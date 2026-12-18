"""
AuraScan Pro features
---------------------
Reports & exports (Excel / PDF / CSV) · staff roles (admin / operator / viewer) · audit log ·
sign-in lockout · alerts for unknown faces (in-app, webhook, e-mail) · branding (logo, accent) ·
first-run setup · backups (manual, automatic, restore) · system information · installable app (PWA).

Imported at the end of app/main.py, so everything in main is already defined here.
"""
from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import smtplib
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

from app import main as core
from app import liveness as _liveness  # noqa: F401  (registers the liveness settings)

VERSION = "3.8.0"
STARTED = time.time()
BRAND_DIR = core.DATA / "branding"
BACKUP_DIR = core.DATA / "backups"
for _d in (BRAND_DIR, BACKUP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# New settings (main.write_settings only accepts keys listed in DEFAULT_SETTINGS)
core.DEFAULT_SETTINGS.update({
    "work_days": "0,1,2,3,4",          # Mon=0 ... Sun=6; absences are only counted on these days
    "accent": "aurora",                 # aurora | ocean | emerald | sunset | royal
    "setup_done": "0",
    "alert_unknown": "1",
    "alert_denied": "1",
    "alert_webhook_url": "",
    "alert_email_to": "",
    "alert_min_interval": "60",         # seconds between alerts of the same kind
    "smtp_host": "", "smtp_port": "587", "smtp_user": "", "smtp_pass": "", "smtp_from": "", "smtp_security": "starttls",
    "auto_backup": "1",
    "backup_keep": "7",
    "backup_snapshots": "0",
})
SECRET_SETTINGS = {"smtp_pass"}
ADMIN_ONLY_SETTINGS = {"smtp_host", "smtp_port", "smtp_user", "smtp_pass", "smtp_from", "smtp_security",
                       "alert_webhook_url", "alert_email_to"}
ACCENTS = ("aurora", "ocean", "emerald", "sunset", "royal")

router = APIRouter()


def staff_only(user=Depends(core.current_user)):
    if user["role"] not in ("admin", "operator"):
        raise HTTPException(403, "Your account is view-only")
    return user


# =============================================================================
# Database additions
# =============================================================================
def init_pro_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS audit(
                id INTEGER PRIMARY KEY, ts TEXT, username TEXT, role TEXT, action TEXT, detail TEXT, ip TEXT);
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
            CREATE INDEX IF NOT EXISTS idx_att_person ON attendance(person_id, day);
            CREATE INDEX IF NOT EXISTS idx_events_type ON events(type, id);
            """
        )
        ucols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
        if "active" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN active INTEGER DEFAULT 1")
        if "last_login" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN last_login TEXT DEFAULT ''")
        if "full_name" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN full_name TEXT DEFAULT ''")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # Existing installations that were already configured skip the first-run wizard
        n_people = c.execute("SELECT COUNT(*) FROM people").fetchone()[0]
        org = c.execute("SELECT value FROM settings WHERE key='org_name'").fetchone()
        if n_people and org and org[0] != "My Organization":
            c.execute("UPDATE settings SET value='1' WHERE key='setup_done' AND value='0'")
    try:
        with core.db() as c:
            c.execute("PRAGMA journal_mode=WAL")   # readers never block the camera writer
    except Exception:
        pass


def client_ip(request: Request) -> str:
    # X-Forwarded-For can be forged, so only trust it when the admin says a reverse proxy is in front
    # (with app.serve --proxy, uvicorn already puts the real address into request.client).
    if os.environ.get("AURASCAN_BEHIND_PROXY") == "1":
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""


def audit(username, role, action, detail="", ip=""):
    try:
        with core.db() as c:
            c.execute("INSERT INTO audit(ts,username,role,action,detail,ip) VALUES(?,?,?,?,?,?)",
                      (core.now_iso(), username or "", role or "", action, (detail or "")[:500], ip or ""))
    except Exception:
        pass


# =============================================================================
# Sign-in protection (called from main.login)
# =============================================================================
_fails = defaultdict(list)
_fails_lock = threading.Lock()
MAX_FAILS, WINDOW = 5, 15 * 60


def _recent(key):
    t = time.time()
    _fails[key] = [x for x in _fails[key] if t - x < WINDOW]
    return _fails[key]


def login_check(username: str, ip: str):
    with _fails_lock:
        for key in ((username.lower(), ip), ("ip", ip), ("user", username.lower())):
            limit = {"ip": MAX_FAILS * 4, "user": MAX_FAILS * 6}.get(key[0], MAX_FAILS)
            r = _recent(key)
            if len(r) >= limit:
                wait = int((WINDOW - (time.time() - r[0])) / 60) + 1
                raise HTTPException(429, f"Too many failed sign-in attempts. Try again in {wait} minute{'s' if wait != 1 else ''}.")


def login_failed(username: str, ip: str):
    with _fails_lock:
        _fails[(username.lower(), ip)].append(time.time())
        _fails[("ip", ip)].append(time.time())
        _fails[("user", username.lower())].append(time.time())
    audit(username, "", "Sign-in failed", "Wrong username or password", ip)


def login_ok(user_row, ip: str):
    with _fails_lock:
        _fails.pop((user_row["username"].lower(), ip), None)
        _fails.pop(("user", user_row["username"].lower()), None)
    with core.db() as c:
        c.execute("UPDATE users SET last_login=? WHERE id=?", (core.now_iso(), user_row["id"]))
    audit(user_row["username"], user_row["role"], "Signed in", "", ip)


# =============================================================================
# Middleware: security headers · view-only guard · audit trail
# =============================================================================
QUIET = ("/api/recognize", "/api/v1/scan/", "/api/auth/logout", "/api/auth/login", "/api/v1/token/verify")
LOGGED_GETS = ("/api/attendance/export", "/api/reports/export", "/api/backups/")


def _user_from_request(request: Request):
    cands = [request.headers.get("x-auth-token"), request.query_params.get("token"), request.cookies.get(core.SESSION_COOKIE)]
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        cands.append(auth[7:])
    for t in cands:
        if t:
            u = core.verify_token(t)
            if u:
                return u
    return None


def _describe(method, path, pre):
    m = lambda rx: re.fullmatch(rx, path)  # noqa: E731
    if m(r"/api/erase/(wipe/)?preview"): return "Previewed a data delete", ""
    if m(r"/api/erase/run"): return "Delete data: confirmed", ""
    if m(r"/api/erase/wipe"): return "Wipe everything: confirmed", ""
    if m(r"/api/erase/undo/.+/restore"): return "Delete data: undo", ""
    if m(r"/api/erase/undo/.+/destroy"): return "Delete data: undo copy destroyed", ""
    if m(r"/api/erase/backups/delete"): return "Delete data: backup files deleted", ""
    if m(r"/api/people") and method == "POST": return "Registered a person", ""
    if (r := m(r"/api/people/(\d+)")) and method == "PUT": return "Edited a person", pre or f"#{r.group(1)}"
    if (r := m(r"/api/people/(\d+)")) and method == "DELETE": return "Deleted a person", pre or f"#{r.group(1)}"
    if (r := m(r"/api/people/(\d+)/faces.*")): return "Enrolled face scan", pre or f"#{r.group(1)}"
    if m(r"/api/people/import.*"): return "Imported people (CSV)", ""
    if m(r"/api/faces/\d+") and method == "DELETE": return "Removed a face photo", ""
    if m(r"/api/settings"): return "Changed settings", pre
    if m(r"/api/users") and method == "POST": return "Created a user account", pre
    if m(r"/api/users/\d+") and method == "PUT": return "Changed a user account", pre
    if m(r"/api/users/\d+") and method == "DELETE": return "Deleted a user account", pre
    if m(r"/api/auth/password"): return "Changed own password", ""
    if m(r"/api/attendance/manual"): return "Edited attendance by hand", pre
    if m(r"/api/attendance/export") or m(r"/api/reports/export"): return "Exported a report", pre
    if m(r"/api/events") and method == "DELETE": return "Cleared the access log", ""
    if m(r"/api/v1/keys.*"): return {"POST": "Created an API key", "DELETE": "Revoked an API key"}.get(method, "Changed an API key"), ""
    if m(r"/api/v1/sso-clients.*"): return {"POST": "Registered a single sign-on system", "DELETE": "Disabled a single sign-on system"}.get(method, "Changed a single sign-on system"), ""
    if m(r"/api/v1/dropin/package"): return "Created a connection kit", ""
    if m(r"/api/backups/restore"): return "Restored a backup", pre
    if m(r"/api/backups") and method == "POST": return "Created a backup", ""
    if m(r"/api/backups/.+") and method == "GET": return "Downloaded a backup", path.rsplit("/", 1)[-1]
    if m(r"/api/backups/.+") and method == "DELETE": return "Deleted a backup", path.rsplit("/", 1)[-1]
    if m(r"/api/branding/logo"): return "Changed the logo", ""
    if m(r"/api/alerts/test"): return "Sent a test alert", ""
    if m(r"/api/v1/persons/.+") and method == "DELETE": return "Deleted a member (API)", ""
    return f"{method} {path}", ""


@core.app.middleware("http")
async def pro_middleware(request: Request, call_next):
    path, method = request.url.path, request.method
    user, pre = None, ""
    is_api = path.startswith("/api/")
    watch = is_api and (method != "GET" or path.startswith(LOGGED_GETS)) and not path.startswith(QUIET)
    if is_api and method not in ("GET", "HEAD", "OPTIONS") and path not in ("/api/auth/login", "/api/auth/logout", "/api/auth/password"):
        user = _user_from_request(request)
        if user and user["role"] == "viewer":
            return JSONResponse({"detail": "Your account is view-only. Ask an administrator for operator access."}, status_code=403)
    elif watch:
        user = _user_from_request(request)
    if watch:
        if user:
            r = re.fullmatch(r"/api/people/(\d+)(/.*)?", path)
            if r:
                with core.db() as c:
                    p = c.execute("SELECT name FROM people WHERE id=?", (int(r.group(1)),)).fetchone()
                pre = p["name"] if p else ""
            elif path in ("/api/attendance/export", "/api/reports/export"):
                q = request.query_params
                pre = f"{q.get('start', '')} to {q.get('end', '')} {q.get('fmt', 'csv').upper()}"
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if watch and user and resp.status_code < 400:
        action, detail = _describe(method, path, pre)
        audit(user["username"], user["role"], action, detail, client_ip(request))
    return resp


# =============================================================================
# Users (extra management on top of main.py)
# =============================================================================
class UserEdit(BaseModel):
    role: Optional[str] = None
    active: Optional[bool] = None
    password: Optional[str] = None
    full_name: Optional[str] = None


@router.get("/api/users/full")
def users_full(user=Depends(core.admin_only)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT id,username,full_name,role,active,last_login,created_at FROM users ORDER BY id")]


@router.put("/api/users/{uid}")
def edit_user(uid: int, body: UserEdit, user=Depends(core.admin_only)):
    with core.db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise HTTPException(404, "User not found")
        if body.role is not None:
            if body.role not in ("admin", "operator", "viewer"):
                raise HTTPException(400, "Invalid role")
            if uid == user["id"] and body.role != "admin":
                raise HTTPException(400, "You cannot remove your own admin rights")
            c.execute("UPDATE users SET role=? WHERE id=?", (body.role, uid))
        if body.active is not None:
            if uid == user["id"] and not body.active:
                raise HTTPException(400, "You cannot disable your own account")
            c.execute("UPDATE users SET active=? WHERE id=?", (int(body.active), uid))
        if body.full_name is not None:
            c.execute("UPDATE users SET full_name=? WHERE id=?", (body.full_name.strip()[:80], uid))
        if body.password:
            if len(body.password) < 8:
                raise HTTPException(400, "Password must be at least 8 characters")
            import secrets
            salt = secrets.token_hex(16)
            c.execute("UPDATE users SET password_hash=?, salt=? WHERE id=?", (core.hash_pw(body.password, salt), salt, uid))
        admins = c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND COALESCE(active,1)=1").fetchone()[0]
        if admins == 0:
            raise HTTPException(400, "There must be at least one active administrator")
    return {"ok": True}


# =============================================================================
# Audit log
# =============================================================================
@router.get("/api/audit")
def audit_list(q: str = "", username: str = "", day: str = "", limit: int = 300, user=Depends(core.admin_only)):
    sql, args = "SELECT * FROM audit WHERE 1=1", []
    if q:
        sql += " AND (action LIKE ? OR detail LIKE ?)"
        args += [f"%{q}%", f"%{q}%"]
    if username:
        sql += " AND username=?"
        args.append(username)
    if day:
        sql += " AND ts LIKE ?"
        args.append(f"{day}%")
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(max(1, min(limit, 2000)))
    with core.db() as c:
        return [dict(r) for r in c.execute(sql, args)]


# =============================================================================
# Alerts: in-app feed + webhook + e-mail
# =============================================================================
ALERT_TYPES = ("unknown", "denied", "signup_blocked", "spoof")
SCREEN_ALERT_TYPES = ALERT_TYPES + ("watchlist",)  # on-screen only; watch-list already texts security itself


@router.get("/api/alerts")
def alerts(since: int = 0, user=Depends(core.current_user)):
    with core.db() as c:
        latest = c.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
        rows = [dict(r) for r in c.execute(
            f"SELECT id,name,type,camera,ts,snapshot FROM events WHERE type IN ({','.join('?' * len(SCREEN_ALERT_TYPES))}) "
            "ORDER BY id DESC LIMIT 30", SCREEN_ALERT_TYPES)]
    for r in rows:
        r["snapshot"] = bool(r["snapshot"])
    return {"latest_id": latest, "items": rows, "new": [r for r in rows if r["id"] > since] if since else []}


def _alert_text(ev, org):
    kind = {"unknown": "Unknown face", "denied": "Access denied", "signup_blocked": "Blocked sign-up (face already registered)",
            "spoof": "SPOOF ATTEMPT (photo, screen or mask)"}.get(ev["type"], ev["type"])
    who = "" if ev["type"] == "unknown" else (f": someone posing as {ev['name']}" if ev["type"] == "spoof" else f": {ev['name']}")
    return f"AuraScan alert, {org}: {kind}{who} at {ev['camera'] or 'camera'} ({ev['ts']})"


def send_webhook(url, text, ev):
    body = json.dumps({"text": text, "content": text, "source": "AuraScan", "event": ev}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": f"AuraScan/{VERSION}"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def send_email(s, subject, text, attachment: Optional[Path] = None):
    to = [x.strip() for x in s.get("alert_email_to", "").replace(";", ",").split(",") if x.strip()]
    if not (s.get("smtp_host") and to):
        raise RuntimeError("Set the SMTP server and at least one recipient first")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s.get("smtp_from") or s.get("smtp_user") or "aurascan@localhost"
    msg["To"] = ", ".join(to)
    msg.set_content(text + "\n\nSent by AuraScan.")
    if attachment and attachment.exists():
        msg.add_attachment(core.read_image_bytes(attachment), maintype="image", subtype="jpeg", filename=attachment.name)
    port = int(s.get("smtp_port") or 587)
    sec = s.get("smtp_security", "starttls")
    cls = smtplib.SMTP_SSL if sec == "ssl" else smtplib.SMTP
    with cls(s["smtp_host"], port, timeout=15) as srv:
        if sec == "starttls":
            srv.starttls()
        if s.get("smtp_user"):
            srv.login(s["smtp_user"], s.get("smtp_pass", ""))
        srv.send_message(msg)


_last_sent = {}


def _alert_worker():
    with core.db() as c:
        last = c.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
    while True:
        time.sleep(3)
        try:
            with core.db() as c:
                rows = [dict(r) for r in c.execute(
                    f"SELECT * FROM events WHERE id>? AND type IN ({','.join('?' * len(ALERT_TYPES))}) ORDER BY id",
                    (last, *ALERT_TYPES))]
                mx = c.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]
            last = max(last, mx)
            if not rows:
                continue
            s = core.get_settings()
            for ev in rows:
                if ev["type"] == "unknown" and s.get("alert_unknown") != "1":
                    continue
                if ev["type"] in ("denied", "signup_blocked") and s.get("alert_denied") != "1":
                    continue
                if ev["type"] == "spoof" and s.get("alert_spoof", "1") != "1":
                    continue
                gap = int(s.get("alert_min_interval") or 60)
                if time.time() - _last_sent.get(ev["type"], 0) < gap:
                    continue
                _last_sent[ev["type"]] = time.time()
                text = _alert_text(ev, s.get("org_name", "AuraScan"))
                if s.get("alert_webhook_url"):
                    try:
                        send_webhook(s["alert_webhook_url"], text, {k: ev[k] for k in ("id", "type", "name", "camera", "ts", "confidence")})
                    except Exception as e:  # noqa: BLE001
                        audit("system", "", "Alert webhook failed", str(e))
                if s.get("alert_email_to") and s.get("smtp_host"):
                    try:
                        snap = core.DATA / ev["snapshot"] if ev.get("snapshot") else None
                        send_email(s, text.split(":", 1)[-1].strip()[:120], text, snap)
                    except Exception as e:  # noqa: BLE001
                        audit("system", "", "Alert e-mail failed", str(e))
        except Exception:
            time.sleep(10)


class TestAlertIn(BaseModel):
    channel: str = "webhook"   # webhook | email


@router.post("/api/alerts/test")
def test_alert(body: TestAlertIn, user=Depends(core.admin_only)):
    s = core.get_settings()
    text = f"AuraScan test alert from {s.get('org_name', 'AuraScan')}: alerts are working."
    try:
        if body.channel == "email":
            send_email(s, "AuraScan test alert", text)
        else:
            if not s.get("alert_webhook_url"):
                raise RuntimeError("Enter a webhook URL first and save")
            send_webhook(s["alert_webhook_url"], text, {"type": "test", "ts": core.now_iso()})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Could not send: {e}")
    return {"ok": True}


# =============================================================================
# Reports
# =============================================================================
def _dates(start: str, end: str):
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d").date()
        d1 = datetime.strptime(end, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, "Dates must look like 2026-01-31")
    if d1 < d0:
        d0, d1 = d1, d0
    if (d1 - d0).days > 366:
        raise HTTPException(400, "Choose a period of one year or less")
    return [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]


def _mins(ts):  # "YYYY-MM-DD HH:MM:SS" -> minutes after midnight
    try:
        return int(ts[11:13]) * 60 + int(ts[14:16])
    except Exception:
        return None


def _hhmm(m):
    return "" if m is None else f"{int(m) // 60:02d}:{int(m) % 60:02d}"


EXCUSED_HOOKS = []   # hook(start, end) -> set of (person_id, "YYYY-MM-DD") on approved leave (Phase C)


def build_report(start: str, end: str, role: str = "", group: str = ""):
    if not start or not end:   # default: this month so far
        t = date.today()
        start, end = start or t.replace(day=1).isoformat(), end or t.isoformat()
    days = _dates(start, end)
    s = core.get_settings()
    work = {int(x) for x in (s.get("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()}
    today = date.today()
    sql, args = "SELECT id,name,person_code,role,group_name,created_at FROM people WHERE active=1 AND COALESCE(kind,'')<>'visitor'", []
    if role:
        sql += " AND role=?"; args.append(role)  # noqa: E702
    if group:
        sql += " AND group_name=?"; args.append(group)  # noqa: E702
    sql += " ORDER BY group_name, name COLLATE NOCASE"
    with core.db() as c:
        people = [dict(r) for r in c.execute(sql, args)]
        att = c.execute("SELECT person_id,day,check_in,check_out,late FROM attendance WHERE day BETWEEN ? AND ?",
                        (days[0].isoformat(), days[-1].isoformat())).fetchall()
        sec = c.execute("SELECT substr(ts,1,10) d, type, COUNT(*) n FROM events WHERE type IN ('unknown','denied','spoof') "
                        "AND ts BETWEEN ? AND ? GROUP BY d, type", (days[0].isoformat(), days[-1].isoformat() + " 99")).fetchall()
    ids = {p["id"] for p in people}
    rec = {}
    for a in att:
        if a["person_id"] in ids:
            rec[(a["person_id"], a["day"])] = a
    since = {p["id"]: (p["created_at"] or "0000")[:10] for p in people}
    excused = set()
    for h in EXCUSED_HOOKS:
        try:
            excused |= set(h(days[0].isoformat(), days[-1].isoformat()))
        except Exception as e:
            print("[AuraScan] excused hook error:", e)

    daily, per = [], {p["id"]: {"present": 0, "late": 0, "absent": 0, "excused": 0, "arr": []} for p in people}
    hist = defaultdict(int)
    for d in days:
        ds = d.isoformat()
        is_work = d.weekday() in work and d <= today
        expected = [p for p in people if since[p["id"]] <= ds]
        pres = late = exc = 0
        for p in expected:
            a = rec.get((p["id"], ds))
            if a:
                if a["late"]:
                    late += 1; per[p["id"]]["late"] += 1  # noqa: E702
                else:
                    pres += 1; per[p["id"]]["present"] += 1  # noqa: E702
                m = _mins(a["check_in"])
                if m is not None:
                    per[p["id"]]["arr"].append(m)
                    hist[m // 30] += 1
            elif is_work and (p["id"], ds) in excused:
                per[p["id"]]["excused"] += 1
                exc += 1
            elif is_work:
                per[p["id"]]["absent"] += 1
        exp_n = (len(expected) - exc) if is_work else 0
        daily.append({"day": ds, "weekday": d.strftime("%a"), "work": is_work, "expected": exp_n,
                      "present": pres, "late": late, "absent": max(exp_n - pres - late, 0) if is_work else 0,
                      "rate": round(100 * (pres + late) / exp_n, 1) if exp_n else None})
    secmap = defaultdict(lambda: {"unknown": 0, "denied": 0, "spoof": 0})
    for r in sec:
        secmap[r["d"]][r["type"]] = r["n"]
    for dd in daily:
        dd.update(secmap.get(dd["day"], {"unknown": 0, "denied": 0, "spoof": 0}))

    persons, groups = [], defaultdict(lambda: {"expected": 0, "attended": 0, "late": 0, "people": 0})
    for p in people:
        r = per[p["id"]]
        attended = r["present"] + r["late"]
        exp = attended + r["absent"]
        avg = sum(r["arr"]) / len(r["arr"]) if r["arr"] else None
        persons.append({"id": p["id"], "name": p["name"], "code": p["person_code"] or "", "role": p["role"] or "",
                        "group": p["group_name"] or "", "present": r["present"], "late": r["late"], "absent": r["absent"],
                        "attended": attended, "rate": round(100 * attended / exp, 1) if exp else None, "avg_arrival": _hhmm(avg),
                        **({"excused": r["excused"]} if r["excused"] else {})})
        g = groups[p["group_name"] or "Unassigned"]
        g["expected"] += exp; g["attended"] += attended; g["late"] += r["late"]; g["people"] += 1  # noqa: E702
    group_rows = [{"group": k, **v, "rate": round(100 * v["attended"] / v["expected"], 1) if v["expected"] else None}
                  for k, v in sorted(groups.items())]
    all_arr = [m for r in per.values() for m in r["arr"]]
    tot_exp = sum(d["expected"] for d in daily)
    tot_att = sum(x["attended"] for x in persons)
    tot_late = sum(x["late"] for x in persons)
    work_days = sum(1 for d in daily if d["work"])
    return {
        "org": s.get("org_name", ""), "start": days[0].isoformat(), "end": days[-1].isoformat(),
        "filters": {"role": role, "group": group}, "generated": core.now_iso(),
        "totals": {
            "people": len(people), "work_days": work_days, "expected": tot_exp, "attended": tot_att,
            "late": tot_late, "absences": sum(x["absent"] for x in persons),
            "rate": round(100 * sum(d["present"] + d["late"] for d in daily if d["work"]) / tot_exp, 1) if tot_exp else None,
            "punctuality": round(100 * (tot_att - tot_late) / tot_att, 1) if tot_att else None,
            "avg_arrival": _hhmm(sum(all_arr) / len(all_arr)) if all_arr else "",
            "unknown": sum(d["unknown"] for d in daily), "denied": sum(d["denied"] for d in daily),
            "spoof": sum(d.get("spoof", 0) for d in daily),
        },
        "daily": daily, "people": persons, "groups": group_rows,
        "arrivals": [{"slot": _hhmm(k * 30), "count": hist[k]} for k in range(min(hist), max(hist) + 1)] if hist else [],
        "register": {p["id"]: {d.isoformat(): ("L" if rec[(p["id"], d.isoformat())]["late"] else "P") if (p["id"], d.isoformat()) in rec
                               else ("E" if (p["id"], d.isoformat()) in excused and d.weekday() in work and d <= today
                                     else "A" if d.weekday() in work and d <= today and since[p["id"]] <= d.isoformat() else "")
                               for d in days} for p in people},
    }


@router.get("/api/reports/summary")
def report_summary(start: str = "", end: str = "", role: str = "", group: str = "", user=Depends(core.current_user)):
    r = build_report(start, end, role, group)
    r.pop("register")
    return r


def _fname(r, ext):
    return f"attendance-report_{r['start']}_to_{r['end']}.{ext}"


def export_xlsx(r) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    head = PatternFill("solid", fgColor="5B5CF0")
    hfont = Font(bold=True, color="FFFFFF")
    thin = Side(style="thin", color="E5E8F0")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    fills = {"P": PatternFill("solid", fgColor="DCFCE7"), "L": PatternFill("solid", fgColor="FEF3C7"), "A": PatternFill("solid", fgColor="FEE2E2"),
             "E": PatternFill("solid", fgColor="DBEAFE")}

    def table(ws, row, headers, rows, widths=None):
        for i, h in enumerate(headers, 1):
            cell = ws.cell(row=row, column=i, value=h)
            cell.fill, cell.font, cell.border = head, hfont, box
            cell.alignment = Alignment(vertical="center")
        for rr in rows:
            row += 1
            for i, v in enumerate(rr, 1):
                cell = ws.cell(row=row, column=i, value=v)
                cell.border = box
        if widths:
            for i, w in enumerate(widths, 1):
                ws.column_dimensions[get_column_letter(i)].width = w
        return row

    t = r["totals"]
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"{r['org']}: attendance report"
    ws["A1"].font = Font(bold=True, size=16, color="3D3EC2")
    ws["A2"] = f"Period {r['start']} to {r['end']}" + (f" · role {r['filters']['role']}" if r["filters"]["role"] else "") + (f" · {r['filters']['group']}" if r["filters"]["group"] else "")
    ws["A3"] = f"Generated {r['generated']} by AuraScan"
    ws["A3"].font = Font(italic=True, color="667085")
    kv = [("People", t["people"]), ("Working days", t["work_days"]), ("Attendance rate %", t["rate"]), ("On-time rate %", t["punctuality"]),
          ("Average arrival", t["avg_arrival"]), ("Days attended", t["attended"]), ("Late arrivals", t["late"]), ("Absences", t["absences"]),
          ("Unknown faces", t["unknown"]), ("Denied entries", t["denied"]), ("Spoof attempts blocked", t.get("spoof", 0))]
    row = table(ws, 5, ["Measure", "Value"], kv, [28, 16, 14, 14, 14, 14])
    row = table(ws, row + 2, ["Class / department", "People", "Attended", "Late", "Expected", "Rate %"],
                [[g["group"], g["people"], g["attended"], g["late"], g["expected"], g["rate"]] for g in r["groups"]])

    ws2 = wb.create_sheet("By person")
    table(ws2, 1, ["Name", "ID number", "Role", "Class / department", "Present", "Late", "Absent", "Rate %", "Avg arrival"],
          [[p["name"], p["code"], p["role"], p["group"], p["present"], p["late"], p["absent"], p["rate"], p["avg_arrival"]] for p in r["people"]],
          [28, 16, 14, 22, 10, 10, 10, 10, 12])
    ws2.freeze_panes = "B2"
    ws2.auto_filter.ref = ws2.dimensions

    ws3 = wb.create_sheet("Daily")
    table(ws3, 1, ["Date", "Day", "Working day", "Expected", "On time", "Late", "Absent", "Rate %", "Unknown faces", "Denied", "Spoofs"],
          [[d["day"], d["weekday"], "Yes" if d["work"] else "No", d["expected"], d["present"], d["late"], d["absent"], d["rate"], d["unknown"], d["denied"], d.get("spoof", 0)] for d in r["daily"]],
          [12, 7, 12, 10, 10, 8, 9, 9, 14, 9, 9])
    ws3.freeze_panes = "A2"

    ws4 = wb.create_sheet("Register")
    days = [d["day"] for d in r["daily"]]
    hdr = ["Name", "Class / department"] + [d[5:] for d in days] + ["P", "L", "A"]
    for i, h in enumerate(hdr, 1):
        cell = ws4.cell(row=1, column=i, value=h)
        cell.fill, cell.font, cell.border = head, hfont, box
        cell.alignment = Alignment(horizontal="center", text_rotation=90 if 2 < i <= len(days) + 2 else 0)
    for ri, p in enumerate(r["people"], 2):
        ws4.cell(row=ri, column=1, value=p["name"]).border = box
        ws4.cell(row=ri, column=2, value=p["group"]).border = box
        reg = r["register"][p["id"]]
        for ci, d in enumerate(days, 3):
            v = reg.get(d, "")
            cell = ws4.cell(row=ri, column=ci, value=v)
            cell.alignment, cell.border = Alignment(horizontal="center"), box
            if v in fills:
                cell.fill = fills[v]
        for j, k in enumerate(("present", "late", "absent")):
            ws4.cell(row=ri, column=len(days) + 3 + j, value=p[k]).border = box
    ws4.column_dimensions["A"].width, ws4.column_dimensions["B"].width = 26, 18
    for ci in range(3, len(days) + 6):
        ws4.column_dimensions[get_column_letter(ci)].width = 4.2
    ws4.row_dimensions[1].height = 42
    ws4.freeze_panes = "C2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _latin(s):
    return str(s if s is not None else "").encode("latin-1", "replace").decode("latin-1")


def export_pdf(r) -> bytes:
    from fpdf import FPDF

    t = r["totals"]
    logo = BRAND_DIR / "logo.png"

    class PDF(FPDF):
        def header(self):
            self.set_fill_color(91, 92, 240)
            self.rect(0, 0, self.w, 3, "F")
            x = 12
            if logo.exists():
                try:
                    self.image(str(logo), 12, 8, h=14)
                    x = 30
                except Exception:
                    pass
            self.set_xy(x, 8)
            self.set_font("Helvetica", "B", 15)
            self.set_text_color(11, 18, 32)
            self.cell(0, 7, _latin(f"{r['org']}  |  Attendance report"))
            self.set_xy(x, 15)
            self.set_font("Helvetica", "", 9.5)
            self.set_text_color(102, 112, 133)
            filt = (f"  |  Role: {r['filters']['role']}" if r["filters"]["role"] else "") + (f"  |  {r['filters']['group']}" if r["filters"]["group"] else "")
            self.cell(0, 5, _latin(f"{r['start']} to {r['end']}{filt}"))
            self.ln(14)

        def footer(self):
            self.set_y(-12)
            self.set_font("Helvetica", "", 8)
            self.set_text_color(150, 155, 170)
            self.cell(0, 6, _latin(f"Generated {r['generated']} by AuraScan  |  Page {self.page_no()}/{{nb}}"), align="C")

    pdf = PDF(orientation="L", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(True, 16)
    pdf.add_page()

    kpis = [("Attendance rate", f"{t['rate']}%" if t["rate"] is not None else "-"), ("On time", f"{t['punctuality']}%" if t["punctuality"] is not None else "-"),
            ("Average arrival", t["avg_arrival"] or "-"), ("People", str(t["people"])), ("Working days", str(t["work_days"])),
            ("Late arrivals", str(t["late"])), ("Absences", str(t["absences"])), ("Security alerts", str(t["unknown"] + t["denied"] + t.get("spoof", 0)))]
    w = (pdf.w - 24 - 7 * 3) / 8
    y = pdf.get_y()
    for i, (k, v) in enumerate(kpis):
        x = 12 + i * (w + 3)
        pdf.set_fill_color(244, 246, 251)
        pdf.rect(x, y, w, 19, "F")
        pdf.set_fill_color(91, 92, 240)
        pdf.rect(x, y + 18, w, 1, "F")
        pdf.set_xy(x + 3, y + 3)
        pdf.set_font("Helvetica", "", 7.5); pdf.set_text_color(102, 112, 133)  # noqa: E702
        pdf.cell(w - 6, 4, _latin(k.upper()))
        pdf.set_xy(x + 3, y + 8.5)
        pdf.set_font("Helvetica", "B", 14); pdf.set_text_color(11, 18, 32)  # noqa: E702
        pdf.cell(w - 6, 7, _latin(v))
    pdf.set_y(y + 26)

    def tbl(title, headers, widths, rows, aligns=None):
        pdf.set_font("Helvetica", "B", 11); pdf.set_text_color(11, 18, 32)  # noqa: E702
        pdf.cell(0, 7, _latin(title), new_x="LMARGIN", new_y="NEXT")

        def head():
            pdf.set_fill_color(91, 92, 240); pdf.set_text_color(255, 255, 255); pdf.set_font("Helvetica", "B", 8.5)  # noqa: E702
            for h, wd in zip(headers, widths):
                pdf.cell(wd, 7, _latin(h), fill=True)
            pdf.ln()
        head()
        pdf.set_font("Helvetica", "", 8.5)
        for i, rr in enumerate(rows):
            if pdf.get_y() > pdf.h - 22:
                pdf.add_page(); head(); pdf.set_font("Helvetica", "", 8.5)  # noqa: E702
            pdf.set_text_color(30, 41, 59)
            pdf.set_fill_color(247, 248, 252) if i % 2 else pdf.set_fill_color(255, 255, 255)
            for j, (v, wd) in enumerate(zip(rr, widths)):
                pdf.cell(wd, 6.4, _latin(v)[:60], fill=True, align=(aligns[j] if aligns else "L"))
            pdf.ln()
        pdf.ln(4)

    if r["groups"]:
        tbl("By class / department", ["Class / department", "People", "Attended", "Late", "Expected", "Rate"], [90, 30, 30, 30, 30, 30],
            [[g["group"], g["people"], g["attended"], g["late"], g["expected"], f"{g['rate']}%" if g["rate"] is not None else "-"] for g in r["groups"]],
            ["L", "R", "R", "R", "R", "R"])
    tbl("By person", ["Name", "ID number", "Role", "Class / department", "Present", "Late", "Absent", "Rate", "Avg arrival"],
        [66, 32, 28, 46, 20, 18, 20, 20, 23],
        [[p["name"], p["code"], p["role"], p["group"], p["present"], p["late"], p["absent"], f"{p['rate']}%" if p["rate"] is not None else "-", p["avg_arrival"]] for p in r["people"]],
        ["L", "L", "L", "L", "R", "R", "R", "R", "C"])
    out = pdf.output()
    return bytes(out)


def export_csv(r) -> bytes:
    import csv
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Name", "ID number", "Role", "Class/Department", "Present", "Late", "Absent", "Rate %", "Average arrival"])
    for p in r["people"]:
        w.writerow([p["name"], p["code"], p["role"], p["group"], p["present"], p["late"], p["absent"], p["rate"], p["avg_arrival"]])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")   # BOM: Excel opens UTF-8 names correctly


@router.get("/api/reports/export")
def report_export(start: str = "", end: str = "", fmt: str = "xlsx", role: str = "", group: str = "", user=Depends(core.current_user)):
    r = build_report(start, end, role, group)
    try:
        if fmt == "xlsx":
            data, mt = export_xlsx(r), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "pdf":
            data, mt = export_pdf(r), "application/pdf"
        elif fmt == "csv":
            data, mt = export_csv(r), "text/csv; charset=utf-8"
        else:
            raise HTTPException(400, "fmt must be xlsx, pdf or csv")
    except ImportError as e:
        raise HTTPException(500, f"Export library missing ({e.name}). Run: pip install -r requirements.txt")
    return Response(data, media_type=mt, headers={"Content-Disposition": f'attachment; filename="{_fname(r, fmt)}"'})


# =============================================================================
# Branding
# =============================================================================
@router.get("/api/public/branding")
def public_branding():
    s = core.get_settings()
    logo = BRAND_DIR / "logo.png"
    return {"org_name": s.get("org_name", ""), "accent": s.get("accent", "aurora"), "version": VERSION,
            "logo": f"/api/branding/logo?v={int(logo.stat().st_mtime)}" if logo.exists() else None}


@router.get("/api/branding/logo")
def get_logo():
    logo = BRAND_DIR / "logo.png"
    if not logo.exists():
        raise HTTPException(404)
    return FileResponse(logo, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


class LogoIn(BaseModel):
    image: str   # data URL


@router.post("/api/branding/logo")
def set_logo(body: LogoIn, user=Depends(core.admin_only)):
    import base64
    raw = body.image.split(",", 1)[-1]
    try:
        arr = np.frombuffer(base64.b64decode(raw), dtype=np.uint8)
    except Exception:
        raise HTTPException(400, "Invalid image")
    img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if img is None:
        raise HTTPException(400, "Use a PNG or JPG image")
    h, w = img.shape[:2]
    sc = min(1.0, 512 / max(h, w))
    if sc < 1:
        img = cv2.resize(img, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(str(BRAND_DIR / "logo.png"), img)
    return public_branding()


@router.delete("/api/branding/logo")
def del_logo(user=Depends(core.admin_only)):
    (BRAND_DIR / "logo.png").unlink(missing_ok=True)
    return public_branding()


# =============================================================================
# Backups
# =============================================================================
_backup_lock = threading.Lock()
SKIP_TOP = {"backups"}


def create_backup(kind="manual", include_snapshots=None) -> Path:
    s = core.get_settings()
    if include_snapshots is None:
        include_snapshots = s.get("backup_snapshots") == "1"
    name = f"aurascan-{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"
    out = BACKUP_DIR / name
    with _backup_lock, tempfile.TemporaryDirectory() as td:
        snap_db = Path(td) / "facerec.db"
        src = sqlite3.connect(core.DB_PATH)
        dst = sqlite3.connect(snap_db)
        with dst:
            src.backup(dst)
        src.close(); dst.close()  # noqa: E702
        with core.db() as c:
            counts = {"people": c.execute("SELECT COUNT(*) FROM people").fetchone()[0],
                      "faces": c.execute("SELECT COUNT(*) FROM faces").fetchone()[0]}
        tmp = out.with_suffix(".part")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps({"app": "AuraScan", "version": VERSION, "created": core.now_iso(),
                                                    "kind": kind, **counts, "snapshots": bool(include_snapshots)}, indent=2))
            z.write(snap_db, "facerec.db")
            for p in core.DATA.rglob("*"):
                rel = p.relative_to(core.DATA)
                top = rel.parts[0]
                if p.is_dir() or top in SKIP_TOP or rel.name.startswith("facerec.db") or p.suffix in (".log", ".part"):
                    continue
                if top == "snapshots" and not include_snapshots:
                    continue
                z.write(p, str(rel).replace("\\", "/"))
        tmp.replace(out)
    return out


def prune_backups():
    keep = max(1, int(core.setting("backup_keep") or 7))
    autos = sorted(BACKUP_DIR.glob("aurascan-auto-*.zip"))
    for old in autos[:-keep]:
        old.unlink(missing_ok=True)


def _backup_worker():
    while True:
        try:
            if core.setting("auto_backup") == "1":
                tag = datetime.now().strftime("%Y%m%d")
                if not list(BACKUP_DIR.glob(f"aurascan-auto-{tag}-*.zip")):
                    create_backup("auto")
                    prune_backups()
        except Exception as e:  # noqa: BLE001
            audit("system", "", "Automatic backup failed", str(e))
        time.sleep(3600)


def _safe_name(name):
    if not re.fullmatch(r"aurascan-[a-z\-]+-\d{8}-\d{6}\.zip", name):
        raise HTTPException(404, "Backup not found")
    p = BACKUP_DIR / name
    if not p.exists():
        raise HTTPException(404, "Backup not found")
    return p


@router.get("/api/backups")
def list_backups(user=Depends(core.admin_only)):
    out = []
    for p in sorted(BACKUP_DIR.glob("aurascan-*.zip"), reverse=True):
        info = {"name": p.name, "size": p.stat().st_size, "created": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                "kind": p.name.split("-")[1]}
        try:
            with zipfile.ZipFile(p) as z:
                m = json.loads(z.read("manifest.json"))
                info.update(people=m.get("people"), faces=m.get("faces"))
        except Exception:
            pass
        out.append(info)
    return out


class BackupIn(BaseModel):
    include_snapshots: Optional[bool] = None


@router.post("/api/backups")
def make_backup(body: BackupIn = BackupIn(), user=Depends(core.admin_only)):
    p = create_backup("manual", body.include_snapshots)
    return {"name": p.name, "size": p.stat().st_size}


@router.get("/api/backups/{name}")
def download_backup(name: str, user=Depends(core.admin_only)):
    p = _safe_name(name)
    return FileResponse(p, media_type="application/zip", filename=p.name)


@router.delete("/api/backups/{name}")
def delete_backup(name: str, user=Depends(core.admin_only)):
    _safe_name(name).unlink()
    return {"ok": True}


def restore_from(zpath: Path):
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        if "facerec.db" not in names:
            raise HTTPException(400, "This is not an AuraScan backup (facerec.db missing)")
        for n in names:
            if n.startswith("/") or ".." in Path(n).parts or ":" in n:
                raise HTTPException(400, "Unsafe file name inside the backup")
        with tempfile.TemporaryDirectory() as td:
            z.extract("facerec.db", td)
            test = sqlite3.connect(Path(td) / "facerec.db")
            try:
                tables = {r[0] for r in test.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            finally:
                test.close()
            if not {"people", "faces", "settings"} <= tables:
                raise HTTPException(400, "The backup database is incomplete")
            safety = create_backup("pre-restore")
            src = sqlite3.connect(Path(td) / "facerec.db")
            dst = sqlite3.connect(core.DB_PATH)
            with dst:
                src.backup(dst)
            src.close(); dst.close()  # noqa: E702
        for n in names:
            if n in ("facerec.db", "manifest.json") or n.endswith("/"):
                continue
            target = core.DATA / n
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as fsrc, open(target, "wb") as fdst:
                shutil.copyfileobj(fsrc, fdst)
    core.init_db()
    init_pro_db()
    core.engine.reload()
    return safety.name


@router.post("/api/backups/restore")
async def restore_backup(file: UploadFile = File(...), user=Depends(core.admin_only)):
    with tempfile.NamedTemporaryFile(delete=False, suffix=".zip") as tmp:
        while chunk := await file.read(1 << 20):
            tmp.write(chunk)
    try:
        if not zipfile.is_zipfile(tmp.name):
            raise HTTPException(400, "Upload a .zip backup made by AuraScan")
        safety = restore_from(Path(tmp.name))
    finally:
        os.unlink(tmp.name)
    return {"ok": True, "safety_backup": safety}


@router.post("/api/backups/{name}/restore")
def restore_existing(name: str, user=Depends(core.admin_only)):
    return {"ok": True, "safety_backup": restore_from(_safe_name(name))}


# =============================================================================
# System information
# =============================================================================
def lan_addresses():
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            ips.add(ip)
    except Exception:
        pass
    return sorted(i for i in ips if not i.startswith("127.") and not i.startswith("169.254."))


def _dir_size(p: Path):
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file())


@router.get("/api/liveness/status")
def liveness_status(user=Depends(core.current_user)):
    st = _liveness.status()
    st["mode"] = core.get_settings().get("gate_liveness", "standard")
    return st


@router.get("/api/system")
def system_info(request: Request, user=Depends(core.admin_only)):
    with core.db() as c:
        counts = {k: c.execute(f"SELECT COUNT(*) FROM {k}").fetchone()[0] for k in ("people", "faces", "attendance", "events", "users", "audit")}
    du = shutil.disk_usage(core.DATA)
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    autos = sorted(BACKUP_DIR.glob("aurascan-*.zip"))
    return {
        "version": VERSION, "python": platform.python_version(), "os": f"{platform.system()} {platform.release()}",
        "machine": platform.machine(), "opencv": cv2.__version__, "hostname": socket.gethostname(),
        "uptime_s": int(time.time() - STARTED), "https": request.url.scheme == "https",
        "lan_urls": [f"{request.url.scheme}://{ip}:{port}" for ip in lan_addresses()],
        "https_urls": ([f"https://{ip}:{os.environ['AURASCAN_HTTPS_PORT']}" for ip in lan_addresses()] if os.environ.get("AURASCAN_HTTPS_PORT") else
                       ([f"https://{ip}:{port}" for ip in lan_addresses()] if request.url.scheme == "https" else [])),
        "counts": counts, "db_bytes": core.DB_PATH.stat().st_size, "data_bytes": _dir_size(core.DATA),
        "disk_free": du.free, "disk_total": du.total, "data_dir": str(core.DATA),
        "last_backup": datetime.fromtimestamp(autos[-1].stat().st_mtime).strftime("%Y-%m-%d %H:%M") if autos else None,
        "default_password": _default_pw_in_use(),
        "liveness": _liveness.status(),
    }


def _default_pw_in_use():
    with core.db() as c:
        u = c.execute("SELECT password_hash,salt FROM users WHERE username='admin'").fetchone()
    return bool(u and core.hash_pw("admin123", u["salt"]) == u["password_hash"])


@router.get("/api/setup/status")
def setup_status(user=Depends(core.current_user)):
    s = core.get_settings()
    return {"setup_done": s.get("setup_done") == "1", "default_password": _default_pw_in_use() if user["role"] == "admin" else False}


# =============================================================================
# Installable app (PWA): service worker must be served from the site root
# =============================================================================
@router.get("/sw.js")
def service_worker():
    return FileResponse(core.STATIC / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@router.get("/manifest.webmanifest")
def manifest():
    s = core.get_settings()
    data = json.loads((core.STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
    if s.get("org_name") and s["org_name"] != "My Organization":
        data["short_name"] = "AuraScan"
        data["name"] = f"AuraScan · {s['org_name']}"
    return JSONResponse(data, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


core.app.include_router(router)


@core.app.on_event("startup")
def _pro_startup():
    init_pro_db()
    threading.Thread(target=_alert_worker, daemon=True, name="aurascan-alerts").start()
    threading.Thread(target=_backup_worker, daemon=True, name="aurascan-backups").start()
    threading.Thread(target=_liveness.passive.load, daemon=True, name="aurascan-liveness-load").start()
