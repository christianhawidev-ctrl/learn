"""AuraScan Cloud.

This AuraScan is a SITE (a school / firm): it pushes attendance summaries + health to the cloud
whenever the internet is up (offline days are caught up automatically), can store its encrypted
off-site backups there, and renews its subscription by M-PESA through the cloud.

Since 3.1 the HUB side (sites register / sync / backups / owner pages) lives ONLY in the separate
AuraScan Seller Console, which only the seller runs. No customer copy can act as a hub.

Face templates and face photos NEVER go to the cloud. Names go only if the site turns on
"share per-person attendance"; backups are encrypted on the site with a password the hub never sees.
"""
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
core.DEFAULT_SETTINGS.update({
    # site side
    "cloud_on": "0", "cloud_url": "", "cloud_site_id": "", "cloud_secret": "", "cloud_owner_code": "",
    "cloud_share_names": "0", "cloud_last_sync": "", "cloud_last_error": "",
    # hub side
    "cloud_hub": "0", "cloud_join_code": "",
})
core.SECRET_SETTING_KEYS |= {"cloud_secret", "cloud_join_code"}
core.ADMIN_ONLY_SETTING_KEYS |= {"cloud_on", "cloud_url", "cloud_share_names", "cloud_hub"}
HUB_DIR = core.DATA / "cloud_backups"


def init_db():
    with core.db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS cloud_sites(id INTEGER PRIMARY KEY, site_key TEXT UNIQUE, secret_hash TEXT, org TEXT, contact TEXT,
            install_id TEXT, owner_code TEXT, created_at TEXT, last_sync TEXT, last_ip TEXT, version TEXT, health TEXT, licence TEXT,
            people INTEGER DEFAULT 0, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS cloud_days(site_id INTEGER, day TEXT, total INTEGER, present INTEGER, late INTEGER, absent INTEGER,
            excused INTEGER DEFAULT 0, PRIMARY KEY(site_id, day));
        CREATE TABLE IF NOT EXISTS cloud_people_days(site_id INTEGER, day TEXT, code TEXT, name TEXT, grp TEXT, status TEXT,
            check_in TEXT, check_out TEXT, PRIMARY KEY(site_id, day, code, name));
        CREATE TABLE IF NOT EXISTS cloud_backups(id INTEGER PRIMARY KEY, site_id INTEGER, name TEXT, size INTEGER, ts TEXT);
        """)
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def _h(x):
    return hashlib.sha256(x.encode()).hexdigest()


# =============================================================================
# SITE
# =============================================================================
def _call(method, path, body=None, raw=None, headers=None, timeout=30):
    s = core.get_settings()
    url = (s.get("cloud_url") or "").rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise RuntimeError("Cloud address not set")
    h = {"User-Agent": "AuraScan", **(headers or {})}
    if s.get("cloud_site_id"):
        h.update({"X-Site": s["cloud_site_id"], "Authorization": "Bearer " + (s.get("cloud_secret") or "")})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    elif raw is not None:
        data = raw
        h["Content-Type"] = "application/octet-stream"
    req = urllib.request.Request(url + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("detail")
        except Exception:
            msg = str(e)
        raise RuntimeError(f"Cloud said: {msg}")


class ConnectIn(BaseModel):
    url: str
    contact: str = ""
    owner_code: str = ""
    join_code: str = ""


@router.post("/api/cloud/connect")
def site_connect(b: ConnectIn, user=Depends(core.admin_only)):
    url = b.url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Type the full cloud address, e.g. https://cloud.aurascan.co.ke")
    s = core.get_settings()
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_url',?)", (url,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_site_id','')")
    try:
        r = _call("POST", "/api/public/cloud/register", {"org": s.get("org_name"), "contact": b.contact, "install_id": s.get("install_id"),
                                                         "owner_code": b.owner_code, "join_code": b.join_code, "version": pro.VERSION})
    except Exception as e:
        raise HTTPException(400, str(e))
    with core.db() as c:
        for k, v in (("cloud_site_id", r["site_id"]), ("cloud_secret", r["secret"]), ("cloud_owner_code", r["owner_code"]), ("cloud_on", "1")):
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, v))
        if not s.get("vendor_url"):       # pay / renew the subscription through the same cloud
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('vendor_url',?)", (url,))
    pro.audit(user["username"], user["role"], "Connected to AuraScan Cloud", url)
    threading.Thread(target=lambda: _safe_sync(), daemon=True).start()
    return {"ok": True, "owner_code": r["owner_code"], "owner_page": url + r["owner_page"]}


@router.post("/api/cloud/disconnect")
def site_disconnect(user=Depends(core.admin_only)):
    with core.db() as c:
        for k in ("cloud_on", "cloud_site_id", "cloud_secret"):
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, "0" if k == "cloud_on" else ""))
    return {"ok": True}


def _day_summary(day):
    rows = core.attendance_report(day)
    pres = sum(1 for r in rows if r["status"] in ("present", "late"))
    return rows, {"day": day, "total": len(rows), "present": pres, "late": sum(1 for r in rows if r["status"] == "late"),
                  "absent": sum(1 for r in rows if r["status"] == "absent"), "excused": sum(1 for r in rows if r["status"] in ("leave", "holiday", "off"))}


def sync_now():
    s = core.get_settings()
    if not (s.get("cloud_url") and s.get("cloud_site_id")):
        raise RuntimeError("Not connected to AuraScan Cloud")
    last = (s.get("cloud_last_sync") or "")[:10]
    start = max(date.fromisoformat(last) - timedelta(days=1) if last else date.today() - timedelta(days=30), date.today() - timedelta(days=60))
    days, people_days = [], []
    d = start
    share = s.get("cloud_share_names") == "1"
    while d <= date.today():
        rows, summ = _day_summary(d.isoformat())
        days.append(summ)
        if share:
            people_days += [{"day": d.isoformat(), "code": r.get("person_code") or "", "name": r["name"], "group": r.get("group_name") or "",
                             "status": r["status"], "in": (r.get("check_in") or "")[11:16], "out": (r.get("check_out") or "")[11:16]} for r in rows]
        d += timedelta(days=1)
    try:
        from app import plus_auto
        h = plus_auto.health_data()
        h.pop("log", None)
    except Exception:
        h = {}
    try:
        from app import plus_pay
        lic = plus_pay.licence_status()
        lic = {k: lic.get(k) for k in ("state", "plan", "expires", "days_left")}
    except Exception:
        lic = {}
    body = {"org": s.get("org_name"), "version": pro.VERSION, "days": days, "health": h, "licence": lic, "people": days[-1]["total"] if days else 0}
    if share:
        body["people_days"] = people_days
    else:
        body["names_off"] = True
    r = _call("POST", "/api/public/cloud/sync", body, timeout=60)
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_last_sync',?)", (core.now_iso(),))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_last_error','')")
    installed = False
    if r.get("licence_key") and r["licence_key"] != s.get("license_key"):
        try:
            from app import plus_pay
            lic_new, err = plus_pay.verify_key(r["licence_key"])
            cur, _ = plus_pay.verify_key(s.get("license_key") or "") if s.get("license_key") else (None, None)
            if lic_new and (not cur or lic_new.get("exp", "") >= cur.get("exp", "")):
                with core.db() as c:
                    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('license_key',?)", (r["licence_key"],))
                plus_pay.key_installed()
                installed = True
        except Exception as e:
            print("[AuraScan] cloud licence:", e)
    return {"ok": True, "days": len(days), "licence_installed": installed}


def _safe_sync():
    try:
        return sync_now()
    except Exception as e:
        with core.db() as c:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_last_error',?)", (f"{core.now_iso()[11:16]} {str(e)[:200]}",))
        return None


def _sync_loop():
    time.sleep(150)
    while True:
        if core.setting("cloud_on") == "1" and core.setting("cloud_site_id"):
            _safe_sync()          # offline? it simply tries again in 10 minutes and catches up all missed days
        time.sleep(600)


def upload_backup(path: Path):
    if not core.setting("cloud_site_id"):
        raise RuntimeError("Not connected to AuraScan Cloud")
    return _call("PUT", "/api/public/cloud/backup", raw=path.read_bytes(), headers={"X-Filename": path.name}, timeout=600)


@router.post("/api/cloud/sync-now")
def site_sync_now(user=Depends(core.admin_only)):
    try:
        return sync_now()
    except Exception as e:
        with core.db() as c:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cloud_last_error',?)", (f"{core.now_iso()[11:16]} {str(e)[:200]}",))
        raise HTTPException(502, str(e))


@router.get("/api/cloud/status")
def site_status(user=Depends(core.admin_only)):
    s = core.get_settings()
    url = s.get("cloud_url") or ""
    return {"connected": bool(s.get("cloud_site_id")), "on": s.get("cloud_on") == "1", "url": url, "site_id": s.get("cloud_site_id"),
            "owner_code": s.get("cloud_owner_code"), "owner_page": f"{url}/cloud/owner/{s.get('cloud_owner_code')}" if s.get("cloud_owner_code") else "",
            "last_sync": s.get("cloud_last_sync"), "last_error": s.get("cloud_last_error"), "share_names": s.get("cloud_share_names") == "1",
            "hub": False, "seller": False}


core.app.include_router(router)


@core.app.on_event("startup")
def _cloud_startup():
    init_db()
    threading.Thread(target=_sync_loop, daemon=True, name="aurascan-cloud").start()
