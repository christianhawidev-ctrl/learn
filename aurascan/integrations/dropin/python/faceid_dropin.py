"""
AuraScan drop-in for an EXISTING Python web app (Flask, FastAPI / Starlette, or any framework with a dict-like session).
Nothing in your app or database changes. The kit only READS your users table.

    1. Copy this file next to your app.
    2. One line in your app:
         Flask:    app.register_blueprint(faceid_dropin.flask_blueprint(FACEID))
         FastAPI:  app.include_router(faceid_dropin.fastapi_router(FACEID))      # needs SessionMiddleware
         Django:   urlpatterns += faceid_dropin.django_urls({...})              # see django_urls() below
    3. One line on your login page:
         <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>

FACEID = {
    "url": "https://faceid.myorg.ac.ke",
    "secret_key": os.environ["FACEID_SECRET_KEY"],
    # YOUR existing database (any DB-API driver: sqlite3, pymysql, mysql.connector, psycopg2/psycopg, pyodbc, oracledb)
    "db_connect": lambda: sqlite3.connect("school.db"),
    "users_table": "users",
    "match_column": "admission_no",       # the value the admin types into AuraScan's "External ID"
    # Sign in exactly like your password login: session key -> users column
    "session": {"user_id": "id", "role": "role"},
    "session_fixed": {},                   # e.g. {"logged_in": True}
    "after_login": "/dashboard",
    # Optional "Enable face sign-in" on the profile page (data-enable="/faceid/enable")
    "current_user": {"session_key": "user_id", "column": "id"},
    "name_column": "name", "email_column": "email",
    # Optional: custom sign-in, e.g. flask_login.login_user:  "on_login": lambda user_row, session: ...
}
Only the Python standard library is used.
"""
import importlib
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import quote

PREFIX = "/faceid"


# --------------------------------------------------------------------------- AuraScan API (secret key)
class _FaceIdError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def _api(cfg, method, path, body=None):
    req = urllib.request.Request(cfg["url"].rstrip("/") + "/api/v1" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-API-Key": cfg["secret_key"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=cfg.get("timeout", 15)) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read() or b"{}").get("detail")
        except ValueError:
            d = None
        msg = d.get("message") if isinstance(d, dict) else d
        raise _FaceIdError(msg or f"AuraScan error {e.code}", e.code)


def _lookup(cfg, ext):
    try:
        p = _api(cfg, "GET", "/persons/lookup?identifier=" + quote(ext)).get("person")
    except _FaceIdError as e:
        if e.status == 404:
            return None
        raise
    return p if p and str(p.get("external_id")) == ext else None


# --------------------------------------------------------------------------- your database (read-only)
def _ident(name):
    if not re.fullmatch(r"[A-Za-z0-9_.]+", name or ""):
        raise ValueError(f"Invalid table/column name in FACEID config: {name!r}")
    return name


def _placeholder(conn):
    mod = importlib.import_module(type(conn).__module__.split(".")[0])
    style = getattr(mod, "paramstyle", "qmark")
    return {"qmark": "?", "format": "%s", "pyformat": "%s", "named": ":v", "numeric": ":1"}.get(style, "?")


def find_user(cfg, column, value):
    conn = cfg["db_connect"]()
    try:
        cur = conn.cursor()
        ph = _placeholder(conn)
        cur.execute(f"SELECT * FROM {_ident(cfg['users_table'])} WHERE {_ident(column)} = {ph}",
                    {"v": value} if ph == ":v" else (value,))
        row = cur.fetchone()
        if not row:
            return None
        if isinstance(row, dict):
            return row
        return {d[0]: v for d, v in zip(cur.description, row)}
    finally:
        try:
            conn.close()
        except Exception:
            pass


# --------------------------------------------------------------------------- the two endpoints (framework-free)
def handle_login(cfg, body, session):
    """Returns (status, json). `session` is your framework's dict-like session."""
    try:
        token = body.get("token") if isinstance(body, dict) else None
        r = _api(cfg, "POST", "/token/verify", {"token": str(token or "")})
    except Exception:
        return 502, {"error": "Could not reach the AuraScan server. Please use your password."}
    if not r.get("valid"):
        return 401, {"error": f"Face sign-in failed: {r.get('reason') or 'not verified'}. Please try again."}
    ext = str((r.get("payload") or {}).get("external_id") or "").strip()
    user = find_user(cfg, cfg["match_column"], ext) if ext else None
    if not user:
        return 403, {"error": "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator."}
    if hasattr(session, "clear"):
        session.clear()                                        # drop anything from before the sign-in
    for key, column in (cfg.get("session") or {}).items():
        session[key] = user.get(column)
    for key, value in (cfg.get("session_fixed") or {}).items():
        session[key] = value
    session["faceid_login"] = {"method": r["payload"].get("method", "face"), "at": int(time.time())}
    if callable(cfg.get("on_login")):
        cfg["on_login"](user, session)
    return 200, {"ok": True, "redirect": cfg.get("after_login", "/")}


def handle_enable(cfg, method, body, session):
    cu = cfg.get("current_user")
    if not cu:
        return 404, {"error": "Self-service is not enabled"}
    v = session.get(cu["session_key"])
    user = find_user(cfg, cu["column"], v) if v not in (None, "") else None
    if not user:
        return 401, {"error": "Please sign in with your password first."}
    ext = str(user[cfg["match_column"]])                        # from YOUR database, never from the browser
    return _enable_core(cfg, method, body, ext, str(user.get(cfg.get("name_column", "name")) or ext),
                        str(user.get(cfg.get("email_column", "email"), "") or ""))


def _enable_core(cfg, method, body, ext, name, email):
    try:
        existing = _lookup(cfg, ext)
        if method == "GET":
            return 200, {"enabled": bool(existing)}
        if method == "DELETE":
            if existing:
                _api(cfg, "DELETE", f"/persons/{existing['id']}")
            return 200, {"ok": True, "message": "Face sign-in turned off and your face data deleted."}
        ch = body.get("challenge_id") if isinstance(body, dict) else None
        if not ch:
            return 400, {"error": "Missing face scan"}
        if existing:
            _api(cfg, "POST", f"/persons/{existing['id']}/faces", {"challenge_id": ch})
        else:
            _api(cfg, "POST", "/signup", {"challenge_id": ch, "external_id": ext, "person_code": ext,
                                          "name": name or ext, "email": email or ""})
        return 200, {"ok": True, "message": "Face sign-in is now enabled for your account."}
    except _FaceIdError as e:
        return (400 if e.status < 500 else 502), {"error": str(e)}


# --------------------------------------------------------------------------- framework adapters
def flask_blueprint(cfg, prefix=PREFIX):
    from flask import Blueprint, jsonify, request, session

    bp = Blueprint("faceid_dropin", __name__, url_prefix=prefix)

    def out(status, data):
        resp = jsonify(data)
        resp.status_code = status
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @bp.post("/login")
    def faceid_login():
        return out(*handle_login(cfg, request.get_json(silent=True) or {}, session))

    @bp.route("/enable", methods=["GET", "POST", "DELETE"])
    def faceid_enable():
        return out(*handle_enable(cfg, request.method, request.get_json(silent=True) or {}, session))

    return bp


def fastapi_router(cfg, prefix=PREFIX):
    """FastAPI / Starlette. Requires app.add_middleware(SessionMiddleware, secret_key=...)."""
    from fastapi import APIRouter, Request
    from fastapi.responses import JSONResponse
    from starlette.concurrency import run_in_threadpool

    router = APIRouter(prefix=prefix)

    async def _body(request):
        try:
            return await request.json()
        except Exception:
            return {}

    @router.post("/login", include_in_schema=False)
    async def faceid_login(request: Request):
        s, d = await run_in_threadpool(handle_login, cfg, await _body(request), request.session)
        return JSONResponse(d, status_code=s, headers={"Cache-Control": "no-store"})

    @router.api_route("/enable", methods=["GET", "POST", "DELETE"], include_in_schema=False)
    async def faceid_enable(request: Request):
        s, d = await run_in_threadpool(handle_enable, cfg, request.method, await _body(request), request.session)
        return JSONResponse(d, status_code=s, headers={"Cache-Control": "no-store"})

    return router


def django_urls(cfg, prefix=PREFIX):
    """
    Django: signs people in with Django's own auth (django.contrib.auth.login), so @login_required,
    permissions and the admin keep working. Users are found with the ORM, read-only.

        # urls.py
        import faceid_dropin
        urlpatterns += faceid_dropin.django_urls({
            "url": "https://faceid.myorg.ac.ke", "secret_key": os.environ["FACEID_SECRET_KEY"],
            "match_field": "username",          # or "email", "pk", "profile__staff_no" (a related model works)
            "after_login": "/",
        })
    CSRF stays on: the button sends Django's csrftoken automatically.
    """
    from django.contrib.auth import get_user_model, login
    from django.http import JsonResponse
    from django.urls import path

    field = cfg.get("match_field", "username")

    def out(status, data):
        r = JsonResponse(data, status=status)
        r["Cache-Control"] = "no-store"
        return r

    def body(request):
        try:
            b = json.loads(request.body or b"{}")
        except ValueError:
            return {}
        return b if isinstance(b, dict) else {}

    def value_of(user):
        v = user
        for part in field.split("__"):
            v = getattr(v, "pk" if part == "pk" else part, None)
            if v is None:
                return None
        return v

    def login_view(request):
        if request.method != "POST":
            return out(405, {"error": "POST only"})
        try:
            r = _api(cfg, "POST", "/token/verify", {"token": str(body(request).get("token") or "")})
        except Exception:
            return out(502, {"error": "Could not reach the AuraScan server. Please use your password."})
        if not r.get("valid"):
            return out(401, {"error": f"Face sign-in failed: {r.get('reason') or 'not verified'}. Please try again."})
        ext = str((r.get("payload") or {}).get("external_id") or "").strip()
        user = None
        if ext:
            try:
                user = get_user_model().objects.filter(**{field: ext}).first()
            except (ValueError, TypeError):
                user = None
        if not user or not user.is_active:
            return out(403, {"error": "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator."})
        login(request, user, backend=cfg.get("backend", "django.contrib.auth.backends.ModelBackend"))   # new session id
        request.session["faceid_login"] = {"method": r["payload"].get("method", "face"), "at": int(time.time())}
        return out(200, {"ok": True, "redirect": cfg.get("after_login", "/")})

    def enable_view(request):
        if request.method not in ("GET", "POST", "DELETE"):
            return out(405, {"error": "Method not allowed"})
        u = request.user
        ext = value_of(u) if u.is_authenticated else None
        if ext in (None, ""):
            return out(401, {"error": "Please sign in with your password first."})
        name = (u.get_full_name() if hasattr(u, "get_full_name") else "") or u.get_username()
        s, d = _enable_core(cfg, request.method, body(request), str(ext), name, getattr(u, "email", "") or "")
        return out(s, d)

    p = prefix.strip("/")
    return [path(f"{p}/login", login_view, name="faceid_dropin_login"),
            path(f"{p}/enable", enable_view, name="faceid_dropin_enable")]
