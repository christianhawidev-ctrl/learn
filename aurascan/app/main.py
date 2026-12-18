"""
AuraScan — Face Recognition, Attendance & Access Control System
Backend: FastAPI + SQLite + OpenCV (YuNet face detector + SFace face recognizer)
"""
import base64
import mimetypes
# Windows can map .js to text/plain in the registry; browsers then refuse module scripts (3D brain).
for _ext, _typ in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"),
                   (".json", "application/json"), (".webmanifest", "application/manifest+json"), (".wasm", "application/wasm")):
    mimetypes.add_type(_typ, _ext)
import re
import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional

import os as _os
_os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # hide harmless OpenCV [ WARN ] lines
import cv2
import numpy as np
from fastapi import Cookie, Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("AURASCAN_DATA") or (BASE / "data")).resolve()   # override for Docker / servers
FACES_DIR = DATA / "faces"
SNAP_DIR = DATA / "snapshots"
MODELS = BASE / "models"
DB_PATH = DATA / "facerec.db"
for d in (DATA, FACES_DIR, SNAP_DIR):
    d.mkdir(parents=True, exist_ok=True)


# ---- at-rest protection hooks (the Trust pack swaps VAULT[0] for an AES-GCM vault; default = plain) ----
class _PlainVault:
    enabled = False

    def seal(self, b: bytes) -> bytes:
        return b

    def open(self, b: bytes) -> bytes:
        return b


VAULT = [_PlainVault()]


def seal_bytes(b: bytes) -> bytes:
    return VAULT[0].seal(b)


def open_bytes(b: bytes) -> bytes:
    return VAULT[0].open(b)


def read_image_bytes(path) -> bytes:
    return open_bytes(Path(path).read_bytes())


def write_image_bytes(path, b: bytes):
    Path(path).write_bytes(seal_bytes(b))


def image_response(path):
    from fastapi.responses import Response as _R
    return _R(read_image_bytes(path), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

DEFAULT_SETTINGS = {
    "org_name": "My Organization",
    "org_type": "school",          # school | firm
    "match_threshold": "0.42",     # cosine similarity (SFace recommends >= 0.363)
    "late_time": "08:00",          # arrivals after this are marked late
    "checkout_gap_minutes": "60",  # min minutes after check-in before a sighting counts as check-out
    "event_cooldown_seconds": "60",
    "unknown_cooldown_seconds": "20",
    "min_face_size": "60",
    "login_threshold": "0.45",       # stricter similarity for 1:1 face login
    "block_duplicate_faces": "1",    # refuse sign-up if the face already belongs to someone
    "default_login_mode": "face_or_password",  # face_only | face_or_password | face_and_password
    "password_min_length": "8",
}

# ----------------------------------------------------------------------------
# Database
# ----------------------------------------------------------------------------
_db_lock = threading.RLock()


def db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    with db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, salt TEXT,
                role TEXT DEFAULT 'admin', created_at TEXT);
            CREATE TABLE IF NOT EXISTS people(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, person_code TEXT, role TEXT,
                group_name TEXT, email TEXT, phone TEXT, notes TEXT,
                access_allowed INTEGER DEFAULT 1, active INTEGER DEFAULT 1, created_at TEXT);
            CREATE TABLE IF NOT EXISTS faces(
                id INTEGER PRIMARY KEY, person_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
                embedding BLOB, image_path TEXT, quality REAL, created_at TEXT);
            CREATE TABLE IF NOT EXISTS attendance(
                id INTEGER PRIMARY KEY, person_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
                day TEXT, check_in TEXT, check_out TEXT, camera TEXT, late INTEGER DEFAULT 0,
                UNIQUE(person_id, day));
            CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, person_id INTEGER, name TEXT, type TEXT, confidence REAL,
                camera TEXT, snapshot TEXT, ts TEXT);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS api_keys(
                id INTEGER PRIMARY KEY, name TEXT, kind TEXT, key_hash TEXT UNIQUE, prefix TEXT,
                active INTEGER DEFAULT 1, created_at TEXT, last_used TEXT);
            CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
            CREATE INDEX IF NOT EXISTS idx_att_day ON attendance(day);
            """
        )
        kcols = {r[1] for r in c.execute("PRAGMA table_info(api_keys)")}
        if "login_mode" not in kcols:
            c.execute("ALTER TABLE api_keys ADD COLUMN login_mode TEXT DEFAULT 'face_or_password'")
        cols = {r[1] for r in c.execute("PRAGMA table_info(people)")}
        for col in ("username", "external_id", "metadata", "password_hash", "pw_salt", "kind"):
            if col not in cols:
                c.execute(f"ALTER TABLE people ADD COLUMN {col} TEXT DEFAULT ''")
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('secret',?)", (secrets.token_hex(32),))
        if not c.execute("SELECT 1 FROM users").fetchone():
            create_user(c, "admin", "admin123", "admin")


def hash_pw(pw: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000).hex()


def create_user(c, username, pw, role):
    salt = secrets.token_hex(16)
    c.execute(
        "INSERT INTO users(username,password_hash,salt,role,created_at) VALUES(?,?,?,?,?)",
        (username, hash_pw(pw, salt), salt, role, now_iso()),
    )


def get_settings() -> dict:
    with db() as c:
        return {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")}


def setting(key, cast=str):
    return cast(get_settings().get(key, DEFAULT_SETTINGS.get(key)))


def now_iso():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ----------------------------------------------------------------------------
# Auth (signed tokens)
# ----------------------------------------------------------------------------
TOKEN_TTL = 7 * 24 * 3600


def make_token(username: str) -> str:
    secret = setting("secret").encode()
    payload = f"{username}|{int(time.time()) + TOKEN_TTL}"
    sig = hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}|{sig}".encode()).decode()


def verify_token(token: str) -> Optional[dict]:
    try:
        raw = base64.urlsafe_b64decode(token.encode()).decode()
        username, exp, sig = raw.rsplit("|", 2)
        secret = setting("secret").encode()
        good = hmac.new(secret, f"{username}|{exp}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good) or int(exp) < time.time():
            return None
        with db() as c:
            u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if not u or ("active" in u.keys() and u["active"] == 0):
            return None
        return {"id": u["id"], "username": u["username"], "role": u["role"],
                "full_name": u["full_name"] if "full_name" in u.keys() else ""}
    except Exception:
        return None


SESSION_COOKIE = "fid_session"


def current_user(request: Request, authorization: Optional[str] = Header(None), token: Optional[str] = Query(None),
                 x_auth_token: Optional[str] = Header(None), fid_session: Optional[str] = Cookie(None)):
    """Accepts the session token from ANY of: X-Auth-Token header, ?token= query, Bearer header, cookie.
    (Some reverse proxies strip headers, so the dashboard sends several of these at once.)"""
    candidates = [x_auth_token, token, fid_session]
    if authorization and authorization.lower().startswith("bearer "):
        candidates.append(authorization[7:])
    for t in candidates:
        if t:
            user = verify_token(t)
            if user:
                return user
    _log_auth_failure(request, x_auth_token, token, fid_session, authorization)
    raise HTTPException(401, "Not authenticated — please sign in again")


def _log_auth_failure(request, xh, q, ck, auth):
    try:
        with open(DATA / "auth_debug.log", "a", encoding="utf-8") as f:
            f.write(f"{now_iso()} {request.method} {request.url.path} x-auth={'yes' if xh else 'no'} "
                    f"query={'yes' if q else 'no'} cookie={'yes' if ck else 'no'} bearer={'yes' if auth else 'no'} "
                    f"headers={sorted(request.headers.keys())}\n")
    except Exception:
        pass


def admin_only(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    return user


# ----------------------------------------------------------------------------
# Face engine
# ----------------------------------------------------------------------------
class FaceEngine:
    def __init__(self):
        self.lock = threading.Lock()
        self._reload_lock = threading.RLock()
        self._db_signature = None
        self.detector = cv2.FaceDetectorYN.create(
            str(MODELS / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.8, 0.3, 5000
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(MODELS / "face_recognition_sface_2021dec.onnx"), "")
        self.matrix = np.zeros((0, 128), dtype=np.float32)
        self.person_ids: List[int] = []
        self.people = {}
        self.reload()

    def _database_signature(self):
        """Detect writes made by another School Hub or AuraScan process."""
        signature = []
        for path in (DB_PATH, Path(str(DB_PATH) + "-wal")):
            try:
                stat = path.stat()
                signature.append((stat.st_mtime_ns, stat.st_size))
            except OSError:
                signature.append(None)
        return tuple(signature)

    def reload(self):
        with self._reload_lock:
            self._reload()

    def reload_if_changed(self):
        try:
            if self._database_signature() == self._db_signature:
                return
            with self._reload_lock:
                if self._database_signature() != self._db_signature:
                    self._reload()
        except (OSError, sqlite3.Error):
            # Keep the last known-good people cache during a transient database lock.
            # The next camera frame will retry the refresh.
            return

    def _reload(self):
        with db() as c:
            rows = c.execute(
                "SELECT f.person_id, f.embedding FROM faces f JOIN people p ON p.id=f.person_id"
            ).fetchall()
            people = c.execute("SELECT * FROM people").fetchall()
        rows = sorted(rows, key=lambda r: r["person_id"])   # group each person's faces together
        dec = []
        for r in rows:
            try:
                dec.append((r, np.frombuffer(open_bytes(r["embedding"]), dtype=np.float32)))
            except Exception:
                pass          # encrypted with a key this computer doesn't have: skipped (Trust page explains)
        self.unreadable = len(rows) - len(dec)
        rows = [r for r, _ in dec]
        embs = [e for _, e in dec]
        self.matrix = np.ascontiguousarray(np.vstack(embs)) if embs else np.zeros((0, 128), dtype=np.float32)
        self.person_ids = [r["person_id"] for r in rows]
        pids = np.array(self.person_ids, dtype=np.int64)
        self._starts = np.flatnonzero(np.r_[True, pids[1:] != pids[:-1]]) if len(pids) else np.zeros(0, dtype=np.int64)
        self._uniq = pids[self._starts] if len(pids) else pids
        self.people = {p["id"]: dict(p) for p in people}
        self._db_signature = self._database_signature()

    def detect(self, img):
        h, w = img.shape[:2]
        with self.lock:
            self.detector.setInputSize((w, h))
            _, faces = self.detector.detect(img)
        return [] if faces is None else faces

    def embed(self, img, face):
        with self.lock:
            aligned = self.recognizer.alignCrop(img, face)
            feat = self.recognizer.feature(aligned)
        feat = feat.flatten().astype(np.float32)
        feat /= np.linalg.norm(feat) + 1e-9
        return feat, aligned

    def match(self, feat):
        """Return (person_id, score) of best match using per-person max cosine similarity."""
        if self.matrix.shape[0] == 0:
            return None, 0.0
        # Vectorised: best score per person in one pass (fast even with tens of thousands of faces)
        matrix, starts, uniq = self.matrix, self._starts, self._uniq
        sims = matrix @ feat
        per_person = np.maximum.reduceat(sims, starts)
        i = int(np.argmax(per_person))
        return int(uniq[i]), float(per_person[i])


engine: Optional[FaceEngine] = None


def decode_image(data: bytes):
    arr = np.frombuffer(data, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(400, "Invalid image")
    # Keep processing fast: cap the long side
    h, w = img.shape[:2]
    m = max(h, w)
    if m > 1280:
        s = 1280 / m
        img = cv2.resize(img, (int(w * s), int(h * s)))
    return img


def decode_data_url(s: str):
    if "," in s:
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s)
    except Exception:
        raise HTTPException(400, "Invalid image data")
    return decode_image(raw)


def crop_with_pad(img, box, pad=0.35):
    x, y, w, h = [int(v) for v in box]
    px, py = int(w * pad), int(h * pad)
    H, W = img.shape[:2]
    x0, y0 = max(0, x - px), max(0, y - py)
    x1, y1 = min(W, x + w + px), min(H, y + h + py)
    return img[y0:y1, x0:x1]


# ----------------------------------------------------------------------------
# App
# ----------------------------------------------------------------------------
app = FastAPI(
    title="AuraScan API",
    description="Face recognition, face sign-up / login and face search API. "
    "Integration endpoints live under /api/v1 and use the X-API-Key header.",
)
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

# Allow other websites/apps to call the integration API from the browser (auth is by API key, no cookies)
# Which websites may call this API from the browser. Set FACEREC_ALLOWED_ORIGINS to a comma-separated
# list in production, e.g. "https://portal.myschool.ac.ke,https://hr.myfirm.co.ke". Default: any site.
_origins = [o.strip().rstrip("/") for o in os.environ.get("FACEREC_ALLOWED_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=_origins or ["*"], allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def startup():
    global engine
    init_db()
    engine = FaceEngine()


# ---------------- Auth ----------------
class LoginIn(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request):
    from app import pro
    ip = pro.client_ip(request)
    pro.login_check(body.username.strip(), ip)
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (body.username.strip(),)).fetchone()
    if not u or not hmac.compare_digest(u["password_hash"], hash_pw(body.password, u["salt"])):
        pro.login_failed(body.username.strip(), ip)
        raise HTTPException(401, "Invalid username or password")
    if "active" in u.keys() and u["active"] == 0:
        raise HTTPException(403, "This account has been disabled. Ask an administrator.")
    pro.login_ok(u, ip)
    tok = make_token(u["username"])
    resp = JSONResponse({"token": tok, "user": {"username": u["username"], "role": u["role"]}})
    # Cookie as an extra transport (works even if a proxy strips custom headers)
    resp.set_cookie(SESSION_COOKIE, tok, max_age=TOKEN_TTL, httponly=True, secure=True, samesite="none", path="/")
    return resp


@app.post("/api/auth/logout")
def logout_route():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(SESSION_COOKIE, path="/", secure=True, samesite="none")
    return resp


@app.get("/api/auth/me")
def me(user=Depends(current_user)):
    return user


class PwIn(BaseModel):
    old_password: str
    new_password: str


@app.post("/api/auth/password")
def change_pw(body: PwIn, user=Depends(current_user)):
    if len(body.new_password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        if not hmac.compare_digest(u["password_hash"], hash_pw(body.old_password, u["salt"])):
            raise HTTPException(400, "Current password is incorrect")
        salt = secrets.token_hex(16)
        c.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (hash_pw(body.new_password, salt), salt, u["id"]))
    return {"ok": True}


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "operator"  # admin | operator | viewer
    full_name: str = ""


@app.get("/api/users")
def list_users(user=Depends(admin_only)):
    with db() as c:
        return [dict(r) for r in c.execute("SELECT id,username,role,created_at FROM users ORDER BY id")]


@app.post("/api/users")
def add_user(body: UserIn, user=Depends(admin_only)):
    if body.role not in ("admin", "operator", "viewer"):
        raise HTTPException(400, "Invalid role")
    if len(body.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters")
    if not re.fullmatch(r"[A-Za-z0-9_.@-]{3,40}", body.username.strip()):
        raise HTTPException(400, "Username: 3-40 letters, numbers, dots, dashes or underscores")
    try:
        with db() as c:
            create_user(c, body.username.strip(), body.password, body.role)
            if body.full_name:
                c.execute("UPDATE users SET full_name=? WHERE username=?", (body.full_name.strip()[:80], body.username.strip()))
    except sqlite3.IntegrityError:
        raise HTTPException(400, "Username already exists")
    return {"ok": True}


@app.delete("/api/users/{uid}")
def del_user(uid: int, user=Depends(admin_only)):
    if uid == user["id"]:
        raise HTTPException(400, "You cannot delete yourself")
    with db() as c:
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


# ---------------- Settings ----------------
# Add-on modules add their own keys: SECRET = shown as ******** and kept when saved unchanged;
# ADMIN_ONLY = hidden from operators / viewers.
SECRET_SETTING_KEYS = {"smtp_pass"}
ADMIN_ONLY_SETTING_KEYS = {"smtp_host", "smtp_port", "smtp_user", "smtp_pass", "smtp_from", "smtp_security", "alert_webhook_url", "alert_email_to"}
PROTECTED_SETTING_KEYS = set()   # add-ons: keys only their own code may change (never through PUT /api/settings)


@app.get("/api/settings")
def read_settings(user=Depends(current_user)):
    s = get_settings()
    s.pop("secret", None)
    for k in SECRET_SETTING_KEYS:
        if k in s:
            s[k] = "********" if s.get(k) else ""
    if user["role"] != "admin":
        for k in ADMIN_ONLY_SETTING_KEYS | SECRET_SETTING_KEYS:
            s.pop(k, None)
    return s


@app.put("/api/settings")
def write_settings(body: dict, user=Depends(admin_only)):
    with db() as c:
        for k, v in body.items():
            if k in SECRET_SETTING_KEYS and v == "********":
                continue
            if k in DEFAULT_SETTINGS and k not in PROTECTED_SETTING_KEYS:
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, str(v)))
    return read_settings(user)


# ---------------- People ----------------
class PersonIn(BaseModel):
    name: str
    person_code: Optional[str] = ""
    role: Optional[str] = ""
    group_name: Optional[str] = ""
    email: Optional[str] = ""
    phone: Optional[str] = ""
    notes: Optional[str] = ""
    username: Optional[str] = ""
    external_id: Optional[str] = ""
    password: Optional[str] = ""   # optional: lets the person sign in with username/email + password
    access_allowed: bool = True
    active: bool = True


def clean_person(d: dict) -> dict:
    """Never send password hashes to clients."""
    if d is None:
        return d
    d["has_password"] = bool(d.pop("password_hash", None))
    d.pop("pw_salt", None)
    return d


def apply_password(pid: int, body):
    if body.password:
        from app.integration import set_password, validate_password
        if not (body.email or body.username):
            raise HTTPException(400, "Add a username or email so the person can sign in with a password")
        validate_password(body.password)
        set_password(pid, body.password)


def check_unique(c, body, pid=None):
    for col, label in (("person_code", "ID number"), ("email", "Email"), ("username", "Username"), ("external_id", "External ID")):
        v = (getattr(body, col, "") or "").strip()
        if v and c.execute(f"SELECT 1 FROM people WHERE {col}=? COLLATE NOCASE AND id<>?", (v, pid or -1)).fetchone():
            raise HTTPException(409, f"{label} '{v}' is already registered")


def person_row(c, pid):
    p = c.execute(
        """SELECT p.*, (SELECT COUNT(*) FROM faces f WHERE f.person_id=p.id) AS face_count,
                  (SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS thumb_face_id
           FROM people p WHERE p.id=?""",
        (pid,),
    ).fetchone()
    return clean_person(dict(p)) if p else None


@app.get("/api/people")
def list_people(q: str = "", role: str = "", group: str = "", kind: str = "", user=Depends(current_user)):
    sql = """SELECT p.*, (SELECT COUNT(*) FROM faces f WHERE f.person_id=p.id) AS face_count,
                    (SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS thumb_face_id
             FROM people p WHERE 1=1"""
    args = []
    if kind == "visitor":
        sql += " AND p.kind='visitor'"
    elif kind != "all":
        sql += " AND COALESCE(p.kind,'')<>'visitor'"
    if q:
        sql += " AND (p.name LIKE ? OR p.person_code LIKE ? OR p.email LIKE ? OR p.username LIKE ? OR p.external_id LIKE ? OR p.phone LIKE ?)"
        args += [f"%{q}%"] * 6
    if role:
        sql += " AND p.role=?"
        args.append(role)
    if group:
        sql += " AND p.group_name=?"
        args.append(group)
    sql += " ORDER BY p.name COLLATE NOCASE"
    with db() as c:
        return [clean_person(dict(r)) for r in c.execute(sql, args)]


@app.get("/api/people/meta")
def people_meta(user=Depends(current_user)):
    with db() as c:
        roles = [r[0] for r in c.execute("SELECT DISTINCT role FROM people WHERE role<>'' ORDER BY role")]
        groups = [r[0] for r in c.execute("SELECT DISTINCT group_name FROM people WHERE group_name<>'' ORDER BY group_name")]
    return {"roles": roles, "groups": groups}


@app.post("/api/people")
def add_person(body: PersonIn, user=Depends(current_user)):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    with db() as c:
        check_unique(c, body)
        cur = c.execute(
            """INSERT INTO people(name,person_code,role,group_name,email,phone,notes,username,external_id,
                                  access_allowed,active,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (body.name.strip(), body.person_code, body.role, body.group_name, body.email, body.phone,
             body.notes, body.username, body.external_id, int(body.access_allowed), int(body.active), now_iso()),
        )
        pid = cur.lastrowid
    apply_password(pid, body)
    with db() as c:
        p = person_row(c, pid)
    engine.reload()
    return p


@app.get("/api/people/{pid}")
def get_person(pid: int, user=Depends(current_user)):
    with db() as c:
        p = person_row(c, pid)
        if not p:
            raise HTTPException(404, "Not found")
        p["faces"] = [dict(r) for r in c.execute("SELECT id,quality,created_at FROM faces WHERE person_id=?", (pid,))]
        p["recent_attendance"] = [dict(r) for r in c.execute(
            "SELECT day,check_in,check_out,late FROM attendance WHERE person_id=? ORDER BY day DESC LIMIT 30", (pid,))]
    return p


@app.put("/api/people/{pid}")
def update_person(pid: int, body: PersonIn, user=Depends(current_user)):
    with db() as c:
        check_unique(c, body, pid)
        c.execute(
            """UPDATE people SET name=?,person_code=?,role=?,group_name=?,email=?,phone=?,notes=?,
               username=?,external_id=?,access_allowed=?,active=? WHERE id=?""",
            (body.name.strip(), body.person_code, body.role, body.group_name, body.email, body.phone,
             body.notes, body.username, body.external_id, int(body.access_allowed), int(body.active), pid),
        )
    apply_password(pid, body)
    with db() as c:
        p = person_row(c, pid)
    engine.reload()
    return p


@app.delete("/api/people/{pid}")
def delete_person(pid: int, user=Depends(admin_only)):
    with db() as c:
        for r in c.execute("SELECT image_path FROM faces WHERE person_id=?", (pid,)).fetchall():
            try:
                os.remove(DATA / r["image_path"])
            except OSError:
                pass
        c.execute("DELETE FROM people WHERE id=?", (pid,))
    engine.reload()
    return {"ok": True}


# NOTE: face enrolment from uploaded pictures was removed on purpose.
# Faces can only be enrolled from a LIVE face scan: POST /api/v1/persons/{id}/faces {challenge_id}


@app.get("/api/faces/{fid}/image")
def face_image(fid: int, user=Depends(current_user)):
    with db() as c:
        r = c.execute("SELECT image_path FROM faces WHERE id=?", (fid,)).fetchone()
    if not r or not (DATA / r["image_path"]).exists():
        raise HTTPException(404)
    return image_response(DATA / r["image_path"])


@app.delete("/api/faces/{fid}")
def delete_face(fid: int, user=Depends(current_user)):
    with db() as c:
        r = c.execute("SELECT image_path FROM faces WHERE id=?", (fid,)).fetchone()
        if r:
            try:
                os.remove(DATA / r["image_path"])
            except OSError:
                pass
        c.execute("DELETE FROM faces WHERE id=?", (fid,))
    engine.reload()
    return {"ok": True}


# ---------------- Recognition ----------------
class RecognizeIn(BaseModel):
    image: str
    camera: str = "Main Entrance"
    log: bool = True


_last_event = {}  # key -> timestamp
_last_lock = threading.Lock()


def _cooldown_ok(key, seconds):
    t = time.time()
    with _last_lock:
        if t - _last_event.get(key, 0) < seconds:
            return False
        _last_event[key] = t
        return True


def record_attendance(pid, camera, at=None, direction=None):
    """at: when the person was seen (default now; external devices may deliver late).
    direction: "in" | "out" | "both" from an external device, overrides the check-point rule."""
    rule = None
    try:
        rule = CHECKPOINT_RULE[0](camera)
    except Exception:
        rule = None
    if rule and not rule.get("counts", True):
        return "skip"      # e.g. dining hall / library / bus: logged as a passage, not attendance
    direction = direction or (rule or {}).get("direction", "both")
    s = get_settings()
    now = at or datetime.now()
    day = now.strftime("%Y-%m-%d")
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    gap = int(s.get("checkout_gap_minutes", 60))
    late_h, late_m = [int(x) for x in s.get("late_time", "08:00").split(":")]
    late = int((now.hour, now.minute) > (late_h, late_m))
    for ar in ATTENDANCE_RULES:      # add-ons: shifts (late / night shift day), visitors (no attendance)
        try:
            ov = ar(pid, camera, now) or {}
        except Exception as e:
            print("[AuraScan] attendance rule error:", e)
            ov = {}
        if ov.get("skip"):
            return ov["skip"]
        day = ov.get("day", day)
        if "late" in ov:
            late = int(bool(ov["late"]))
    with db() as c:
        row = c.execute("SELECT * FROM attendance WHERE person_id=? AND day=?", (pid, day)).fetchone()
        if direction == "out":       # dedicated exit camera: leaving is always a check-out
            if not row:
                c.execute("INSERT INTO attendance(person_id,day,check_in,check_out,camera,late) VALUES(?,?,?,?,?,?)",
                          (pid, day, ts, ts, camera, 0))
            else:
                c.execute("UPDATE attendance SET check_out=? WHERE id=?", (ts, row["id"]))
            return "check_out"
        if not row:
            c.execute(
                "INSERT INTO attendance(person_id,day,check_in,camera,late) VALUES(?,?,?,?,?)",
                (pid, day, ts, camera, late),
            )
            return "check_in"
        if direction == "in":        # dedicated entry camera: coming back in re-opens the day
            if row["check_out"]:
                c.execute("UPDATE attendance SET check_out=NULL WHERE id=?", (row["id"],))
                return "back_in"
            return "seen"
        cin = datetime.strptime(row["check_in"], "%Y-%m-%d %H:%M:%S")
        if now - cin >= timedelta(minutes=gap):
            c.execute("UPDATE attendance SET check_out=? WHERE id=?", (ts, row["id"]))
            return "check_out"
    return "seen"


# ---------------- Extension points (used by app/plus_*.py modules) ----------------
# ATTENDANCE_RULES: rule(person_id, camera, now) -> dict | None : {"skip": action} | {"day": "YYYY-MM-DD"} | {"late": bool}
# ATTENDANCE_ROW_HOOKS: hook(rows, day) may annotate daily attendance rows (e.g. status "leave")
# CHECKPOINT_RULE(camera_name) -> dict | None : {"counts": bool, "direction": "in"|"out"|"both", "kind": str}
CHECKPOINT_RULE = [lambda camera: None]
ATTENDANCE_RULES = []
ATTENDANCE_ROW_HOOKS = []
# Each hook is called as hook(ctx) after a face is decided and logged. ctx keys:
#   type (granted|denied|unknown|spoof), person_id, person (dict), camera, action, confidence, img, face, snapshot, source
EVENT_HOOKS = []
# FRAME_FILTERS: hook(item, ctx) may modify the result item for display (e.g. visitor badge, exam check)
ITEM_FILTERS = []


def _run_hooks(ctx):
    for h in list(EVENT_HOOKS):
        try:
            h(ctx)
        except Exception as e:  # an add-on must never break recognition
            print("[AuraScan] hook error:", h.__name__, e)


@app.post("/api/recognize")
def recognize(body: RecognizeIn, user=Depends(current_user)):
    img = decode_data_url(body.image)
    return process_frame(img, body.camera, body.log, source="browser")


def process_frame(img, camera: str, log: bool = True, source: str = "browser"):
    """Detect, recognise, run the liveness check and log one camera frame. Shared by the browser
    Live page, server-side CCTV/IP cameras and add-on modules."""
    if engine is not None:
        # School Hub sync can write to a dedicated instance from another process.
        engine.reload_if_changed()
    class _B:  # keeps the original variable names below
        pass
    body = _B()
    body.camera, body.log = camera or "Camera", log
    s = get_settings()
    thr = float(s["match_threshold"])
    min_size = int(s["min_face_size"])
    ev_cd = int(s["event_cooldown_seconds"])
    unk_cd = int(s["unknown_cooldown_seconds"])
    from app import liveness as lv
    lcfg = lv.settings(s)
    results = []
    for face in engine.detect(img):
        x, y, w, h = [float(v) for v in face[:4]]
        item = {"box": [x, y, w, h], "det_score": float(face[14])}
        if min(w, h) < min_size * 0.6:
            item.update(status="too_far", name="Move closer", confidence=0)
            results.append(item)
            continue
        feat, _ = engine.embed(img, face)
        pid, score = engine.match(feat)
        if pid is not None and score >= thr:
            p = engine.people.get(pid, {})
            allowed = bool(p.get("access_allowed")) and bool(p.get("active"))
            item.update(
                person_id=pid, name=p.get("name"), person_code=p.get("person_code"),
                role=p.get("role"), group=p.get("group_name"), confidence=round(score, 3),
                status="granted" if allowed else "denied",
            )
            # ---- liveness / anti-spoofing: nothing is recorded until the face is confirmed live
            live = lv.gate_check(body.camera, pid, img, face, lcfg) if allowed else {"state": "off"}
            if live["state"] not in ("off", "pass"):
                item["liveness"] = live
                st = live["state"]
                if st == "spoof":
                    item.update(status="spoof", name="Fake face", impersonated=p.get("name"))
                    for k in ("person_code", "role", "group"):
                        item.pop(k, None)
                    if body.log and _cooldown_ok(f"spoof{pid}", unk_cd):
                        item["logged"] = True
                        snap = save_snapshot(img, face, "spoof")
                        with db() as c:
                            c.execute(
                                "INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                                (pid, p.get("name"), "spoof", score, body.camera, snap, now_iso()),
                            )
                        _run_hooks({"type": "spoof", "person_id": pid, "person": p, "camera": body.camera, "action": None,
                                    "confidence": score, "img": img, "face": face, "snapshot": snap, "source": source, "item": item})
                else:
                    item["status"] = {"too_far": "too_far", "challenge": "challenge"}.get(st, "verifying")
                    item["prompt"] = live.get("prompt", "")
                results.append(item)
                continue
            if live["state"] == "pass":
                item["live"] = True
            if body.log and _cooldown_ok(f"p{pid}", ev_cd):
                action = record_attendance(pid, body.camera) if allowed else None
                if action == "skip":
                    action = "passage"
                item["action"] = action
                item["logged"] = True
                snap = None
                if not allowed:
                    snap = save_snapshot(img, face, "denied")
                with db() as c:
                    c.execute(
                        "INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                        (pid, p.get("name"), "granted" if allowed else "denied", score, body.camera, snap, now_iso()),
                    )
                _run_hooks({"type": "granted" if allowed else "denied", "person_id": pid, "person": p, "camera": body.camera,
                            "action": action, "confidence": score, "img": img, "face": face, "snapshot": snap,
                            "source": source, "item": item, "live": live["state"] == "pass"})
        else:
            item.update(status="unknown", name="Unknown", confidence=round(max(score, 0), 3))
            if body.log and _cooldown_ok("unknown", unk_cd):
                item["logged"] = True
                snap = save_snapshot(img, face, "unknown")
                with db() as c:
                    c.execute(
                        "INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                        (None, "Unknown", "unknown", score, body.camera, snap, now_iso()),
                    )
                _run_hooks({"type": "unknown", "person_id": None, "person": {}, "camera": body.camera, "action": None,
                            "confidence": score, "img": img, "face": face, "snapshot": snap, "source": source, "item": item})
        for f in ITEM_FILTERS:
            try:
                f(item, {"camera": body.camera, "img": img, "face": face, "source": source})
            except Exception as e:
                print("[AuraScan] filter error:", e)
        results.append(item)
    return {"width": img.shape[1], "height": img.shape[0], "faces": results}


def save_snapshot(img, face, kind):
    crop = crop_with_pad(img, face[:4], 0.6)
    fname = f"{kind}_{int(time.time() * 1000)}.jpg"
    write_image_bytes(SNAP_DIR / fname, cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    return f"snapshots/{fname}"


# ---------------- Events ----------------
@app.get("/api/events")
def list_events(type: str = "", day: str = "", limit: int = 200, user=Depends(current_user)):
    sql = "SELECT * FROM events WHERE 1=1"
    args = []
    if type:
        sql += " AND type=?"
        args.append(type)
    if day:
        sql += " AND ts LIKE ?"
        args.append(f"{day}%")
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(min(limit, 2000))
    with db() as c:
        return [dict(r) for r in c.execute(sql, args)]


@app.get("/api/events/{eid}/snapshot")
def event_snapshot(eid: int, user=Depends(current_user)):
    with db() as c:
        r = c.execute("SELECT snapshot FROM events WHERE id=?", (eid,)).fetchone()
    if not r or not r["snapshot"] or not (DATA / r["snapshot"]).exists():
        raise HTTPException(404)
    return image_response(DATA / r["snapshot"])


@app.delete("/api/events")
def clear_events(user=Depends(admin_only)):
    with db() as c:
        c.execute("DELETE FROM events")
    for f in SNAP_DIR.glob("*.jpg"):
        f.unlink(missing_ok=True)
    return {"ok": True}


# ---------------- Attendance ----------------
def attendance_report(day: str, role: str = "", group: str = ""):
    sql = """SELECT p.id AS person_id, p.name, p.person_code, p.role, p.group_name,
                    a.check_in, a.check_out, a.late, a.camera
             FROM people p LEFT JOIN attendance a ON a.person_id=p.id AND a.day=?
             WHERE p.active=1 AND COALESCE(p.kind,'')<>'visitor'"""
    args = [day]
    if role:
        sql += " AND p.role=?"
        args.append(role)
    if group:
        sql += " AND p.group_name=?"
        args.append(group)
    sql += " ORDER BY p.group_name, p.name COLLATE NOCASE"
    with db() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    for r in rows:
        r["status"] = "absent" if not r["check_in"] else ("late" if r["late"] else "present")
    for h in ATTENDANCE_ROW_HOOKS:
        try:
            h(rows, day)
        except Exception as e:
            print("[AuraScan] attendance row hook error:", e)
    return rows


@app.get("/api/attendance")
def get_attendance(day: str = "", role: str = "", group: str = "", user=Depends(current_user)):
    day = day or date.today().isoformat()
    rows = attendance_report(day, role, group)
    summary = {
        "total": len(rows),
        "present": sum(r["status"] == "present" for r in rows),
        "late": sum(r["status"] == "late" for r in rows),
        "absent": sum(r["status"] == "absent" for r in rows),
        "leave": sum(r["status"] == "leave" for r in rows),
    }
    return {"day": day, "summary": summary, "rows": rows}


class ManualAttIn(BaseModel):
    person_id: int
    day: str
    status: str  # present | late | absent


@app.post("/api/attendance/manual")
def manual_attendance(body: ManualAttIn, user=Depends(current_user)):
    with db() as c:
        if body.status == "absent":
            c.execute("DELETE FROM attendance WHERE person_id=? AND day=?", (body.person_id, body.day))
        else:
            late = int(body.status == "late")
            ex = c.execute("SELECT id FROM attendance WHERE person_id=? AND day=?", (body.person_id, body.day)).fetchone()
            if ex:
                c.execute("UPDATE attendance SET late=? WHERE id=?", (late, ex["id"]))
            else:
                t = datetime.now().strftime("%H:%M:%S") if body.day == date.today().isoformat() else "08:00:00"
                c.execute(
                    "INSERT INTO attendance(person_id,day,check_in,camera,late) VALUES(?,?,?,?,?)",
                    (body.person_id, body.day, f"{body.day} {t}", "Manual", late),
                )
    return {"ok": True}


@app.get("/api/attendance/export")
def export_attendance(start: str, end: str, role: str = "", group: str = "", user=Depends(current_user)):
    d0 = datetime.strptime(start, "%Y-%m-%d").date()
    d1 = datetime.strptime(end, "%Y-%m-%d").date()
    if (d1 - d0).days > 366:
        raise HTTPException(400, "Range too large (max 1 year)")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Name", "ID Number", "Role", "Class/Department", "Status", "Check In", "Check Out", "Camera"])
    d = d0
    while d <= d1:
        for r in attendance_report(d.isoformat(), role, group):
            w.writerow([d.isoformat(), r["name"], r["person_code"], r["role"], r["group_name"], r["status"],
                        (r["check_in"] or "")[11:], (r["check_out"] or "")[11:], r["camera"] or ""])
        d += timedelta(days=1)
    return Response(
        buf.getvalue(), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="attendance_{start}_to_{end}.csv"'},
    )


# ---------------- Dashboard ----------------
@app.get("/api/stats")
def stats(user=Depends(current_user)):
    today = date.today().isoformat()
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM people WHERE active=1 AND COALESCE(kind,'')<>'visitor'").fetchone()[0]
        enrolled = c.execute(
            "SELECT COUNT(DISTINCT person_id) FROM faces f JOIN people p ON p.id=f.person_id WHERE p.active=1 AND COALESCE(p.kind,'')<>'visitor'"
        ).fetchone()[0]
        present = c.execute("SELECT COUNT(*) FROM attendance WHERE day=?", (today,)).fetchone()[0]
        late = c.execute("SELECT COUNT(*) FROM attendance WHERE day=? AND late=1", (today,)).fetchone()[0]
        unknown = c.execute("SELECT COUNT(*) FROM events WHERE type='unknown' AND ts LIKE ?", (f"{today}%",)).fetchone()[0]
        spoof = c.execute("SELECT COUNT(*) FROM events WHERE type='spoof' AND ts LIKE ?", (f"{today}%",)).fetchone()[0]
        denied = c.execute("SELECT COUNT(*) FROM events WHERE type='denied' AND ts LIKE ?", (f"{today}%",)).fetchone()[0]
        recent = [dict(r) for r in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 10")]
        week = []
        for i in range(6, -1, -1):
            d = (date.today() - timedelta(days=i)).isoformat()
            n = c.execute("SELECT COUNT(*) FROM attendance WHERE day=?", (d,)).fetchone()[0]
            week.append({"day": d, "present": n})
        groups = [dict(r) for r in c.execute(
            """SELECT COALESCE(NULLIF(p.group_name,''),'Unassigned') AS grp, COUNT(p.id) AS total,
                      SUM(CASE WHEN a.id IS NOT NULL THEN 1 ELSE 0 END) AS present
               FROM people p LEFT JOIN attendance a ON a.person_id=p.id AND a.day=?
               WHERE p.active=1 AND COALESCE(p.kind,'')<>'visitor' GROUP BY grp ORDER BY grp""", (today,))]
    return {
        "total_people": total, "enrolled": enrolled, "present_today": present, "late_today": late,
        "absent_today": max(total - present, 0), "unknown_today": unknown, "denied_today": denied, "spoof_today": spoof,
        "recent_events": recent, "week": week, "groups": groups,
    }


# ---------------- Integration API (/api/v1) ----------------
from app.integration import router as integration_router  # noqa: E402

app.include_router(integration_router)

# ---------------- Single sign-on: OpenID Connect provider ----------------
from app import oidc as _oidc  # noqa: E402

app.include_router(_oidc.router)
app.include_router(_oidc.admin_router)

# ---------------- Connect an existing system: ready-filled drop-in kits ----------------
from app import dropin_pkg as _dropin  # noqa: E402

app.include_router(_dropin.router)

# ---------------- Reports, roles, audit, alerts, branding, backups, PWA ----------------
from app import pro as _pro  # noqa: E402,F401

# ---------------- AuraScan Plus: cameras, doors, check-points, roll call, alerts, payroll, schools... ----------------
from app import plus_ops as _plus_ops  # noqa: E402,F401
from app import plus_msg as _plus_msg  # noqa: E402,F401
from app import plus_pay as _plus_pay  # noqa: E402,F401
from app import plus_dev as _plus_dev  # noqa: E402,F401  (external face terminals + gate tablets)
# ---------------- AuraScan 3.0 ----------------
from app import plus_trust as _plus_trust  # noqa: E402,F401  (encryption at rest, consent, retention, DPA)
from app import plus_hr as _plus_hr  # noqa: E402,F401  (shifts, leave, holidays, visitors, payroll)
from app import plus_reg as _plus_reg  # noqa: E402,F401  (mass registration, imports, face re-learning)
from app import plus_school as _plus_school  # noqa: E402,F401  (lessons, exams, safe pick-up, promotion)
from app import plus_insights as _plus_insights  # noqa: E402,F401  (insights, early warning, weekly summary)
from app import plus_assist as _plus_assist  # noqa: E402,F401  (WhatsApp / SMS assistant, Kiswahili)
from app import plus_auto as _plus_auto  # noqa: E402,F401  (off-site backups, updates, offline alerts, health)
from app import plus_cloud as _plus_cloud  # noqa: E402,F401  (AuraScan Cloud: sync, multi-site, subscription)
# ---------------- AuraScan 3.1 ----------------
from app import plus_licence as _plus_licence  # noqa: E402,F401  (licence check-in, revocation, Limited mode)
# ---- AuraScan 3.2
from app import plus_insta as _plus_insta  # noqa: E402,F401  (Instagram assistant: DMs, public answers, linked parents, alerts)
# ---- AuraScan 3.3
from app import plus_brain as _plus_brain  # noqa: E402,F401  (Organisation Brain: the database as a living brain network)
from app import plus_music as _plus_music  # noqa: E402,F401  (background music: Souls to Sounds default playlist, own songs)
# ---- AuraScan 3.5
from app import plus_powers as _plus_powers  # noqa: E402,F401  (brain: precise locations + 8 powers)
from app import plus_geo as _plus_geo  # noqa: E402,F401  (brain: precise location capture + find a person)
from app import plus_checkin as _plus_checkin  # noqa: E402,F401  (exact GPS of the person: phone check-in + live location during a shift)
# ---- AuraScan 3.7
from app import plus_aide as _plus_aide  # noqa: E402,F401  (Ask AuraScan: staff assistant, offline or with an optional AI, actions need Approve)
# ---- AuraScan 3.8
from app import plus_erase as _plus_erase  # noqa: E402,F401  (Delete data: people, kinds of data by date, leftovers, wipe; undo copy for 7 days)
# Multi-school Learning Hub: isolated school accounts, roles, portals and learning workflows.
from app import school_hub as _school_hub  # noqa: E402,F401
# LearnLive Brain Lab and private AI library.  This is additive: the existing
# AuraScan and School Hub routers and databases remain in place.
from app import learn_live_routes as _learn_live  # noqa: E402,F401

app.include_router(_learn_live.router)


@app.on_event("startup")
def _learn_live_startup():
    _learn_live.ll.init_db()


@app.on_event("startup")
def _oidc_startup():
    _oidc.init_tables()
    threading.Thread(target=_oidc.rsa_key, daemon=True).start()  # create the signing key in the background

# ---------------- Frontend ----------------
STATIC = BASE / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


NO_CACHE = {"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"}


def _versioned_html(name: str):
    """Serve HTML with ?v=<file mtime> on our scripts/styles so browsers never run a stale copy."""
    html = (STATIC / name).read_text(encoding="utf-8")
    for asset in ("app.js", "plus.js", "plus3.js", "insta.js", "brain.js", "brain3d.js", "powers.js", "geo.js", "music.js", "i18n.js", "faceauth.js", "style.css"):
        if not (STATIC / asset).exists():
            continue
        v = int((STATIC / asset).stat().st_mtime)
        html = html.replace(f"/static/{asset}\"", f"/static/{asset}?v={v}\"")
    from fastapi.responses import HTMLResponse
    return HTMLResponse(html, headers=NO_CACHE)


@app.middleware("http")
async def no_cache_static(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith("/static/"):
        resp.headers.update(NO_CACHE)
    return resp


_SCHOOL_HUB_RATE = {}
_SCHOOL_HUB_RATE_LOCK = threading.Lock()


@app.middleware("http")
async def school_hub_security(request: Request, call_next):
    global _SCHOOL_HUB_RATE
    path = request.url.path
    is_school_hub = path.startswith("/api/school-hub") or path.startswith("/school-hub") or path.startswith("/api/learn-live") or path in {"/school", "/teacher", "/student", "/principal"}
    if is_school_hub and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        limit = int(os.environ.get("SCHOOL_HUB_RATE_LIMIT", "120") or 0)
        if limit > 0:
            now = time.time()
            key = (request.client.host if request.client else "unknown", path.split("?")[0])
            with _SCHOOL_HUB_RATE_LOCK:
                window, count = _SCHOOL_HUB_RATE.get(key, (now, 0))
                if now - window >= 60:
                    window, count = now, 0
                count += 1
                _SCHOOL_HUB_RATE[key] = (window, count)
                # Keep the in-memory map bounded during long-running deployments.
                if len(_SCHOOL_HUB_RATE) > 5000:
                    _SCHOOL_HUB_RATE = {k: v for k, v in _SCHOOL_HUB_RATE.items() if now - v[0] < 300}
            if count > limit:
                return JSONResponse({"detail": "Too many requests; try again shortly"}, status_code=429,
                                    headers={"Retry-After": "60"})
    resp = await call_next(request)
    if is_school_hub or path.startswith("/static/school-hub"):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(self), geolocation=()")
        resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        resp.headers.setdefault("Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https:; connect-src 'self' ws: wss: https:; "
            "media-src 'self' blob: data:; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        if path.startswith("/api/school-hub") or path.startswith("/api/learn-live"):
            resp.headers["Cache-Control"] = "no-store"
        forwarded_https = request.headers.get("x-forwarded-proto", "").split(",")[0].strip() == "https"
        if forwarded_https or request.url.scheme == "https" or os.environ.get("SCHOOL_HUB_HTTPS") == "1":
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp


@app.get("/")
def index():
    return _versioned_html("index.html")


@app.get("/demo")
def demo_page():
    return _versioned_html("demo.html")
