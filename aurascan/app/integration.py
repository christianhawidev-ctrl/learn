"""
AuraScan — Integration API (/api/v1)

Rules enforced by this module
  1. SIGN-UP requires a LIVE FACE SCAN (head-turn liveness challenge). Uploaded pictures are NOT accepted.
  2. SIGN-IN depends on the integrating application's login mode (set per API key):
        face_only          – face scan only (for systems that need face alone)
        face_or_password   – face scan OR username/email + password
        face_and_password  – username/email + password, THEN face scan (2-step)
  3. PICTURES (uploads / single photos) are used ONLY to SEARCH the database for a member's information
     (secret key / admin only).

Authentication
  * X-API-Key: pk_...  public key  – browser/mobile. Allowed: config, liveness, signup, login, token verify
  * X-API-Key: sk_...  secret key  – server only. Also: search, person lookup, add face scans, set password, delete
  * X-Auth-Token / Authorization: Bearer <admin session> – admin dashboard (full access)
"""
import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from typing import Dict, List, Optional

import cv2
import numpy as np
from fastapi import APIRouter, Cookie, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import main as core

router = APIRouter(prefix="/api/v1", tags=["Integration API"])

TOKEN_TTL = 300          # login token lifetime (s)
PENDING_TTL = 180        # 2-step: time allowed between password step and face step (s)
CHALLENGE_TTL = 120      # face scan (liveness challenge) lifetime (s)
CENTER_YAW = 0.12        # |yaw| below this = looking straight
TURN_YAW = 0.25          # |yaw| above this = head turned
MAX_FAILS, FAIL_WINDOW = 5, 600

LOGIN_MODES = {
    "face_only": "Face scan only",
    "face_or_password": "Face scan OR username & password",
    "face_and_password": "Username & password AND face scan (2-step)",
}


# =============================================================================
# API keys & callers
# =============================================================================
def _hash(k: str) -> str:
    return hashlib.sha256(k.encode()).hexdigest()


def _new_key(kind: str) -> str:
    return ("pk_" if kind == "public" else "sk_") + secrets.token_urlsafe(28)


def _store_key(name: str, kind: str, key: str, mode: str):
    with core.db() as c:
        c.execute(
            "INSERT INTO api_keys(name,kind,key_hash,prefix,created_at,login_mode) VALUES(?,?,?,?,?,?)",
            (name, kind, _hash(key), key[:10], core.now_iso(), mode),
        )


def default_mode() -> str:
    m = core.setting("default_login_mode")
    return m if m in LOGIN_MODES else "face_or_password"


class Caller:
    def __init__(self, kind, name, key_id=None, login_mode=None, allow_signup=True):
        self.kind, self.name, self.key_id, self.allow_signup = kind, name, key_id, allow_signup
        self.login_mode = login_mode if login_mode in LOGIN_MODES else default_mode()

    @property
    def label(self):
        return f"API:{self.name}" if self.key_id else "Dashboard"

    @property
    def is_admin(self):
        return self.kind == "admin"


def api_caller(
    x_api_key: Optional[str] = Header(None),
    authorization: Optional[str] = Header(None),
    x_auth_token: Optional[str] = Header(None, include_in_schema=False),
    api_key: Optional[str] = Query(None, include_in_schema=False),
    token: Optional[str] = Query(None, include_in_schema=False),
    fid_session: Optional[str] = Cookie(None, include_in_schema=False),
) -> Caller:
    key = x_api_key or api_key
    if key:
        with core.db() as c:
            r = c.execute("SELECT * FROM api_keys WHERE key_hash=? AND active=1", (_hash(key),)).fetchone()
            if r:
                c.execute("UPDATE api_keys SET last_used=? WHERE id=?", (core.now_iso(), r["id"]))
        if not r and key.startswith("fid_"):
            # An SSO application's client_id works as its public key (used by the hosted /oauth/authorize page)
            with core.db() as c:
                o = c.execute("SELECT * FROM oidc_clients WHERE client_id=? AND active=1", (key,)).fetchone()
            if o:
                return Caller("public", f"{o['name']} (SSO)", f"sso{o['id']}", o["login_mode"], bool(o["allow_signup"]))
        if not r:
            raise HTTPException(401, "Invalid or revoked API key")
        return Caller(r["kind"], r["name"], r["id"], r["login_mode"])
    for t in (x_auth_token, token, authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None, fid_session):
        if t:
            u = core.verify_token(t)
            if u:
                return Caller("admin", u["username"])
    raise HTTPException(401, "Missing credentials: send an X-API-Key header")


def secret_caller(caller: Caller = Depends(api_caller)) -> Caller:
    if caller.kind == "public":
        raise HTTPException(403, "This endpoint needs a SECRET key (sk_...). Call it from your server, never from browser code.")
    return caller


class KeyIn(BaseModel):
    name: str
    kind: str = "public"
    login_mode: str = "face_or_password"


class KeyUpdate(BaseModel):
    name: Optional[str] = None
    login_mode: Optional[str] = None


@router.get("/keys", summary="List API keys (admin)")
def list_keys(user=Depends(core.admin_only)):
    with core.db() as c:
        return [dict(r) for r in c.execute(
            "SELECT id,name,kind,prefix,login_mode,active,created_at,last_used FROM api_keys ORDER BY id DESC")]


@router.post("/keys", summary="Create an API key (admin). The full key is shown only once.")
def create_key(body: KeyIn, user=Depends(core.admin_only)):
    if body.kind not in ("public", "secret"):
        raise HTTPException(400, "kind must be 'public' or 'secret'")
    if body.login_mode not in LOGIN_MODES:
        raise HTTPException(400, f"login_mode must be one of {list(LOGIN_MODES)}")
    key = _new_key(body.kind)
    _store_key(body.name.strip() or "Unnamed", body.kind, key, body.login_mode)
    return {"key": key, "kind": body.kind, "name": body.name, "login_mode": body.login_mode}


@router.put("/keys/{kid}", summary="Change an API key's name or sign-in mode (admin)")
def update_key(kid: int, body: KeyUpdate, user=Depends(core.admin_only)):
    with core.db() as c:
        if body.login_mode is not None:
            if body.login_mode not in LOGIN_MODES:
                raise HTTPException(400, "Invalid login_mode")
            c.execute("UPDATE api_keys SET login_mode=? WHERE id=?", (body.login_mode, kid))
        if body.name:
            c.execute("UPDATE api_keys SET name=? WHERE id=?", (body.name, kid))
    return {"ok": True}


@router.delete("/keys/{kid}", summary="Revoke an API key (admin)")
def revoke_key(kid: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("UPDATE api_keys SET active=0 WHERE id=?", (kid,))
    return {"ok": True}


@router.get("/demo-key", include_in_schema=False)
def demo_key(mode: str = "face_or_password"):
    """Public keys used by the bundled /demo page — one per sign-in mode (public keys are safe to expose)."""
    if mode not in LOGIN_MODES:
        mode = "face_or_password"
    skey = f"demo_key_{mode}"
    k = core.get_settings().get(skey)
    if k:
        with core.db() as c:
            if c.execute("SELECT 1 FROM api_keys WHERE key_hash=? AND active=1", (_hash(k),)).fetchone():
                return {"key": k, "login_mode": mode}
    k = _new_key("public")
    _store_key(f"Demo page ({LOGIN_MODES[mode]})", "public", k, mode)
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (skey, k))
    return {"key": k, "login_mode": mode}


@router.get("/config", summary="Sign-in rules for the calling application (the SDK reads this automatically)")
def config(caller: Caller = Depends(api_caller)):
    mode = caller.login_mode
    return {
        "app": caller.name, "login_mode": mode, "login_mode_label": LOGIN_MODES[mode],
        "face_login": True,
        "password_login": mode == "face_or_password",
        "two_step": mode == "face_and_password",
        "password_required_at_signup": mode != "face_only",
        "password_min_length": core.setting("password_min_length", int),
        "signup_requires_live_scan": True, "photo_upload_for_signup": False,
    }


# =============================================================================
# Helpers
# =============================================================================
def person_public(p: dict, full: bool = True) -> dict:
    try:
        meta = json.loads(p.get("metadata") or "{}")
    except Exception:
        meta = {}
    out = {
        "id": p["id"], "name": p["name"], "email": p.get("email") or "", "username": p.get("username") or "",
        "external_id": p.get("external_id") or "", "person_code": p.get("person_code") or "",
        "role": p.get("role") or "", "group": p.get("group_name") or "",
    }
    if full:
        out.update(
            phone=p.get("phone") or "", notes=p.get("notes") or "", metadata=meta,
            access_allowed=bool(p.get("access_allowed")), active=bool(p.get("active")),
            has_password=bool(p.get("password_hash")), created_at=p.get("created_at"),
            photo_url=f"/api/v1/persons/{p['id']}/photo",
        )
    return out


def get_person(pid: int) -> Optional[dict]:
    with core.db() as c:
        r = c.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else None


def find_by_identifier(ident: str) -> Optional[dict]:
    ident = (ident or "").strip()
    if not ident:
        return None
    with core.db() as c:
        r = c.execute(
            """SELECT * FROM people WHERE (email<>'' AND email=? COLLATE NOCASE)
               OR (username<>'' AND username=? COLLATE NOCASE) OR (external_id<>'' AND external_id=?)
               OR (person_code<>'' AND person_code=? COLLATE NOCASE) LIMIT 1""",
            (ident, ident, ident, ident),
        ).fetchone()
    return dict(r) if r else None


def person_scores(feat: np.ndarray) -> Dict[int, float]:
    eng = core.engine
    if eng.matrix.shape[0] == 0:
        return {}
    sims = eng.matrix @ feat
    best: Dict[int, float] = {}
    for pid, s in zip(eng.person_ids, sims):
        if s > best.get(pid, -2):
            best[pid] = float(s)
    return best


def yaw_of(face) -> float:
    """Head turn, measured along the eye line so that tilting/rotating a photo does not count."""
    from app import liveness as lv
    return lv.yaw_rp(face)


def turn_is_3d(img, frontal_face, face) -> bool:
    """A real head turn: eye line roughly level, not a rotated flat picture, and the nose moves
    out of the plane of the eyes and mouth (3D parallax). Printed photos and screens fail this."""
    from app import liveness as lv
    if frontal_face is None or abs(lv.roll_deg(face)) > lv.MAX_ROLL:
        return False
    if lv.parallax(frontal_face, face) < lv.PARALLAX_MIN:
        return False
    return not lv.rotated_flat_face(img, face)


def passive_live_score(img, face):
    """Passive photo/screen score (0-1) for API face scans; None if disabled or unavailable."""
    if core.setting("api_liveness") != "1":
        return None
    from app import liveness as lv
    if min(face[2], face[3]) < 60:
        return None
    return lv.passive.score(img, face)


def save_face(pid: int, img, face, feat) -> int:
    crop = core.crop_with_pad(img, face[:4])
    fname = f"{pid}_{int(time.time() * 1000)}_{secrets.token_hex(3)}.jpg"
    core.write_image_bytes(core.FACES_DIR / fname, cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tobytes())
    with core.db() as c:
        cur = c.execute(
            "INSERT INTO faces(person_id,embedding,image_path,quality,created_at) VALUES(?,?,?,?,?)",
            (pid, core.seal_bytes(feat.tobytes()), f"faces/{fname}", float(face[14]), core.now_iso()),
        )
        return cur.lastrowid


def log_event(pid, name, typ, conf, source, snapshot=None):
    with core.db() as c:
        c.execute(
            "INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
            (pid, name, typ, float(conf or 0), source, snapshot, core.now_iso()),
        )


# ---- passwords ----
def set_password(pid: int, pw: str):
    salt = secrets.token_hex(16)
    with core.db() as c:
        c.execute("UPDATE people SET password_hash=?, pw_salt=? WHERE id=?", (core.hash_pw(pw, salt), salt, pid))


def check_password(p: dict, pw: str) -> bool:
    if not p or not p.get("password_hash") or not pw:
        return False
    return hmac.compare_digest(p["password_hash"], core.hash_pw(pw, p["pw_salt"]))


def validate_password(pw: str):
    n = core.setting("password_min_length", int)
    if not pw or len(pw) < n:
        raise HTTPException(400, f"Password must be at least {n} characters")
    if pw.isdigit() or pw.isalpha():
        raise HTTPException(400, "Password must contain both letters and numbers")


# ---- lockout ----
_fails: Dict[str, list] = {}
_fail_lock = threading.Lock()


def _check_lock(key):
    now = time.time()
    with _fail_lock:
        arr = [t for t in _fails.get(key, []) if now - t < FAIL_WINDOW]
        _fails[key] = arr
        if len(arr) >= MAX_FAILS:
            raise HTTPException(429, f"Too many failed sign-in attempts. Try again in {int((FAIL_WINDOW - (now - arr[0])) / 60) + 1} min.")


def _add_fail(key):
    with _fail_lock:
        _fails.setdefault(key, []).append(time.time())


def _clear_fails(key):
    with _fail_lock:
        _fails.pop(key, None)


# ---- signed login tokens (JWT HS256) ----
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_login_token(p: dict, score: float, method: str, app: str) -> str:
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": "faceid-pro", "sub": str(p["id"]), "name": p["name"], "email": p.get("email") or "",
        "username": p.get("username") or "", "external_id": p.get("external_id") or "",
        "method": method, "face_score": round(score, 4) if score else None, "liveness": "face" in method,
        "app": app, "iat": now, "exp": now + TOKEN_TTL, "jti": secrets.token_hex(12),
    }
    msg = f"{_b64(json.dumps(header, separators=(',', ':')).encode())}.{_b64(json.dumps(payload, separators=(',', ':')).encode())}"
    sig = hmac.new(core.setting("secret").encode(), msg.encode(), hashlib.sha256).digest()
    return f"{msg}.{_b64(sig)}"


_used_jti: Dict[str, float] = {}


# =============================================================================
# LIVE FACE SCAN (liveness challenge) — used for sign-up, sign-in and re-enrolment
# =============================================================================
_challenges: Dict[str, dict] = {}
_ch_lock = threading.Lock()


@router.post("/scan/start", summary="Start a live face scan (look straight → turn head → turn other way → straight)")
def scan_start(caller: Caller = Depends(api_caller)):
    now = time.time()
    with _ch_lock:
        for k in [k for k, v in _challenges.items() if v["exp"] < now]:
            _challenges.pop(k, None)
        first = secrets.choice(["LEFT", "RIGHT"])
        second = "RIGHT" if first == "LEFT" else "LEFT"
        steps = [
            {"id": "center", "instruction": "Look straight at the camera"},
            {"id": "turn1", "instruction": f"Slowly turn your head to the {first}"},
            {"id": "turn2", "instruction": f"Now turn your head to the {second}"},
            {"id": "center2", "instruction": "Look straight at the camera again"},
        ]
        cid = secrets.token_urlsafe(16)
        _challenges[cid] = {"exp": now + CHALLENGE_TTL, "steps": steps, "idx": 0, "sign": 0, "frontal": None,
                            "captures": [], "passed": False, "used": False, "n": 0, "caller": caller.key_id or caller.name}
    return {"challenge_id": cid, "steps": steps, "expires_in": CHALLENGE_TTL}


class FrameIn(BaseModel):
    challenge_id: str
    image: str = Field(..., description="A live camera frame (JPEG data URL)")


@router.post("/scan/frame", summary="Send one live camera frame for the active face scan")
def scan_frame(body: FrameIn, caller: Caller = Depends(api_caller)):
    ch = _challenges.get(body.challenge_id)
    if not ch or ch["exp"] < time.time():
        raise HTTPException(410, "Face scan expired — start again")
    ch["n"] += 1
    if ch["n"] > 500:
        raise HTTPException(429, "Too many frames — start again")
    total = len(ch["steps"])
    if ch["passed"]:
        return {"passed": True, "step_index": total, "total": total, "instruction": "Done"}
    img = core.decode_data_url(body.image)
    faces = core.engine.detect(img)
    step = ch["steps"][ch["idx"]]
    resp = {"passed": False, "step_index": ch["idx"], "total": total, "step": step["id"], "instruction": step["instruction"]}
    if len(faces) == 0:
        return {**resp, "message": "No face detected"}
    if len(faces) > 1:
        return {**resp, "message": "Only one person should be in view"}
    face = faces[0]
    if min(face[2], face[3]) < core.setting("min_face_size", int):
        return {**resp, "message": "Move closer to the camera"}
    yaw = yaw_of(face)
    resp["yaw"] = round(yaw, 3)
    sc = passive_live_score(img, face)
    if sc is not None:
        ch.setdefault("live_scores", []).append(sc)
    ok = False
    if step["id"] in ("center", "center2") and abs(yaw) < CENTER_YAW:
        feat, _ = core.engine.embed(img, face)
        if step["id"] == "center":
            ch["frontal"] = feat
            ch["frontal_face"] = face.copy()
            ch["captures"] = [(img, face, feat)]
            ok = True
        else:
            if float(ch["frontal"] @ feat) < 0.45:
                ch["idx"], ch["captures"] = 0, []
                return {**resp, "step_index": 0, "step": "center", "instruction": ch["steps"][0]["instruction"],
                        "message": "A different face appeared — starting over"}
            ch["captures"].append((img, face, feat))
            f = ch["frontal"] + feat
            ch["frontal"] = f / (np.linalg.norm(f) + 1e-9)
            ok = True
    elif step["id"] == "turn1" and abs(yaw) > TURN_YAW:
        feat, _ = core.engine.embed(img, face)
        if float(ch["frontal"] @ feat) > 0.2 and turn_is_3d(img, ch.get("frontal_face"), face):
            ch["sign"] = 1 if yaw > 0 else -1
            ok = True
    elif step["id"] == "turn2" and abs(yaw) > TURN_YAW and (1 if yaw > 0 else -1) == -ch["sign"]:
        feat, _ = core.engine.embed(img, face)
        if float(ch["frontal"] @ feat) > 0.2 and turn_is_3d(img, ch.get("frontal_face"), face):
            ok = True
    if ok:
        ch["idx"] += 1
        if ch["idx"] >= total:
            scores = sorted(ch.get("live_scores", []))
            if scores:
                from app import liveness as lv
                cfg = lv.settings()
                median = scores[len(scores) // 2]
                if median < min(0.3, cfg["thr"] * 0.5):
                    ch["spoof_fails"] = ch.get("spoof_fails", 0) + 1
                    ch["idx"], ch["captures"], ch["live_scores"], ch["frontal_face"] = 0, [], [], None
                    try:
                        with core.db() as c:
                            c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                                      (None, f"Face scan via {ch.get('caller') or 'API'}", "spoof", float(median), "Face sign-in / sign-up",
                                       core.save_snapshot(img, face, "spoof"), core.now_iso()))
                    except Exception:
                        pass
                    if ch["spoof_fails"] >= 3:
                        ch["exp"] = 0
                        raise HTTPException(403, "Photo or screen detected. Please use your real face in front of the camera.")
                    return {**resp, "step_index": 0, "step": "center", "instruction": ch["steps"][0]["instruction"],
                            "message": "Photo or screen detected. Use your real face and try again."}
            ch["passed"] = True
            return {"passed": True, "step_index": total, "total": total, "instruction": "Live face confirmed ✓", "yaw": round(yaw, 3)}
        nxt = ch["steps"][ch["idx"]]
        return {**resp, "step_index": ch["idx"], "step": nxt["id"], "instruction": nxt["instruction"], "message": "✓"}
    return resp


# Backwards-compatible aliases
router.add_api_route("/liveness/start", scan_start, methods=["POST"], include_in_schema=False)
router.add_api_route("/liveness/frame", scan_frame, methods=["POST"], include_in_schema=False)


def take_scan(cid: Optional[str]) -> dict:
    """Consume a PASSED face scan (single use)."""
    if not cid:
        raise HTTPException(400, "A live face scan is required (challenge_id). Uploaded pictures are not accepted.")
    ch = _challenges.get(cid)
    if not ch or ch["exp"] < time.time():
        raise HTTPException(410, "Face scan expired — please scan again")
    if not ch["passed"]:
        raise HTTPException(400, "Face scan not completed")
    if ch["used"]:
        raise HTTPException(400, "Face scan already used — please scan again")
    ch["used"] = True
    return ch


# =============================================================================
# SIGN-UP (live face scan required — no photo uploads)
# =============================================================================
class SignupIn(BaseModel):
    challenge_id: str = Field(..., description="ID of a PASSED live face scan (/scan/start + /scan/frame)")
    name: str = Field(..., examples=["Jane Wanjiru"])
    email: Optional[str] = ""
    username: Optional[str] = ""
    password: Optional[str] = Field(None, description="Required when the app's mode is face_or_password or face_and_password")
    phone: Optional[str] = ""
    external_id: Optional[str] = Field("", description="Your system's user ID")
    person_code: Optional[str] = Field("", description="Admission / employee / member number")
    role: Optional[str] = ""
    group_name: Optional[str] = ""
    notes: Optional[str] = ""
    metadata: Optional[dict] = Field(default_factory=dict, description="Any extra details (JSON)")


@router.post("/signup", summary="Sign up with a LIVE face scan (+ password if the app's mode needs it)")
def signup(body: SignupIn, caller: Caller = Depends(api_caller)):
    mode = caller.login_mode
    if not caller.allow_signup:
        raise HTTPException(403, "Self sign-up is turned off for this application. Ask an administrator to register you.")
    if not body.name.strip():
        raise HTTPException(400, "name is required")
    # Only browser/public sign-ups must set a password; trusted callers (dashboard admin or a
    # SECRET key on the organisation's own server) can link a face to an account they already manage.
    needs_pw = mode != "face_only" and caller.kind == "public"
    if needs_pw or body.password:
        if not (body.email or body.username):
            raise HTTPException(400, "A username or email is required to sign in with a password")
        validate_password(body.password or "")
    # uniqueness first (so the scan isn't wasted on a taken email)
    with core.db() as c:
        core.check_unique(c, body)
    ch = take_scan(body.challenge_id)
    captures = ch["captures"]

    s = core.get_settings()
    if s.get("block_duplicate_faces", "1") == "1":
        thr = float(s["match_threshold"])
        sc = person_scores(ch["frontal"])
        if sc:
            pid = max(sc, key=sc.get)
            if sc[pid] >= thr:
                log_event(pid, body.name, "signup_blocked", sc[pid], caller.label)
                raise HTTPException(409, {"message": "This face is already registered to an existing account", "score": round(sc[pid], 3)})

    body.metadata = body.metadata or {}
    with core.db() as c:
        core.check_unique(c, body)
        cur = c.execute(
            """INSERT INTO people(name,person_code,role,group_name,email,phone,notes,username,external_id,metadata,
                                  access_allowed,active,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,1,1,?)""",
            (body.name.strip(), body.person_code, body.role, body.group_name, body.email, body.phone, body.notes,
             body.username, body.external_id, json.dumps(body.metadata), core.now_iso()),
        )
        pid = cur.lastrowid
    for img, face, feat in captures:
        save_face(pid, img, face, feat)
    if body.password:
        set_password(pid, body.password)
    core.engine.reload()
    log_event(pid, body.name, "signup", 1, caller.label)
    p = get_person(pid)
    return {"ok": True, "person": person_public(p), "faces_added": len(captures), "login_mode": mode,
            "token": make_login_token(p, 1.0, "face_signup", caller.name), "expires_in": TOKEN_TTL}


# =============================================================================
# SIGN-IN
# =============================================================================
class LoginIn(BaseModel):
    identifier: Optional[str] = Field(None, description="email / username / external_id / member number. Optional for face-only sign-in.")
    password: Optional[str] = None
    challenge_id: Optional[str] = Field(None, description="ID of a PASSED live face scan")
    pending_token: Optional[str] = Field(None, description="2-step mode: token returned by the password step")


_pending: Dict[str, dict] = {}


def _face_match(ch, person=None):
    """Return (person, score). If person given → 1:1, else 1:N."""
    thr = core.setting("login_threshold", float)
    scores = person_scores(ch["frontal"])
    if person:
        sc = scores.get(person["id"], 0.0)
        return (person if sc >= thr else None), sc
    if not scores:
        return None, 0.0
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    pid, sc = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else -1
    if sc >= thr and sc - second >= 0.05:
        return get_person(pid), sc
    return None, sc


def _fail(lock_key, caller, name, reason, score=0.0, ch=None):
    _add_fail(lock_key)
    snap = None
    if ch and ch.get("captures"):
        img, face, _ = ch["captures"][0]
        snap = core.save_snapshot(img, face, "loginfail")
    log_event(None, name or "Unknown", "login_failed", score, caller.label, snap)
    return {"verified": False, "reason": reason, "score": round(score, 3) if score else None}


def _success(lock_key, caller, person, score, method):
    if not person.get("active") or not person.get("access_allowed"):
        log_event(person["id"], person["name"], "login_failed", score, caller.label + " (account disabled)")
        return {"verified": False, "reason": "This account is disabled"}
    _clear_fails(lock_key)
    log_event(person["id"], person["name"], "login_success", score, f"{caller.label} · {method}")
    return {"verified": True, "method": method, "score": round(score, 3) if score else None,
            "person": person_public(person), "token": make_login_token(person, score, method, caller.name),
            "expires_in": TOKEN_TTL}


@router.post("/login", summary="Sign in — by face scan, password, or both, according to the app's login mode")
def login(body: LoginIn, caller: Caller = Depends(api_caller)):
    mode = "any" if caller.is_admin else caller.login_mode
    ident = (body.identifier or "").strip()
    lock_key = f"id:{ident.lower()}" if ident else f"caller:{caller.key_id or caller.name}"
    _check_lock(lock_key)

    # ---- 2-step: second step (face after password) ----
    if body.pending_token:
        pend = _pending.pop(body.pending_token, None)
        if not pend or pend["exp"] < time.time():
            raise HTTPException(410, "Sign-in session expired — enter your password again")
        lock_key = pend["lock_key"]
        ch = take_scan(body.challenge_id)
        person = get_person(pend["pid"])
        matched, sc = _face_match(ch, person)
        if not matched:
            return _fail(lock_key, caller, person["name"] if person else ident, "Face does not match this account", sc, ch)
        return _success(lock_key, caller, matched, sc, "password+face")

    use_face = bool(body.challenge_id)
    use_pw = bool(body.password)

    if mode == "face_only" and use_pw:
        raise HTTPException(403, "Password sign-in is disabled for this application — please scan your face")
    if mode == "face_and_password" and not use_pw:
        raise HTTPException(400, "This application requires your username/email and password first, then a face scan")
    if not use_face and not use_pw:
        raise HTTPException(400, "Provide a live face scan (challenge_id)" + ("" if mode == "face_only" else " or identifier + password"))

    # ---- password (alone, or step 1 of 2) ----
    if use_pw:
        if not ident:
            raise HTTPException(400, "Username or email is required with a password")
        person = find_by_identifier(ident)
        if not check_password(person, body.password):
            core.hash_pw(body.password, "timing-equaliser")  # constant-ish time
            return _fail(lock_key, caller, ident, "Incorrect username/email or password")
        if mode == "face_and_password" or (mode == "any" and use_face):
            if not use_face:
                tok = secrets.token_urlsafe(24)
                _pending[tok] = {"pid": person["id"], "exp": time.time() + PENDING_TTL, "lock_key": lock_key}
                for k in [k for k, v in _pending.items() if v["exp"] < time.time()]:
                    _pending.pop(k, None)
                return {"verified": False, "step": "face_required", "pending_token": tok,
                        "message": "Password correct — now scan your face", "expires_in": PENDING_TTL}
            ch = take_scan(body.challenge_id)
            matched, sc = _face_match(ch, person)
            if not matched:
                return _fail(lock_key, caller, person["name"], "Face does not match this account", sc, ch)
            return _success(lock_key, caller, matched, sc, "password+face")
        return _success(lock_key, caller, person, 0.0, "password")

    # ---- face only ----
    ch = take_scan(body.challenge_id)
    person = find_by_identifier(ident) if ident else None
    if ident and not person:
        return _fail(lock_key, caller, ident, "Face does not match this account", 0.0, ch)
    matched, sc = _face_match(ch, person)
    if not matched:
        return _fail(lock_key, caller, ident, "Face does not match this account" if ident else "Face not recognised", sc, ch)
    return _success(lock_key, caller, matched, sc, "face")


router.add_api_route("/login/verify", login, methods=["POST"], include_in_schema=False)


class TokenIn(BaseModel):
    token: str
    consume: bool = Field(True, description="Mark the token as used so it cannot be replayed")


@router.post("/token/verify", summary="Server-side check of a sign-in token")
def token_verify(body: TokenIn, caller: Caller = Depends(api_caller)):
    try:
        h, p, sig = body.token.split(".")
        good = hmac.new(core.setting("secret").encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_unb64(sig), good):
            return {"valid": False, "reason": "Bad signature"}
        payload = json.loads(_unb64(p))
    except Exception:
        return {"valid": False, "reason": "Malformed token"}
    now = time.time()
    if payload.get("exp", 0) < now:
        return {"valid": False, "reason": "Token expired"}
    for k in [k for k, e in _used_jti.items() if e < now]:
        _used_jti.pop(k, None)
    if payload["jti"] in _used_jti:
        return {"valid": False, "reason": "Token already used"}
    if body.consume:
        _used_jti[payload["jti"]] = payload["exp"]
    return {"valid": True, "payload": payload}


# =============================================================================
# SEARCH — the ONLY place where a picture (upload or snapshot) is used
# =============================================================================
class SearchIn(BaseModel):
    image: str = Field(..., description="Photo as base64 data URL (camera snapshot or uploaded picture)")
    top_k: int = Field(5, ge=1, le=50)
    min_score: Optional[float] = Field(None, description="Default: match threshold − 0.07 (includes possible matches)")
    all_faces: bool = Field(False, description="Search every face in the photo instead of just the largest")
    reason: Optional[str] = Field("", description="Why the member's information is needed (stored in the audit log)")


def _person_extra(pid: int) -> dict:
    with core.db() as c:
        last = c.execute("SELECT ts,type,camera FROM events WHERE person_id=? ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
        att = c.execute("SELECT day,check_in,check_out,late FROM attendance WHERE person_id=? ORDER BY day DESC LIMIT 1", (pid,)).fetchone()
        days = c.execute("SELECT COUNT(*) FROM attendance WHERE person_id=?", (pid,)).fetchone()[0]
    return {"last_seen": dict(last) if last else None, "last_attendance": dict(att) if att else None, "days_attended": days}


def _search(img, body: SearchIn, caller: Caller):
    thr = core.setting("match_threshold", float)
    min_score = body.min_score if body.min_score is not None else thr - 0.07
    faces = core.engine.detect(img)
    if len(faces) == 0:
        return {"faces": [], "message": "No face detected in the photo", "database_size": len(set(core.engine.person_ids))}
    if not body.all_faces:
        faces = [max(faces, key=lambda f: f[2] * f[3])]
    out = []
    for face in faces:
        feat, _ = core.engine.embed(img, face)
        ranked = sorted(person_scores(feat).items(), key=lambda kv: kv[1], reverse=True)[: body.top_k]
        cands = []
        for pid, sc in ranked:
            if sc < min_score:
                continue
            p = get_person(pid)
            if not p:
                continue
            level = "high" if sc >= thr + 0.15 else "match" if sc >= thr else "possible"
            cands.append({"score": round(sc, 3), "confidence": level, "person": person_public(p), **_person_extra(pid)})
        out.append({"box": [float(v) for v in face[:4]], "match": cands[0] if cands and cands[0]["confidence"] != "possible" else None, "candidates": cands})
    best = out[0]["match"]
    src = caller.label + (f" · reason: {body.reason}" if body.reason else "")
    log_event(best["person"]["id"] if best else None, best["person"]["name"] if best else "No match", "search",
              best["score"] if best else 0, src)
    return {"faces": out, "width": img.shape[1], "height": img.shape[0], "database_size": len(set(core.engine.person_ids))}


@router.post("/search", summary="Find a member's information from a picture. SECRET key required.")
def search(body: SearchIn, caller: Caller = Depends(secret_caller)):
    return _search(core.decode_data_url(body.image), body, caller)


@router.post("/search/upload", summary="Member search with a multipart picture upload. SECRET key required.")
async def search_upload(file: UploadFile = File(...), top_k: int = Form(5), all_faces: bool = Form(False),
                        reason: str = Form(""), caller: Caller = Depends(secret_caller)):
    img = core.decode_image(await file.read())
    return _search(img, SearchIn(image="x", top_k=top_k, all_faces=all_faces, reason=reason), caller)


# =============================================================================
# PERSON management (SECRET key / admin)
# =============================================================================
@router.get("/persons/lookup", summary="Find a member by email / username / external_id / member number")
def person_lookup(identifier: str, caller: Caller = Depends(secret_caller)):
    p = find_by_identifier(identifier)
    if not p:
        raise HTTPException(404, "Not found")
    return {"person": person_public(p), **_person_extra(p["id"])}


@router.get("/persons/{pid}", summary="Get a member's details")
def person_get(pid: int, caller: Caller = Depends(secret_caller)):
    p = get_person(pid)
    if not p:
        raise HTTPException(404, "Not found")
    return {"person": person_public(p), **_person_extra(pid)}


@router.get("/persons/{pid}/photo", summary="Member's enrolled face image (JPEG)")
def person_photo(pid: int, caller: Caller = Depends(secret_caller)):
    with core.db() as c:
        r = c.execute("SELECT image_path FROM faces WHERE person_id=? ORDER BY id LIMIT 1", (pid,)).fetchone()
    if not r or not (core.DATA / r["image_path"]).exists():
        raise HTTPException(404, "No photo")
    return core.image_response(core.DATA / r["image_path"])


class ScanIn(BaseModel):
    challenge_id: str


@router.post("/persons/{pid}/faces", summary="Add / refresh a member's face data from a LIVE face scan")
def person_add_scan(pid: int, body: ScanIn, caller: Caller = Depends(secret_caller)):
    p = get_person(pid)
    if not p:
        raise HTTPException(404, "Person not found")
    ch = take_scan(body.challenge_id)
    warnings = []
    thr = core.setting("match_threshold", float)
    sc = person_scores(ch["frontal"])
    others = {k: v for k, v in sc.items() if k != pid}
    if others:
        o = max(others, key=others.get)
        if others[o] >= thr:
            name = (get_person(o) or {}).get("name", "another person")
            raise HTTPException(409, f"This face is already registered to {name}")
    if pid in sc and sc[pid] < thr - 0.1:
        warnings.append("This scan looks different from the existing face data — check it is the same person")
    for img, face, feat in ch["captures"]:
        save_face(pid, img, face, feat)
    core.engine.reload()
    return {"added": len(ch["captures"]), "errors": [], "warnings": warnings}


class PasswordIn(BaseModel):
    password: str


@router.put("/persons/{pid}/password", summary="Set or reset a member's password")
def person_set_password(pid: int, body: PasswordIn, caller: Caller = Depends(secret_caller)):
    p = get_person(pid)
    if not p:
        raise HTTPException(404, "Person not found")
    if not (p.get("email") or p.get("username")):
        raise HTTPException(400, "Give this person a username or email first")
    validate_password(body.password)
    set_password(pid, body.password)
    return {"ok": True}


@router.delete("/persons/{pid}", summary="Delete a member and all their biometric data (right to erasure)")
def person_delete(pid: int, caller: Caller = Depends(secret_caller)):
    with core.db() as c:
        for r in c.execute("SELECT image_path FROM faces WHERE person_id=?", (pid,)).fetchall():
            (core.DATA / r["image_path"]).unlink(missing_ok=True)
        c.execute("DELETE FROM people WHERE id=?", (pid,))
    core.engine.reload()
    return {"ok": True}


@router.get("/health", summary="Service status (no auth)")
def health():
    return {"ok": True, "people": len(core.engine.people), "faces": int(core.engine.matrix.shape[0])}
