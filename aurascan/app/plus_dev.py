"""
AuraScan Plus: external face devices and gate tablets.

Use AuraScan's own face scanning (browser, CCTV), an external face terminal, or both at once.
Everything lands in the same attendance, alerts, messages and reports.

* Face terminals (the device recognises the face, AuraScan records it)
  - ZKTeco (SpeedFace, ProFace, MB/UFace... with ADMS / "Cloud server"): the device calls AuraScan
    (/iclock/...). Works across the internet and behind NAT. New devices wait for approval.
  - Hikvision access terminals (DS-K1T...): AuraScan polls ISAPI events, or the terminal pushes
    events to AuraScan ("HTTP listening").
  - Dahua access terminals (ASI...): AuraScan polls the access records.
  - Any other device or system: a simple webhook (/api/public/devices/{token}/event).
  - Optional: send AuraScan people and their LIVE-scan face photos to the terminal, so you register
    people once (in AuraScan) and the terminal recognises them too.
* Gate tablets: any Android tablet or phone (or iPad / laptop) becomes a locked entrance kiosk at
  /kiosk. Uses AuraScan recognition + anti-spoofing; keeps capturing when the network is down and
  catches up when it is back.
"""
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from typing import List, Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
BRANDS = ("zkteco", "hikvision", "dahua", "webhook")
PW_MASK = "********"

core.DEFAULT_SETTINGS.update({
    "dev_poll_seconds": "5",          # Hikvision / Dahua event polling
    "dev_sync_minutes": "2",          # how often people are pushed to terminals
    "kiosk_offline_hours": "72",      # offline tablet captures older than this are ignored
    "kiosk_exit_pin": "",             # PIN to leave kiosk mode on a tablet (blank = admin password)
})
core.ADMIN_ONLY_SETTING_KEYS |= {"kiosk_exit_pin"}
core.SECRET_SETTING_KEYS |= {"kiosk_exit_pin"}


# =============================================================================
# Database
# =============================================================================
def init_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS face_devices(
                id INTEGER PRIMARY KEY, name TEXT, brand TEXT, host TEXT DEFAULT '', username TEXT DEFAULT '',
                password TEXT DEFAULT '', serial TEXT DEFAULT '', token TEXT, checkpoint TEXT DEFAULT '',
                id_field TEXT DEFAULT 'code', use_device_inout INTEGER DEFAULT 1, sync_people INTEGER DEFAULT 0,
                sync_roles TEXT DEFAULT '', allowed_ip TEXT DEFAULT '', enabled INTEGER DEFAULT 1, approved INTEGER DEFAULT 1,
                cursor TEXT DEFAULT '', status TEXT DEFAULT 'new', error TEXT DEFAULT '', last_seen TEXT, last_event TEXT,
                last_ip TEXT, info TEXT DEFAULT '', minors TEXT DEFAULT '75,76', created_at TEXT);
            CREATE TABLE IF NOT EXISTS device_punches(
                id INTEGER PRIMARY KEY, device_id INTEGER, user_key TEXT, person_id INTEGER, name TEXT, ts TEXT,
                direction TEXT, method TEXT, result TEXT, action TEXT, received_at TEXT,
                UNIQUE(device_id, user_key, ts));
            CREATE INDEX IF NOT EXISTS idx_dpunch_ts ON device_punches(ts);
            CREATE TABLE IF NOT EXISTS device_users(
                device_id INTEGER, user_key TEXT, person_id INTEGER, PRIMARY KEY(device_id, user_key));
            CREATE TABLE IF NOT EXISTS device_cmds(
                id INTEGER PRIMARY KEY, device_id INTEGER, person_id INTEGER, cmd TEXT, status TEXT DEFAULT 'queued',
                tries INTEGER DEFAULT 0, sent_at REAL, done_at TEXT, result TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS device_sync(
                device_id INTEGER, person_id INTEGER, user_key TEXT, face_id INTEGER, name TEXT, valid_to TEXT,
                state TEXT, error TEXT, synced_at TEXT, PRIMARY KEY(device_id, person_id));
            CREATE TABLE IF NOT EXISTS kiosks(
                id INTEGER PRIMARY KEY, name TEXT, checkpoint TEXT DEFAULT '', token_hash TEXT, pair_code TEXT,
                pair_expires REAL, enabled INTEGER DEFAULT 1, last_seen TEXT, last_ip TEXT, battery TEXT,
                queued INTEGER DEFAULT 0, info TEXT DEFAULT '', backlog_total INTEGER DEFAULT 0, created_at TEXT);
            """
        )
        cols = [r[1] for r in c.execute("PRAGMA table_info(face_devices)")]
        if "saw_out" not in cols:
            c.execute("ALTER TABLE face_devices ADD COLUMN saw_out INTEGER DEFAULT 0")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def _dev(did):
    with core.db() as c:
        r = c.execute("SELECT * FROM face_devices WHERE id=?", (did,)).fetchone()
    return dict(r) if r else None


def _touch(did, **kw):
    kw.setdefault("last_seen", core.now_iso())
    cols = ",".join(f"{k}=?" for k in kw)
    with core.db() as c:
        c.execute(f"UPDATE face_devices SET {cols} WHERE id=?", (*kw.values(), did))


def _online(d):
    if not d.get("last_seen"):
        return False
    try:
        return (datetime.now() - datetime.strptime(d["last_seen"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 120
    except ValueError:
        return False


# =============================================================================
# Recording a recognition made by an external device
# =============================================================================
def find_person(dev, key):
    key = str(key or "").strip()
    if not key or key in ("0", "-1"):
        return None
    with core.db() as c:
        m = c.execute("SELECT person_id FROM device_users WHERE device_id=? AND user_key=?", (dev["id"], key)).fetchone()
        if m:
            r = c.execute("SELECT * FROM people WHERE id=?", (m[0],)).fetchone()
            if r:
                return dict(r)
        if dev.get("id_field") == "id":
            k = key[2:] if key.upper().startswith("AS") else key
            if k.isdigit():
                r = c.execute("SELECT * FROM people WHERE id=?", (int(k),)).fetchone()
                if r:
                    return dict(r)
        for col in ("person_code", "external_id", "username"):
            r = c.execute(f"SELECT * FROM people WHERE {col}=? AND COALESCE({col},'')<>'' ORDER BY active DESC, id LIMIT 1", (key,)).fetchone()
            if r:
                return dict(r)
        if key.isdigit():   # "0012" on the device == "12" in AuraScan
            for r in c.execute("SELECT * FROM people WHERE person_code GLOB '[0-9]*' AND person_code NOT GLOB '*[^0-9]*'"):
                if int(r["person_code"]) == int(key):
                    return dict(r)
    return None


def _recent_granted(pid, when, seconds):
    a = (when - timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")
    b = (when + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")
    with core.db() as c:
        return bool(c.execute("SELECT 1 FROM events WHERE person_id=? AND type='granted' AND ts BETWEEN ? AND ?", (pid, a, b)).fetchone())


def record_external(dev, user_key, when=None, hint=None, method="face", result="granted", source="device", person=None):
    """One recognition reported by an external device / tablet. Returns a summary dict.
    result: granted (device recognised & allowed) | denied (device refused) | unknown (face not recognised)."""
    now = datetime.now()
    when = when or now
    if when > now + timedelta(minutes=5):      # device clock ahead: never record the future
        when = now
    ts = when.strftime("%Y-%m-%d %H:%M:%S")
    camera = (dev.get("checkpoint") or dev.get("name") or "Device").strip()
    p = person or (find_person(dev, user_key) if user_key else None)
    key = str(user_key or "")
    if dev.get("id") and key:
        with core.db() as c:
            try:
                pun = c.execute("INSERT INTO device_punches(device_id,user_key,ts,direction,method,result,received_at) VALUES(?,?,?,?,?,?,?)",
                                (dev["id"], key, ts, hint or "", method or "", result, core.now_iso())).lastrowid
            except Exception:
                return {"duplicate": True}
    else:
        pun = None
    if hint == "out" and dev.get("id") and not dev.get("saw_out"):
        dev["saw_out"] = 1
        _touch(dev["id"], saw_out=1, last_seen=dev.get("last_seen") or core.now_iso())
    if p is None:
        typ = "unknown"
    elif result == "denied" or not (p.get("access_allowed") and p.get("active")):
        typ = "denied"
    elif result == "unknown":
        typ = "unknown"
    else:
        typ = "granted"
    action = None
    cd = max(5, int(core.setting("event_cooldown_seconds") or 60))
    if typ == "granted":
        live = abs((now - when).total_seconds()) < 120
        fresh = core._cooldown_ok(f"p{p['id']}", cd) if live else not _recent_granted(p["id"], when, cd)
        if fresh:
            direction = hint if dev.get("use_device_inout", 1) and hint in ("in", "out") else None
            # Many ZKTeco / Dahua terminals report "in" for EVERY punch unless in/out keys are set up.
            # Only trust "in" once the terminal has shown it really sends "out" too; otherwise AuraScan's own
            # rule applies (first scan = in, later scan = out, or the check-point's direction).
            if direction == "in" and dev.get("brand") in ("zkteco", "dahua") and not dev.get("saw_out"):
                direction = None
            action = core.record_attendance(p["id"], camera, at=when, direction=direction)
            if action == "skip":
                action = "passage"
        else:
            action = "seen"
    name = p["name"] if p else "Unknown"
    if action != "seen":
        with core.db() as c:
            c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                      (p["id"] if p else None, name, typ, 1.0, camera, None, ts))
    if pun:
        with core.db() as c:
            c.execute("UPDATE device_punches SET person_id=?, name=?, result=?, action=? WHERE id=?",
                      (p["id"] if p else None, name if p else "", typ, action or "", pun))
    if dev.get("id"):
        _touch(dev["id"], last_event=ts)
    if action != "seen":
        core._run_hooks({"type": typ, "person_id": p["id"] if p else None, "person": p or {}, "camera": camera, "action": action,
                         "confidence": 1.0, "img": None, "face": None, "snapshot": None, "source": source, "item": {},
                         "live": True, "device": dev.get("name")})
    return {"type": typ, "person_id": p["id"] if p else None, "name": name, "action": action, "ts": ts}


def _parse_time(v):
    """ISO (with or without zone), 'YYYY-MM-DD HH:MM:SS', or unix seconds -> local naive datetime."""
    if v in (None, ""):
        return None
    try:
        f = float(v)
        if f > 1e9:
            return datetime.fromtimestamp(f / 1000 if f > 1e12 else f)
    except (TypeError, ValueError):
        pass
    s = str(v).strip().replace("Z", "+00:00")
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo:
        d = d.astimezone().replace(tzinfo=None)
    return d


def _hint(v):
    v = str(v or "").strip().lower()
    if v in ("in", "entry", "checkin", "check_in", "check-in", "0", "3", "4", "1in", "enter"):
        return "in"
    if v in ("out", "exit", "checkout", "check_out", "check-out", "1", "2", "5", "leave"):
        return "out"
    return None


# =============================================================================
# HTTP helper (digest / basic auth). Module-level so tests can replace it.
# =============================================================================
def _http(method, url, user="", pw="", body=None, headers=None, timeout=8):
    pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    if user:
        pm.add_password(None, url, user, pw)
    opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(pm), urllib.request.HTTPBasicAuthHandler(pm))
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with opener.open(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""


def _base(dev):
    h = (dev.get("host") or "").strip().rstrip("/")
    if h and not h.startswith(("http://", "https://")):
        h = "http://" + h
    return h


def _friendly_err(e):
    s = str(e)
    if "timed out" in s or "timeout" in s.lower():
        return "No answer from the device: check the IP address and that it is switched on and on the same network"
    if "refused" in s.lower():
        return "The device refused the connection: check the port (usually 80) and that ISAPI / HTTP is enabled"
    if "401" in s:
        return "Wrong device username or password"
    if "Name or service" in s or "getaddrinfo" in s:
        return "Device address not found: type the IP address, e.g. 192.168.1.64"
    return s[:200]


# =============================================================================
# Hikvision (ISAPI)
# =============================================================================
def _hik_iso(d):
    off = -time.timezone if time.localtime().tm_isdst == 0 else -time.altzone
    sign = "+" if off >= 0 else "-"
    off = abs(off)
    return d.strftime("%Y-%m-%dT%H:%M:%S") + f"{sign}{off // 3600:02d}:{(off % 3600) // 60:02d}"


HIK_FAIL_MINORS = {76, 9, 6, 21, 26}     # face failed, no permission, ... -> unknown / denied


def hik_handle_event(dev, ev):
    emp = str(ev.get("employeeNoString") or ev.get("employeeNo") or "").strip()
    minor = int(ev.get("minor") or ev.get("subEventType") or 0)
    when = _parse_time(ev.get("time") or ev.get("dateTime"))
    hint = _hint(ev.get("attendanceStatus"))
    method = str(ev.get("currentVerifyMode") or ev.get("verifyMode") or "face")
    if minor in HIK_FAIL_MINORS or not emp:
        if not emp and minor not in HIK_FAIL_MINORS:
            return None                       # door / system event, not a person
        return record_external(dev, emp or f"unknown-{(when or datetime.now()).strftime('%H%M%S')}", when, hint, method,
                               "denied" if emp else "unknown")
    return record_external(dev, emp, when, hint, method, "granted")


def hik_poll(dev):
    base = _base(dev)
    start = _parse_time(dev.get("cursor")) or (datetime.now() - timedelta(minutes=10))
    end = datetime.now() + timedelta(minutes=2)
    newest = start
    n = 0
    for minor in [int(x) for x in (dev.get("minors") or "75,76").split(",") if x.strip().isdigit()]:
        pos = 0
        for _ in range(20):
            body = {"AcsEventCond": {"searchID": uuid.uuid4().hex[:16], "searchResultPosition": pos, "maxResults": 30,
                                     "major": 5, "minor": minor, "startTime": _hik_iso(start), "endTime": _hik_iso(end)}}
            st, raw = _http("POST", f"{base}/ISAPI/AccessControl/AcsEvent?format=json", dev["username"], dev["password"],
                            json.dumps(body).encode(), {"Content-Type": "application/json"})
            if st == 401:
                raise RuntimeError("401 Wrong device username or password")
            if st != 200:
                raise RuntimeError(f"Device answered HTTP {st}: {raw[:120].decode('utf-8', 'replace')}")
            data = json.loads(raw or b"{}").get("AcsEvent", {})
            items = data.get("InfoList") or []
            for ev in items:
                ev.setdefault("minor", minor)
                r = hik_handle_event(dev, ev)
                if r and not r.get("duplicate"):
                    n += 1
                t = _parse_time(ev.get("time"))
                if t and t > newest:
                    newest = t
            pos += len(items)
            if data.get("responseStatusStrg") != "MORE" or not items:
                break
    _touch(dev["id"], cursor=newest.strftime("%Y-%m-%d %H:%M:%S"), status="online", error="")
    return n


def _multipart(fields):
    """fields: [(name, content_type, bytes)] -> (body, content_type)."""
    b = "----aurascan" + secrets.token_hex(8)
    out = b""
    for name, ctype, data in fields:
        fn = f'; filename="{name}.jpg"' if ctype == "image/jpeg" else ""
        out += (f"--{b}\r\nContent-Disposition: form-data; name=\"{name}\"{fn}\r\nContent-Type: {ctype}\r\n"
                f"Content-Length: {len(data)}\r\n\r\n").encode() + data + b"\r\n"
    return out + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def hik_push_person(dev, p, key, jpeg, valid_to):
    base, u, pw = _base(dev), dev["username"], dev["password"]
    info = {"UserInfo": {"employeeNo": key, "name": p["name"][:32], "userType": "visitor" if p.get("kind") == "visitor" else "normal",
                         "Valid": {"enable": True, "beginTime": "2000-01-01T00:00:00", "endTime": valid_to, "timeType": "local"},
                         "doorRight": "1", "RightPlan": [{"doorNo": 1, "planTemplateNo": "1"}]}}
    hdr = {"Content-Type": "application/json"}
    st, raw = _http("POST", f"{base}/ISAPI/AccessControl/UserInfo/Record?format=json", u, pw, json.dumps(info).encode(), hdr)
    if st != 200:
        st, raw = _http("PUT", f"{base}/ISAPI/AccessControl/UserInfo/Modify?format=json", u, pw, json.dumps(info).encode(), hdr)
        if st != 200:
            raise RuntimeError(f"Could not save the person on the terminal (HTTP {st}): {raw[:160].decode('utf-8', 'replace')}")
    if jpeg:
        meta = json.dumps({"faceLibType": "blackFD", "FDID": "1", "FPID": key}).encode()
        body, ctype = _multipart([("FaceDataRecord", "application/json", meta), ("FaceImage", "image/jpeg", jpeg)])
        st, raw = _http("POST", f"{base}/ISAPI/Intelligent/FDLib/FaceDataRecord?format=json", u, pw, body, {"Content-Type": ctype})
        if st != 200:
            body, ctype = _multipart([("FaceDataRecord", "application/json", meta), ("FaceImage", "image/jpeg", jpeg)])
            st, raw = _http("PUT", f"{base}/ISAPI/Intelligent/FDLib/FDModify?format=json", u, pw, body, {"Content-Type": ctype})
            if st != 200:
                raise RuntimeError(f"Person saved, but the terminal refused the face photo (HTTP {st}): {raw[:160].decode('utf-8', 'replace')}")


def hik_delete_person(dev, key):
    hdr = {"Content-Type": "application/json"}
    body = {"UserInfoDetail": {"mode": "byEmployeeNo", "EmployeeNoList": [{"employeeNo": key}]}}
    st, _ = _http("PUT", f"{_base(dev)}/ISAPI/AccessControl/UserInfoDetail/Delete?format=json", dev["username"], dev["password"],
                  json.dumps(body).encode(), hdr)
    if st != 200:   # older firmware
        body = {"UserInfoDelCond": {"EmployeeNoList": [{"employeeNo": key}]}}
        _http("PUT", f"{_base(dev)}/ISAPI/AccessControl/UserInfo/Delete?format=json", dev["username"], dev["password"],
              json.dumps(body).encode(), hdr)


def hik_list_users(dev):
    out, pos = [], 0
    for _ in range(100):
        body = {"UserInfoSearchCond": {"searchID": uuid.uuid4().hex[:16], "searchResultPosition": pos, "maxResults": 30}}
        st, raw = _http("POST", f"{_base(dev)}/ISAPI/AccessControl/UserInfo/Search?format=json", dev["username"], dev["password"],
                        json.dumps(body).encode(), {"Content-Type": "application/json"})
        if st != 200:
            raise RuntimeError(f"Device answered HTTP {st}")
        d = json.loads(raw).get("UserInfoSearch", {})
        items = d.get("UserInfo") or []
        out += [{"user_key": str(x.get("employeeNo")), "name": x.get("name", "")} for x in items]
        pos += len(items)
        if d.get("responseStatusStrg") != "MORE" or not items:
            break
    return out


# =============================================================================
# Dahua (CGI)
# =============================================================================
def _kv_records(text):
    recs = {}
    for line in text.splitlines():
        m = re.match(r"records\[(\d+)\]\.(\w+)=(.*)", line.strip())
        if m:
            recs.setdefault(int(m.group(1)), {})[m.group(2)] = m.group(3).strip()
    return [recs[k] for k in sorted(recs)]


def dahua_poll(dev):
    start = _parse_time(dev.get("cursor")) or (datetime.now() - timedelta(minutes=10))
    t0, t1 = int(start.timestamp()), int(time.time()) + 120
    n = 0
    newest = t0
    for _ in range(20):
        st, raw = _http("GET", f"{_base(dev)}/cgi-bin/recordFinder.cgi?action=find&name=AccessControlCardRec&StartTime={t0}&EndTime={t1}&count=100",
                        dev["username"], dev["password"])
        if st == 401:
            raise RuntimeError("401 Wrong device username or password")
        if st != 200:
            raise RuntimeError(f"Device answered HTTP {st}")
        recs = _kv_records(raw.decode("utf-8", "replace"))
        for r in recs:
            uid = (r.get("UserID") or "").strip()
            ct = int(r.get("CreateTime") or 0)
            ok = str(r.get("Status", "1")) == "1"
            res = record_external(dev, uid or f"unknown-{ct}", datetime.fromtimestamp(ct) if ct else None,
                                  _hint(r.get("Type")), "face" if r.get("Method") == "15" else f"method {r.get('Method', '')}",
                                  "granted" if ok and uid else ("denied" if uid else "unknown"))
            if res and not res.get("duplicate"):
                n += 1
            newest = max(newest, ct)
        if len(recs) < 100:
            break
        t0 = newest
    _touch(dev["id"], cursor=datetime.fromtimestamp(newest).strftime("%Y-%m-%d %H:%M:%S"), status="online", error="")
    return n


def dahua_push_person(dev, p, key, jpeg, valid_to):
    u, pw, base = dev["username"], dev["password"], _base(dev)
    user = {"UserList": [{"UserID": key, "UserName": p["name"][:32], "UserType": 0, "Authority": 2, "Doors": [0], "TimeSections": [255],
                          "ValidFrom": "2000-01-01 00:00:00", "ValidTo": valid_to.replace("T", " ")}]}
    st, raw = _http("POST", f"{base}/cgi-bin/AccessUser.cgi?action=insertMulti", u, pw, json.dumps(user).encode(), {"Content-Type": "application/json"})
    if st != 200:
        st, raw = _http("POST", f"{base}/cgi-bin/AccessUser.cgi?action=updateMulti", u, pw, json.dumps(user).encode(), {"Content-Type": "application/json"})
        if st != 200:
            raise RuntimeError(f"Could not save the person on the terminal (HTTP {st})")
    if jpeg:
        face = {"FaceList": [{"UserID": key, "PhotoData": [base64.b64encode(jpeg).decode()]}]}
        st, raw = _http("POST", f"{base}/cgi-bin/AccessFace.cgi?action=insertMulti", u, pw, json.dumps(face).encode(), {"Content-Type": "application/json"})
        if st != 200:
            st, raw = _http("POST", f"{base}/cgi-bin/AccessFace.cgi?action=updateMulti", u, pw, json.dumps(face).encode(), {"Content-Type": "application/json"})
            if st != 200:
                raise RuntimeError(f"Person saved, but the terminal refused the face photo (HTTP {st})")


def dahua_delete_person(dev, key):
    _http("GET", f"{_base(dev)}/cgi-bin/AccessUser.cgi?action=removeMulti&UserIDList[0]={urllib.parse.quote(key)}", dev["username"], dev["password"])


# =============================================================================
# ZKTeco ADMS ("Cloud server" / push): the device calls us
# =============================================================================
def _zk_device(request: Request, sn: str):
    sn = (sn or "").strip()[:40]
    if not sn:
        raise HTTPException(400, "SN missing")
    ip = request.client.host if request.client else ""
    with core.db() as c:
        r = c.execute("SELECT * FROM face_devices WHERE brand='zkteco' AND serial=?", (sn,)).fetchone()
        if not r:
            c.execute("INSERT INTO face_devices(name,brand,serial,token,approved,status,last_seen,last_ip,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (f"ZKTeco {sn}", "zkteco", sn, secrets.token_urlsafe(18), 0, "waiting", core.now_iso(), ip, core.now_iso()))
            r = c.execute("SELECT * FROM face_devices WHERE brand='zkteco' AND serial=?", (sn,)).fetchone()
    d = dict(r)
    allowed = [x.strip() for x in (d.get("allowed_ip") or "").split(",") if x.strip()]
    if allowed and not any(ip == a or (a.endswith(".") and ip.startswith(a)) for a in allowed):
        _touch(d["id"], last_ip=ip, error=f"Refused a connection from {ip} (not in the allowed addresses)", last_seen=d.get("last_seen") or "")
        raise HTTPException(403, "address not allowed")
    _touch(d["id"], last_ip=ip, status="online" if d["approved"] else "waiting", error="")
    d["_ok"] = bool(d["approved"] and d["enabled"])
    return d


def _zk_options(sn):
    tz = round(time.localtime().tm_gmtoff / 3600) if hasattr(time.localtime(), "tm_gmtoff") else 3
    return "\r\n".join([
        f"GET OPTION FROM: {sn}", "ATTLOGStamp=None", "OPERLOGStamp=9999", "ATTPHOTOStamp=None", "BIODATAStamp=None",
        "ErrorDelay=30", "Delay=10", "TransTimes=00:00;14:05", "TransInterval=1",
        "TransFlag=TransData AttLog\tOpLog\tEnrollUser\tChgUser\tFACE\tUserPic", f"TimeZone={tz}", "Realtime=1", "Encrypt=None",
        "ServerVer=2.4.1", "PushProtVer=2.4.1", "SupportPing=1", ""])


ZK_VERIFY = {"0": "password", "1": "fingerprint", "2": "card", "3": "password", "4": "card", "15": "face", "25": "palm"}


def zk_parse_attlog(text):
    out = []
    for line in text.replace("\r", "").split("\n"):
        line = line.strip("\n")
        if not line.strip():
            continue
        f = line.split("\t")
        if "=" in f[0]:
            kv = dict(x.split("=", 1) for x in f if "=" in x)
            out.append((kv.get("PIN", ""), kv.get("DateTime") or kv.get("Time", ""), kv.get("Status", ""), kv.get("Verified") or kv.get("Verify", "")))
        elif len(f) >= 2 and re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", f[1] or ""):
            out.append((f[0], f[1], f[2] if len(f) > 2 else "", f[3] if len(f) > 3 else ""))
        else:
            dt = next((i for i, x in enumerate(f) if re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", x or "")), None)
            if dt:
                out.append((f[dt - 1] if dt >= 1 else "", f[dt], "", ""))
    return out


async def _body(request):
    raw = await request.body()
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return ""


@router.get("/iclock/cdata", include_in_schema=False)
@router.get("/iclock/cdata.aspx", include_in_schema=False)
def zk_cdata_get(request: Request, SN: str = "", options: str = ""):
    d = _zk_device(request, SN)
    if options:
        return PlainTextResponse(_zk_options(SN))
    return PlainTextResponse("OK")


@router.post("/iclock/cdata", include_in_schema=False)
@router.post("/iclock/cdata.aspx", include_in_schema=False)
async def zk_cdata_post(request: Request, SN: str = "", table: str = ""):
    d = _zk_device(request, SN)
    text = await _body(request)
    if table.upper() == "ATTLOG":
        if not d["_ok"]:
            return PlainTextResponse("Device not approved in AuraScan yet", status_code=401)   # device keeps the records and retries
        rows = zk_parse_attlog(text)
        for pin, ts, status, verify in rows:
            record_external(d, pin, _parse_time(ts), _hint(status) if str(status) not in ("", "255") else None,
                            ZK_VERIFY.get(str(verify), f"verify {verify}"), "granted")
        return PlainTextResponse(f"OK: {len(rows)}")
    if table.upper() in ("USERINFO", "USER", "OPERLOG") and d["_ok"]:
        users = []
        for line in text.replace("\r", "").split("\n"):
            line = re.sub(r"^USER\s+", "", line.strip())
            if "PIN=" in line:
                kv = dict(x.split("=", 1) for x in line.split("\t") if "=" in x)
                users.append({"user_key": kv.get("PIN", ""), "name": kv.get("Name", "")})
        if users:
            _remember_device_users(d["id"], users)
    return PlainTextResponse("OK")


@router.get("/iclock/getrequest", include_in_schema=False)
@router.get("/iclock/getrequest.aspx", include_in_schema=False)
def zk_getrequest(request: Request, SN: str = "", INFO: str = ""):
    d = _zk_device(request, SN)
    if INFO:
        _touch(d["id"], info=INFO[:300])
    if not d["_ok"]:
        return PlainTextResponse("OK")
    t = time.time()
    with core.db() as c:
        c.execute("UPDATE device_cmds SET status='failed', result='No answer from the device' WHERE device_id=? AND status='sent' AND tries>=3 AND sent_at<?",
                  (d["id"], t - 600))
        rows = c.execute("SELECT id, cmd FROM device_cmds WHERE device_id=? AND (status='queued' OR (status='sent' AND sent_at<?)) ORDER BY id LIMIT 10",
                         (d["id"], t - 600)).fetchall()
        for r in rows:
            c.execute("UPDATE device_cmds SET status='sent', sent_at=?, tries=tries+1 WHERE id=?", (t, r["id"]))
    if not rows:
        return PlainTextResponse("OK")
    return PlainTextResponse("\n".join(f"C:{r['id']}:{r['cmd']}" for r in rows) + "\n")


@router.post("/iclock/devicecmd", include_in_schema=False)
@router.post("/iclock/devicecmd.aspx", include_in_schema=False)
async def zk_devicecmd(request: Request, SN: str = ""):
    d = _zk_device(request, SN)
    text = await _body(request)
    for line in text.replace("\r", "").split("\n"):
        if "ID=" not in line:
            continue
        kv = dict(urllib.parse.parse_qsl(line.strip()))
        try:
            cid, ret = int(kv.get("ID", 0)), str(kv.get("Return", "0"))
        except ValueError:
            continue
        ok = ret == "0"
        with core.db() as c:
            row = c.execute("SELECT person_id, cmd FROM device_cmds WHERE id=? AND device_id=?", (cid, d["id"])).fetchone()
            c.execute("UPDATE device_cmds SET status=?, done_at=?, result=? WHERE id=? AND device_id=?",
                      ("done" if ok else "failed", core.now_iso(), ret, cid, d["id"]))
            if row and row["person_id"] and not ok:
                what = "face photo" if "BIOPHOTO" in row["cmd"] else "person"
                c.execute("UPDATE device_sync SET state='error', error=? WHERE device_id=? AND person_id=?",
                          (f"The terminal refused the {what} (code {ret})", d["id"], row["person_id"]))
            elif row and row["person_id"] and not c.execute(
                    "SELECT 1 FROM device_cmds WHERE device_id=? AND person_id=? AND status IN ('queued','sent')", (d["id"], row["person_id"])).fetchone():
                c.execute("UPDATE device_sync SET state='ok', error='' WHERE device_id=? AND person_id=? AND state='queued'", (d["id"], row["person_id"]))
    return PlainTextResponse("OK")


@router.api_route("/iclock/ping", methods=["GET", "POST"], include_in_schema=False)
def zk_ping(request: Request, SN: str = ""):
    _zk_device(request, SN)
    return PlainTextResponse("OK")


@router.api_route("/iclock/registry", methods=["GET", "POST"], include_in_schema=False)
def zk_registry(request: Request, SN: str = ""):
    _zk_device(request, SN)
    return PlainTextResponse("RegistryCode=" + hashlib.sha1(SN.encode()).hexdigest()[:10])


@router.api_route("/iclock/push", methods=["GET", "POST"], include_in_schema=False)
def zk_push(request: Request, SN: str = ""):
    _zk_device(request, SN)
    return PlainTextResponse(_zk_options(SN))


def zk_queue(did, cmd, person_id=None):
    with core.db() as c:
        return c.execute("INSERT INTO device_cmds(device_id,person_id,cmd,created_at) VALUES(?,?,?,?)",
                         (did, person_id, cmd, core.now_iso())).lastrowid


def _zk_clean(s):
    return re.sub(r"[\t\r\n]", " ", str(s or ""))


def zk_push_person(dev, p, key, jpeg, valid_to):
    zk_queue(dev["id"], f"DATA UPDATE USERINFO PIN={key}\tName={_zk_clean(p['name'])[:24]}\tPri=0\tPasswd=\tCard=\tGrp=1\tTZ=0000000100000000\tVerify=0", p["id"])
    if jpeg:
        b64 = base64.b64encode(jpeg).decode()
        zk_queue(dev["id"], f"DATA UPDATE BIOPHOTO PIN={key}\tType=9\tSize={len(b64)}\tContent={b64}\tFormat=0\tUrl=\tPostBackTmpFlag=0", p["id"])
    return "queued"


def zk_delete_person(dev, key):
    zk_queue(dev["id"], f"DATA DELETE USERINFO PIN={key}")


# =============================================================================
# Generic webhook (any other device, door controller or system) + Hikvision event push
# =============================================================================
def _dev_by_token(token):
    with core.db() as c:
        r = c.execute("SELECT * FROM face_devices WHERE token=?", (token,)).fetchone()
    if not r or not r["enabled"]:
        raise HTTPException(404, "Unknown device link")
    return dict(r)


@router.api_route("/api/public/devices/{token}/event", methods=["GET", "POST"], summary="Report a face recognition from an external device")
async def webhook_event(token: str, request: Request):
    """Send **user_id** (or person_code / employee_no / pin), optional **time** (ISO or unix),
    **direction** (in / out) and **result** (granted / denied / unknown). JSON, form or query string."""
    d = _dev_by_token(token)
    data = dict(request.query_params)
    if request.method == "POST":
        ct = request.headers.get("content-type", "")
        try:
            if "json" in ct:
                data.update(await request.json())
            elif "form" in ct:
                data.update(dict(await request.form()))
        except Exception:
            raise HTTPException(400, "Could not read the request body")
    key = next((str(data[k]) for k in ("user_id", "person_code", "employee_no", "employeeNo", "pin", "PIN", "UserID", "id") if data.get(k) not in (None, "")), "")
    res = str(data.get("result") or ("granted" if key else "unknown")).lower()
    _touch(d["id"], status="online", error="", last_ip=request.client.host if request.client else "")
    r = record_external(d, key or f"unknown-{int(time.time())}", _parse_time(data.get("time") or data.get("timestamp")),
                        _hint(data.get("direction")), str(data.get("method") or "face"), res if res in ("granted", "denied", "unknown") else "granted")
    return {"ok": True, **{k: v for k, v in r.items() if k in ("type", "name", "action", "duplicate", "ts")}}


@router.post("/api/public/devices/{token}/hikvision", include_in_schema=False)
async def hik_push(token: str, request: Request):
    """Hikvision 'HTTP listening' / event notification: multipart (event_log part) or JSON body."""
    d = _dev_by_token(token)
    ct = request.headers.get("content-type", "")
    payload = None
    try:
        if "multipart" in ct:
            form = await request.form()
            for k, v in form.multi_items():
                if isinstance(v, str) and v.strip().startswith("{"):
                    payload = json.loads(v)
                    break
                if hasattr(v, "read") and (k in ("event_log", "AccessControllerEvent") or "json" in (getattr(v, "content_type", "") or "")):
                    payload = json.loads((await v.read()).decode("utf-8", "replace"))
                    break
        else:
            raw = await request.body()
            payload = json.loads(raw.decode("utf-8", "replace")) if raw.strip().startswith(b"{") else None
    except Exception:
        payload = None
    _touch(d["id"], status="online", error="", last_ip=request.client.host if request.client else "")
    if payload:
        ev = dict(payload.get("AccessControllerEvent") or {})
        if ev:
            ev.setdefault("dateTime", payload.get("dateTime"))
            ev["minor"] = ev.get("subEventType", 0)
            hik_handle_event(d, ev)
    return PlainTextResponse("OK")


# =============================================================================
# People sync (AuraScan -> terminal). Photos are the LIVE-scan captures already in AuraScan.
# =============================================================================
def _user_key(dev, p):
    if dev.get("id_field") == "id":
        return str(p["id"])
    code = re.sub(r"[^0-9A-Za-z_-]", "", p.get("person_code") or "")
    return code[:32] or None


def _face_jpeg(face_id):
    with core.db() as c:
        r = c.execute("SELECT image_path FROM faces WHERE id=?", (face_id,)).fetchone()
    if not r:
        return None
    try:
        img = cv2.imdecode(np.frombuffer(core.read_image_bytes(core.DATA / r["image_path"]), np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        img = None
    if img is None:
        return None
    h, w = img.shape[:2]
    if min(h, w) < 320:                 # terminals want a reasonably sized portrait
        f = 320 / min(h, w)
        img = cv2.resize(img, (int(w * f), int(h * f)), interpolation=cv2.INTER_CUBIC)
    for q in (90, 80, 70, 60):
        b = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()
        if len(b) < 190_000:
            return b
    return b


PUSH = {"hikvision": hik_push_person, "dahua": dahua_push_person, "zkteco": zk_push_person}
DELETE = {"hikvision": hik_delete_person, "dahua": dahua_delete_person, "zkteco": zk_delete_person}


def sync_device(dev, force=False):
    if dev["brand"] not in PUSH:
        return {"pushed": 0, "removed": 0, "errors": 0}
    roles = [r.strip().lower() for r in (dev.get("sync_roles") or "").split(",") if r.strip()]
    with core.db() as c:
        people = [dict(r) for r in c.execute(
            "SELECT p.*, (SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS face_id FROM people p "
            "WHERE p.active=1 AND p.access_allowed=1")]
        synced = {r["person_id"]: dict(r) for r in c.execute("SELECT * FROM device_sync WHERE device_id=?", (dev["id"],))}
    want = {}
    for p in people:
        if roles and (p.get("role") or "").lower() not in roles and p.get("kind") != "visitor":
            continue
        if not p.get("face_id"):
            continue
        want[p["id"]] = p
    pushed = removed = errors = 0
    for pid, p in want.items():
        key = _user_key(dev, p)
        valid_to = ((p.get("valid_until") or "")[:19].replace(" ", "T") or "2037-12-31T23:59:59")
        if len(valid_to) == 16:
            valid_to += ":00"
        cur = synced.get(pid)
        if not key:
            with core.db() as c:
                c.execute("INSERT OR REPLACE INTO device_sync(device_id,person_id,user_key,face_id,name,valid_to,state,error,synced_at) VALUES(?,?,?,?,?,?,?,?,?)",
                          (dev["id"], pid, "", p["face_id"], p["name"], valid_to, "error",
                           "No ID number: give this person an ID number, or set the device to use AuraScan numbers", core.now_iso()))
            errors += 1
            continue
        if cur and not force and cur["state"] in ("ok", "queued") and cur["user_key"] == key and cur["face_id"] == p["face_id"] \
                and cur["name"] == p["name"] and cur["valid_to"] == valid_to:
            continue
        if cur and cur["state"] == "error" and not force and cur["user_key"] == key and cur["face_id"] == p["face_id"] and cur["name"] == p["name"] \
                and cur["synced_at"] and cur["synced_at"] > (datetime.now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S"):
            continue   # wait before retrying a refused person
        try:
            if cur and cur["user_key"] and cur["user_key"] != key:
                DELETE[dev["brand"]](dev, cur["user_key"])
            r = PUSH[dev["brand"]](dev, p, key, _face_jpeg(p["face_id"]), valid_to)
            state, err = ("queued" if r == "queued" else "ok"), ""
            pushed += 1
        except Exception as e:
            state, err = "error", _friendly_err(e)
            errors += 1
        with core.db() as c:
            c.execute("INSERT OR REPLACE INTO device_sync(device_id,person_id,user_key,face_id,name,valid_to,state,error,synced_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (dev["id"], pid, key, p["face_id"], p["name"], valid_to, state, err, core.now_iso()))
            if state != "error":
                c.execute("INSERT OR REPLACE INTO device_users(device_id,user_key,person_id) VALUES(?,?,?)", (dev["id"], key, pid))
    for pid, cur in synced.items():
        if pid in want:
            continue
        try:
            if cur["user_key"]:
                DELETE[dev["brand"]](dev, cur["user_key"])
            with core.db() as c:
                c.execute("DELETE FROM device_sync WHERE device_id=? AND person_id=?", (dev["id"], pid))
            removed += 1
        except Exception:
            errors += 1
    return {"pushed": pushed, "removed": removed, "errors": errors}


def _remember_device_users(did, users):
    """Names reported by a device, used to label unmatched punches."""
    with core.db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS device_user_names(device_id INTEGER, user_key TEXT, name TEXT, PRIMARY KEY(device_id,user_key))")
        for u in users:
            if u.get("user_key"):
                c.execute("INSERT OR REPLACE INTO device_user_names(device_id,user_key,name) VALUES(?,?,?)", (did, str(u["user_key"]), u.get("name", "")))


# =============================================================================
# Background: polling (Hikvision / Dahua) and people sync
# =============================================================================
_threads = {}
_stop = threading.Event()


def _device_loop(did):
    last_sync = 0
    backoff = 0
    while not _stop.is_set():
        d = _dev(did)
        if not d or not d["enabled"] or not d["approved"]:
            break
        try:
            if d["brand"] == "hikvision":
                hik_poll(d)
            elif d["brand"] == "dahua":
                dahua_poll(d)
            backoff = 0
        except Exception as e:
            _touch(did, status="offline", error=_friendly_err(e), last_seen=d.get("last_seen") or "")
            backoff = min(backoff + 1, 6)
        if d["sync_people"] and time.time() - last_sync > 60 * max(1, int(core.setting("dev_sync_minutes") or 2)):
            last_sync = time.time()
            try:
                sync_device(_dev(did))
            except Exception as e:
                print("[AuraScan] device sync error:", e)
        wait = max(2, int(core.setting("dev_poll_seconds") or 5)) * (1 + backoff * 2)
        if d["brand"] in ("zkteco", "webhook"):
            wait = 30
        _stop.wait(wait)
    _threads.pop(did, None)


def ensure_threads():
    with core.db() as c:
        ids = [r[0] for r in c.execute("SELECT id FROM face_devices WHERE enabled=1 AND approved=1")]
    for did in ids:
        t = _threads.get(did)
        if not t or not t.is_alive():
            t = threading.Thread(target=_device_loop, args=(did,), daemon=True, name=f"aurascan-dev-{did}")
            _threads[did] = t
            t.start()


# =============================================================================
# Admin API: devices
# =============================================================================
class DeviceIn(BaseModel):
    name: str
    brand: str
    host: str = ""
    username: str = ""
    password: str = ""
    serial: str = ""
    checkpoint: str = ""
    id_field: str = "code"
    use_device_inout: bool = True
    sync_people: bool = False
    sync_roles: str = ""
    allowed_ip: str = ""
    enabled: bool = True
    minors: str = "75,76"


def _public(d, request=None):
    d = dict(d)
    d["password"] = PW_MASK if d.get("password") else ""
    d["online"] = _online(d)
    if d["brand"] == "webhook" or d["brand"] == "hikvision":
        d["webhook_path"] = f"/api/public/devices/{d['token']}/{'event' if d['brand'] == 'webhook' else 'hikvision'}"
    with core.db() as c:
        d["punches_today"] = c.execute("SELECT COUNT(*) FROM device_punches WHERE device_id=? AND ts LIKE ?",
                                       (d["id"], core.now_iso()[:10] + "%")).fetchone()[0]
        d["unmatched"] = c.execute("SELECT COUNT(DISTINCT user_key) FROM device_punches WHERE device_id=? AND person_id IS NULL AND user_key NOT LIKE 'unknown-%'",
                                   (d["id"],)).fetchone()[0]
        s = c.execute("SELECT state, COUNT(*) n FROM device_sync WHERE device_id=? GROUP BY state", (d["id"],)).fetchall()
        d["sync"] = {r["state"]: r["n"] for r in s}
        d["cmds_waiting"] = c.execute("SELECT COUNT(*) FROM device_cmds WHERE device_id=? AND status IN ('queued','sent')", (d["id"],)).fetchone()[0]
    return d


@router.get("/api/devices/server-info")
def server_info(request: Request, user=Depends(core.current_user)):
    """The addresses a terminal / tablet on the same network should use to reach this computer."""
    import os
    try:
        from app.serve import lan_ips
        ips = lan_ips()
    except Exception:
        ips = []
    host = request.url.hostname or ""
    http_port = int(os.environ.get("AURASCAN_HTTP_PORT") or (request.url.port if request.url.scheme == "http" and request.url.port else 8000))
    https_port = int(os.environ["AURASCAN_HTTPS_PORT"]) if os.environ.get("AURASCAN_HTTPS_PORT") else None
    if host and host not in ("localhost", "127.0.0.1") and not host.replace(".", "").isdigit():
        public = f"{request.url.scheme}://{request.url.netloc}"     # opened through a public link (tunnel / domain)
    else:
        public = ""
    return {"ips": ips, "http_port": http_port, "https_port": https_port, "public": public,
            "kiosk_urls": ([f"https://{ip}:{https_port}/kiosk" for ip in ips] if https_port else []) + ([public + "/kiosk"] if public.startswith("https") else [])}


@router.get("/api/devices")
def list_devices(user=Depends(core.current_user)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM face_devices ORDER BY approved, id")]
    out = [_public(r) for r in rows]
    if user["role"] != "admin":
        for d in out:
            for k in ("username", "token", "webhook_path", "allowed_ip"):
                d.pop(k, None)
    return out


def _validate(b: DeviceIn):
    if b.brand not in BRANDS:
        raise HTTPException(400, "Choose the device make")
    if not b.name.strip():
        raise HTTPException(400, "Give the device a name, e.g. Main gate terminal")
    if b.brand in ("hikvision", "dahua") and not b.host.strip():
        raise HTTPException(400, "Type the device's IP address, e.g. 192.168.1.64")
    if b.brand == "zkteco" and not b.serial.strip():
        raise HTTPException(400, "Type the device's serial number (Menu > System info > Device info)")
    if b.id_field not in ("code", "id"):
        raise HTTPException(400, "id_field must be code or id")


@router.post("/api/devices")
def add_device(b: DeviceIn, request: Request, user=Depends(core.admin_only)):
    _validate(b)
    with core.db() as c:
        if b.brand == "zkteco":
            ex = c.execute("SELECT id FROM face_devices WHERE brand='zkteco' AND serial=?", (b.serial.strip(),)).fetchone()
            if ex:   # it already called in: approve and update it instead of making a second one
                c.execute("UPDATE face_devices SET name=?, checkpoint=?, id_field=?, use_device_inout=?, sync_people=?, sync_roles=?, allowed_ip=?, "
                          "enabled=?, approved=1 WHERE id=?", (b.name.strip(), b.checkpoint, b.id_field, int(b.use_device_inout), int(b.sync_people),
                                                               b.sync_roles, b.allowed_ip, int(b.enabled), ex[0]))
                did = ex[0]
            else:
                did = None
        else:
            did = None
        if did is None:
            did = c.execute(
                "INSERT INTO face_devices(name,brand,host,username,password,serial,token,checkpoint,id_field,use_device_inout,sync_people,"
                "sync_roles,allowed_ip,enabled,approved,minors,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)",
                (b.name.strip(), b.brand, b.host.strip(), b.username.strip(), "" if b.password == PW_MASK else b.password, b.serial.strip(),
                 secrets.token_urlsafe(18), b.checkpoint, b.id_field, int(b.use_device_inout), int(b.sync_people), b.sync_roles, b.allowed_ip,
                 int(b.enabled), b.minors or "75,76", "new", core.now_iso())).lastrowid
    pro.audit(user["username"], user["role"], f"Added face device: {b.name}", b.brand)
    ensure_threads()
    return _public(_dev(did))


@router.put("/api/devices/{did}")
def update_device(did: int, b: DeviceIn, user=Depends(core.admin_only)):
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    _validate(b)
    pw = d["password"] if b.password == PW_MASK else b.password
    reset = (b.host.strip() != d["host"]) or b.brand != d["brand"]
    with core.db() as c:
        c.execute("UPDATE face_devices SET name=?, brand=?, host=?, username=?, password=?, serial=?, checkpoint=?, id_field=?, use_device_inout=?, "
                  "sync_people=?, sync_roles=?, allowed_ip=?, enabled=?, minors=?, approved=1" + (", cursor=''" if reset else "") + " WHERE id=?",
                  (b.name.strip(), b.brand, b.host.strip(), b.username.strip(), pw, b.serial.strip(), b.checkpoint, b.id_field,
                   int(b.use_device_inout), int(b.sync_people), b.sync_roles, b.allowed_ip, int(b.enabled), b.minors or "75,76", did))
    pro.audit(user["username"], user["role"], f"Changed face device: {b.name}", "")
    ensure_threads()
    return _public(_dev(did))


@router.post("/api/devices/{did}/approve")
def approve_device(did: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("UPDATE face_devices SET approved=1, enabled=1, status='online' WHERE id=?", (did,))
    pro.audit(user["username"], user["role"], "Approved a face device", str(did))
    ensure_threads()
    return _public(_dev(did))


@router.delete("/api/devices/{did}")
def delete_device(did: int, user=Depends(core.admin_only)):
    with core.db() as c:
        for t in ("device_cmds", "device_sync", "device_users"):
            c.execute(f"DELETE FROM {t} WHERE device_id=?", (did,))
        c.execute("DELETE FROM face_devices WHERE id=?", (did,))
    pro.audit(user["username"], user["role"], "Removed a face device", str(did))
    return {"ok": True}


@router.post("/api/devices/{did}/test")
def test_device(did: int, user=Depends(core.admin_only)):
    """Check the connection (Hikvision / Dahua) or report whether a push device has called in."""
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    try:
        if d["brand"] == "hikvision":
            st, raw = _http("GET", f"{_base(d)}/ISAPI/System/deviceInfo", d["username"], d["password"])
            if st == 401:
                raise RuntimeError("401")
            if st != 200:
                raise RuntimeError(f"Device answered HTTP {st}")
            m = re.search(rb"<model>(.*?)</model>", raw)
            info = (m.group(1).decode() if m else "Hikvision device")
            _touch(did, status="online", error="", info=info)
            return {"ok": True, "message": f"Connected: {info}"}
        if d["brand"] == "dahua":
            st, raw = _http("GET", f"{_base(d)}/cgi-bin/magicBox.cgi?action=getDeviceType", d["username"], d["password"])
            if st == 401:
                raise RuntimeError("401")
            if st != 200:
                raise RuntimeError(f"Device answered HTTP {st}")
            info = raw.decode("utf-8", "replace").strip().replace("type=", "") or "Dahua device"
            _touch(did, status="online", error="", info=info)
            return {"ok": True, "message": f"Connected: {info}"}
        if _online(d):
            return {"ok": True, "message": f"The device is talking to AuraScan (last contact {d['last_seen'][11:]})."}
        return {"ok": False, "message": "AuraScan has not heard from this device yet. Check its server settings (see the steps)."}
    except Exception as e:
        msg = _friendly_err(e)
        _touch(did, status="offline", error=msg, last_seen=d.get("last_seen") or "")
        return {"ok": False, "message": msg}


@router.post("/api/devices/{did}/sync")
def sync_now(did: int, force: bool = False, user=Depends(core.admin_only)):
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    if d["brand"] not in PUSH:
        raise HTTPException(400, "This kind of device cannot receive people")
    return sync_device(d, force=force)


@router.get("/api/devices/{did}/sync")
def sync_status(did: int, user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT s.*, p.person_code FROM device_sync s LEFT JOIN people p ON p.id=s.person_id "
                                           "WHERE s.device_id=? ORDER BY s.state<>'error', s.name", (did,))]


class TestPunchIn(BaseModel):
    person_id: Optional[int] = None
    user_key: str = ""
    direction: str = ""


@router.post("/api/devices/{did}/test-punch")
def test_punch(did: int, b: TestPunchIn, user=Depends(core.admin_only)):
    """Pretend the device recognised someone (to try the set-up without standing in front of it)."""
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    p = None
    if b.person_id:
        with core.db() as c:
            r = c.execute("SELECT * FROM people WHERE id=?", (b.person_id,)).fetchone()
        p = dict(r) if r else None
    key = b.user_key or (_user_key(d, p) if p else "") or (str(p["id"]) if p else "")
    r = record_external(d, key, datetime.now(), _hint(b.direction), "test", "granted" if (p or key) else "unknown", person=p)
    if r.get("duplicate"):
        r["message"] = "This person was just recorded by this device. Wait a second and try again."
    return r


@router.get("/api/device-punches")
def list_punches(device_id: int = 0, day: str = "", unmatched: bool = False, limit: int = 300, user=Depends(core.current_user)):
    sql = "SELECT d.*, f.name AS device FROM device_punches d LEFT JOIN face_devices f ON f.id=d.device_id WHERE 1=1"
    args = []
    if device_id:
        sql += " AND d.device_id=?"; args.append(device_id)  # noqa: E702
    if day:
        sql += " AND d.ts LIKE ?"; args.append(day + "%")  # noqa: E702
    if unmatched:
        sql += " AND d.person_id IS NULL AND d.user_key NOT LIKE 'unknown-%'"
    sql += " ORDER BY d.ts DESC, d.id DESC LIMIT ?"
    args.append(min(max(limit, 1), 2000))
    with core.db() as c:
        return [dict(r) for r in c.execute(sql, args)]


@router.get("/api/devices/{did}/unmatched")
def unmatched(did: int, user=Depends(core.current_user)):
    """Device users AuraScan does not know yet (people enrolled on the terminal before AuraScan)."""
    with core.db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS device_user_names(device_id INTEGER, user_key TEXT, name TEXT, PRIMARY KEY(device_id,user_key))")
        rows = [dict(r) for r in c.execute(
            "SELECT d.user_key, COUNT(*) punches, MAX(d.ts) last, n.name FROM device_punches d "
            "LEFT JOIN device_user_names n ON n.device_id=d.device_id AND n.user_key=d.user_key "
            "WHERE d.device_id=? AND d.person_id IS NULL AND d.user_key NOT LIKE 'unknown-%' GROUP BY d.user_key ORDER BY last DESC", (did,))]
    return rows


class LinkIn(BaseModel):
    user_key: str
    person_id: Optional[int] = None
    create_name: str = ""


@router.post("/api/devices/{did}/link")
def link_user(did: int, b: LinkIn, user=Depends(pro.staff_only)):
    """Tie a device user number to an AuraScan person (or create the person, without a face), then
    record their earlier punches."""
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    pid = b.person_id
    with core.db() as c:
        if not pid:
            if not b.create_name.strip():
                raise HTTPException(400, "Pick a person or type a name")
            pid = c.execute("INSERT INTO people(name,person_code,role,group_name,email,phone,notes,access_allowed,active,created_at) "
                            "VALUES(?,?,?,?,?,?,?,1,1,?)", (b.create_name.strip(), b.user_key, "", "", "", "", f"Added from device {d['name']}",
                                                           core.now_iso())).lastrowid
        c.execute("INSERT OR REPLACE INTO device_users(device_id,user_key,person_id) VALUES(?,?,?)", (did, b.user_key, pid))
        old = [dict(r) for r in c.execute("SELECT * FROM device_punches WHERE device_id=? AND user_key=? AND person_id IS NULL ORDER BY ts", (did, b.user_key))]
        c.execute("DELETE FROM device_punches WHERE device_id=? AND user_key=? AND person_id IS NULL", (did, b.user_key))
    core.engine.reload()
    n = 0
    for r in old:
        x = record_external(d, b.user_key, datetime.strptime(r["ts"], "%Y-%m-%d %H:%M:%S"), r["direction"] or None, r["method"], "granted")
        n += 0 if x.get("duplicate") else 1
    pro.audit(user["username"], user["role"], f"Linked device user {b.user_key}", d["name"])
    return {"ok": True, "person_id": pid, "replayed": n}


@router.post("/api/devices/{did}/import-users")
def import_users(did: int, user=Depends(core.admin_only)):
    """Read the user list from the terminal so unmatched punches show names (faces are NOT copied:
    AuraScan faces only come from live scans)."""
    d = _dev(did)
    if not d:
        raise HTTPException(404, "Device not found")
    if d["brand"] == "hikvision":
        try:
            users = hik_list_users(d)
        except Exception as e:
            raise HTTPException(502, _friendly_err(e))
        _remember_device_users(did, users)
        return {"ok": True, "count": len(users)}
    if d["brand"] == "zkteco":
        zk_queue(did, "DATA QUERY USERINFO")
        return {"ok": True, "queued": True, "message": "Asked the terminal for its user list: it arrives within a minute."}
    raise HTTPException(400, "This device cannot send its user list")


# =============================================================================
# Gate tablets (kiosk)
# =============================================================================
def _hash(t):
    return hashlib.sha256(t.encode()).hexdigest()


def _kiosk(token):
    if not token:
        raise HTTPException(401, "This tablet is not paired. Open the kiosk and pair it again.")
    with core.db() as c:
        r = c.execute("SELECT * FROM kiosks WHERE token_hash=?", (_hash(token),)).fetchone()
    if not r or not r["enabled"]:
        raise HTTPException(401, "This tablet was removed or turned off in AuraScan. Pair it again.")
    return dict(r)


class KioskIn(BaseModel):
    name: str
    checkpoint: str = ""
    enabled: bool = True


def _kiosk_public(k):
    k = dict(k)
    k.pop("token_hash", None)
    k["online"] = bool(k.get("last_seen")) and (datetime.now() - datetime.strptime(k["last_seen"], "%Y-%m-%d %H:%M:%S")).total_seconds() < 90
    k["paired"] = bool(k.get("info"))
    if not (k.get("pair_expires") and k["pair_expires"] > time.time()):
        k["pair_code"] = None
    return k


@router.get("/api/kiosks")
def list_kiosks(user=Depends(core.current_user)):
    with core.db() as c:
        return [_kiosk_public(r) for r in c.execute("SELECT * FROM kiosks ORDER BY id")]


@router.post("/api/kiosks")
def add_kiosk(b: KioskIn, user=Depends(core.admin_only)):
    if not b.name.strip():
        raise HTTPException(400, "Give the tablet a name, e.g. Main gate tablet")
    code = f"{secrets.randbelow(900000) + 100000}"
    with core.db() as c:
        kid = c.execute("INSERT INTO kiosks(name,checkpoint,pair_code,pair_expires,enabled,created_at) VALUES(?,?,?,?,?,?)",
                        (b.name.strip(), b.checkpoint, code, time.time() + 1800, int(b.enabled), core.now_iso())).lastrowid
        r = c.execute("SELECT * FROM kiosks WHERE id=?", (kid,)).fetchone()
    pro.audit(user["username"], user["role"], f"Added gate tablet: {b.name}", "")
    return _kiosk_public(r)


@router.put("/api/kiosks/{kid}")
def update_kiosk(kid: int, b: KioskIn, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("UPDATE kiosks SET name=?, checkpoint=?, enabled=? WHERE id=?", (b.name.strip(), b.checkpoint, int(b.enabled), kid))
        r = c.execute("SELECT * FROM kiosks WHERE id=?", (kid,)).fetchone()
    if not r:
        raise HTTPException(404, "Tablet not found")
    return _kiosk_public(r)


@router.post("/api/kiosks/{kid}/pair-code")
def new_pair_code(kid: int, user=Depends(core.admin_only)):
    code = f"{secrets.randbelow(900000) + 100000}"
    with core.db() as c:
        c.execute("UPDATE kiosks SET pair_code=?, pair_expires=? WHERE id=?", (code, time.time() + 1800, kid))
        r = c.execute("SELECT * FROM kiosks WHERE id=?", (kid,)).fetchone()
    if not r:
        raise HTTPException(404, "Tablet not found")
    return _kiosk_public(r)


@router.delete("/api/kiosks/{kid}")
def delete_kiosk(kid: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("DELETE FROM kiosks WHERE id=?", (kid,))
    return {"ok": True}


class PairIn(BaseModel):
    code: str
    device: str = ""


def _kiosk_config(k):
    s = core.get_settings()
    return {"name": k["name"], "checkpoint": k["checkpoint"] or k["name"], "org": s.get("org_name", ""),
            "org_type": s.get("org_type", "school"), "has_exit_pin": bool(s.get("kiosk_exit_pin")),
            "offline_hours": int(s.get("kiosk_offline_hours") or 72)}


_pair_fail = {}


@router.post("/api/kiosk/pair")
def kiosk_pair(b: PairIn, request: Request):
    ip = request.client.host if request.client else ""
    fails = [t for t in _pair_fail.get(ip, []) if time.time() - t < 600]
    if len(fails) >= 8:
        raise HTTPException(429, "Too many wrong codes. Wait 10 minutes.")
    code = re.sub(r"\D", "", b.code or "")
    with core.db() as c:
        r = c.execute("SELECT * FROM kiosks WHERE pair_code=? AND pair_expires>?", (code, time.time())).fetchone() if code else None
        if not r:
            _pair_fail[ip] = fails + [time.time()]
            raise HTTPException(400, "Wrong or expired code. Create a new code in AuraScan > Face Devices > Gate tablets.")
        token = "kt_" + secrets.token_urlsafe(32)
        c.execute("UPDATE kiosks SET token_hash=?, pair_code=NULL, pair_expires=NULL, info=?, last_seen=?, last_ip=? WHERE id=?",
                  (_hash(token), (b.device or "tablet")[:200], core.now_iso(), ip, r["id"]))
    pro.audit("kiosk", "kiosk", f"Gate tablet paired: {r['name']}", ip)
    return {"token": token, "config": _kiosk_config(dict(r))}


class FrameIn(BaseModel):
    image: str


def _kiosk_seen(k, request, **kw):
    kw["last_seen"] = core.now_iso()
    kw["last_ip"] = request.client.host if request.client else ""
    cols = ",".join(f"{a}=?" for a in kw)
    with core.db() as c:
        c.execute(f"UPDATE kiosks SET {cols} WHERE id=?", (*kw.values(), k["id"]))


@router.get("/api/kiosk/config")
def kiosk_config(request: Request, x_kiosk_token: str = Header("")):
    k = _kiosk(x_kiosk_token)
    _kiosk_seen(k, request)
    return _kiosk_config(k)


@router.post("/api/kiosk/frame")
def kiosk_frame(b: FrameIn, request: Request, x_kiosk_token: str = Header("")):
    k = _kiosk(x_kiosk_token)
    _kiosk_seen(k, request)
    img = core.decode_data_url(b.image)
    r = core.process_frame(img, (k["checkpoint"] or k["name"]), True, source="kiosk")
    keep = ("box", "status", "name", "action", "prompt", "liveness", "live", "role", "group", "person_code", "rollcall", "door", "verify")
    return {"width": r["width"], "height": r["height"], "faces": [{x: f[x] for x in keep if x in f} for f in r["faces"]]}


class BacklogItem(BaseModel):
    image: str
    at: float          # unix seconds (from the tablet clock)


class BacklogIn(BaseModel):
    items: List[BacklogItem]
    clock: float = 0   # tablet's clock now, to correct a wrong tablet clock


@router.post("/api/kiosk/backlog")
def kiosk_backlog(b: BacklogIn, request: Request, x_kiosk_token: str = Header("")):
    """Frames the tablet captured while the network was down. Recognised with the same models and
    the passive anti-spoof check; recorded at the time they were captured."""
    k = _kiosk(x_kiosk_token)
    from app import liveness as lv
    s = core.get_settings()
    thr, min_size = float(s["match_threshold"]), int(s["min_face_size"])
    lthr = float(s.get("liveness_threshold") or 0.55)
    use_live = (s.get("gate_liveness") or "standard") != "off"
    skew = (time.time() - b.clock) if b.clock else 0
    max_age = 3600 * int(s.get("kiosk_offline_hours") or 72)
    dev = {"id": None, "name": k["name"], "checkpoint": k["checkpoint"] or k["name"], "use_device_inout": 0}
    out = {"received": len(b.items), "recorded": 0, "unknown": 0, "spoof": 0, "skipped": 0}
    for it in b.items[:200]:
        at = it.at + skew
        if time.time() - at > max_age or at > time.time() + 300:
            out["skipped"] += 1
            continue
        try:
            img = core.decode_data_url(it.image)
        except Exception:
            out["skipped"] += 1
            continue
        when = datetime.fromtimestamp(at)
        for face in core.engine.detect(img):
            if min(face[2], face[3]) < min_size * 0.6:
                continue
            feat, _ = core.engine.embed(img, face)
            pid, score = core.engine.match(feat)
            if pid is None or score < thr:
                out["unknown"] += 1
                continue
            if use_live and min(face[2], face[3]) >= 60:
                try:
                    real = float(lv.passive.score(img, face))
                except Exception:
                    real = 1.0
                if real < lthr:
                    out["spoof"] += 1
                    p = core.engine.people.get(pid, {})
                    with core.db() as c:
                        c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                                  (pid, p.get("name"), "spoof", score, dev["checkpoint"], core.save_snapshot(img, face, "spoof"),
                                   when.strftime("%Y-%m-%d %H:%M:%S")))
                    continue
            p = dict(core.engine.people.get(pid, {}))
            r = record_external(dev, "", when, None, "kiosk-offline", "granted", source="kiosk-offline", person=p)
            if r.get("type") == "granted" and r.get("action") != "seen":
                out["recorded"] += 1
            elif r.get("action") == "seen":
                out["already"] = out.get("already", 0) + 1
    with core.db() as c:
        c.execute("UPDATE kiosks SET backlog_total=backlog_total+?, queued=0, last_seen=? WHERE id=?", (out["received"], core.now_iso(), k["id"]))
    return out


class BeatIn(BaseModel):
    battery: str = ""
    queued: int = 0
    info: str = ""


@router.post("/api/kiosk/heartbeat")
def kiosk_heartbeat(b: BeatIn, request: Request, x_kiosk_token: str = Header("")):
    k = _kiosk(x_kiosk_token)
    _kiosk_seen(k, request, battery=b.battery[:20], queued=max(0, int(b.queued)))
    return {"ok": True, "config": _kiosk_config(k)}


class ExitIn(BaseModel):
    pin: str


@router.post("/api/kiosk/exit")
def kiosk_exit(b: ExitIn, request: Request, x_kiosk_token: str = Header("")):
    """Check the PIN to leave kiosk mode (kiosk_exit_pin, or any admin password if no PIN is set)."""
    k = _kiosk(x_kiosk_token)
    fk = f"exit{k['id']}"
    fails = [t for t in _pair_fail.get(fk, []) if time.time() - t < 600]
    if len(fails) >= 6:
        raise HTTPException(429, "Too many wrong PINs. Wait 10 minutes.")
    pin = core.setting("kiosk_exit_pin") or ""
    ok = False
    if pin:
        ok = secrets.compare_digest(pin, b.pin or "")
    else:
        with core.db() as c:
            for u in c.execute("SELECT * FROM users WHERE role='admin' AND COALESCE(active,1)=1"):
                if secrets.compare_digest(u["password_hash"], core.hash_pw(b.pin or "", u["salt"])):
                    ok = True
    if not ok:
        _pair_fail[fk] = fails + [time.time()]
        raise HTTPException(403, "Wrong PIN")
    _pair_fail.pop(fk, None)
    pro.audit("kiosk", "kiosk", f"Gate tablet unlocked: {k['name']}", "")
    return {"ok": True}


@router.get("/kiosk", include_in_schema=False)
def kiosk_page():
    return core._versioned_html("kiosk.html")


core.app.include_router(router)


@core.app.on_event("startup")
def _dev_startup():
    init_db()
    threading.Thread(target=ensure_threads, daemon=True, name="aurascan-dev-start").start()


@core.app.get("/kiosk.webmanifest", include_in_schema=False)
def kiosk_manifest():
    """Lets the gate tablet be 'installed' (Add to Home screen) and open straight into full-screen gate mode."""
    org = core.setting("org_name") or ""
    name = "AuraScan Gate" + (f" · {org}" if org and org != "My Organization" else "")
    return JSONResponse({
        "name": name, "short_name": "AuraScan Gate", "start_url": "/kiosk", "scope": "/",
        "display": "fullscreen", "orientation": "any", "background_color": "#070b16", "theme_color": "#070b16",
        "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png"}],
    }, media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})
