"""
AuraScan: OpenID Connect provider ("Sign in with AuraScan")

Lets ANY system that supports OpenID Connect / OAuth2 single sign-on use AuraScan as its login,
usually with configuration only: Laravel, WordPress, Moodle, Nextcloud, Keycloak, Auth0, Okta,
Microsoft Entra / Azure AD B2C, Django, Spring Boot, ASP.NET Core, Node, GitLab, Grafana,
ERPNext, mobile apps (AppAuth / flutter_appauth) ...

Flow: Authorization Code (+ optional PKCE)
  1. Client redirects the user to   GET  /oauth/authorize?response_type=code&client_id=...&redirect_uri=...&scope=openid profile email&state=...&nonce=...
  2. AuraScan shows its hosted sign-in page (live face scan / password, following the client's sign-in mode)
  3. AuraScan redirects back to       redirect_uri?code=...&state=...
  4. Client's server calls          POST /oauth/token   (code + client_secret, or PKCE code_verifier)
     → access_token + id_token (RS256 JWT, verifiable with /oauth/jwks)
  5. Optional                       GET  /oauth/userinfo  (Bearer access_token)

Discovery document: /.well-known/openid-configuration

Notes
  * Every sign-in is a fresh live face scan (or password, per mode). AuraScan keeps no SSO session cookie,
    so a shared kiosk or PC never stays signed in.
  * Set FACEREC_PUBLIC_URL (e.g. https://faceid.myschool.ac.ke) in production so the issuer is fixed.
  * The RSA signing key is generated on first start in data/oidc_key.json (pure Python, no extra packages).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Dict, Optional
from urllib.parse import urlencode, urlparse

from fastapi import APIRouter, Depends, Form, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from app import integration as I
from app import main as core

router = APIRouter(tags=["Single sign-on (OpenID Connect)"])
admin_router = APIRouter(prefix="/api/v1/sso-clients", tags=["Single sign-on (OpenID Connect)"])

CODE_TTL = 120            # authorization code lifetime (s)
ACCESS_TTL = 3600         # access token lifetime (s)
ID_TTL = 3600             # id_token lifetime (s)
SCOPES = ["openid", "profile", "email", "phone"]

_codes: Dict[str, dict] = {}
_access: Dict[str, dict] = {}
_lock = threading.Lock()


def init_tables():
    with core.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS oidc_clients(
            id INTEGER PRIMARY KEY, name TEXT, client_id TEXT UNIQUE, secret_hash TEXT,
            redirect_uris TEXT, login_mode TEXT DEFAULT 'face_or_password',
            active INTEGER DEFAULT 1, created_at TEXT, last_used TEXT)""")
        cols = {r[1] for r in c.execute("PRAGMA table_info(oidc_clients)")}
        if "allow_signup" not in cols:
            c.execute("ALTER TABLE oidc_clients ADD COLUMN allow_signup INTEGER DEFAULT 0")


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# =============================================================================
# RSA (RS256) in pure Python, so nothing extra to install on Windows/Linux
# =============================================================================
_SMALL_PRIMES = [p for p in range(3, 2000, 2) if all(p % d for d in range(3, int(p ** 0.5) + 1, 2))]


def _probable_prime(n: int, rounds: int = 40) -> bool:
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d, r = n - 1, 0
    while d % 2 == 0:
        d //= 2
        r += 1
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(r - 1):
            x = pow(x, 2, n)
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int, e: int) -> int:
    while True:
        c = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if (c - 1) % e and _probable_prime(c):
            return c


def _generate_rsa(bits: int = 2048) -> dict:
    e = 65537
    while True:
        p, q = _prime(bits // 2, e), _prime(bits // 2, e)
        if p != q and (p * q).bit_length() == bits:
            break
    n, phi = p * q, (p - 1) * (q - 1)
    d = pow(e, -1, phi)
    return {"n": n, "e": e, "d": d, "p": p, "q": q}


_key: Optional[dict] = None
_key_lock = threading.Lock()


def rsa_key() -> dict:
    global _key
    if _key:
        return _key
    with _key_lock:
        if _key:
            return _key
        path = core.DATA / "oidc_key.json"
        if path.exists():
            k = {a: int(v) for a, v in json.loads(path.read_text(encoding="utf-8")).items()}
        else:
            k = _generate_rsa()
            path.write_text(json.dumps({a: str(v) for a, v in k.items()}), encoding="utf-8")
            try:
                os.chmod(path, 0o600)
            except Exception:
                pass
        k["dp"], k["dq"], k["qi"] = k["d"] % (k["p"] - 1), k["d"] % (k["q"] - 1), pow(k["q"], -1, k["p"])
        k["size"] = (k["n"].bit_length() + 7) // 8
        k["kid"] = b64u(hashlib.sha256(k["n"].to_bytes(k["size"], "big")).digest()[:12])
        _key = k
        return k


_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def rs256_sign(msg: bytes) -> bytes:
    k = rsa_key()
    t = _SHA256_PREFIX + hashlib.sha256(msg).digest()
    em = b"\x00\x01" + b"\xff" * (k["size"] - len(t) - 3) + b"\x00" + t
    m = int.from_bytes(em, "big")
    s1, s2 = pow(m, k["dp"], k["p"]), pow(m, k["dq"], k["q"])
    s = s2 + ((k["qi"] * (s1 - s2)) % k["p"]) * k["q"]
    return s.to_bytes(k["size"], "big")


def jwt_rs256(payload: dict) -> str:
    head = {"alg": "RS256", "typ": "JWT", "kid": rsa_key()["kid"]}
    msg = b64u(json.dumps(head, separators=(",", ":")).encode()) + "." + b64u(json.dumps(payload, separators=(",", ":")).encode())
    return msg + "." + b64u(rs256_sign(msg.encode()))


def jwks() -> dict:
    k = rsa_key()
    return {"keys": [{"kty": "RSA", "use": "sig", "alg": "RS256", "kid": k["kid"],
                      "n": b64u(k["n"].to_bytes(k["size"], "big")), "e": b64u(k["e"].to_bytes(3, "big"))}]}


# =============================================================================
# Helpers
# =============================================================================
def issuer(request: Request) -> str:
    env = os.environ.get("FACEREC_PUBLIC_URL", "").strip().rstrip("/")
    if env:
        return env
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host.split(',')[0].strip()}"


def get_client(client_id: str) -> Optional[dict]:
    if not client_id:
        return None
    with core.db() as c:
        r = c.execute("SELECT * FROM oidc_clients WHERE client_id=? AND active=1", (client_id,)).fetchone()
    return dict(r) if r else None


def caller_name(client: dict) -> str:
    return f"{client['name']} (SSO)"


def redirect_ok(client: dict, uri: str) -> bool:
    allowed = [u.strip() for u in (client.get("redirect_uris") or "").splitlines() if u.strip()]
    return bool(uri) and uri in allowed


def _err_page(title: str, msg: str, status: int = 400) -> HTMLResponse:
    org = core.setting("org_name") or "AuraScan"
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_h(title)}</title><body style="font-family:system-ui,Segoe UI,sans-serif;background:#f1f5f9;display:grid;place-items:center;min-height:100vh;margin:0">
<div style="background:#fff;padding:28px;border-radius:18px;max-width:440px;box-shadow:0 10px 40px rgba(0,0,0,.08)">
<h2 style="margin:0 0 8px;color:#b91c1c">{_h(title)}</h2><p style="color:#475569;line-height:1.5">{_h(msg)}</p>
<p style="color:#94a3b8;font-size:13px;margin-bottom:0">{_h(org)} · AuraScan sign-in</p></div>""", status_code=status)


def _h(s) -> str:
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def _redirect_with(uri: str, params: dict) -> str:
    sep = "&" if "?" in uri else "?"
    return uri + sep + urlencode({k: v for k, v in params.items() if v not in (None, "")})


def _check_login_token(token: str, client: dict) -> dict:
    """Validates a AuraScan sign-in token (from /api/v1/login) for this SSO client and consumes it."""
    try:
        h, p, sig = token.split(".")
        good = hmac.new(core.setting("secret").encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(I._unb64(sig), good):
            raise ValueError
        payload = json.loads(I._unb64(p))
    except Exception:
        raise HTTPException(400, "Invalid sign-in token")
    now = time.time()
    if payload.get("exp", 0) < now:
        raise HTTPException(400, "Sign-in expired. Please try again.")
    if payload.get("app") != caller_name(client):
        raise HTTPException(400, "This sign-in was not made for this application")
    with _lock:
        if payload["jti"] in I._used_jti:
            raise HTTPException(400, "Sign-in already used")
        I._used_jti[payload["jti"]] = payload["exp"]
    return payload


def user_claims(pid: int, scope: str, method: str, auth_time: int) -> dict:
    p = I.get_person(int(pid))
    if not p or not p.get("active") or not p.get("access_allowed"):
        raise HTTPException(403, "Account disabled")
    sc = set((scope or "openid").split())
    parts = (p.get("name") or "").split()
    cl = {"sub": str(p["id"]), "auth_time": auth_time,
          "amr": ["face"] if method == "face" else ["pwd"] if method == "password" else ["pwd", "face", "mfa"],
          "auth_method": method, "external_id": p.get("external_id") or "", "person_code": p.get("person_code") or ""}
    if "profile" in sc:
        cl.update({"name": p.get("name") or "", "given_name": parts[0] if parts else "",
                   "family_name": " ".join(parts[1:]) if len(parts) > 1 else "",
                   "preferred_username": p.get("username") or p.get("email") or p.get("person_code") or str(p["id"]),
                   "role": p.get("role") or "", "group": p.get("group_name") or ""})
    if "email" in sc and p.get("email"):
        cl.update({"email": p["email"], "email_verified": False})
    if "phone" in sc and p.get("phone"):
        cl.update({"phone_number": p["phone"], "phone_number_verified": False})
    return cl


def _cleanup():
    now = time.time()
    with _lock:
        for d in (_codes, _access):
            for k in [k for k, v in d.items() if v["exp"] < now]:
                d.pop(k, None)


# =============================================================================
# Discovery & keys
# =============================================================================
@router.get("/.well-known/openid-configuration", summary="OpenID Connect discovery document")
def discovery(request: Request):
    iss = issuer(request)
    return {
        "issuer": iss,
        "authorization_endpoint": f"{iss}/oauth/authorize",
        "token_endpoint": f"{iss}/oauth/token",
        "userinfo_endpoint": f"{iss}/oauth/userinfo",
        "jwks_uri": f"{iss}/oauth/jwks",
        "end_session_endpoint": f"{iss}/oauth/logout",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query", "form_post"],
        "grant_types_supported": ["authorization_code"],
        "subject_types_supported": ["public"],
        "id_token_signing_alg_values_supported": ["RS256"],
        "scopes_supported": SCOPES,
        "token_endpoint_auth_methods_supported": ["client_secret_basic", "client_secret_post", "none"],
        "code_challenge_methods_supported": ["S256", "plain"],
        "acr_values_supported": ["face", "pwd"],
        "claims_supported": ["acr", "sub", "name", "given_name", "family_name", "preferred_username", "email", "email_verified",
                             "phone_number", "external_id", "person_code", "role", "group", "amr", "auth_time", "auth_method"],
    }


@router.get("/oauth/jwks", summary="Public keys for verifying id_tokens")
def get_jwks():
    return jwks()


# =============================================================================
# Authorization endpoint: hosted sign-in page
# =============================================================================
@router.get("/oauth/authorize", response_class=HTMLResponse, summary="Start sign-in (browser redirect)")
def authorize(request: Request, client_id: str = "", redirect_uri: str = "", response_type: str = "code",
              scope: str = "openid", state: str = "", nonce: str = "", code_challenge: str = "",
              code_challenge_method: str = "", prompt: str = "", login_hint: str = "", acr_values: str = "",
              response_mode: str = ""):
    client = get_client(client_id)
    if not client:
        return _err_page("Unknown application", "This application is not registered with AuraScan (client_id not found or disabled).")
    if not redirect_ok(client, redirect_uri):
        return _err_page("Redirect address not allowed",
                         f"The return address '{redirect_uri}' is not registered for “{client['name']}”. An administrator must add it in AuraScan → Developers / API → Single sign-on.")
    if response_mode not in ("", "query", "form_post"):
        return RedirectResponse(_redirect_with(redirect_uri, {"error": "invalid_request", "error_description": "Unsupported response_mode", "state": state}), 302)
    if response_type != "code":
        return RedirectResponse(_redirect_with(redirect_uri, {"error": "unsupported_response_type", "state": state}), 302)
    if "openid" not in scope.split():
        scope = "openid " + scope
    if code_challenge and code_challenge_method not in ("", "S256", "plain"):
        return RedirectResponse(_redirect_with(redirect_uri, {"error": "invalid_request", "error_description": "Unsupported code_challenge_method", "state": state}), 302)
    if prompt == "none":  # no SSO session: every sign-in needs the person present
        return RedirectResponse(_redirect_with(redirect_uri, {"error": "login_required", "state": state}), 302)

    params = {"client_id": client_id, "redirect_uri": redirect_uri, "scope": scope, "state": state, "nonce": nonce,
              "code_challenge": code_challenge, "code_challenge_method": code_challenge_method or ("plain" if code_challenge else ""),
              "login_hint": login_hint, "issuer": issuer(request), "allow_signup": bool(client.get("allow_signup")),
              "force_face": "face" in acr_values.split(), "response_mode": response_mode}
    html = (core.STATIC / "authorize.html").read_text(encoding="utf-8")
    v = int((core.STATIC / "faceauth.js").stat().st_mtime)
    html = (html.replace("__PARAMS__", json.dumps(params).replace("<", "\\u003c"))
                .replace("__APP__", _h(client["name"]))
                .replace("__ORG__", _h(core.setting("org_name") or "AuraScan"))
                .replace("__V__", str(v)))
    return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                                       "Content-Security-Policy": "frame-ancestors 'none'"})


class CompleteIn(BaseModel):
    token: str
    client_id: str
    redirect_uri: str
    scope: str = "openid"
    state: str = ""
    nonce: str = ""
    code_challenge: str = ""
    code_challenge_method: str = ""
    issuer: str = ""
    force_face: bool = False
    response_mode: str = ""


def _form_post_page(action: str, fields: dict) -> HTMLResponse:
    """OAuth 2.0 Form Post Response Mode: the browser POSTs the result to the app (used by ASP.NET, Azure-style clients)."""
    inputs = "".join(f'<input type="hidden" name="{_h(k)}" value="{_h(v)}">' for k, v in fields.items() if v)
    return HTMLResponse(f'<!doctype html><html><head><meta charset="utf-8"><title>Signing in…</title></head>'
                        f'<body onload="document.forms[0].submit()"><form method="post" action="{_h(action)}">{inputs}'
                        f'<noscript><button type="submit">Continue</button></noscript></form></body></html>',
                        headers={"Cache-Control": "no-store"})


@router.post("/oauth/authorize/complete", include_in_schema=False)
def authorize_complete(body: CompleteIn, request: Request):
    client = get_client(body.client_id)
    if not client or not redirect_ok(client, body.redirect_uri):
        raise HTTPException(400, "Invalid application or return address")
    payload = _check_login_token(body.token, client)
    _cleanup()
    code = secrets.token_urlsafe(32)
    with _lock:
        method = payload.get("method", "face")
        if body.force_face and "face" not in method:
            raise HTTPException(400, "This step needs a live face scan. A password alone is not enough.")
        _codes[code] = {"client_id": client["client_id"], "redirect_uri": body.redirect_uri, "pid": int(payload["sub"]),
                        "method": "face" if method == "face_signup" else method, "scope": body.scope, "nonce": body.nonce,
                        "cc": body.code_challenge, "ccm": body.code_challenge_method or "plain",
                        "issuer": body.issuer or issuer(request), "auth_time": int(payload.get("iat", time.time())),
                        "acr": "face" if "face" in method else "pwd",
                        "exp": time.time() + CODE_TTL}
    with core.db() as c:
        c.execute("UPDATE oidc_clients SET last_used=? WHERE id=?", (core.now_iso(), client["id"]))
    out = {"redirect": _redirect_with(body.redirect_uri, {"code": code, "state": body.state})}
    if body.response_mode == "form_post":
        out["form_post"] = {"action": body.redirect_uri, "fields": {"code": code, "state": body.state}}
    return out


@router.get("/oauth/cancel", include_in_schema=False)
def authorize_cancel(client_id: str, redirect_uri: str, state: str = "", response_mode: str = ""):
    client = get_client(client_id)
    if not client or not redirect_ok(client, redirect_uri):
        return _err_page("Sign-in cancelled", "You can close this window.")
    if response_mode == "form_post":
        return _form_post_page(redirect_uri, {"error": "access_denied", "error_description": "The user cancelled sign-in", "state": state})
    return RedirectResponse(_redirect_with(redirect_uri, {"error": "access_denied", "error_description": "The user cancelled sign-in", "state": state}), 302)


# =============================================================================
# Token & userinfo endpoints (server to server)
# =============================================================================
def _oauth_error(error: str, desc: str, status: int = 400):
    return JSONResponse({"error": error, "error_description": desc}, status_code=status,
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@router.post("/oauth/token", summary="Exchange an authorization code for tokens")
def token(request: Request, grant_type: str = Form(""), code: str = Form(""), redirect_uri: str = Form(""),
          client_id: str = Form(""), client_secret: str = Form(""), code_verifier: str = Form(""),
          authorization: Optional[str] = Header(None)):
    if authorization and authorization.lower().startswith("basic "):
        try:
            from urllib.parse import unquote
            cid, _, csec = base64.b64decode(authorization[6:]).decode().partition(":")
            client_id, client_secret = unquote(cid), unquote(csec)
        except Exception:
            return _oauth_error("invalid_client", "Malformed Basic credentials", 401)
    if grant_type != "authorization_code":
        return _oauth_error("unsupported_grant_type", "Only authorization_code is supported")
    client = get_client(client_id)
    if not client:
        return _oauth_error("invalid_client", "Unknown client", 401)
    with _lock:
        rec = _codes.pop(code, None)
    if not rec or rec["exp"] < time.time() or rec["client_id"] != client_id:
        return _oauth_error("invalid_grant", "Code is invalid, expired or already used")
    if rec["redirect_uri"] != redirect_uri:
        return _oauth_error("invalid_grant", "redirect_uri does not match")
    # Client authentication: secret, or PKCE for public clients (SPA / mobile)
    secret_ok = bool(client_secret) and hmac.compare_digest(I._hash(client_secret), client["secret_hash"])
    if client_secret and not secret_ok:
        return _oauth_error("invalid_client", "Wrong client secret", 401)
    if rec["cc"]:
        calc = b64u(hashlib.sha256(code_verifier.encode()).digest()) if rec["ccm"] == "S256" else code_verifier
        if not code_verifier or not hmac.compare_digest(calc, rec["cc"]):
            return _oauth_error("invalid_grant", "PKCE code_verifier does not match")
    elif not secret_ok:
        return _oauth_error("invalid_client", "Client authentication required", 401)

    claims = user_claims(rec["pid"], rec["scope"], rec["method"], rec["auth_time"])
    now = int(time.time())
    at = secrets.token_urlsafe(32)
    with _lock:
        _access[at] = {"pid": rec["pid"], "scope": rec["scope"], "method": rec["method"], "auth_time": rec["auth_time"],
                       "client_id": client_id, "exp": time.time() + ACCESS_TTL}
    idt = {**claims, "iss": rec["issuer"], "aud": client_id, "azp": client_id, "iat": now, "exp": now + ID_TTL,
           "at_hash": b64u(hashlib.sha256(at.encode()).digest()[:16])}
    if rec["nonce"]:
        idt["nonce"] = rec["nonce"]
    idt["acr"] = rec.get("acr", "face")
    I.log_event(rec["pid"], claims.get("name") or "", "sso_token", 1, f"SSO:{client['name']}")
    return JSONResponse({"access_token": at, "token_type": "Bearer", "expires_in": ACCESS_TTL,
                         "id_token": jwt_rs256(idt), "scope": rec["scope"]},
                        headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


@router.api_route("/oauth/userinfo", methods=["GET", "POST"], summary="Signed-in user's profile (Bearer access token)")
async def userinfo(request: Request, authorization: Optional[str] = Header(None), access_token: str = Query("")):
    tok = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else access_token
    if not tok and request.method == "POST":
        try:
            tok = (await request.form()).get("access_token", "")
        except Exception:
            tok = ""
    rec = _access.get(tok or "")
    if not rec or rec["exp"] < time.time():
        return JSONResponse({"error": "invalid_token"}, status_code=401, headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})
    return user_claims(rec["pid"], rec["scope"], rec["method"], rec["auth_time"])


@router.get("/oauth/logout", include_in_schema=False)
def logout(post_logout_redirect_uri: str = "", client_id: str = "", state: str = "", id_token_hint: str = ""):
    # AuraScan keeps no SSO session, so there is nothing to end here. Return to the app if the address is registered.
    cid = client_id
    if not cid and id_token_hint:
        try:
            cid = json.loads(b64u_dec(id_token_hint.split(".")[1])).get("aud", "")
        except Exception:
            cid = ""
    client = get_client(cid)
    if client and post_logout_redirect_uri:
        base = lambda u: "{0.scheme}://{0.netloc}".format(urlparse(u))
        if any(base(u) == base(post_logout_redirect_uri) for u in (client["redirect_uris"] or "").splitlines() if u.strip()):
            return RedirectResponse(_redirect_with(post_logout_redirect_uri, {"state": state}), 302)
    return _err_page("Signed out", "You have been signed out. You can close this window.", 200)


# =============================================================================
# Admin: manage SSO applications
# =============================================================================
class ClientIn(BaseModel):
    name: str
    redirect_uris: str
    login_mode: str = "face_or_password"
    allow_signup: bool = False


class ClientUpdate(BaseModel):
    name: Optional[str] = None
    redirect_uris: Optional[str] = None
    login_mode: Optional[str] = None
    allow_signup: Optional[bool] = None


def _admin(caller: I.Caller = Depends(I.api_caller)):
    if not caller.is_admin:
        raise HTTPException(403, "Admin only")
    return caller


def _clean_uris(text: str) -> str:
    out = []
    for u in text.replace(",", "\n").splitlines():
        u = u.strip()
        if not u:
            continue
        pu = urlparse(u)
        if not pu.scheme or (pu.scheme in ("http", "https") and not pu.netloc) or "#" in u:
            raise HTTPException(400, f"Invalid redirect address: {u}")
        out.append(u)
    if not out:
        raise HTTPException(400, "Add at least one redirect (callback) address")
    return "\n".join(dict.fromkeys(out))


@admin_router.get("", summary="List SSO applications (admin)")
def list_clients(_=Depends(_admin)):
    with core.db() as c:
        rows = c.execute("SELECT id,name,client_id,redirect_uris,login_mode,allow_signup,active,created_at,last_used FROM oidc_clients ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


@admin_router.post("", summary="Register an SSO application (admin). The secret is shown only once.")
def create_client(body: ClientIn, _=Depends(_admin)):
    if body.login_mode not in I.LOGIN_MODES:
        raise HTTPException(400, "Invalid login_mode")
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    uris = _clean_uris(body.redirect_uris)
    cid, csec = "fid_" + secrets.token_urlsafe(18), "fsec_" + secrets.token_urlsafe(32)
    with core.db() as c:
        c.execute("INSERT INTO oidc_clients(name,client_id,secret_hash,redirect_uris,login_mode,allow_signup,created_at) VALUES(?,?,?,?,?,?,?)",
                  (body.name.strip(), cid, I._hash(csec), uris, body.login_mode, 1 if body.allow_signup else 0, core.now_iso()))
    return {"name": body.name.strip(), "client_id": cid, "client_secret": csec, "redirect_uris": uris,
            "login_mode": body.login_mode, "allow_signup": body.allow_signup}


@admin_router.put("/{cid}", summary="Update an SSO application (admin)")
def update_client(cid: int, body: ClientUpdate, _=Depends(_admin)):
    sets, vals = [], []
    if body.name is not None:
        sets.append("name=?"); vals.append(body.name.strip())
    if body.redirect_uris is not None:
        sets.append("redirect_uris=?"); vals.append(_clean_uris(body.redirect_uris))
    if body.login_mode is not None:
        if body.login_mode not in I.LOGIN_MODES:
            raise HTTPException(400, "Invalid login_mode")
        sets.append("login_mode=?"); vals.append(body.login_mode)
    if body.allow_signup is not None:
        sets.append("allow_signup=?"); vals.append(1 if body.allow_signup else 0)
    if sets:
        with core.db() as c:
            c.execute(f"UPDATE oidc_clients SET {','.join(sets)} WHERE id=?", (*vals, cid))
    return {"ok": True}


@admin_router.post("/{cid}/rotate-secret", summary="Issue a new client secret (admin)")
def rotate_secret(cid: int, _=Depends(_admin)):
    csec = "fsec_" + secrets.token_urlsafe(32)
    with core.db() as c:
        c.execute("UPDATE oidc_clients SET secret_hash=? WHERE id=?", (I._hash(csec), cid))
    return {"client_secret": csec}


@admin_router.delete("/{cid}", summary="Disable an SSO application (admin)")
def delete_client(cid: int, _=Depends(_admin)):
    with core.db() as c:
        c.execute("UPDATE oidc_clients SET active=0 WHERE id=?", (cid,))
    return {"ok": True}
