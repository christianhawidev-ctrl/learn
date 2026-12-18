"""
AuraScan Plus, Phase A: cameras, doors, check-points and emergency roll call.

* CCTV / IP cameras: RTSP (Hikvision, Dahua, Uniview, any ONVIF camera), HTTP MJPEG (phone
  "IP Webcam" apps) and USB cameras plugged into the server. Each camera runs in its own
  background thread with the same recognition + anti-spoofing as the browser Live page.
* Doors: open a gate, door or turnstile through an HTTP relay (ESP32 / Arduino / Shelly / Sonoff),
  a Hikvision access controller, or a USB relay board. Only live, recognised, allowed people.
* Check-points: name every place a camera watches (main gate in/out, bus, dining hall, library,
  exam room, assembly point). Each decides whether it counts for attendance and its direction.
* Emergency roll call: who is on site right now, tick people off at the assembly point by face
  or by hand, export the list.
"""
import base64
import json
import os
import threading
import time
import urllib.request
from datetime import datetime
from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel

from app import main as core
from app import pro

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|stimeout;8000000")

router = APIRouter()
CHECKPOINT_KINDS = ("gate", "classroom", "bus", "dining", "library", "exam", "assembly", "office", "other")


# =============================================================================
# Database
# =============================================================================
def init_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS checkpoints(
                id INTEGER PRIMARY KEY, name TEXT UNIQUE, kind TEXT DEFAULT 'gate',
                counts_attendance INTEGER DEFAULT 1, direction TEXT DEFAULT 'both', created_at TEXT);
            CREATE TABLE IF NOT EXISTS passages(
                id INTEGER PRIMARY KEY, person_id INTEGER, name TEXT, checkpoint TEXT, kind TEXT,
                direction TEXT, action TEXT, ts TEXT);
            CREATE INDEX IF NOT EXISTS idx_passages_ts ON passages(ts);
            CREATE TABLE IF NOT EXISTS cameras(
                id INTEGER PRIMARY KEY, name TEXT, url TEXT, checkpoint TEXT, enabled INTEGER DEFAULT 1,
                fps REAL DEFAULT 4, created_at TEXT);
            CREATE TABLE IF NOT EXISTS doors(
                id INTEGER PRIMARY KEY, name TEXT, kind TEXT DEFAULT 'test', config TEXT DEFAULT '{}',
                checkpoints TEXT DEFAULT '', open_seconds INTEGER DEFAULT 3, allowed_roles TEXT DEFAULT '',
                allowed_groups TEXT DEFAULT '', hours TEXT DEFAULT '', enabled INTEGER DEFAULT 1,
                created_at TEXT, last_opened TEXT, last_result TEXT);
            CREATE TABLE IF NOT EXISTS rollcalls(
                id INTEGER PRIMARY KEY, title TEXT, scope TEXT, started_at TEXT, ended_at TEXT, started_by TEXT);
            CREATE TABLE IF NOT EXISTS rollcall_marks(
                rollcall_id INTEGER, person_id INTEGER, status TEXT DEFAULT 'missing', method TEXT,
                marked_at TEXT, marked_by TEXT, PRIMARY KEY(rollcall_id, person_id));
            """
        )
        if not c.execute("SELECT 1 FROM checkpoints").fetchone():
            c.execute("INSERT INTO checkpoints(name,kind,counts_attendance,direction,created_at) VALUES(?,?,?,?,?)",
                      ("Main Entrance", "gate", 1, "both", core.now_iso()))


# =============================================================================
# Check-points
# =============================================================================
_cp_cache = {"t": 0, "map": {}}


def checkpoint_map():
    if time.time() - _cp_cache["t"] > 5:
        with core.db() as c:
            _cp_cache["map"] = {r["name"].strip().lower(): dict(r) for r in c.execute("SELECT * FROM checkpoints")}
        _cp_cache["t"] = time.time()
    return _cp_cache["map"]


def checkpoint_rule(camera):
    cp = checkpoint_map().get((camera or "").strip().lower())
    if not cp:
        return None
    return {"counts": bool(cp["counts_attendance"]), "direction": cp["direction"] or "both", "kind": cp["kind"]}


class CheckpointIn(BaseModel):
    name: str
    kind: str = "gate"
    counts_attendance: bool = True
    direction: str = "both"


@router.get("/api/checkpoints")
def list_checkpoints(user=Depends(core.current_user)):
    day = core.now_iso()[:10]
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM checkpoints ORDER BY name")]
        counts = {r["checkpoint"]: r["n"] for r in c.execute(
            "SELECT checkpoint, COUNT(*) n FROM passages WHERE ts LIKE ? GROUP BY checkpoint", (f"{day}%",))}
    for r in rows:
        r["today"] = counts.get(r["name"], 0)
    return rows


def _cp_validate(b: CheckpointIn):
    if not b.name.strip():
        raise HTTPException(400, "Give the check-point a name")
    if b.kind not in CHECKPOINT_KINDS:
        raise HTTPException(400, "Unknown check-point type")
    if b.direction not in ("in", "out", "both"):
        raise HTTPException(400, "Direction must be in, out or both")


@router.post("/api/checkpoints")
def add_checkpoint(b: CheckpointIn, user=Depends(core.admin_only)):
    _cp_validate(b)
    try:
        with core.db() as c:
            cur = c.execute("INSERT INTO checkpoints(name,kind,counts_attendance,direction,created_at) VALUES(?,?,?,?,?)",
                            (b.name.strip(), b.kind, int(b.counts_attendance), b.direction, core.now_iso()))
    except Exception:
        raise HTTPException(400, "A check-point with that name already exists")
    _cp_cache["t"] = 0
    return {"id": cur.lastrowid}


@router.put("/api/checkpoints/{cid}")
def edit_checkpoint(cid: int, b: CheckpointIn, user=Depends(core.admin_only)):
    _cp_validate(b)
    with core.db() as c:
        old = c.execute("SELECT name FROM checkpoints WHERE id=?", (cid,)).fetchone()
        if not old:
            raise HTTPException(404, "Not found")
        c.execute("UPDATE checkpoints SET name=?,kind=?,counts_attendance=?,direction=? WHERE id=?",
                  (b.name.strip(), b.kind, int(b.counts_attendance), b.direction, cid))
        if old["name"] != b.name.strip():
            c.execute("UPDATE cameras SET checkpoint=? WHERE checkpoint=?", (b.name.strip(), old["name"]))
    _cp_cache["t"] = 0
    return {"ok": True}


@router.delete("/api/checkpoints/{cid}")
def del_checkpoint(cid: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("DELETE FROM checkpoints WHERE id=?", (cid,))
    _cp_cache["t"] = 0
    return {"ok": True}


@router.get("/api/passages")
def list_passages(checkpoint: str = "", day: str = "", limit: int = 300, user=Depends(core.current_user)):
    sql, args = "SELECT * FROM passages WHERE 1=1", []
    if checkpoint:
        sql += " AND checkpoint=?"; args.append(checkpoint)
    if day:
        sql += " AND ts LIKE ?"; args.append(f"{day}%")
    sql += " ORDER BY id DESC LIMIT ?"; args.append(min(limit, 5000))
    with core.db() as c:
        return [dict(r) for r in c.execute(sql, args)]


def _thumb_face(pid):
    with core.db() as c:
        r = c.execute("SELECT id FROM faces WHERE person_id=? ORDER BY id LIMIT 1", (pid,)).fetchone()
    return r["id"] if r else None


# =============================================================================
# Doors / gates / turnstiles
# =============================================================================
DOOR_KINDS = ("test", "http", "hikvision", "serial")


def _http_call(method, url, body="", headers=None, username="", password="", auth="none", timeout=6):
    data = body.encode() if body else None
    req = urllib.request.Request(url, data=data, method=method.upper(), headers=headers or {})
    handlers = []
    if auth in ("basic", "digest") and username:
        pm = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        pm.add_password(None, url, username, password)
        handlers.append(urllib.request.HTTPDigestAuthHandler(pm) if auth == "digest" else urllib.request.HTTPBasicAuthHandler(pm))
    opener = urllib.request.build_opener(*handlers)
    with opener.open(req, timeout=timeout) as r:
        return r.status


def _serial_relay(cfg, on: bool):
    try:
        import serial  # pyserial
    except ImportError:
        raise RuntimeError("USB relay needs the 'pyserial' package: run  pip install pyserial")
    ch = int(cfg.get("channel", 1))
    cmd = bytes([0xA0, ch, 1 if on else 0, (0xA0 + ch + (1 if on else 0)) & 0xFF])  # LCUS / CH340 relay boards
    with serial.Serial(cfg.get("port", "COM3"), int(cfg.get("baud", 9600)), timeout=2) as s:
        s.write(cmd)


def _do_open(door: dict):
    cfg = json.loads(door.get("config") or "{}")
    kind = door["kind"]
    secs = max(1, int(door.get("open_seconds") or 3))
    if kind == "test":
        return "simulated: door opened (test mode, no hardware)"
    if kind == "http":
        hdr = {}
        if cfg.get("headers"):
            try:
                hdr = json.loads(cfg["headers"])
            except Exception:
                raise RuntimeError("Headers must be JSON, e.g. {\"Content-Type\": \"application/json\"}")
        st = _http_call(cfg.get("method", "GET"), cfg["url"], cfg.get("body", ""), hdr, cfg.get("username", ""),
                        cfg.get("password", ""), cfg.get("auth", "none"))
        if cfg.get("close_url"):
            def close():
                time.sleep(secs)
                try:
                    _http_call(cfg.get("close_method", cfg.get("method", "GET")), cfg["close_url"], cfg.get("close_body", ""),
                               hdr, cfg.get("username", ""), cfg.get("password", ""), cfg.get("auth", "none"))
                except Exception as e:
                    print("[AuraScan] door close failed:", e)
            threading.Thread(target=close, daemon=True).start()
        return f"HTTP {st}"
    if kind == "hikvision":
        host = cfg.get("host", "").strip().rstrip("/")
        if not host.startswith("http"):
            host = "http://" + host
        n = int(cfg.get("door_no", 1))
        xml = "<RemoteControlDoor><cmd>open</cmd></RemoteControlDoor>"
        st = _http_call("PUT", f"{host}/ISAPI/AccessControl/RemoteControl/door/{n}", xml,
                        {"Content-Type": "application/xml"}, cfg.get("username", "admin"), cfg.get("password", ""), "digest")
        return f"Hikvision HTTP {st}"
    if kind == "serial":
        _serial_relay(cfg, True)

        def off():
            time.sleep(secs)
            try:
                _serial_relay(cfg, False)
            except Exception as e:
                print("[AuraScan] relay off failed:", e)
        threading.Thread(target=off, daemon=True).start()
        return f"relay {cfg.get('port')} ch{cfg.get('channel', 1)} on for {secs}s"
    raise RuntimeError("Unknown door type")


def _friendly(e, door):
    m = str(e)
    cfg = json.loads(door.get("config") or "{}")
    where = cfg.get("url") or cfg.get("host") or cfg.get("port") or ""
    if "refused" in m or "Errno 111" in m or "10061" in m:
        return f"the relay at {where} refused the connection. Is it switched on, and is the address right?"
    if "timed out" in m or "Errno 110" in m or "10060" in m:
        return f"no answer from {where}. Check it is on the same network / Wi-Fi as this computer."
    if "401" in m:
        return "wrong user name or password for the relay / controller."
    if "404" in m:
        return "the relay answered but the address path is wrong (404). Check the relay's manual for its URL."
    if "Name or service not known" in m or "getaddrinfo" in m:
        return f"cannot find {where}. Use the device's IP address, e.g. 192.168.1.50."
    return m


def open_door(door: dict, who: str, person_id=None, camera="", wait=False):
    """Open a door in the background (never slows recognition). Logs an event."""
    def run():
        try:
            res, ok = _do_open(door), True
        except Exception as e:
            res, ok = f"FAILED: {_friendly(e, door)}", False
        with core.db() as c:
            c.execute("UPDATE doors SET last_opened=?, last_result=? WHERE id=?", (core.now_iso(), res, door["id"]))
            c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                      (person_id, who, "door_open" if ok else "door_error", None, f"{door['name']}" + (f" ({camera})" if camera else ""),
                       None, core.now_iso()))
        out["result"], out["ok"] = res, ok
    out = {}
    t = threading.Thread(target=run, daemon=True)
    t.start()
    if wait:
        t.join(15)
    return out


def _in_hours(spec: str) -> bool:
    """'06:00-18:00' or '06:00-10:00,14:00-18:00'; empty = always."""
    spec = (spec or "").strip()
    if not spec:
        return True
    now = datetime.now().strftime("%H:%M")
    for part in spec.split(","):
        try:
            a, b = [x.strip() for x in part.split("-")]
        except ValueError:
            continue
        if (a <= now <= b) if a <= b else (now >= a or now <= b):
            return True
    return False


def _csv_has(lst: str, val: str) -> bool:
    items = [x.strip().lower() for x in (lst or "").split(",") if x.strip()]
    return not items or (val or "").strip().lower() in items


_door_cache = {"t": 0, "rows": []}
_door_cd = {}


def doors_for(camera):
    if time.time() - _door_cache["t"] > 5:
        with core.db() as c:
            _door_cache["rows"] = [dict(r) for r in c.execute("SELECT * FROM doors WHERE enabled=1")]
        _door_cache["t"] = time.time()
    cam = (camera or "").strip().lower()
    return [d for d in _door_cache["rows"]
            if "*" in (d["checkpoints"] or "") or cam in [x.strip().lower() for x in (d["checkpoints"] or "").split(",")]]


def door_filter(item, ctx):
    """Runs on every recognised face (each frame). Opens linked doors for live, allowed people."""
    if item.get("status") != "granted" or not item.get("person_id"):
        return
    ds = doors_for(ctx["camera"])
    if not ds:
        return
    p = core.engine.people.get(item["person_id"], {})
    shown = []
    for d in ds:
        reason = None
        if not _csv_has(d["allowed_roles"], p.get("role", "")):
            reason = "role not allowed"
        elif not _csv_has(d["allowed_groups"], p.get("group_name", "")):
            reason = "group not allowed"
        elif not _in_hours(d["hours"]):
            reason = f"outside opening hours ({d['hours']})"
        if reason:
            shown.append({"name": d["name"], "opened": False, "reason": reason})
            continue
        key = (d["id"], item["person_id"])
        if time.time() - _door_cd.get(key, 0) < max(4, int(d["open_seconds"] or 3) + 2):
            shown.append({"name": d["name"], "opened": True, "reason": "open"})
            continue
        _door_cd[key] = time.time()
        open_door(d, p.get("name", ""), item["person_id"], ctx["camera"])
        shown.append({"name": d["name"], "opened": True, "reason": "opening"})
    item["doors"] = shown


class DoorIn(BaseModel):
    name: str
    kind: str = "test"
    config: dict = {}
    checkpoints: str = ""
    open_seconds: int = 3
    allowed_roles: str = ""
    allowed_groups: str = ""
    hours: str = ""
    enabled: bool = True


def _mask_cfg(cfg: dict):
    cfg = dict(cfg)
    if cfg.get("password"):
        cfg["password"] = "********"
    return cfg


@router.get("/api/doors")
def list_doors(user=Depends(core.current_user)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM doors ORDER BY name")]
    for r in rows:
        r["config"] = _mask_cfg(json.loads(r["config"] or "{}"))
        r["enabled"] = bool(r["enabled"])
    return rows


def _door_save(b: DoorIn, did=None):
    if b.kind not in DOOR_KINDS:
        raise HTTPException(400, "Unknown door type")
    if not b.name.strip():
        raise HTTPException(400, "Give the door a name")
    cfg = dict(b.config or {})
    if b.kind == "http" and not str(cfg.get("url", "")).startswith(("http://", "https://")):
        raise HTTPException(400, "Enter the relay URL, starting with http://")
    if b.kind == "hikvision" and not cfg.get("host"):
        raise HTTPException(400, "Enter the controller's IP address")
    with core.db() as c:
        if did and cfg.get("password") == "********":
            old = c.execute("SELECT config FROM doors WHERE id=?", (did,)).fetchone()
            cfg["password"] = json.loads(old["config"] or "{}").get("password", "") if old else ""
        vals = (b.name.strip(), b.kind, json.dumps(cfg), b.checkpoints, max(1, min(b.open_seconds, 120)),
                b.allowed_roles, b.allowed_groups, b.hours, int(b.enabled))
        if did:
            c.execute("UPDATE doors SET name=?,kind=?,config=?,checkpoints=?,open_seconds=?,allowed_roles=?,allowed_groups=?,hours=?,enabled=? WHERE id=?",
                      vals + (did,))
        else:
            did = c.execute("INSERT INTO doors(name,kind,config,checkpoints,open_seconds,allowed_roles,allowed_groups,hours,enabled,created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?)", vals + (core.now_iso(),)).lastrowid
    _door_cache["t"] = 0
    return {"id": did}


@router.post("/api/doors")
def add_door(b: DoorIn, user=Depends(core.admin_only)):
    return _door_save(b)


@router.put("/api/doors/{did}")
def edit_door(did: int, b: DoorIn, user=Depends(core.admin_only)):
    return _door_save(b, did)


@router.delete("/api/doors/{did}")
def del_door(did: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("DELETE FROM doors WHERE id=?", (did,))
    _door_cache["t"] = 0
    return {"ok": True}


@router.post("/api/doors/{did}/open")
def manual_open(did: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        d = c.execute("SELECT * FROM doors WHERE id=?", (did,)).fetchone()
    if not d:
        raise HTTPException(404, "Door not found")
    r = open_door(dict(d), f"Opened by {user['username']}", None, "manual", wait=True)
    if not r.get("ok"):
        raise HTTPException(502, r.get("result", "Could not open the door"))
    return {"ok": True, "result": r["result"]}


# =============================================================================
# Server-side cameras (CCTV / IP / USB)
# =============================================================================
def _source(url: str):
    u = (url or "").strip()
    if u.lower().startswith("usb:"):
        u = u[4:]
    return int(u) if u.isdigit() else u


def mask_url(url: str):
    try:
        if "://" in url and "@" in url.split("://", 1)[1].split("/", 1)[0]:
            scheme, rest = url.split("://", 1)
            cred, host = rest.split("@", 1)
            user = cred.split(":", 1)[0]
            return f"{scheme}://{user}:****@{host}" if ":" in cred else url
    except Exception:
        pass
    return url


COLORS = {"granted": (94, 197, 34), "denied": (68, 68, 239), "unknown": (11, 158, 245), "spoof": (60, 18, 190),
          "verifying": (241, 102, 99), "challenge": (246, 92, 139), "too_far": (184, 163, 148)}


def annotate(frame, faces):
    out = frame.copy()
    for f in faces:
        x, y, w, h = [int(v) for v in f["box"]]
        col = COLORS.get(f["status"], (200, 200, 200))
        cv2.rectangle(out, (x, y), (x + w, y + h), col, 2)
        label = {"too_far": "Move closer", "verifying": "Checking...", "challenge": f.get("prompt") or "Turn head",
                 "spoof": "FAKE FACE"}.get(f["status"], f.get("name") or "")
        if label:
            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1)
            cv2.rectangle(out, (x, max(0, y - th - 10)), (x + tw + 8, y), col, -1)
            cv2.putText(out, label, (x + 4, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return out


class CamWorker(threading.Thread):
    def __init__(self, cam: dict):
        super().__init__(daemon=True, name=f"aurascan-cam-{cam['id']}")
        self.cam = cam
        self.stop_evt = threading.Event()
        self.status, self.error = "starting", ""
        self.jpeg, self.last_frame_t, self.proc_fps, self.faces = None, 0.0, 0.0, 0
        self.recent = []      # last recognitions for the UI
        self.width = self.height = 0

    def stop(self):
        self.stop_evt.set()

    def run(self):
        backoff = 2
        while not self.stop_evt.is_set():
            src = _source(self.cam["url"])
            cap = cv2.VideoCapture(src)
            try:
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            except Exception:
                pass
            if not cap.isOpened():
                self.status, self.error = "offline", "Cannot connect. Check the address, user name, password and that the camera is on the same network."
                cap.release()
                self.stop_evt.wait(backoff)
                backoff = min(backoff * 2, 30)
                continue
            backoff = 2
            self.status, self.error = "live", ""
            is_file = isinstance(src, str) and not src.lower().startswith(("rtsp", "http", "rtmp", "udp", "tcp"))
            src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
            interval = 1.0 / max(0.5, float(self.cam.get("fps") or 4))
            last_proc, n, t0 = 0.0, 0, time.time()
            while not self.stop_evt.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    if is_file:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        continue
                    self.status, self.error = "reconnecting", "The video stream stopped. Reconnecting..."
                    break
                if is_file:
                    time.sleep(1.0 / min(src_fps, 30))
                now = time.time()
                if now - last_proc < interval:
                    continue
                last_proc = now
                h, w = frame.shape[:2]
                sc = min(1.0, 960 / w)
                small = cv2.resize(frame, (int(w * sc), int(h * sc))) if sc < 1 else frame
                self.height, self.width = small.shape[:2]
                try:
                    res = core.process_frame(small, self.cam.get("checkpoint") or self.cam["name"], log=True, source="camera")
                except Exception as e:
                    self.error = f"Recognition error: {e}"
                    continue
                self.faces = len(res["faces"])
                for f in res["faces"]:
                    if f.get("logged"):
                        key = (f.get("name"), f["status"], f.get("action"))
                        if self.recent and (self.recent[0]["name"], self.recent[0]["status"], self.recent[0]["action"]) == key \
                                and now - self.recent[0].get("_t", 0) < 60:
                            self.recent[0]["ts"], self.recent[0]["_t"] = core.now_iso()[11:19], now
                            continue
                        self.recent.insert(0, {"name": f.get("name"), "status": f["status"], "action": f.get("action"),
                                               "ts": core.now_iso()[11:19], "impersonated": f.get("impersonated"), "_t": now})
                del self.recent[12:]
                self.jpeg = cv2.imencode(".jpg", annotate(small, res["faces"]), [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()
                self.last_frame_t = now
                n += 1
                if now - t0 >= 2:
                    self.proc_fps, n, t0 = n / (now - t0), 0, now
            cap.release()
        self.status = "stopped"


_workers = {}
_wlock = threading.Lock()


def start_camera(cam: dict):
    with _wlock:
        old = _workers.pop(cam["id"], None)
        if old:
            old.stop()
        if cam.get("enabled"):
            w = CamWorker(cam)
            _workers[cam["id"]] = w
            w.start()


def stop_camera(cid):
    with _wlock:
        w = _workers.pop(cid, None)
    if w:
        w.stop()


def start_all():
    with core.db() as c:
        cams = [dict(r) for r in c.execute("SELECT * FROM cameras WHERE enabled=1")]
    for cam in cams:
        start_camera(cam)


class CameraIn(BaseModel):
    name: str
    url: str
    checkpoint: str = ""
    enabled: bool = True
    fps: float = 4


def _cam_out(r):
    r = dict(r)
    w = _workers.get(r["id"])
    r["url"] = mask_url(r["url"])
    r["enabled"] = bool(r["enabled"])
    r["status"] = (w.status if w else "stopped") if r["enabled"] else "disabled"
    r["error"] = w.error if w else ""
    r["proc_fps"] = round(w.proc_fps, 1) if w else 0
    r["faces"] = w.faces if w else 0
    r["recent"] = w.recent[:6] if w else []
    r["stale"] = bool(w and w.last_frame_t and time.time() - w.last_frame_t > 10)
    return r


@router.get("/api/cameras")
def list_cameras(user=Depends(core.current_user)):
    with core.db() as c:
        return [_cam_out(r) for r in c.execute("SELECT * FROM cameras ORDER BY name")]


def _cam_save(b: CameraIn, cid=None):
    if not b.name.strip() or not b.url.strip():
        raise HTTPException(400, "Enter a name and the camera address")
    with core.db() as c:
        url = b.url.strip()
        if cid and "****" in url:
            old = c.execute("SELECT url FROM cameras WHERE id=?", (cid,)).fetchone()
            url = old["url"] if old else url
        vals = (b.name.strip(), url, b.checkpoint.strip(), int(b.enabled), max(0.5, min(b.fps, 15)))
        if cid:
            c.execute("UPDATE cameras SET name=?,url=?,checkpoint=?,enabled=?,fps=? WHERE id=?", vals + (cid,))
        else:
            cid = c.execute("INSERT INTO cameras(name,url,checkpoint,enabled,fps,created_at) VALUES(?,?,?,?,?,?)",
                            vals + (core.now_iso(),)).lastrowid
        cam = dict(c.execute("SELECT * FROM cameras WHERE id=?", (cid,)).fetchone())
    start_camera(cam) if cam["enabled"] else stop_camera(cid)
    return {"id": cid}


@router.post("/api/cameras")
def add_camera(b: CameraIn, user=Depends(core.admin_only)):
    return _cam_save(b)


@router.put("/api/cameras/{cid}")
def edit_camera(cid: int, b: CameraIn, user=Depends(core.admin_only)):
    return _cam_save(b, cid)


@router.delete("/api/cameras/{cid}")
def del_camera(cid: int, user=Depends(core.admin_only)):
    stop_camera(cid)
    with core.db() as c:
        c.execute("DELETE FROM cameras WHERE id=?", (cid,))
    return {"ok": True}


class CamTest(BaseModel):
    url: str
    camera_id: Optional[int] = None


@router.post("/api/cameras/test")
def test_camera(b: CamTest, user=Depends(core.admin_only)):
    url = b.url.strip()
    if "****" in url and b.camera_id:
        with core.db() as c:
            r = c.execute("SELECT url FROM cameras WHERE id=?", (b.camera_id,)).fetchone()
            url = r["url"] if r else url
    out = {}

    def grab():
        cap = cv2.VideoCapture(_source(url))
        ok, frame = (cap.read() if cap.isOpened() else (False, None))
        cap.release()
        out["frame"] = frame if ok else None
    t = threading.Thread(target=grab, daemon=True)
    t.start()
    t.join(15)
    f = out.get("frame")
    if f is None:
        raise HTTPException(400, "Could not get a picture from this camera. Check the address, user name and password, "
                                 "and that this computer is on the same network as the camera.")
    h, w = f.shape[:2]
    sc = min(1.0, 640 / w)
    f = cv2.resize(f, (int(w * sc), int(h * sc)))
    faces = len(core.engine.detect(f))
    return {"ok": True, "width": w, "height": h, "faces": faces,
            "image": "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", f)[1]).decode()}


@router.get("/api/cameras/{cid}/preview.jpg")
def camera_preview(cid: int, user=Depends(core.current_user)):
    w = _workers.get(cid)
    if not w or not w.jpeg:
        raise HTTPException(404, "No picture yet")
    return Response(w.jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


# =============================================================================
# Emergency roll call
# =============================================================================
def active_rollcall():
    with core.db() as c:
        r = c.execute("SELECT * FROM rollcalls WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
    return dict(r) if r else None


ONSITE_HOOKS = []         # hook() -> [{"id","name","person_code","role","group_name","check_in"}] e.g. visitors on site
ROLLCALL_EXCLUDE = []     # hook() -> set of person ids not expected on site (e.g. on approved leave)


def _onsite_extra():
    out = []
    for h in ONSITE_HOOKS:
        try:
            out += list(h())
        except Exception as e:
            print("[AuraScan] onsite hook error:", e)
    return out


def on_site_ids():
    day = core.now_iso()[:10]
    with core.db() as c:
        ids = [r[0] for r in c.execute(
            "SELECT a.person_id FROM attendance a JOIN people p ON p.id=a.person_id "
            "WHERE a.day=? AND a.check_in IS NOT NULL AND (a.check_out IS NULL OR a.check_out='') AND p.active=1", (day,))]
    return ids + [x["id"] for x in _onsite_extra() if x["id"] not in ids]


ROLLCALL_HOOKS = []   # phase B: SMS / WhatsApp when a roll call starts


class RollcallIn(BaseModel):
    title: str = "Emergency roll call"
    scope: str = "onsite"     # onsite | all


@router.get("/api/onsite")
def onsite(user=Depends(core.current_user)):
    ids = on_site_ids()
    if not ids:
        return {"count": 0, "people": []}
    with core.db() as c:
        q = ",".join("?" * len(ids))
        rows = [dict(r) for r in c.execute(
            f"SELECT p.id,p.name,p.person_code,p.role,p.group_name,a.check_in FROM people p JOIN attendance a "
            f"ON a.person_id=p.id AND a.day=? WHERE p.id IN ({q}) ORDER BY p.group_name,p.name", (core.now_iso()[:10], *ids))]
    have = {r["id"] for r in rows}
    rows += [x for x in _onsite_extra() if x["id"] not in have]
    return {"count": len(rows), "people": rows}


@router.post("/api/rollcall/start")
def rollcall_start(b: RollcallIn, user=Depends(pro.staff_only)):
    if active_rollcall():
        raise HTTPException(400, "A roll call is already running")
    with core.db() as c:
        if b.scope == "all":
            ids = [r[0] for r in c.execute("SELECT id FROM people WHERE active=1")]
            away = set()
            for h in ROLLCALL_EXCLUDE:
                try:
                    away |= set(h())
                except Exception as e:
                    print("[AuraScan] roll call exclude error:", e)
            ids = [i for i in ids if i not in away]
        else:
            ids = on_site_ids()
        rid = c.execute("INSERT INTO rollcalls(title,scope,started_at,started_by) VALUES(?,?,?,?)",
                        (b.title or "Emergency roll call", b.scope, core.now_iso(), user["username"])).lastrowid
        c.executemany("INSERT OR IGNORE INTO rollcall_marks(rollcall_id,person_id,status) VALUES(?,?,'missing')",
                      [(rid, i) for i in ids])
        c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                  (None, f"{b.title} started by {user['username']}", "rollcall", None, "Roll call", None, core.now_iso()))
    for h in ROLLCALL_HOOKS:
        try:
            h(rid, len(ids))
        except Exception as e:
            print("[AuraScan] roll call hook error:", e)
    return {"id": rid, "expected": len(ids)}


def _rollcall_detail(rid):
    with core.db() as c:
        rc = c.execute("SELECT * FROM rollcalls WHERE id=?", (rid,)).fetchone()
        if not rc:
            raise HTTPException(404, "Roll call not found")
        rows = [dict(r) for r in c.execute(
            "SELECT m.person_id, m.status, m.method, m.marked_at, m.marked_by, p.name, p.person_code, p.role, p.group_name, p.phone, "
            "(SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS thumb_face_id "
            "FROM rollcall_marks m JOIN people p ON p.id=m.person_id WHERE m.rollcall_id=? ORDER BY p.group_name, p.name", (rid,))]
    safe = sum(1 for r in rows if r["status"] == "safe")
    return {**dict(rc), "people": rows, "expected": len(rows), "safe": safe, "missing": len(rows) - safe}


@router.get("/api/rollcall")
def rollcall_list(user=Depends(core.current_user)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT r.*, (SELECT COUNT(*) FROM rollcall_marks m WHERE m.rollcall_id=r.id) expected, "
            "(SELECT COUNT(*) FROM rollcall_marks m WHERE m.rollcall_id=r.id AND m.status='safe') safe "
            "FROM rollcalls r ORDER BY id DESC LIMIT 50")]
    return {"active": active_rollcall(), "history": rows}


@router.get("/api/rollcall/{rid}")
def rollcall_get(rid: int, user=Depends(core.current_user)):
    return _rollcall_detail(rid)


class MarkIn(BaseModel):
    person_id: int
    status: str = "safe"


@router.post("/api/rollcall/{rid}/mark")
def rollcall_mark(rid: int, b: MarkIn, user=Depends(pro.staff_only)):
    if b.status not in ("safe", "missing"):
        raise HTTPException(400, "Status must be safe or missing")
    with core.db() as c:
        rc = c.execute("SELECT ended_at FROM rollcalls WHERE id=?", (rid,)).fetchone()
        if not rc or rc["ended_at"]:
            raise HTTPException(400, "This roll call has ended")
        c.execute("INSERT INTO rollcall_marks(rollcall_id,person_id,status,method,marked_at,marked_by) VALUES(?,?,?,?,?,?) "
                  "ON CONFLICT(rollcall_id,person_id) DO UPDATE SET status=excluded.status, method=excluded.method, "
                  "marked_at=excluded.marked_at, marked_by=excluded.marked_by",
                  (rid, b.person_id, b.status, "manual", core.now_iso(), user["username"]))
    return {"ok": True}


def _mark_safe_by_face(rid, pid, by="face scan"):
    with core.db() as c:
        cur = c.execute("UPDATE rollcall_marks SET status='safe', method='face', marked_at=?, marked_by=? "
                        "WHERE rollcall_id=? AND person_id=? AND status!='safe'", (core.now_iso(), by, rid, pid))
        if cur.rowcount == 0 and not c.execute("SELECT 1 FROM rollcall_marks WHERE rollcall_id=? AND person_id=?", (rid, pid)).fetchone():
            # not on the expected list (e.g. arrived without checking in): add as safe so nobody is lost
            c.execute("INSERT INTO rollcall_marks(rollcall_id,person_id,status,method,marked_at,marked_by) VALUES(?,?,?,?,?,?)",
                      (rid, pid, "safe", "face", core.now_iso(), by))
            return True
        return cur.rowcount > 0


class ScanIn(BaseModel):
    image: str


@router.post("/api/rollcall/{rid}/scan")
def rollcall_scan(rid: int, b: ScanIn, user=Depends(pro.staff_only)):
    rc = active_rollcall()
    if not rc or rc["id"] != rid:
        raise HTTPException(400, "This roll call has ended")
    img = core.decode_data_url(b.image)
    thr = float(core.setting("match_threshold"))
    found = []
    for face in core.engine.detect(img):
        if min(face[2], face[3]) < 40:
            continue
        feat, _ = core.engine.embed(img, face)
        pid, score = core.engine.match(feat)
        item = {"box": [float(v) for v in face[:4]]}
        if pid is not None and score >= thr:
            p = core.engine.people.get(pid, {})
            new = _mark_safe_by_face(rid, pid, user["username"])
            item.update(person_id=pid, name=p.get("name"), group=p.get("group_name"), new=new, status="safe")
        else:
            item.update(status="unknown", name="Unknown")
        found.append(item)
    return {"width": img.shape[1], "height": img.shape[0], "faces": found}


@router.post("/api/rollcall/{rid}/end")
def rollcall_end(rid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("UPDATE rollcalls SET ended_at=? WHERE id=? AND ended_at IS NULL", (core.now_iso(), rid))
    d = _rollcall_detail(rid)
    with core.db() as c:
        c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                  (None, f"Roll call ended: {d['safe']}/{d['expected']} safe, {d['missing']} missing", "rollcall", None, "Roll call", None, core.now_iso()))
    return d


@router.get("/api/rollcall/{rid}/export")
def rollcall_export(rid: int, fmt: str = "pdf", user=Depends(core.current_user)):
    d = _rollcall_detail(rid)
    org = core.setting("org_name")
    if fmt == "csv":
        import csv
        import io
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Status", "Name", "ID number", "Role", "Group", "Phone", "Marked at", "How", "By"])
        for p in sorted(d["people"], key=lambda r: (r["status"] != "missing", r["group_name"] or "", r["name"])):
            w.writerow([p["status"].upper(), p["name"], p["person_code"], p["role"], p["group_name"], p["phone"],
                        p["marked_at"] or "", p["method"] or "", p["marked_by"] or ""])
        return Response("\ufeff" + buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="rollcall-{rid}.csv"'})
    from fpdf import FPDF
    L = pro._latin
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(True, 14)
    pdf.add_page()
    pdf.set_fill_color(190, 18, 60)
    pdf.rect(0, 0, pdf.w, 3, "F")
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 9, L(f"{org}  |  {d['title']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(0, 6, L(f"Started {d['started_at']} by {d['started_by']}" + (f"  |  ended {d['ended_at']}" if d["ended_at"] else "  |  STILL RUNNING")),
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_text_color(22, 128, 61)
    pdf.cell(60, 9, L(f"Safe: {d['safe']}"))
    pdf.set_text_color(190, 18, 60)
    pdf.cell(60, 9, L(f"Missing: {d['missing']}"))
    pdf.set_text_color(40, 40, 40)
    pdf.cell(0, 9, L(f"Expected: {d['expected']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for title, st in (("MISSING (not yet accounted for)", "missing"), ("Safe", "safe")):
        rows = [p for p in d["people"] if p["status"] == st]
        if not rows:
            continue
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_text_color(190, 18, 60) if st == "missing" else pdf.set_text_color(22, 128, 61)
        pdf.cell(0, 8, L(f"{title}: {len(rows)}"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(30, 30, 30)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_fill_color(244, 246, 251)
        for h, wd in (("Name", 58), ("ID", 26), ("Group", 34), ("Phone", 30), ("Marked", 38)):
            pdf.cell(wd, 7, h, border=0, fill=True)
        pdf.ln(7)
        pdf.set_font("Helvetica", "", 9)
        for p in rows:
            for v, wd in ((p["name"], 58), (p["person_code"], 26), (p["group_name"], 34), (p["phone"], 30),
                          ((p["marked_at"] or "")[11:19] + (f" {p['method']}" if p["method"] else ""), 38)):
                pdf.cell(wd, 6, L(str(v or ""))[:34])
            pdf.ln(6)
        pdf.ln(3)
    return Response(bytes(pdf.output()), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="rollcall-{rid}.pdf"'})


# =============================================================================
# Hooks: passages, assembly-point auto-marking, exam verification
# =============================================================================
def passage_hook(ctx):
    if ctx["type"] != "granted":
        return
    cp = checkpoint_map().get((ctx["camera"] or "").strip().lower()) or {}
    with core.db() as c:
        c.execute("INSERT INTO passages(person_id,name,checkpoint,kind,direction,action,ts) VALUES(?,?,?,?,?,?,?)",
                  (ctx["person_id"], ctx["person"].get("name"), ctx["camera"], cp.get("kind", "gate"),
                   cp.get("direction", "both"), ctx.get("action"), core.now_iso()))


def assembly_filter(item, ctx):
    """During a roll call, anyone recognised by any camera at an 'assembly' check-point is marked safe."""
    if item.get("status") != "granted" or not item.get("person_id"):
        return
    cp = checkpoint_map().get((ctx["camera"] or "").strip().lower())
    if not cp or cp["kind"] != "assembly":
        return
    rc = active_rollcall()
    if rc and _mark_safe_by_face(rc["id"], item["person_id"], f"camera {ctx['camera']}"):
        item["rollcall"] = "marked safe"


def exam_filter(item, ctx):
    """Exam rooms (and any 'exam' check-point): show the enrolled photo next to the live face."""
    if not item.get("person_id"):
        return
    cp = checkpoint_map().get((ctx["camera"] or "").strip().lower())
    if cp and cp["kind"] == "exam":
        item["verify"] = {"face_id": _thumb_face(item["person_id"]), "checkpoint": cp["name"]}


core.CHECKPOINT_RULE[0] = checkpoint_rule
core.EVENT_HOOKS.append(passage_hook)
core.ITEM_FILTERS.extend([door_filter, assembly_filter, exam_filter])
core.app.include_router(router)


@core.app.on_event("startup")
def _ops_startup():
    init_db()
    threading.Thread(target=start_all, daemon=True, name="aurascan-cams-start").start()
