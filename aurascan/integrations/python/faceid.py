"""
AuraScan client for Python 3.8+ (Django, Flask, FastAPI, Odoo modules, scripts ...). Standard library only.

    from faceid import FaceId
    faceid = FaceId("https://faceid.myorg.ac.ke",
                    secret_key=os.environ["FACEID_SECRET_KEY"],        # sk_...   server only
                    client_id=os.environ.get("FACEID_CLIENT_ID"),       # fid_...  single sign-on
                    client_secret=os.environ.get("FACEID_CLIENT_SECRET"))

    faceid.verify_token(token)                    # JS SDK flow → {"valid": True, "payload": {...}}
    a = faceid.authorization_url(redirect_uri)    # SSO → a["url"], keep a["state"], a["nonce"], a["code_verifier"]
    claims = faceid.exchange_code(code, redirect_uri, a["code_verifier"], a["nonce"])["claims"]
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

__all__ = ["FaceId", "FaceIdError"]


class FaceIdError(Exception):
    def __init__(self, message, status=0, data=None):
        super().__init__(message)
        self.status, self.data = status, data or {}


def _b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class FaceId:
    def __init__(self, url, secret_key=None, client_id=None, client_secret=None, scopes="openid profile email", timeout=15):
        self.url = url.rstrip("/")
        self.secret_key, self.client_id, self.client_secret = secret_key, client_id, client_secret
        self.scopes, self.timeout = scopes, timeout
        self._disc = self._jwks = None

    # ------------------------------------------------------------------ http
    def _http(self, method, url, body=None, headers=None):
        req = urllib.request.Request(url, data=body, method=method, headers={"Accept": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                data = json.loads(raw)
            except Exception:
                data = {"raw": raw.decode(errors="replace")}
            d = data.get("detail") or data.get("error_description") or data.get("error") or data.get("raw")
            raise FaceIdError(d.get("message", json.dumps(d)) if isinstance(d, dict) else str(d), e.code, data) from None
        except urllib.error.URLError as e:
            raise FaceIdError(f"Cannot reach AuraScan server: {e.reason}") from None

    def _api(self, method, path, body=None):
        if not self.secret_key:
            raise FaceIdError("secret_key is not configured")
        return self._http(method, f"{self.url}/api/v1{path}", None if body is None else json.dumps(body).encode(),
                          {"Content-Type": "application/json", "X-API-Key": self.secret_key})

    # ------------------------------------------------------- SDK flow & members
    def verify_token(self, token, consume=True):
        return self._api("POST", "/token/verify", {"token": token, "consume": consume})

    def link_face(self, challenge_id, **person):
        """Link a passed LIVE face scan (challenge_id from fa.scan() in the browser) to one of your users."""
        return self._api("POST", "/signup", {**person, "challenge_id": challenge_id})

    def add_faces(self, person_id, challenge_id):
        return self._api("POST", f"/persons/{person_id}/faces", {"challenge_id": challenge_id})

    def lookup(self, identifier):
        try:
            return self._api("GET", "/persons/lookup?identifier=" + urllib.parse.quote(str(identifier)))["person"]
        except FaceIdError as e:
            if e.status == 404:
                return None
            raise

    def person(self, person_id):
        return self._api("GET", f"/persons/{person_id}")

    def search_image(self, image, reason, top_k=5):
        """image = data URL, bytes, or a file path. The reason is stored in AuraScan's audit log."""
        if isinstance(image, bytes):
            image = "data:image/jpeg;base64," + base64.b64encode(image).decode()
        elif not str(image).startswith("data:"):
            with open(image, "rb") as f:
                image = "data:image/jpeg;base64," + base64.b64encode(f.read()).decode()
        return self._api("POST", "/search", {"image": image, "reason": reason, "top_k": top_k})

    def set_password(self, person_id, password):
        return self._api("PUT", f"/persons/{person_id}/password", {"password": password})

    def delete_person(self, person_id):
        return self._api("DELETE", f"/persons/{person_id}")

    def health(self):
        return self._http("GET", f"{self.url}/api/v1/health")

    # ---------------------------------------------------- single sign-on (OIDC)
    def discovery(self):
        if not self._disc:
            self._disc = self._http("GET", f"{self.url}/.well-known/openid-configuration")
        return self._disc

    def authorization_url(self, redirect_uri, **extra):
        state, nonce, verifier = _b64u(secrets.token_bytes(32)), _b64u(secrets.token_bytes(32)), _b64u(secrets.token_bytes(48))
        q = {"response_type": "code", "client_id": self.client_id, "redirect_uri": redirect_uri, "scope": self.scopes,
             "state": state, "nonce": nonce, "code_challenge": _b64u(hashlib.sha256(verifier.encode()).digest()),
             "code_challenge_method": "S256", **extra}
        return {"url": self.discovery()["authorization_endpoint"] + "?" + urllib.parse.urlencode(q),
                "state": state, "nonce": nonce, "code_verifier": verifier}

    def exchange_code(self, code, redirect_uri, code_verifier, nonce):
        basic = base64.b64encode(f"{urllib.parse.quote(self.client_id, safe='')}:{urllib.parse.quote(self.client_secret or '', safe='')}".encode()).decode()
        tok = self._http("POST", self.discovery()["token_endpoint"],
                         urllib.parse.urlencode({"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                                                 "code_verifier": code_verifier}).encode(),
                         {"Content-Type": "application/x-www-form-urlencoded", "Authorization": f"Basic {basic}"})
        return {"claims": self.verify_id_token(tok["id_token"], nonce), "access_token": tok.get("access_token")}

    def verify_id_token(self, jwt, nonce=None):
        try:
            h, p, s = jwt.split(".")
            head, claims, sig = json.loads(_b64d(h)), json.loads(_b64d(p)), _b64d(s)
        except Exception:
            raise FaceIdError("Malformed id_token") from None
        if head.get("alg") != "RS256":
            raise FaceIdError("Unexpected algorithm")
        if not self._verify_rs256(f"{h}.{p}".encode(), sig, head.get("kid")):
            self._jwks = None  # key rotation: refresh once
            if not self._verify_rs256(f"{h}.{p}".encode(), sig, head.get("kid")):
                raise FaceIdError("id_token signature is invalid")
        d = self.discovery()
        if claims.get("iss") != d["issuer"]:
            raise FaceIdError("id_token issuer mismatch")
        aud = claims.get("aud")
        if self.client_id not in (aud if isinstance(aud, list) else [aud]):
            raise FaceIdError("id_token audience mismatch")
        if claims.get("exp", 0) < time.time() - 60:
            raise FaceIdError("id_token expired")
        if nonce is not None and not hmac.compare_digest(str(nonce), str(claims.get("nonce", ""))):
            raise FaceIdError("id_token nonce mismatch")
        return claims

    def _verify_rs256(self, msg, sig, kid):
        if not self._jwks:
            self._jwks = self._http("GET", self.discovery()["jwks_uri"])
        for k in self._jwks.get("keys", []):
            if k.get("kty") == "RSA" and (kid is None or k.get("kid") == kid):
                n, e = int.from_bytes(_b64d(k["n"]), "big"), int.from_bytes(_b64d(k["e"]), "big")
                size = (n.bit_length() + 7) // 8
                if len(sig) != size:
                    return False
                em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(size, "big")
                t = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(msg).digest()
                expected = b"\x00\x01" + b"\xff" * (size - len(t) - 3) + b"\x00" + t
                return hmac.compare_digest(em, expected)
        return False
