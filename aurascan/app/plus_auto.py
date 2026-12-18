"""AuraScan runs itself:
* Automatic off-site backups: encrypted with your backup password, copied to a cloud-synced folder
  (OneDrive / Google Drive / Dropbox desktop folder), a WebDAV drive (Nextcloud, Koofr, pCloud, Box...)
  and/or AuraScan Cloud.
* One-click updates: upload an AuraScan update pack (or fetch one from an update link); old files are
  saved first so it can be undone; AuraScan restarts itself.
* SMS / WhatsApp when a camera, face terminal or gate tablet goes offline (and when it is back).
* Remote health page: a private link the owner / technician can open from anywhere.
"""
import base64
import hashlib
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
BASE = Path(__file__).resolve().parent.parent
STARTED = time.time()
core.DEFAULT_SETTINGS.update({
    "offsite_on": "0",
    "offsite_folder": "",            # e.g. C:\\Users\\me\\OneDrive\\AuraScan backups
    "offsite_webdav_url": "", "offsite_webdav_user": "", "offsite_webdav_pass": "",
    "offsite_cloud": "0",            # also upload to AuraScan Cloud (if this site is connected)
    "offsite_password": "",          # backups are encrypted with this before they leave the computer
    "offsite_keep": "14",
    "offline_alerts": "1",
    "offline_minutes": "10",
    "offline_hours": "06:00-20:00",  # only alert in these hours (tablets may sleep at night)
    "health_token": "",
    "update_url": "",                # optional link to an update manifest (JSON) or pack (.zip)
    "update_auth": "",               # optional token for that link (e.g. a GitHub token for a private repo)
})
core.SECRET_SETTING_KEYS |= {"offsite_webdav_pass", "offsite_password", "update_auth", "health_token"}
core.ADMIN_ONLY_SETTING_KEYS |= {"offsite_on", "offsite_folder", "offsite_webdav_url", "offsite_webdav_user", "offsite_cloud", "offsite_keep",
                                 "offline_alerts", "offline_minutes", "offline_hours", "update_url"}


def init_db():
    with core.db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS auto_log(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, ok INTEGER, detail TEXT)")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        r = c.execute("SELECT value FROM settings WHERE key='health_token'").fetchone()
        if not r or not r[0]:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('health_token',?)", (secrets.token_urlsafe(16),))


def _log(kind, ok, detail=""):
    with core.db() as c:
        c.execute("INSERT INTO auto_log(ts,kind,ok,detail) VALUES(?,?,?,?)", (core.now_iso(), kind, int(bool(ok)), str(detail)[:500]))
        c.execute("DELETE FROM auto_log WHERE id < (SELECT MAX(id) - 500 FROM auto_log)")


# =============================================================================
# Encrypted off-site backups
# =============================================================================
BMAGIC = b"ASB1"


def _kdf(pw: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(pw.encode())


def encrypt_file(src: Path, dst: Path, pw: str):
    salt, nonce = os.urandom(16), os.urandom(12)
    data = AESGCM(_kdf(pw, salt)).encrypt(nonce, src.read_bytes(), BMAGIC)
    dst.write_bytes(BMAGIC + salt + nonce + data)


def decrypt_bytes(b: bytes, pw: str) -> bytes:
    if not b.startswith(BMAGIC):
        raise ValueError("Not an encrypted AuraScan backup")
    return AESGCM(_kdf(pw, b[4:20])).decrypt(b[20:32], b[32:], BMAGIC)


def _webdav_put(url, user, pw, name, data):
    u = url.rstrip("/") + "/" + name
    req = urllib.request.Request(u, data=data, method="PUT", headers={"Content-Type": "application/octet-stream"})
    if user:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode())
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.status


_off_lock = threading.Lock()


def offsite_backup(force=False):
    s = core.get_settings()
    if not force and s.get("offsite_on") != "1":
        return {"skipped": "off"}
    pw = s.get("offsite_password") or ""
    if len(pw) < 8:
        raise RuntimeError("Set a backup password (8+ characters) first: off-site backups are always encrypted")
    with _off_lock:
        src = pro.create_backup("offsite")
        enc = src.with_suffix(".aenc")
        encrypt_file(src, enc, pw)
        src.unlink(missing_ok=True)
        done, errors = [], []
        if s.get("offsite_folder"):
            try:
                d = Path(os.path.expandvars(os.path.expanduser(s["offsite_folder"])))
                d.mkdir(parents=True, exist_ok=True)
                shutil.copy2(enc, d / enc.name)
                keep = max(1, int(s.get("offsite_keep") or 14))
                old = sorted(d.glob("aurascan-offsite-*.aenc"))[:-keep]
                for o in old:
                    o.unlink(missing_ok=True)
                done.append("folder")
            except Exception as e:
                errors.append(f"folder: {e}")
        if s.get("offsite_webdav_url"):
            try:
                _webdav_put(s["offsite_webdav_url"], s.get("offsite_webdav_user"), s.get("offsite_webdav_pass"), enc.name, enc.read_bytes())
                done.append("webdav")
            except Exception as e:
                errors.append(f"webdav: {e}")
        if s.get("offsite_cloud") == "1":
            try:
                from app import plus_cloud
                plus_cloud.upload_backup(enc)
                done.append("cloud")
            except Exception as e:
                errors.append(f"cloud: {e}")
        for o in sorted(pro.BACKUP_DIR.glob("aurascan-offsite-*.aenc"))[:-3]:   # keep 3 local copies
            o.unlink(missing_ok=True)
        ok = bool(done) and not errors
        _log("offsite", ok, f"{enc.name} -> {', '.join(done) or 'nowhere'}" + (f" | errors: {'; '.join(errors)}" if errors else ""))
        with core.db() as c:
            if done:
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('offsite_last',?)", (core.now_iso(),))
        if not done:
            raise RuntimeError("; ".join(errors) or "No destination set: choose a folder, WebDAV or AuraScan Cloud")
        return {"file": enc.name, "sent_to": done, "errors": errors}


def _offsite_loop():
    time.sleep(240)
    while True:
        try:
            s = core.get_settings()
            last = s.get("offsite_last") or ""
            if s.get("offsite_on") == "1" and last[:10] != datetime.now().strftime("%Y-%m-%d"):
                offsite_backup()
        except Exception as e:
            _log("offsite", False, str(e))
            _alert(f"offsite-{datetime.now():%Y%m%d}", f"AuraScan {core.setting('org_name')}: off-site backup FAILED ({str(e)[:80]}).")
        time.sleep(1800)


@router.post("/api/auto/backup-now")
def backup_now(user=Depends(core.admin_only)):
    try:
        return offsite_backup(force=True)
    except Exception as e:
        raise HTTPException(400, str(e))


@router.post("/api/auto/decrypt-backup")
async def decrypt_backup(file: UploadFile = File(...), password: str = Form(...), user=Depends(core.admin_only)):
    try:
        data = decrypt_bytes(await file.read(), password)
    except Exception:
        raise HTTPException(400, "Wrong password or not an AuraScan encrypted backup")
    name = (file.filename or "backup.aenc").replace(".aenc", ".zip")
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# =============================================================================
# One-click updates
# =============================================================================
ALLOWED_TOP = {"app", "static", "integrations", "deploy", "models"}
ALLOWED_ROOT = {".bat", ".sh", ".command", ".md", ".txt", ".yml", ".yaml"}
ROOT_NAMES = {"Dockerfile", "requirements.txt"}


def _plan_update(z: zipfile.ZipFile):
    names = [n for n in z.namelist() if not n.endswith("/")]
    tops = {n.split("/")[0] for n in names}
    strip = ""
    if len(tops) == 1 and next(iter(tops)) not in ALLOWED_TOP:
        strip = next(iter(tops)) + "/"
    plan, skipped = [], []
    for n in names:
        rel = n[len(strip):] if n.startswith(strip) else n
        parts = rel.split("/")
        if not rel or ".." in parts or rel.startswith("/") or "\\" in rel or "__pycache__" in parts:
            skipped.append(rel)
            continue
        if parts[0] in ALLOWED_TOP or (len(parts) == 1 and (Path(rel).suffix.lower() in ALLOWED_ROOT or rel in ROOT_NAMES)):
            if rel in (".gitignore",) or rel.upper().startswith("HOW-TO-UPDATE"):
                skipped.append(rel)
                continue
            plan.append((n, rel))
        else:
            skipped.append(rel)
    return plan, skipped


def _read_version(src: str):
    for line in src.splitlines():
        if line.startswith("VERSION ="):
            return line.split("=", 1)[1].strip().strip('"\'')
    return ""


def apply_update(data: bytes, by="admin"):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise HTTPException(400, "That is not a .zip update pack")
    plan, skipped = _plan_update(z)
    if not plan or not any(rel.startswith(("app/", "static/")) for _, rel in plan):
        raise HTTPException(400, "This zip is not an AuraScan update pack (no app/ or static/ files inside)")
    for n, rel in plan:                         # refuse broken Python before touching anything
        if rel.endswith(".py"):
            try:
                compile(z.read(n).decode("utf-8"), rel, "exec")
            except Exception as e:
                raise HTTPException(400, f"The update looks damaged ({rel}: {e}). Nothing was changed.")
    newv = ""
    for n, rel in plan:
        if rel == "app/pro.py":
            newv = _read_version(z.read(n).decode("utf-8"))
    oldv = pro.VERSION
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bdir = core.DATA / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    bk = bdir / f"code-before-update-{oldv}-{stamp}.zip"
    req_changed = False
    with zipfile.ZipFile(bk, "w", zipfile.ZIP_DEFLATED) as out:
        manifest = []
        for n, rel in plan:
            p = BASE / rel
            if p.exists():
                out.write(p, rel)
                manifest.append({"file": rel, "existed": True})
            else:
                manifest.append({"file": rel, "existed": False})
        out.writestr("rollback.json", json.dumps({"from": oldv, "to": newv, "files": manifest}, indent=1))
    for n, rel in plan:
        p = BASE / rel
        new = z.read(n)
        if rel == "requirements.txt" and (not p.exists() or p.read_bytes() != new):
            req_changed = True
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".new")
        tmp.write_bytes(new)
        os.replace(tmp, p)
    _log("update", True, f"{oldv} -> {newv or '?'}: {len(plan)} files (undo file {bk.name})")
    pro.audit(by, "admin", "Installed an update", f"{oldv} -> {newv or '?'} ({len(plan)} files)")
    return {"from": oldv, "to": newv, "files": len(plan), "skipped": skipped[:20], "undo": bk.name, "requirements_changed": req_changed}


def _pip_install():
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", str(BASE / "requirements.txt")],
                       timeout=600, capture_output=True)
    except Exception as e:
        print("[AuraScan] pip:", e)


def restart_soon(pip=False):
    def go():
        time.sleep(1.5)
        if pip and os.environ.get("AURASCAN_SUPERVISED") != "1":
            _pip_install()
        os.environ["AURASCAN_RESTARTED"] = "1"
        if os.environ.get("AURASCAN_SUPERVISED") == "1" or not sys.argv[0].endswith(("serve.py", "serve")):
            os._exit(3)                      # START-AURASCAN.bat / Docker / systemd start it again
        if os.name == "nt":
            subprocess.Popen([sys.executable, "-m", "app.serve", *sys.argv[1:]], cwd=str(BASE),
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
            os._exit(0)
        os.chdir(BASE)
        os.execv(sys.executable, [sys.executable, "-m", "app.serve", *sys.argv[1:]])
    threading.Thread(target=go, daemon=True).start()


@router.post("/api/auto/update")
async def upload_update(file: UploadFile = File(...), restart: bool = Form(True), user=Depends(core.admin_only)):
    r = apply_update(await file.read(), user["username"])
    if restart:
        restart_soon(r["requirements_changed"])
    r["restarting"] = restart
    return r


@router.get("/api/auto/update/check")
def check_update(user=Depends(core.admin_only)):
    s = core.get_settings()
    url = s.get("update_url") or ""
    if not url:
        return {"configured": False, "current": pro.VERSION}
    try:
        data = _fetch(url, s.get("update_auth"))
    except Exception as e:
        raise HTTPException(502, f"Could not reach the update link: {e}")
    if data[:2] == b"PK":
        return {"configured": True, "current": pro.VERSION, "latest": "pack", "url": url, "newer": True, "notes": "A ready update pack is at this link."}
    try:
        m = json.loads(data.decode())
    except Exception:
        raise HTTPException(400, "The update link must give a JSON manifest {version, url, sha256, notes} or a .zip pack")
    newer = tuple(int(x) for x in str(m.get("version", "0")).split(".") if x.isdigit()) > tuple(int(x) for x in pro.VERSION.split(".") if x.isdigit())
    return {"configured": True, "current": pro.VERSION, "latest": m.get("version"), "notes": m.get("notes", ""), "newer": newer, "url": m.get("url")}


def _fetch(url, auth=""):
    req = urllib.request.Request(url, headers={"User-Agent": "AuraScan", "Accept": "application/octet-stream, application/json, */*"})
    if auth:
        req.add_header("Authorization", ("token " if auth.startswith(("ghp_", "github_pat_")) else "Bearer ") + auth)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read(300_000_000)


@router.post("/api/auto/update/online")
def online_update(user=Depends(core.admin_only)):
    s = core.get_settings()
    info = check_update(user)
    if not info.get("configured") or not info.get("newer"):
        raise HTTPException(400, "No newer version available")
    url = info.get("url") or s.get("update_url")
    data = _fetch(url, s.get("update_auth"))
    if info.get("latest") != "pack":
        try:
            m = json.loads(_fetch(s["update_url"], s.get("update_auth")).decode())
            if m.get("sha256") and hashlib.sha256(data).hexdigest() != m["sha256"].lower():
                raise HTTPException(400, "The downloaded update failed its integrity check: nothing was changed")
        except HTTPException:
            raise
        except Exception:
            pass
    r = apply_update(data, user["username"])
    restart_soon(r["requirements_changed"])
    return {**r, "restarting": True}


@router.get("/api/auto/update/undo-list")
def undo_list(user=Depends(core.admin_only)):
    return [{"name": p.name, "size": p.stat().st_size, "created": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}
            for p in sorted((core.DATA / "backups").glob("code-before-update-*.zip"), reverse=True)[:10]]


class UndoIn(BaseModel):
    name: str


@router.post("/api/auto/update/undo")
def undo_update(b: UndoIn, user=Depends(core.admin_only)):
    p = core.DATA / "backups" / Path(b.name).name
    if not p.exists() or not p.name.startswith("code-before-update-"):
        raise HTTPException(404, "Undo file not found")
    with zipfile.ZipFile(p) as z:
        man = json.loads(z.read("rollback.json"))
        for f in man["files"]:
            dst = BASE / f["file"]
            if f["existed"]:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(z.read(f["file"]))
            elif dst.exists() and f["file"] not in ("app/main.py", "app/pro.py"):
                dst.unlink()
    _log("update", True, f"Undo: back to {man.get('from')}")
    pro.audit(user["username"], user["role"], "Undid an update", f"back to {man.get('from')}")
    restart_soon()
    return {"ok": True, "version": man.get("from"), "restarting": True}


@router.post("/api/auto/restart")
def restart_now(user=Depends(core.admin_only)):
    restart_soon()
    return {"restarting": True}


# =============================================================================
# Offline alerts + health
# =============================================================================
def components():
    out = []
    try:
        from app import plus_ops
        with core.db() as c:
            cams = [dict(r) for r in c.execute("SELECT id, name, enabled FROM cameras")]
        for cam in cams:
            if not cam["enabled"]:
                continue
            w = plus_ops._workers.get(cam["id"])
            st = w.status if w else "stopped"
            stale = bool(w and w.last_frame_t and time.time() - w.last_frame_t > 30)
            out.append({"kind": "camera", "key": f"cam{cam['id']}", "name": cam["name"], "ok": st == "live" and not stale,
                        "status": "no new frames" if (st == "live" and stale) else st})
    except Exception:
        pass
    try:
        from app import plus_dev
        with core.db() as c:
            devs = [dict(r) for r in c.execute("SELECT * FROM face_devices WHERE approved=1 AND COALESCE(enabled,1)=1")]
            tabs = [dict(r) for r in c.execute("SELECT * FROM kiosks WHERE enabled=1 AND token_hash IS NOT NULL")] if _has_col(c, "kiosks", "token_hash") \
                else [dict(r) for r in c.execute("SELECT * FROM kiosks WHERE enabled=1 AND last_seen IS NOT NULL")]
        for d in devs:
            out.append({"kind": "device", "key": f"dev{d['id']}", "name": d["name"], "ok": plus_dev._online(d), "status": "online" if plus_dev._online(d) else "offline"})
        for k in tabs:
            if not k.get("last_seen"):
                continue
            ok = (datetime.now() - datetime.strptime(k["last_seen"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 300
            out.append({"kind": "tablet", "key": f"kio{k['id']}", "name": k["name"], "ok": ok, "status": "online" if ok else "offline"})
    except Exception:
        pass
    return out


def _has_col(c, table, col):
    try:
        return col in [r[1] for r in c.execute(f"PRAGMA table_info({table})")]
    except Exception:
        return False


def _alert(dedupe, body):
    try:
        from app import plus_msg as pm
        for ph in pm.split_phones(core.setting("alert_phones") or ""):
            pm.queue(ph, body, "system", "sms", None, dedupe=f"{dedupe}{ph}")
    except Exception as e:
        print("[AuraScan] alert:", e)


_down = {}


def _in_hours(s):
    try:
        a, b = (s.get("offline_hours") or "00:00-23:59").split("-")
        now = datetime.now().strftime("%H:%M")
        return a.strip() <= now <= b.strip()
    except Exception:
        return True


def _watch_loop():
    time.sleep(120)
    while True:
        try:
            s = core.get_settings()
            mins = max(2, int(s.get("offline_minutes") or 10))
            org = s.get("org_name")
            for comp in components():
                k = comp["key"]
                if not comp["ok"]:
                    st = _down.setdefault(k, {"since": time.time(), "sent": False})
                    if not st["sent"] and time.time() - st["since"] >= mins * 60 and s.get("offline_alerts") == "1" and _in_hours(s):
                        st["sent"] = True
                        since = datetime.fromtimestamp(st["since"]).strftime("%H:%M")
                        _alert(f"off{k}{int(st['since'])}", f"AuraScan {org}: {comp['kind']} '{comp['name']}' is OFFLINE since {since}. Please check its power and network.")
                        _log("offline", False, f"{comp['kind']} {comp['name']} offline")
                elif k in _down:
                    st = _down.pop(k)
                    if st["sent"]:
                        _alert(f"on{k}{int(time.time())}", f"AuraScan {org}: {comp['kind']} '{comp['name']}' is back ONLINE.")
                        _log("offline", True, f"{comp['kind']} {comp['name']} back online")
            free = shutil.disk_usage(core.DATA).free
            if free < 2 * 1024 ** 3:
                _alert(f"disk{datetime.now():%Y%m%d}", f"AuraScan {org}: the computer's disk is almost full ({free // 1024 ** 2} MB left).")
        except Exception as e:
            print("[AuraScan] watch:", e)
        time.sleep(60)


def health_data():
    s = core.get_settings()
    today = datetime.now().strftime("%Y-%m-%d")
    with core.db() as c:
        total = c.execute("SELECT COUNT(*) FROM people WHERE active=1 AND COALESCE(kind,'')<>'visitor'").fetchone()[0]
        present = c.execute("SELECT COUNT(*) FROM attendance WHERE day=?", (today,)).fetchone()[0]
        last_ev = c.execute("SELECT MAX(ts) FROM events").fetchone()[0]
        failed = 0
        try:
            failed = c.execute("SELECT COUNT(*) FROM messages WHERE status='failed' AND substr(ts,1,10)=?", (today,)).fetchone()[0]
        except Exception:
            pass
        logs = [dict(r) for r in c.execute("SELECT ts, kind, ok, detail FROM auto_log ORDER BY id DESC LIMIT 15")]
    backups = sorted(pro.BACKUP_DIR.glob("aurascan-*.zip")) if pro.BACKUP_DIR.exists() else []
    du = shutil.disk_usage(core.DATA)
    try:
        from app import plus_pay
        lic = plus_pay.licence_status()
        lic = {k: lic.get(k) for k in ("plan", "state", "expires", "days_left") if k in lic}
    except Exception:
        lic = {}
    comps = components()
    issues = [f"{c['kind']} '{c['name']}' is offline" for c in comps if not c["ok"]]
    if not core.engine:
        issues.append("the face engine is not running")
    if du.free <= 2 * 1024 ** 3:
        issues.append(f"low disk space ({round(du.free / 1024 ** 3, 1)} GB free, keep at least 2 GB)")
    return {"issues": issues, "org": s.get("org_name"), "version": pro.VERSION, "server_time": core.now_iso(), "uptime_h": round((time.time() - STARTED) / 3600, 1),
            "people": total, "present_today": present, "last_recognition": last_ev, "engine": bool(core.engine),
            "disk_free_gb": round(du.free / 1024 ** 3, 1), "disk_total_gb": round(du.total / 1024 ** 3, 1),
            "last_local_backup": datetime.fromtimestamp(backups[-1].stat().st_mtime).strftime("%Y-%m-%d %H:%M") if backups else None,
            "last_offsite_backup": s.get("offsite_last") or None, "messages_failed_today": failed, "licence": lic,
            "components": comps, "problems": [c for c in comps if not c["ok"]], "log": logs,
            "ok": bool(core.engine) and all(c["ok"] for c in comps) and du.free > 2 * 1024 ** 3}


def _htok(token):
    if not token or not secrets.compare_digest(token, core.setting("health_token") or "-"):
        raise HTTPException(404, "Not found")


@router.get("/api/public/health/{token}")
def public_health(token: str):
    _htok(token)
    d = health_data()
    d.pop("log", None)
    return d


@router.get("/health/{token}", response_class=HTMLResponse)
def health_page(token: str):
    _htok(token)
    d = health_data()
    esc = lambda x: str(x if x is not None else "-").replace("&", "&amp;").replace("<", "&lt;")
    rows = "".join(f"<tr><td>{esc(c['kind'])}</td><td>{esc(c['name'])}</td><td class='{'ok' if c['ok'] else 'bad'}'>{esc(c['status'])}</td></tr>" for c in d["components"]) \
        or "<tr><td colspan=3 class='mut'>No cameras, terminals or tablets connected</td></tr>"
    logs = "".join(f"<tr><td>{esc(l['ts'])}</td><td>{esc(l['kind'])}</td><td class='{'ok' if l['ok'] else 'bad'}'>{esc(l['detail'])}</td></tr>" for l in d["log"])
    card = lambda k, v: f"<div class='c'><div class='mut'>{k}</div><b>{esc(v)}</b></div>"
    html = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><title>AuraScan health · {esc(d['org'])}</title>
<style>body{{font-family:system-ui,Segoe UI,Arial,sans-serif;margin:0;background:#0b1020;color:#e8ebf7}}main{{max-width:900px;margin:auto;padding:20px}}
h1{{margin:0 0 4px;font-size:22px}}.mut{{color:#8a93ad;font-size:13px}}.g{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin:16px 0}}
.c{{background:#121a2e;border:1px solid #1d2742;border-radius:12px;padding:12px}}.c b{{font-size:18px}}table{{width:100%;border-collapse:collapse;background:#121a2e;border-radius:12px;overflow:hidden;margin-bottom:16px}}
td,th{{padding:8px 10px;border-bottom:1px solid #1d2742;text-align:left;font-size:14px}}.ok{{color:#34d399}}.bad{{color:#f87171}}
.big{{display:inline-block;padding:6px 14px;border-radius:999px;font-weight:700;background:{'#065f46' if d['ok'] else '#7f1d1d'}}}</style></head>
<body><main><h1>{esc(d['org'])}</h1><div class="mut">AuraScan {esc(d['version'])} · {esc(d['server_time'])} · refreshes every minute</div>
<p><span class="big">{'All systems OK' if d['ok'] else f"{len(d['issues'])} problem(s)" if d['issues'] else 'Check needed'}</span></p>{''.join(f"<div class='bad'>• {esc(x)}</div>" for x in d['issues'])}
<div class="g">{card('Present today', f"{d['present_today']} / {d['people']}")}{card('Last recognition', (d['last_recognition'] or '-')[5:16])}
{card('Running for', f"{d['uptime_h']} h")}{card('Disk free', f"{d['disk_free_gb']} GB")}{card('Last backup', d['last_local_backup'])}
{card('Off-site backup', (d['last_offsite_backup'] or 'never')[:16])}{card('Failed messages today', d['messages_failed_today'])}
{card('Licence', (d['licence'] or {}).get('state', '-'))}</div>
<h3>Cameras, terminals and tablets</h3><table>{rows}</table><h3>Recent automatic jobs</h3><table>{logs or "<tr><td class='mut'>Nothing yet</td></tr>"}</table>
<p class="mut">This private page shows no names or faces. Keep the link private.</p></main></body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"})


@router.get("/api/auto/status")
def auto_status(request: Request, user=Depends(core.admin_only)):
    s = core.get_settings()
    pub = (s.get("public_url") or "").rstrip("/") or str(request.base_url).rstrip("/")
    with core.db() as c:
        tok = c.execute("SELECT value FROM settings WHERE key='health_token'").fetchone()[0]
    return {**health_data(), "health_link": f"{pub}/health/{tok}", "supervised": os.environ.get("AURASCAN_SUPERVISED") == "1",
            "offsite_password_set": bool(s.get("offsite_password"))}


@router.post("/api/auto/health-link/new")
def new_health_link(user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('health_token',?)", (secrets.token_urlsafe(16),))
    return {"ok": True}


core.app.include_router(router)


@core.app.on_event("startup")
def _auto_startup():
    init_db()
    for t, n in ((_offsite_loop, "offsite"), (_watch_loop, "watch")):
        threading.Thread(target=t, daemon=True, name=f"aurascan-{n}").start()
