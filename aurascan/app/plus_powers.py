"""AuraScan 3.5: the Organisation Brain gets precise locations and "supernatural powers".

PRECISE LOCATION
  Every check-point, camera, face terminal, gate tablet and door can be given an exact place once:
  building, floor, room, a note and a map pin (latitude / longitude, e.g. from the phone's GPS while
  standing at the gate).  Cameras / terminals / tablets without their own pin inherit the pin of their
  check-point.  Then every sighting of a person, every camera and every message that was triggered by a
  sighting shows WHERE (building > floor > room > check-point > camera, map pin) and WHEN (to the second).

POWERS (all read-only; they never change the organisation's data)
  1 Footsteps     - a person's exact path today: every place, every time, in order.
  2 Time travel   - where everyone was at any minute of a day (the browser scrubs the timeline).
  3 Omnipresence  - where everyone is right now, place by place.
  4 Telepathy     - read the messages (SMS / WhatsApp / e-mail / Instagram / assistant), with exact time,
                    who it was for and the place + time of the sighting that triggered it.
  5 X-ray         - how the database tables, cameras, check-points, doors, devices and outside services are
                    wired together, and where the data is physically stored.
  6 Sixth sense   - impossible journeys (same person in two places too fast), unknown faces, spoof attempts,
                    repeated denials, after-hours visits, people on leave who were seen, blind cameras.
  7 Foresight     - who is likely to be absent or late today, who is overdue now, expected attendance.
  8 Oracle        - ask in plain English or Kiswahili: "where is Amina?", "who is late in Form 2?" ...

Only the new table `places` is added.  Nothing else in the database is changed.
"""
from __future__ import annotations

import math
import re
import time
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app import main as core

router = APIRouter()
TTYPES = ("checkpoint", "camera", "device", "kiosk", "door")
MAX_TIMELINE = 40000


def init_db():
    with core.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS places(
            id INTEGER PRIMARY KEY, ttype TEXT, tkey TEXT, building TEXT DEFAULT '', floor TEXT DEFAULT '',
            room TEXT DEFAULT '', note TEXT DEFAULT '', lat REAL, lon REAL, acc REAL,
            updated_at TEXT, updated_by TEXT, UNIQUE(ttype, tkey))""")


init_db()


@core.app.on_event("startup")
def _powers_startup():
    init_db()


# ---------------------------------------------------------------- helpers
def _tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _today():
    return datetime.now().strftime("%Y-%m-%d")


def _hide(user):
    return user.get("role") == "viewer"


def _staff(user):
    return user.get("role") in ("admin", "operator")


def _initials(name):
    parts = [p for p in re.split(r"\s+", (name or "").strip()) if p]
    return "".join(p[0].upper() + "." for p in parts[:3]) or "?"


def _mask_phone(p):
    p = str(p or "")
    return p[:-4] + "****" if len(p) > 6 else ("****" if p else "")


def _hms(ts):
    return (ts or "")[11:19]


def _sec(ts):
    try:
        h, m, s = (ts or "")[11:19].split(":")
        return int(h) * 3600 + int(m) * 60 + int(s)
    except Exception:
        return None


def _dist_m(a, b):
    if a.get("lat") is None or b.get("lat") is None:
        return None
    R = 6371000.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(h)))


def _cam_kind(url):
    u = str(url or "").strip().lower()
    if u.isdigit():
        return "USB / built-in camera on this computer"
    if ":4747" in u:
        return "Phone camera (DroidCam)"
    if u.startswith("rtsp"):
        return "IP camera (RTSP stream)"
    if u.startswith("http"):
        return "IP / web camera (HTTP stream)"
    return "Camera"


def _host(url):
    u = str(url or "")
    if "://" not in u:
        return u if not u.isdigit() else f"USB #{u}"
    rest = u.split("://", 1)[1]
    hp = rest.split("/", 1)[0].split("@")[-1]
    return hp


def _workers():
    try:
        from app import plus_ops
        return plus_ops._workers
    except Exception:
        return {}


def _cam_status(cid, enabled):
    if not enabled:
        return {"status": "disabled", "error": "", "stale": False, "fps": 0}
    w = _workers().get(cid)
    if not w:
        return {"status": "stopped", "error": "", "stale": False, "fps": 0}
    stale = bool(getattr(w, "last_frame_t", 0) and time.time() - w.last_frame_t > 10)
    return {"status": getattr(w, "status", "?"), "error": getattr(w, "error", "") or "", "stale": stale,
            "fps": round(getattr(w, "proc_fps", 0) or 0, 1)}


# ---------------------------------------------------------------- the locator: names -> exact places
class Loc:
    """Knows every check-point, camera, terminal, tablet and door and the exact place set for each."""

    def __init__(self, c):
        T = _tables(c)
        self.T = T
        self.places = {}
        if "places" in T:
            for r in c.execute("SELECT * FROM places"):
                self.places[(r["ttype"], str(r["tkey"]))] = dict(r)
        self.cps = {}
        if "checkpoints" in T:
            for r in c.execute("SELECT id, name, kind FROM checkpoints"):
                self.cps[(r["name"] or "").lower()] = dict(r)
        self.cams, self.cam_by_name = {}, {}
        if "cameras" in T:
            for r in c.execute("SELECT id, name, url, checkpoint, enabled FROM cameras"):
                d = dict(r)
                self.cams[r["id"]] = d
                self.cam_by_name[(r["name"] or "").lower()] = d
        self.devs = {}
        if "face_devices" in T:
            for r in c.execute("SELECT id, name, brand, host, checkpoint FROM face_devices"):
                self.devs[r["id"]] = dict(r)
        self.kiosks = {}
        if "kiosks" in T:
            for r in c.execute("SELECT id, name, checkpoint, last_seen, last_ip, battery FROM kiosks"):
                self.kiosks[r["id"]] = dict(r)
        self.doors = {}
        if "doors" in T:
            for r in c.execute("SELECT id, name, kind, checkpoints, enabled FROM doors"):
                self.doors[r["id"]] = dict(r)

    # --- raw place of one thing
    def place(self, ttype, key):
        return self.places.get((ttype, str(key)))

    def _merge(self, out, p, src):
        if not p:
            return
        for k in ("building", "floor", "room", "note"):
            if p.get(k) and not out.get(k):
                out[k] = p[k]
        if p.get("lat") is not None and out.get("lat") is None:
            out["lat"], out["lon"], out["acc"] = p["lat"], p["lon"], p.get("acc")
            out["pin_from"] = src

    def _finish(self, out):
        bits = [out.get("building"), (f"Floor {out['floor']}" if out.get("floor") and not str(out["floor"]).lower().startswith(("floor", "ground", "g", "basement")) else out.get("floor")),
                out.get("room")]
        at = out.get("checkpoint") or ""
        dev = out.get("device_label") or ""
        parts = []
        for x in [str(b) for b in bits if b] + [at, dev]:
            if x and not any(x.lower() == y.lower() or x.lower().split(" (")[0] == y.lower() for y in parts):
                parts.append(x)
        where = " › ".join(str(b) for b in bits if b)
        text = " › ".join(parts) or "Unknown place"
        out["text"] = text
        out["exact"] = bool(where or out.get("lat") is not None)
        out["map"] = out.get("lat") is not None
        return out

    def checkpoint(self, name):
        cp = self.cps.get((name or "").lower())
        out = {"checkpoint": cp["name"] if cp else (name or ""), "node": f"C:{cp['id']}" if cp else None, "kind": cp["kind"] if cp else ""}
        if cp:
            self._merge(out, self.place("checkpoint", cp["id"]), "check-point")
        return self._finish(out)

    def camera(self, cid):
        cam = self.cams.get(cid)
        if not cam:
            return self._finish({"device_label": "Camera"})
        out = {"camera": cam["name"], "device_label": f"{cam['name']} (camera)", "node": f"V:{cam['id']}"}
        self._merge(out, self.place("camera", cam["id"]), "camera")
        cp = self.cps.get((cam["checkpoint"] or "").lower())
        out["checkpoint"] = cp["name"] if cp else (cam["checkpoint"] or "")
        if cp:
            out["checkpoint_node"] = f"C:{cp['id']}"
            self._merge(out, self.place("checkpoint", cp["id"]), "check-point")
        return self._finish(out)

    def device(self, did):
        d = self.devs.get(did)
        if not d:
            return self._finish({"device_label": "Face terminal"})
        out = {"device_label": f"{d['name'] or 'Terminal'} (face terminal)", "node": f"F:{did}"}
        self._merge(out, self.place("device", did), "terminal")
        cp = self.cps.get((d["checkpoint"] or "").lower())
        out["checkpoint"] = cp["name"] if cp else (d["checkpoint"] or "")
        if cp:
            out["checkpoint_node"] = f"C:{cp['id']}"
            self._merge(out, self.place("checkpoint", cp["id"]), "check-point")
        return self._finish(out)

    def kiosk(self, kid):
        k = self.kiosks.get(kid)
        if not k:
            return self._finish({"device_label": "Gate tablet"})
        out = {"device_label": f"{k['name'] or 'Tablet'} (gate tablet)", "node": f"K:{kid}"}
        self._merge(out, self.place("kiosk", kid), "tablet")
        cp = self.cps.get((k["checkpoint"] or "").lower())
        out["checkpoint"] = cp["name"] if cp else (k["checkpoint"] or "")
        if cp:
            out["checkpoint_node"] = f"C:{cp['id']}"
            self._merge(out, self.place("checkpoint", cp["id"]), "check-point")
        return self._finish(out)

    def door(self, did):
        d = self.doors.get(did)
        if not d:
            return self._finish({"device_label": "Door"})
        out = {"device_label": f"{d['name']} (door)", "node": f"D:{did}"}
        self._merge(out, self.place("door", did), "door")
        first = [x.strip() for x in (d["checkpoints"] or "").split(",") if x.strip()]
        if first:
            cp = self.cps.get(first[0].lower())
            out["checkpoint"] = cp["name"] if cp else first[0]
            if cp:
                out["checkpoint_node"] = f"C:{cp['id']}"
                self._merge(out, self.place("checkpoint", cp["id"]), "check-point")
        return self._finish(out)

    def by_name(self, name):
        """Events / attendance store a camera OR check-point name."""
        k = (name or "").lower().strip()
        if not k:
            return self._finish({"device_label": "Built-in scanner (browser)", "node": "V:browser"})
        if k in self.cam_by_name:
            return self.camera(self.cam_by_name[k]["id"])
        if k in self.cps:
            return self.checkpoint(name)
        for kid, kk in self.kiosks.items():
            if (kk["name"] or "").lower() == k:
                return self.kiosk(kid)
        return self._finish({"device_label": name, "node": "V:browser"})

    def key(self, loc):
        """A stable "place identity" used to group people by where they are."""
        return (loc.get("checkpoint") or loc.get("device_label") or loc.get("text") or "?").lower()


# ---------------------------------------------------------------- sightings: every trace of every person
def _sightings(c, L: Loc, day: str, pid: Optional[int] = None, limit=MAX_TIMELINE):
    T = L.T
    out = []
    w_pid = " AND person_id=?" if pid else " AND person_id IS NOT NULL"
    a = (f"{day}%",) + ((pid,) if pid else ())
    for r in c.execute(f"SELECT id, person_id, type, camera, ts, snapshot, confidence FROM events WHERE ts LIKE ?{w_pid} ORDER BY ts LIMIT ?", a + (limit,)):
        t = (r["type"] or "").lower()
        what = {"present": "Recognised", "late": "Recognised (late)", "granted": "Access granted", "denied": "Access denied",
                "back_in": "Came back in", "out": "Went out", "in": "Came in", "spoof": "Spoof attempt blocked",
                "login_success": "Signed in with face", "signup": "Registered", "door_open": "Door opened"}.get(t, (r["type"] or "seen").replace("_", " ").capitalize())
        out.append({"ts": r["ts"], "pid": r["person_id"], "what": what, "type": t, "k": "bad" if t in ("denied", "spoof", "watchlist") else "ok",
                    "loc": L.by_name(r["camera"]), "src": f"events #{r['id']}", "ref": f"EV:{r['id']}", "snap": bool(r["snapshot"]),
                    "conf": round(r["confidence"], 2) if r["confidence"] else None})
    if "passages" in T:
        for r in c.execute(f"SELECT id, person_id, checkpoint, action, direction, ts FROM passages WHERE ts LIKE ?{w_pid} ORDER BY ts LIMIT ?", a + (limit,)):
            act = r["action"] or "passage"
            d = (r["direction"] or "").lower()
            what = "Denied at the gate" if act == "denied" else ("Went in" if d == "in" else "Went out" if d == "out" else "Passed")
            out.append({"ts": r["ts"], "pid": r["person_id"], "what": what, "type": "out" if d == "out" else act, "k": "bad" if act == "denied" else "ok",
                        "loc": L.checkpoint(r["checkpoint"]), "src": f"passages #{r['id']}", "ref": f"PS:{r['id']}"})
    if "device_punches" in T:
        for r in c.execute(f"SELECT id, device_id, person_id, result, direction, method, ts FROM device_punches WHERE ts LIKE ?{w_pid} ORDER BY ts LIMIT ?", a + (limit,)):
            bad = (r["result"] or "").lower() in ("denied", "unknown", "fail")
            d = (r["direction"] or "").lower()
            out.append({"ts": r["ts"], "pid": r["person_id"], "what": ("Denied by terminal" if bad else "Terminal " + ({"in": "check-in", "out": "check-out"}.get(d, "punch"))),
                        "type": "out" if d == "out" else "terminal", "k": "bad" if bad else "ok", "loc": L.device(r["device_id"]),
                        "src": f"device_punches #{r['id']}", "ref": f"DP:{r['id']}", "method": r["method"]})
    for r in c.execute(f"SELECT id, person_id, check_in, check_out, camera, late FROM attendance WHERE day=?{w_pid} LIMIT ?", (day,) + ((pid,) if pid else ()) + (limit,)):
        if r["check_in"]:
            out.append({"ts": r["check_in"], "pid": r["person_id"], "what": "Arrived" + (" (late)" if r["late"] else ""), "type": "arrive",
                        "k": "ok", "loc": L.by_name(r["camera"]), "src": f"attendance #{r['id']}", "ref": f"AT:{r['id']}", "att": True})
        if r["check_out"]:
            out.append({"ts": r["check_out"], "pid": r["person_id"], "what": "Left for the day", "type": "out", "k": "ok",
                        "loc": L.by_name(r["camera"]), "src": f"attendance #{r['id']}", "ref": f"AT:{r['id']}", "att": True})
    if "lesson_attendance" in T and "lessons" in T:
        for r in c.execute(f"""SELECT la.id, la.person_id, la.ts, l.subject, l.checkpoint FROM lesson_attendance la JOIN lessons l ON l.id=la.lesson_id
                               WHERE la.day=?{w_pid.replace('person_id', 'la.person_id')} LIMIT ?""", (day,) + ((pid,) if pid else ()) + (limit,)):
            if r["ts"]:
                out.append({"ts": r["ts"] if len(r["ts"] or "") > 10 else f"{day} {r['ts']}", "pid": r["person_id"], "what": f"In lesson: {r['subject']}",
                            "type": "lesson", "k": "ok", "loc": L.checkpoint(r["checkpoint"]), "src": f"lesson_attendance #{r['id']}", "ref": None})
    if "exam_checks" in T and "exams" in T:
        for r in c.execute(f"""SELECT x.id, x.person_id, x.ts, x.result, e.name, e.checkpoint FROM exam_checks x JOIN exams e ON e.id=x.exam_id
                               WHERE x.ts LIKE ?{w_pid.replace('person_id', 'x.person_id')} LIMIT ?""", a + (limit,)):
            out.append({"ts": r["ts"], "pid": r["person_id"], "what": f"Exam check: {r['name']} ({r['result']})", "type": "exam",
                        "k": "ok" if (r["result"] or "") in ("ok", "allowed", "pass") else "bad", "loc": L.checkpoint(r["checkpoint"]),
                        "src": f"exam_checks #{r['id']}", "ref": None})
    if "pickups" in T:
        for r in c.execute(f"SELECT id, child_id, adult_name, method, ts FROM pickups WHERE ts LIKE ?{' AND child_id=?' if pid else ''} LIMIT ?", a + (limit,)):
            out.append({"ts": r["ts"], "pid": r["child_id"], "what": f"Picked up by {r['adult_name'] or 'an adult'}", "type": "out", "k": "ok",
                        "loc": L._finish({"device_label": "Pick-up desk"}), "src": f"pickups #{r['id']}", "ref": None})
    # drop attendance rows that just repeat a real sighting (same place within 3 minutes)
    real = [s for s in out if not s.get("att")]
    keep = []
    for s in out:
        if s.get("att"):
            t0 = _sec(s["ts"])
            if any(x["pid"] == s["pid"] and L.key(x["loc"]) == L.key(s["loc"]) and t0 is not None and _sec(x["ts"]) is not None
                   and abs(_sec(x["ts"]) - t0) <= 180 for x in real):
                continue
        keep.append(s)
    keep.sort(key=lambda s: (s["ts"] or "", s["pid"] or 0))
    return keep


def _people(c, ids=None):
    sql = "SELECT id, name, person_code, role, group_name, phone, access_allowed, active FROM people"
    if ids is not None:
        ids = [i for i in ids if i]
        if not ids:
            return {}
        sql += f" WHERE id IN ({','.join('?' * len(ids))})"
        return {r["id"]: dict(r) for r in c.execute(sql, ids)}
    return {r["id"]: dict(r) for r in c.execute(sql + " WHERE COALESCE(active,1)=1")}


def _pname(p, hide):
    if not p:
        return "Unknown"
    return _initials(p["name"]) if hide else p["name"]


def _step_out(s, hide):
    d = {k: v for k, v in s.items() if k not in ("pid", "att")}
    d["t"] = _hms(s["ts"])
    if hide:
        d.pop("snap", None)
    return d


# ---------------------------------------------------------------- 1. footsteps
def footsteps(user, pid: int, day: str):
    with core.db() as c:
        L = Loc(c)
        p = _people(c, [pid]).get(pid)
        if not p:
            raise HTTPException(404, "Person not found")
        steps = _sightings(c, L, day, pid)
    hide = _hide(user)
    st = [_step_out(s, hide) for s in steps]
    places = []
    for s in steps:
        k = L.key(s["loc"])
        if not places or places[-1]["key"] != k:
            places.append({"key": k, "loc": s["loc"], "from": _hms(s["ts"]), "to": _hms(s["ts"])})
        else:
            places[-1]["to"] = _hms(s["ts"])
    dist = 0.0
    for a, b in zip(places, places[1:]):
        d = _dist_m(a["loc"], b["loc"])
        dist += d or 0
    return {"person": {"id": pid, "name": _pname(p, hide), "code": None if hide else p["person_code"], "role": p["role"], "group": p["group_name"]},
            "day": day, "steps": st, "places": places, "walked_m": round(dist), "last": st[-1] if st else None}


# ---------------------------------------------------------------- 2/3. timeline (time travel) + omnipresence
def timeline(user, day: str):
    hide = _hide(user)
    with core.db() as c:
        L = Loc(c)
        steps = _sightings(c, L, day)
        P = _people(c, {s["pid"] for s in steps})
        total = c.execute("SELECT COUNT(*) FROM people WHERE COALESCE(active,1)=1").fetchone()[0]
    pidx, places, rows = {}, [], []
    for s in steps:
        k = L.key(s["loc"])
        if k not in pidx:
            pidx[k] = len(places)
            places.append({"key": k, **{x: s["loc"].get(x) for x in ("text", "checkpoint", "building", "floor", "room", "lat", "lon", "node", "checkpoint_node", "map")}})
        sec = _sec(s["ts"])
        if sec is None:
            continue
        rows.append([sec, s["pid"], -1 if s["type"] == "out" else pidx[k], 1 if s["k"] == "bad" else 0])
    people = {pid: [_pname(p, hide), p["group_name"] or p["role"] or ""] for pid, p in P.items()}
    return {"day": day, "now": _sec(core.now_iso()) if day == _today() else 86399, "places": places, "people": people,
            "steps": rows, "total_people": total}


# ---------------------------------------------------------------- 4. telepathy (messages)
def _trigger(c, L, pid, ts):
    """The sighting that caused an automatic message (closest before it, within 15 minutes)."""
    if not pid or not ts:
        return None
    day = ts[:10]
    best = None
    t0 = _sec(ts)
    for s in _sightings(c, L, day, pid):
        st = _sec(s["ts"])
        if st is not None and t0 is not None and 0 <= t0 - st <= 900:
            best = s
    return best


def _msg_rows(c, T, limit=60, channel=None, pid=None):
    out = []
    if "messages" in T and channel in (None, "sms", "whatsapp", "email"):
        sql, a = "SELECT * FROM messages WHERE 1=1", []
        if channel:
            sql += " AND LOWER(COALESCE(channel,'sms'))=?"; a.append(channel)
        if pid:
            sql += " AND person_id=?"; a.append(pid)
        for r in c.execute(sql + " ORDER BY id DESC LIMIT ?", a + [limit]):
            out.append({"ref": f"MSG:{r['id']}", "ts": r["ts"], "channel": (r["channel"] or "sms").lower(), "dir": "out", "kind": r["kind"] or "",
                        "pid": r["person_id"], "to": r["to_number"], "body": r["body"] or "", "status": r["status"] or "", "error": r["error"] or "",
                        "sent_at": r["sent_at"], "cost": r["cost"], "src": f"messages #{r['id']}"})
    if "ig_messages" in T and channel in (None, "instagram") and not pid:
        for r in c.execute("""SELECT m.*, k.username, k.name kname, k.phone kphone FROM ig_messages m LEFT JOIN ig_contacts k ON k.id=m.contact_id
                              ORDER BY m.id DESC LIMIT ?""", (limit,)):
            out.append({"ref": f"IG:{r['id']}", "ts": r["ts"], "channel": "instagram", "dir": r["dir"] or "in", "kind": r["who"] or "dm",
                        "pid": None, "to": ("@" + r["username"]) if r["username"] else (r["kname"] or "Instagram user"), "body": r["text"] or "",
                        "status": r["status"] or "", "error": r["error"] or "", "by": r["by"], "src": f"ig_messages #{r['id']}"})
    if "assistant_log" in T and channel in (None, "assistant") and not pid:
        for r in c.execute("SELECT * FROM assistant_log ORDER BY id DESC LIMIT ?", (limit,)):
            out.append({"ref": f"AS:{r['id']}", "ts": r["ts"], "channel": "assistant", "dir": "in", "kind": (r["channel"] or "").lower(),
                        "pid": None, "to": r["phone"], "who": r["who"], "body": r["question"] or "", "answer": r["answer"] or "",
                        "status": "answered", "src": f"assistant_log #{r['id']}"})
    out.sort(key=lambda m: m["ts"] or "", reverse=True)
    return out[:limit]


def _msg_public(m, P, hide, staff):
    p = P.get(m.get("pid"))
    d = {"ref": m["ref"], "ts": m["ts"], "t": _hms(m["ts"]), "day": (m["ts"] or "")[:10], "channel": m["channel"], "dir": m["dir"],
         "kind": m["kind"], "status": m["status"], "src": m["src"],
         "about": {"id": p["id"], "name": _pname(p, hide), "node": f"P:{p['id']}"} if p else None,
         "to": (_mask_phone(m["to"]) if (hide or not staff) and m["channel"] != "instagram" else m["to"]) or ""}
    if staff:
        d["body"] = m["body"]
        if m.get("answer"):
            d["answer"] = m["answer"]
        if m.get("error"):
            d["error"] = m["error"]
    else:
        d["body"] = None
        d["locked"] = "Only admins and operators can read messages."
    d["preview"] = (m["body"] or "")[:80] if staff else "🔒 message"
    return d


def messages(user, limit=60, channel=None):
    hide, staff = _hide(user), _staff(user)
    with core.db() as c:
        T = _tables(c)
        rows = _msg_rows(c, T, limit, channel)
        P = _people(c, {m["pid"] for m in rows})
    return {"messages": [_msg_public(m, P, hide, staff) for m in rows], "can_read": staff}


def message_detail(user, ref):
    hide, staff = _hide(user), _staff(user)
    kind, _, mid = ref.partition(":")
    with core.db() as c:
        T = _tables(c)
        L = Loc(c)
        row = None
        for m in _msg_rows(c, T, 400):
            if m["ref"] == ref:
                row = m
                break
        if not row and kind == "MSG" and "messages" in T:
            r = c.execute("SELECT * FROM messages WHERE id=?", (int(mid or 0),)).fetchone()
            if r:
                row = {"ref": ref, "ts": r["ts"], "channel": (r["channel"] or "sms").lower(), "dir": "out", "kind": r["kind"] or "", "pid": r["person_id"],
                       "to": r["to_number"], "body": r["body"] or "", "status": r["status"] or "", "error": r["error"] or "", "sent_at": r["sent_at"],
                       "cost": r["cost"], "src": f"messages #{r['id']}"}
        if not row:
            raise HTTPException(404, "Message not found")
        P = _people(c, [row["pid"]])
        trig = _trigger(c, L, row["pid"], row["ts"]) if row["kind"] not in ("broadcast", "absent", "test") else None
    d = _msg_public(row, P, hide, staff)
    d["sent_at"] = row.get("sent_at")
    d["cost"] = row.get("cost") if staff else None
    names = {"sms": "SMS", "whatsapp": "WhatsApp", "email": "E-mail", "instagram": "Instagram DM", "assistant": "Assistant question"}
    d["channel_name"] = names.get(row["channel"], row["channel"])
    if d.get("about"):
        d["title"] = f"{d['channel_name']} about {d['about']['name']}"
    else:
        d["title"] = f"{d['channel_name']} {'from' if row['dir'] == 'in' else 'to'} {d.get('to') or ''}".strip()
    if trig:
        d["location"] = trig["loc"]
        d["trigger"] = {"what": trig["what"], "t": _hms(trig["ts"]), "ts": trig["ts"], "ref": trig.get("ref"), "src": trig["src"]}
        d["where_text"] = f"Sent because of: {trig['what']} at {trig['loc']['text']} at {_hms(trig['ts'])}"
    elif row["channel"] == "instagram":
        d["where_text"] = "Came through Instagram. Instagram does not share the sender's location."
    elif row["channel"] == "assistant":
        d["where_text"] = f"Asked through {row['kind'] or 'the assistant'} from {d['to']}. Phones do not share their location."
    elif row["kind"] == "absent":
        d["where_text"] = "Sent because the person was not seen anywhere today."
    else:
        d["where_text"] = "Sent from AuraScan (this computer)."
    return d


# ---------------------------------------------------------------- 5. X-ray: how everything is wired
RELATIONS = [
    # (from_table, column, to_table, meaning)
    ("faces", "person_id", "people", "face prints of"), ("attendance", "person_id", "people", "attendance of"),
    ("events", "person_id", "people", "sightings of"), ("events", "camera", "cameras", "seen by camera"),
    ("events", "camera", "checkpoints", "seen at"), ("passages", "person_id", "people", "gate passes of"),
    ("passages", "checkpoint", "checkpoints", "passed at"), ("cameras", "checkpoint", "checkpoints", "watches"),
    ("doors", "checkpoints", "checkpoints", "opens at"), ("face_devices", "checkpoint", "checkpoints", "stands at"),
    ("kiosks", "checkpoint", "checkpoints", "stands at"), ("device_punches", "device_id", "face_devices", "punched on"),
    ("device_punches", "person_id", "people", "punches of"), ("device_users", "person_id", "people", "enrolled on device"),
    ("device_sync", "device_id", "face_devices", "synced to"), ("device_cmds", "device_id", "face_devices", "commands for"),
    ("messages", "person_id", "people", "messages about"), ("ig_messages", "contact_id", "ig_contacts", "chat with"),
    ("ig_contacts", "phone", "people", "linked parent of"), ("assistant_log", "phone", "people", "questions from"),
    ("shift_assign", "shift_id", "shifts", "uses shift"), ("shift_assign", "target", "people", "shift for"),
    ("leave_requests", "person_id", "people", "leave of"), ("visits", "host_id", "people", "visitor of"),
    ("lessons", "checkpoint", "checkpoints", "held in"), ("lessons", "group_name", "people", "for group"),
    ("lesson_attendance", "lesson_id", "lessons", "attendance in"), ("lesson_attendance", "person_id", "people", "lesson attendance of"),
    ("exams", "checkpoint", "checkpoints", "held in"), ("exam_candidates", "exam_id", "exams", "candidate in"),
    ("exam_candidates", "person_id", "people", "candidate"), ("exam_checks", "exam_id", "exams", "checked into"),
    ("pickup_auth", "child_id", "people", "may pick up"), ("pickups", "child_id", "people", "picked up"),
    ("payments", "person_id", "people", "payment for"), ("rollcall_marks", "rollcall_id", "rollcalls", "mark in"),
    ("rollcall_marks", "person_id", "people", "roll-call of"), ("audit", "username", "users", "actions by"),
    ("places", "tkey", "checkpoints", "exact place of"), ("places", "tkey", "cameras", "exact place of"),
    ("cloud_days", "site_id", "cloud_sites", "days of"), ("oidc_clients", "client_id", "api_keys", "linked app"),
]
GROUP = {"people": "people", "faces": "people", "attendance": "people", "leave_requests": "people", "visits": "people",
         "pickup_auth": "people", "pickups": "people", "pickup_codes": "people", "payments": "people",
         "checkpoints": "access", "passages": "access", "doors": "access", "rollcalls": "access", "rollcall_marks": "access", "places": "access",
         "cameras": "vision", "events": "vision", "face_devices": "vision", "device_punches": "vision", "device_users": "vision",
         "device_cmds": "vision", "device_sync": "vision", "device_user_names": "vision", "kiosks": "vision",
         "messages": "comms", "ig_messages": "comms", "ig_contacts": "comms", "ig_codes": "comms", "ig_code_phone": "comms", "assistant_log": "comms",
         "shifts": "routine", "shift_assign": "routine", "holidays": "routine", "lessons": "routine", "lesson_attendance": "routine",
         "exams": "routine", "exam_candidates": "routine", "exam_checks": "routine"}
NICE = {"people": "People", "faces": "Face prints", "attendance": "Attendance", "events": "Sightings (recognitions)", "passages": "Gate passes",
        "checkpoints": "Check-points", "cameras": "Cameras", "doors": "Doors", "face_devices": "Face terminals", "kiosks": "Gate tablets",
        "device_punches": "Terminal punches", "messages": "Messages (SMS / WhatsApp / e-mail)", "ig_messages": "Instagram messages",
        "ig_contacts": "Instagram contacts", "assistant_log": "Assistant questions", "users": "Sign-in accounts", "settings": "Settings",
        "audit": "Audit trail", "api_keys": "API keys", "oidc_clients": "Face sign-in apps (SSO)", "places": "Exact places (map pins)",
        "lessons": "Lessons", "lesson_attendance": "Lesson attendance", "exams": "Exams", "shifts": "Shifts", "leave_requests": "Leave",
        "visits": "Visitors", "pickups": "Pick-ups", "pickup_auth": "Allowed pick-up adults", "payments": "M-PESA payments"}
SECRET_COLS = {"password_hash", "salt", "key_hash", "secret_hash", "token", "token_hash", "embedding", "password", "code_hash", "key"}
_SECRET_RE = re.compile(r"hash|salt|secret|token|passw|embedding|api_key|private", re.I)


def _secret(col):
    return col in SECRET_COLS or bool(_SECRET_RE.search(col))


def xray(user):
    staff = user.get("role") == "admin"
    s = core.get_settings()
    nodes, links = [], []

    def N(i, t, name, grp, size=2, **info):
        nodes.append({"id": i, "t": t, "n": name, "l": grp, "s": size, "i": {k: v for k, v in info.items() if v not in (None, "")}})

    with core.db() as c:
        T = sorted(_tables(c))
        L = Loc(c)
        counts = {}
        for t in T:
            try:
                counts[t] = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            except Exception:
                counts[t] = 0
        cols = {t: [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')] for t in T}
    db_size = core.DB_PATH.stat().st_size if core.DB_PATH.exists() else 0

    def folder(p):
        n = size = 0
        try:
            for f in p.glob("*"):
                if f.is_file():
                    n += 1
                    size += f.stat().st_size
        except Exception:
            pass
        return n, size

    nf, sf = folder(core.FACES_DIR)
    ns, ss = folder(core.SNAP_DIR)
    N("X:db", "database", "Database (facerec.db)", "core", 40, file=str(core.DB_PATH) if staff else "data/facerec.db",
      size_mb=round(db_size / 1048576, 2), tables=len(T), rows=sum(counts.values()), engine="SQLite, on this computer")
    N("X:faces", "folder", "Face photos folder", "people", 10, folder=str(core.FACES_DIR) if staff else "data/faces", files=nf,
      size_mb=round(sf / 1048576, 2), note="Encrypted when the vault is on")
    N("X:snaps", "folder", "Snapshots folder", "vision", 8, folder=str(core.SNAP_DIR) if staff else "data/snapshots", files=ns,
      size_mb=round(ss / 1048576, 2))
    links.append({"source": "X:faces", "target": "X:db", "kind": "stored", "label": "linked from table faces"})
    links.append({"source": "X:snaps", "target": "X:db", "kind": "stored", "label": "linked from table events"})
    for t in T:
        if t.startswith("sqlite_"):
            continue
        N("T:" + t, "table", NICE.get(t, t.replace("_", " ").capitalize()), GROUP.get(t, "system"), 2 + min(counts[t], 20000) ** 0.33,
          table=t, rows=counts[t], columns=", ".join(x for x in cols[t] if not _secret(x))[:600],
          hidden_columns=len([x for x in cols[t] if _secret(x)]) or None)
        links.append({"source": "T:" + t, "target": "X:db", "kind": "stored", "label": "stored in"})
    have = set(T)
    for a, col, b, meaning in RELATIONS:
        if a in have and b in have:
            links.append({"source": "T:" + a, "target": "T:" + b, "kind": "relation", "label": f"{a}.{col} → {b} ({meaning})"})
    if "faces" in have:
        links.append({"source": "T:faces", "target": "X:faces", "kind": "stored", "label": "image_path → file"})
    if "events" in have:
        links.append({"source": "T:events", "target": "X:snaps", "kind": "stored", "label": "snapshot → file"})
    # ---- hardware wiring
    for cid, cam in L.cams.items():
        stt = _cam_status(cid, cam["enabled"])
        loc = L.camera(cid)
        N(f"V:{cid}", "camera", cam["name"] or f"Camera {cid}", "vision", 6, kind=_cam_kind(cam["url"]),
          address=_host(cam["url"]) if staff else None, status=stt["status"] + (" (no picture)" if stt["stale"] else ""),
          error=stt["error"], fps=stt["fps"] or None, place=loc["text"], lat=loc.get("lat"), lon=loc.get("lon"))
        cp = L.cps.get((cam["checkpoint"] or "").lower())
        if cp:
            links.append({"source": f"V:{cid}", "target": f"C:{cp['id']}", "kind": "wire", "label": "watches"})
        if "events" in have:
            links.append({"source": f"V:{cid}", "target": "T:events", "kind": "writes", "label": "writes sightings to"})
    N("V:browser", "camera", "Built-in scanner (browser)", "vision", 5, kind="The camera of any phone, tablet or PC that opens Live Recognition")
    if "events" in have:
        links.append({"source": "V:browser", "target": "T:events", "kind": "writes", "label": "writes sightings to"})
    for k, cp in L.cps.items():
        loc = L.checkpoint(cp["name"])
        N(f"C:{cp['id']}", "checkpoint", cp["name"], "access", 7, kind=cp["kind"], place=loc["text"], lat=loc.get("lat"), lon=loc.get("lon"))
        if "passages" in have:
            links.append({"source": f"C:{cp['id']}", "target": "T:passages", "kind": "writes", "label": "writes gate passes to"})
        if "attendance" in have:
            links.append({"source": f"C:{cp['id']}", "target": "T:attendance", "kind": "writes", "label": "marks attendance in"})
    for did, d in L.doors.items():
        N(f"D:{did}", "door", d["name"], "access", 4, kind=d["kind"], enabled="yes" if d["enabled"] else "no", place=L.door(did)["text"])
        for x in (d["checkpoints"] or "").split(","):
            cp = L.cps.get(x.strip().lower())
            if cp:
                links.append({"source": f"D:{did}", "target": f"C:{cp['id']}", "kind": "wire", "label": "opens when someone is allowed at"})
    for did, d in L.devs.items():
        N(f"F:{did}", "device", d["name"] or f"Terminal {did}", "vision", 5, brand=d["brand"], address=d["host"] if staff else None, place=L.device(did)["text"])
        cp = L.cps.get((d["checkpoint"] or "").lower())
        if cp:
            links.append({"source": f"F:{did}", "target": f"C:{cp['id']}", "kind": "wire", "label": "stands at"})
        if "device_punches" in have:
            links.append({"source": f"F:{did}", "target": "T:device_punches", "kind": "writes", "label": "writes punches to"})
    for kid, k in L.kiosks.items():
        N(f"K:{kid}", "kiosk", k["name"] or f"Tablet {kid}", "vision", 5, last_seen=k["last_seen"], address=k["last_ip"] if staff else None,
          battery=k["battery"], place=L.kiosk(kid)["text"])
        cp = L.cps.get((k["checkpoint"] or "").lower())
        if cp:
            links.append({"source": f"K:{kid}", "target": f"C:{cp['id']}", "kind": "wire", "label": "stands at"})
        if "events" in have:
            links.append({"source": f"K:{kid}", "target": "T:events", "kind": "writes", "label": "writes sightings to"})
    # ---- outside services (the internet)
    ext = []
    if s.get("sms_provider") or s.get("at_username") or s.get("at_api_key"):
        ext.append(("sms", "SMS gateway (Africa's Talking / Twilio)", "messages"))
    if s.get("wa_token") or s.get("whatsapp_token") or s.get("wa_phone_id"):
        ext.append(("wa", "WhatsApp (Meta)", "messages"))
    if s.get("ig_user_id") or s.get("ig_token"):
        ext.append(("ig", "Instagram (Meta)", "ig_messages"))
    if s.get("mpesa_consumer_key") or s.get("daraja_key"):
        ext.append(("mpesa", "M-PESA (Safaricom Daraja)", "payments"))
    if s.get("cloud_url") or s.get("cloud_key"):
        ext.append(("cloud", "AuraScan Cloud", "attendance"))
    ext.append(("youtube", "YouTube (background music only)", None))
    N("X:net", "internet", "The internet", "system", 9, note="Only these services talk to the outside world. Faces never leave this computer.")
    for k, name, table in ext:
        N("X:" + k, "service", name, "system", 4)
        links.append({"source": "X:" + k, "target": "X:net", "kind": "net", "label": "over the internet"})
        if table and table in have:
            links.append({"source": "T:" + table, "target": "X:" + k, "kind": "net", "label": "sends / receives through"})
    ids = {n["id"] for n in nodes}
    links = [l for l in links if l["source"] in ids and l["target"] in ids]
    return {"nodes": nodes, "links": links, "storage": {"db_mb": round(db_size / 1048576, 2), "faces": nf, "snapshots": ns, "tables": len(T),
                                                        "rows": sum(counts.values())}}


# ---------------------------------------------------------------- 6. sixth sense
def _hhmm(v, default):
    try:
        h, m = str(v or default).split(":")[:2]
        return int(h) * 3600 + int(m) * 60
    except Exception:
        h, m = default.split(":")
        return int(h) * 3600 + int(m) * 60


def sense(user, day: str):
    hide = _hide(user)
    s = core.get_settings()
    late_night = _hhmm(s.get("after_hours_from"), "20:00")
    early = _hhmm(s.get("after_hours_until"), "05:00")
    alerts = []
    with core.db() as c:
        T = _tables(c)
        L = Loc(c)
        steps = _sightings(c, L, day)
        P = _people(c, {x["pid"] for x in steps})
        by = {}
        for x in steps:
            by.setdefault(x["pid"], []).append(x)
        # impossible journeys
        for pid, ss in by.items():
            for a, b in zip(ss, ss[1:]):
                ka, kb = L.key(a["loc"]), L.key(b["loc"])
                ta, tb = _sec(a["ts"]), _sec(b["ts"])
                if ka == kb or ta is None or tb is None:
                    continue
                dt = max(0, tb - ta)
                d = _dist_m(a["loc"], b["loc"])
                if d is not None:      # allow for GPS error of both pins
                    d = max(0.0, d - (a["loc"].get("acc") or 10) - (b["loc"].get("acc") or 10))
                if d is not None and d > 60 and dt < 3600 and d / max(dt, 1) > 4.5:
                    alerts.append({"sev": 3, "kind": "teleport", "icon": "⚡", "title": "Impossible journey",
                                   "text": f"{_pname(P.get(pid), hide)} was at {a['loc']['text']} at {_hms(a['ts'])} and at {b['loc']['text']} "
                                           f"{dt} s later: {round(d)} m away ({round(d / max(dt, 1) * 3.6)} km/h). Possible look-alike, shared face or a camera mix-up.",
                                   "ts": b["ts"], "refs": [f"P:{pid}"] + [x for x in (a["loc"].get("node"), b["loc"].get("node")) if x], "loc": b["loc"], "pid": pid})
                elif d is None and dt <= 6 and a["loc"].get("checkpoint") and b["loc"].get("checkpoint") and a["loc"]["checkpoint"] != b["loc"]["checkpoint"]:
                    alerts.append({"sev": 2, "kind": "teleport", "icon": "⚡", "title": "Two places at once?",
                                   "text": f"{_pname(P.get(pid), hide)} was seen at {a['loc']['checkpoint']} and {b['loc']['checkpoint']} only {dt} s apart. "
                                           "Add map pins to these places so AuraScan can measure the distance.",
                                   "ts": b["ts"], "refs": [f"P:{pid}"] + [x for x in (a["loc"].get("node"), b["loc"].get("node")) if x], "loc": b["loc"], "pid": pid})
        # after hours
        for x in steps:
            t = _sec(x["ts"])
            if t is not None and (t >= late_night or t < early) and x["type"] != "out":
                alerts.append({"sev": 2, "kind": "after_hours", "icon": "🌙", "title": "After-hours visit",
                               "text": f"{_pname(P.get(x['pid']), hide)}: {x['what'].lower()} at {x['loc']['text']} at {_hms(x['ts'])}.",
                               "ts": x["ts"], "refs": [f"P:{x['pid']}", x["loc"].get("node")], "loc": x["loc"], "pid": x["pid"]})
        # unknown faces, spoofs, watchlist (events without a person)
        unk = {}
        for r in c.execute("SELECT id, type, camera, ts, snapshot FROM events WHERE ts LIKE ? AND type IN ('unknown','spoof','watchlist') ORDER BY ts", (f"{day}%",)):
            k = (r["type"], (r["camera"] or "").lower())
            u = unk.setdefault(k, {"n": 0, "first": r["ts"], "last": r["ts"], "camera": r["camera"], "ref": f"EV:{r['id']}", "snap": False, "type": r["type"]})
            u["n"] += 1
            u["last"] = r["ts"]
            if r["snapshot"]:
                u["ref"], u["snap"] = f"EV:{r['id']}", True
        for (t, _), u in unk.items():
            loc = L.by_name(u["camera"])
            title = {"unknown": "Unknown face", "spoof": "Spoof attempt (photo / screen)", "watchlist": "Watch-list person"}[t]
            alerts.append({"sev": 3 if t != "unknown" else (2 if u["n"] >= 3 else 1), "kind": t, "icon": {"unknown": "👤", "spoof": "🎭", "watchlist": "🚨"}[t],
                           "title": title + (f" × {u['n']}" if u["n"] > 1 else ""),
                           "text": f"At {loc['text']}, first at {_hms(u['first'])}, last at {_hms(u['last'])}.",
                           "ts": u["last"], "refs": [x for x in (u["ref"], loc.get("node")) if x], "loc": loc, "snap_ref": u["ref"] if u["snap"] and not hide else None})
        # repeated denials
        den = {}
        for x in steps:
            if x["k"] == "bad":
                den.setdefault(x["pid"], []).append(x)
        for pid, xs in den.items():
            if len(xs) >= 3:
                alerts.append({"sev": 2, "kind": "denied", "icon": "⛔", "title": f"Denied {len(xs)} times",
                               "text": f"{_pname(P.get(pid), hide)} kept trying: last at {xs[-1]['loc']['text']} at {_hms(xs[-1]['ts'])}.",
                               "ts": xs[-1]["ts"], "refs": [f"P:{pid}", xs[-1]["loc"].get("node")], "loc": xs[-1]["loc"], "pid": pid})
        # on leave but seen
        if "leave_requests" in T:
            for r in c.execute("SELECT person_id, type FROM leave_requests WHERE status='approved' AND start_day<=? AND end_day>=?", (day, day)):
                if r["person_id"] in by:
                    x = by[r["person_id"]][0]
                    alerts.append({"sev": 1, "kind": "leave", "icon": "🏖", "title": "Seen while on leave",
                                   "text": f"{_pname(P.get(r['person_id']) or _people(c, [r['person_id']]).get(r['person_id']), hide)} is on {r['type'] or 'leave'} "
                                           f"but was seen at {x['loc']['text']} at {_hms(x['ts'])}.",
                                   "ts": x["ts"], "refs": [f"P:{r['person_id']}"], "loc": x["loc"], "pid": r["person_id"]})
        # blind cameras
        if day == _today():
            for cid, cam in L.cams.items():
                stt = _cam_status(cid, cam["enabled"])
                if cam["enabled"] and (stt["status"] in ("error", "offline") or stt["stale"] or stt["error"]):
                    loc = L.camera(cid)
                    alerts.append({"sev": 2, "kind": "blind", "icon": "🙈", "title": f"Camera is blind: {cam['name']}",
                                   "text": f"No picture from {loc['text']}. {stt['error'] or 'Check power, Wi-Fi and the camera address.'}",
                                   "ts": core.now_iso(), "refs": [f"V:{cid}"], "loc": loc})
    for a in alerts:
        a["t"] = _hms(a["ts"])
        a["refs"] = [r for r in a["refs"] if r]
        a.pop("pid", None)
    alerts.sort(key=lambda a: (-a["sev"], a["ts"] or ""), reverse=False)
    # newest first inside each severity
    alerts.sort(key=lambda a: (-a["sev"], "".join(chr(255 - ord(ch)) for ch in (a["ts"] or ""))))
    return {"day": day, "alerts": alerts[:150], "count": len(alerts)}


# ---------------------------------------------------------------- 7. foresight
def foresight(user, day: Optional[str] = None):
    hide = _hide(user)
    day = day or _today()
    d0 = datetime.strptime(day, "%Y-%m-%d")
    since = (d0 - timedelta(days=42)).strftime("%Y-%m-%d")
    wd = d0.weekday()
    now_s = _sec(core.now_iso()) if day == _today() else 86399
    with core.db() as c:
        P = _people(c)
        days = [r[0] for r in c.execute("SELECT DISTINCT day FROM attendance WHERE day>=? AND day<? ORDER BY day", (since, day))]
        hol = set()
        if "holidays" in _tables(c):
            hol = {r[0] for r in c.execute("SELECT day FROM holidays WHERE day>=?", (since,))}
        days = [x for x in days if x not in hol]
        att = {}
        for r in c.execute("SELECT person_id, day, check_in, late FROM attendance WHERE day>=? AND day<?", (since, day)):
            att[(r["person_id"], r["day"])] = (r["check_in"], r["late"])
        today = {r["person_id"]: (r["check_in"], r["late"]) for r in c.execute("SELECT person_id, check_in, late FROM attendance WHERE day=?", (day,))}
    n_days = len(days)
    wdays = [x for x in days if datetime.strptime(x, "%Y-%m-%d").weekday() == wd]
    out_abs, out_late, overdue = [], [], []
    exp_present = 0.0
    for pid, p in P.items():
        if n_days == 0:
            continue
        rec = [att.get((pid, x)) for x in days]
        came = [r for r in rec if r and r[0]]
        if not came and n_days >= 3:
            p_abs = 0.97
        else:
            w = [0.5 + i / max(1, n_days) for i in range(n_days)]        # recent days weigh more
            p_abs = sum(wi for wi, r in zip(w, rec) if not (r and r[0])) / sum(w)
            wrec = [att.get((pid, x)) for x in wdays]
            if len(wrec) >= 2:
                p_abs = 0.6 * p_abs + 0.4 * (sum(1 for r in wrec if not (r and r[0])) / len(wrec))
        p_late = (sum(1 for r in came if r[1]) / len(came)) if came else 0.0
        secs = sorted(_sec(r[0]) for r in came if _sec(r[0]) is not None)
        usual = secs[len(secs) // 2] if secs else None
        exp_present += 1 - p_abs
        if pid in today and today[pid][0]:
            continue
        item = {"node": f"P:{pid}", "name": _pname(p, hide), "group": p["group_name"] or p["role"] or "", "p_absent": round(p_abs, 2),
                "p_late": round(p_late, 2), "usual": f"{usual // 3600:02d}:{usual % 3600 // 60:02d}" if usual is not None else None,
                "days_seen": len(came), "days": n_days}
        if usual is not None and now_s is not None and now_s > usual + 1800 and len(came) >= 3 and p_abs < 0.5:
            item["late_by_min"] = (now_s - usual) // 60
            overdue.append(item)
        if p_abs >= 0.25:
            out_abs.append(item)
        if p_late >= 0.25 and p_abs < 0.6:
            out_late.append(item)
    out_abs.sort(key=lambda x: -x["p_absent"])
    out_late.sort(key=lambda x: -x["p_late"])
    overdue.sort(key=lambda x: -x.get("late_by_min", 0))
    present_now = sum(1 for v in today.values() if v[0])
    return {"day": day, "history_days": n_days, "expected_present": round(exp_present), "present_now": present_now, "people": len(P),
            "likely_absent": out_abs[:30], "likely_late": out_late[:30], "overdue": overdue[:30],
            "note": "Needs a few days of attendance to learn patterns." if n_days < 3 else ""}


# ---------------------------------------------------------------- 8. oracle
def _find_person(text, P):
    words = [w for w in re.findall(r"[a-zA-Z']+", text.lower()) if len(w) >= 3]
    stop = {"where", "who", "when", "did", "arrive", "come", "came", "the", "yuko", "wapi", "alifika", "saa", "ngapi", "is", "was", "now",
            "today", "show", "find", "late", "absent", "messages", "message", "last", "seen", "footsteps", "path", "trace", "follow", "what", "time",
            "and", "for", "her", "his", "about", "tell", "me", "leo"}
    words = [w for w in words if w not in stop]
    best, bs = None, 0
    tl = text.lower()
    for p in P.values():
        parts = [x for x in re.findall(r"[a-zA-Z']+", (p["name"] or "").lower()) if len(x) >= 2]
        sc = sum(2 if w in parts else (1 if len(w) >= 4 and any(x.startswith(w) for x in parts) else 0) for w in words)
        if len(parts) >= 2 and " ".join(parts) in tl:
            sc += 3
        code = str(p.get("person_code") or "").lower()
        if code and re.search(r"\b" + re.escape(code) + r"\b", tl):
            sc += 6
        if sc > bs:
            best, bs = p, sc
    return best if bs >= 2 else None


def _find_place(text, L):
    tl = text.lower()
    hits = [cp["name"] for k, cp in L.cps.items() if k and k in tl]
    hits += [cam["checkpoint"] for k, cam in L.cam_by_name.items() if k and k in tl and cam["checkpoint"]]
    return max(hits, key=len) if hits else None


def _find_group(text, c):
    tl = text.lower()
    gs = [r[0] for r in c.execute("SELECT DISTINCT group_name FROM people WHERE COALESCE(active,1)=1 AND group_name<>''")]
    hits = [g for g in gs if g.lower() in tl]
    if not hits:   # "form 2" -> every "Form 2 X" group
        m = re.search(r"\b(form|grade|class|std|standard|year)\s*(\d+)\b", tl)
        if m:
            pre = f"{m.group(1)} {m.group(2)}".lower()
            fam = [g for g in gs if g.lower().startswith(pre)]
            if fam:
                return fam
        return None
    return [max(hits, key=len)]


def ask(user, q: str):
    hide = _hide(user)
    q = (q or "").strip()[:300]
    tl = q.lower()
    sw = any(w in tl.split() for w in ("wapi", "yuko", "nani", "ngapi", "leo", "hayupo", "wamechelewa", "alifika", "ujumbe"))
    day = _today()
    with core.db() as c:
        L = Loc(c)
        P = _people(c)
        group = _find_group(q, c)
        place = _find_place(q, L)
        person = _find_person(q, P)
        att = {r["person_id"]: dict(r) for r in c.execute("SELECT person_id, check_in, check_out, late, camera FROM attendance WHERE day=?", (day,))}

        def inscope(pid):
            return not group or (P.get(pid, {}).get("group_name") or "") in group

        def plist(ids, more=""):
            ids = list(ids)
            items = [{"label": _pname(P[i], hide), "sub": (P[i]["group_name"] or P[i]["role"] or "") + more, "ref": f"P:{i}"} for i in ids[:40] if i in P]
            return items

        scope = f" in {', '.join(group)}" if group else ""
        # where is / footsteps
        if person and re.search(r"where|wapi|location|footstep|path|trace|follow|last seen|seen|now|yuko", tl):
            steps = _sightings(c, L, day, person["id"])
            nm = _pname(person, hide)
            if not steps:
                return {"answer": (f"{nm} hajaonekana popote leo." if sw else f"{nm} has not been seen anywhere today."), "refs": [f"P:{person['id']}"],
                        "items": [], "power": None}
            last = steps[-1]
            gone = last["type"] == "out"
            if sw:
                txt = f"{nm} alionekana mara ya mwisho {last['loc']['text']} saa {_hms(last['ts'])} ({last['what'].lower()})."
            else:
                txt = (f"{nm} was last seen at {last['loc']['text']} at {_hms(last['ts'])} ({last['what'].lower()})."
                       + (" They have left." if gone else ""))
            items = [{"label": f"{_hms(s['ts'])} · {s['what']}", "sub": s["loc"]["text"], "ref": s.get("ref") or f"P:{person['id']}"} for s in steps[-12:]]
            return {"answer": txt, "refs": [f"P:{person['id']}"] + [x for x in (last["loc"].get("node"),) if x], "items": items,
                    "power": {"name": "footsteps", "pid": person["id"]}, "loc": last["loc"]}
        if person and re.search(r"arriv|came|come|alifika|check.?in|time|saa", tl):
            a = att.get(person["id"])
            nm = _pname(person, hide)
            if not a or not a["check_in"]:
                return {"answer": f"{nm} has not arrived today." if not sw else f"{nm} hajafika leo.", "refs": [f"P:{person['id']}"], "items": [], "power": None}
            loc = L.by_name(a["camera"])
            return {"answer": (f"{nm} arrived at {_hms(a['check_in'])} at {loc['text']}" + (" (late)." if a["late"] else ".")) if not sw else
                    f"{nm} alifika saa {_hms(a['check_in'])} {loc['text']}" + (" (amechelewa)." if a["late"] else "."),
                    "refs": [f"P:{person['id']}"], "items": [], "power": {"name": "footsteps", "pid": person["id"]}, "loc": loc}
        if person and re.search(r"message|sms|whatsapp|ujumbe", tl):
            rows = _msg_rows(c, _tables(c), 10, pid=person["id"])
            staff = _staff(user)
            items = [{"label": f"{(m['ts'] or '')[5:16]} · {m['channel'].upper()}", "sub": (m["body"][:70] if staff else "🔒"), "ref": m["ref"]} for m in rows]
            return {"answer": f"{len(rows)} recent messages about {_pname(person, hide)}.", "refs": [f"P:{person['id']}"], "items": items, "power": None}
        if re.search(r"\blate\b|chelewa", tl):
            ids = [pid for pid, a in att.items() if a["check_in"] and a["late"] and inscope(pid)]
            return {"answer": (f"{len(ids)} came late today{scope}." if not sw else f"Watu {len(ids)} wamechelewa leo{scope}."),
                    "refs": [f"P:{i}" for i in ids[:60]], "items": plist(ids), "power": None}
        if re.search(r"absent|not in|missing|hayupo|hawapo|not here|not come|haven.t come", tl):
            ids = [pid for pid in P if not (att.get(pid) or {}).get("check_in") and inscope(pid)]
            return {"answer": (f"{len(ids)} are not in yet{scope}." if not sw else f"Watu {len(ids)} hawajafika{scope}."),
                    "refs": [f"P:{i}" for i in ids[:60]], "items": plist(ids), "power": None}
        if place and re.search(r"who|nani|at|here|there|in", tl):
            steps = _sightings(c, L, day)
            last = {}
            for s in steps:
                last[s["pid"]] = s
            ids = [pid for pid, s in last.items() if (s["loc"].get("checkpoint") or "").lower() == place.lower() and s["type"] != "out" and inscope(pid)]
            loc = L.checkpoint(place)
            return {"answer": f"{len(ids)} people were last seen at {loc['text']}.", "refs": [loc.get("node")] + [f"P:{i}" for i in ids[:60]],
                    "items": [{"label": _pname(P[i], hide), "sub": f"since {_hms(last[i]['ts'])}", "ref": f"P:{i}"} for i in ids[:40] if i in P],
                    "power": {"name": "omni"}, "loc": loc}
        if re.search(r"how many|ngapi|present|count|wangapi|in today", tl):
            ids = [pid for pid, a in att.items() if a["check_in"] and inscope(pid)]
            tot = sum(1 for pid in P if inscope(pid))
            late = sum(1 for pid in ids if att[pid]["late"])
            return {"answer": (f"{len(ids)} of {tot} are in today{scope} ({late} late)." if not sw else f"{len(ids)} kati ya {tot} wamefika leo{scope} ({late} wamechelewa)."),
                    "refs": [], "items": [], "power": None}
        if re.search(r"camera|kamera", tl):
            items = []
            for cid, cam in L.cams.items():
                stt = _cam_status(cid, cam["enabled"])
                items.append({"label": cam["name"], "sub": f"{stt['status']}{' · no picture' if stt['stale'] else ''} · {L.camera(cid)['text']}", "ref": f"V:{cid}"})
            return {"answer": f"{len(items)} cameras are connected to AuraScan.", "refs": [i["ref"] for i in items], "items": items, "power": {"name": "xray"}}
        if re.search(r"stranger|unknown|intruder|mgeni|spoof|danger|alert|strange|weird|suspicious", tl):
            return {"answer": "Opening Sixth sense: every strange thing AuraScan noticed today.", "refs": [], "items": [], "power": {"name": "sense"}}
        if re.search(r"predict|tomorrow|will|likely|forecast|foresight|kesho", tl):
            return {"answer": "Opening Foresight: who is likely to be absent or late.", "refs": [], "items": [], "power": {"name": "foresight"}}
        if re.search(r"database|data|stored|wired|connected|how.*work", tl):
            return {"answer": "Opening X-ray: how the database, cameras, gates and outside services are wired together.", "refs": [], "items": [],
                    "power": {"name": "xray"}}
        if person:
            a = att.get(person["id"]) or {}
            nm = _pname(person, hide)
            txt = f"{nm} · {person['role'] or ''} · {person['group_name'] or 'no group'}. " + (
                f"In today at {_hms(a['check_in'])}." if a.get("check_in") else "Not seen today.")
            return {"answer": txt, "refs": [f"P:{person['id']}"], "items": [], "power": {"name": "footsteps", "pid": person["id"]}}
    return {"answer": ("Samahani, sikuelewa. Jaribu: \"Amina yuko wapi?\", \"Nani amechelewa leo?\"" if sw else
                       "I didn't catch that. Try: \"Where is Amina?\", \"Who is late in Form 2?\", \"Who is at the Library?\", "
                       "\"How many are in today?\", \"Are the cameras working?\""), "refs": [], "items": [], "power": None}


# ---------------------------------------------------------------- tap any point: precise details
def node_detail(user, nid: str):
    hide, staff = _hide(user), _staff(user)
    day = _today()
    kind, _, key = nid.partition(":")
    if kind in ("MSG", "IG", "AS"):
        return {"type": "message", **message_detail(user, nid)}
    with core.db() as c:
        T = _tables(c)
        L = Loc(c)
        if kind == "P":
            pid = int(key)
            p = _people(c, [pid]).get(pid)
            if not p:
                raise HTTPException(404, "Not found")
            steps = _sightings(c, L, day, pid)
            a = c.execute("SELECT * FROM attendance WHERE person_id=? AND day=?", (pid, day)).fetchone()
            nface = c.execute("SELECT COUNT(*) FROM faces WHERE person_id=?", (pid,)).fetchone()[0]
            stored = [{"table": "people", "rows": 1, "ids": f"#{pid}"}, {"table": "faces", "rows": nface}]
            for t, col in (("attendance", "person_id"), ("events", "person_id"), ("passages", "person_id"), ("messages", "person_id"),
                           ("device_punches", "person_id"), ("lesson_attendance", "person_id"), ("leave_requests", "person_id"),
                           ("payments", "person_id"), ("pickups", "child_id"), ("exam_candidates", "person_id")):
                if t in T:
                    n = c.execute(f"SELECT COUNT(*) FROM {t} WHERE {col}=?", (pid,)).fetchone()[0]
                    if n:
                        stored.append({"table": t, "rows": n})
            links = []
            if "pickup_auth" in T:
                for r in c.execute("SELECT child_id, adult_id, name, relation FROM pickup_auth WHERE child_id=? OR adult_id=?", (pid, pid)):
                    other = r["adult_id"] if r["child_id"] == pid else r["child_id"]
                    if other:
                        op = _people(c, [other]).get(other)
                        links.append({"label": _pname(op, hide), "sub": ("may pick up" if r["child_id"] == pid else "child") + (f" · {r['relation']}" if r["relation"] else ""), "ref": f"P:{other}"})
            msgs = [_msg_public(m, {pid: p}, hide, staff) for m in _msg_rows(c, T, 6, pid=pid)]
        elif kind == "C":
            cp = next((x for x in L.cps.values() if str(x["id"]) == key), None)
            if not cp:
                raise HTTPException(404, "Not found")
            loc = L.checkpoint(cp["name"])
            things = []
            for cid, cam in L.cams.items():
                if (cam["checkpoint"] or "").lower() == cp["name"].lower():
                    stt = _cam_status(cid, cam["enabled"])
                    things.append({"label": cam["name"], "sub": f"camera · {_cam_kind(cam['url'])} · {stt['status']}", "ref": f"V:{cid}"})
            for did, d in L.devs.items():
                if (d["checkpoint"] or "").lower() == cp["name"].lower():
                    things.append({"label": d["name"], "sub": f"face terminal · {d['brand'] or ''}", "ref": f"F:{did}"})
            for kid, k in L.kiosks.items():
                if (k["checkpoint"] or "").lower() == cp["name"].lower():
                    things.append({"label": k["name"], "sub": "gate tablet", "ref": f"K:{kid}"})
            for did, d in L.doors.items():
                if cp["name"].lower() in [x.strip().lower() for x in (d["checkpoints"] or "").split(",")]:
                    things.append({"label": d["name"], "sub": f"door · {d['kind']}", "ref": f"D:{did}"})
            here = [s for s in _sightings(c, L, day) if (s["loc"].get("checkpoint") or "").lower() == cp["name"].lower()]
            P = _people(c, {s["pid"] for s in here[-40:]})
        elif kind in ("V", "F", "K", "D"):
            P = {}
        else:
            P = {}
    # ---- shape the answer
    if kind == "P":
        last = steps[-1] if steps else None
        return {"type": "person", "id": nid, "title": _pname(p, hide),
                "facts": {"Code": None if hide else p["person_code"], "Role": p["role"], "Group": p["group_name"] or "—",
                          "Phone": None if hide else (_mask_phone(p["phone"]) if not staff else p["phone"]),
                          "Access": "allowed" if p["access_allowed"] else "blocked", "Face prints": nface,
                          "Today": (f"in at {_hms(a['check_in'])}" + (" (late)" if a["late"] else "") + (f", left {_hms(a['check_out'])}" if a["check_out"] else "")) if a and a["check_in"] else "not seen today"},
                "location": last["loc"] if last else None,
                "when": last["ts"] if last else None, "what": last["what"] if last else None,
                "last_ref": last.get("ref") if last else None, "snap": bool(last and last.get("snap") and not hide),
                "steps": [_step_out(s, hide) for s in steps[-30:]], "stored": stored, "links": links, "messages": msgs,
                "page": "people", "q": None if hide else (p["person_code"] or p["name"])}
    if kind == "C":
        return {"type": "checkpoint", "id": nid, "title": cp["name"], "facts": {"Kind": cp["kind"], "People seen here today": len({s["pid"] for s in here})},
                "location": loc, "editable": {"ttype": "checkpoint", "tkey": str(cp["id"])}, "things": things,
                "recent": [{"label": _pname(P.get(s["pid"]), hide), "sub": f"{_hms(s['ts'])} · {s['what']}", "ref": s.get("ref") or f"P:{s['pid']}"} for s in reversed(here[-15:])],
                "stored": [{"table": "checkpoints", "ids": f"#{cp['id']}"}, {"table": "passages", "rows": len(here)}], "page": "cameras"}
    if kind == "V":
        if key == "browser":
            return {"type": "camera", "id": nid, "title": "Built-in scanner (browser)",
                    "facts": {"What": "The camera of any phone, tablet or computer that opens Live Recognition or the kiosk"},
                    "location": None, "page": "live"}
        with core.db() as c:
            L = Loc(c)
            cam = L.cams.get(int(key))
            if not cam:
                raise HTTPException(404, "Not found")
            loc = L.camera(cam["id"])
            stt = _cam_status(cam["id"], cam["enabled"])
            recent = list(c.execute("SELECT id, person_id, name, type, ts FROM events WHERE LOWER(camera) IN (?,?) ORDER BY id DESC LIMIT 12",
                                    ((cam["name"] or "").lower(), (cam["checkpoint"] or "").lower())))
            today_n = c.execute("SELECT COUNT(*) FROM events WHERE LOWER(camera)=? AND ts LIKE ?", ((cam["name"] or "").lower(), f"{day}%")).fetchone()[0]
            doors = [{"label": d["name"], "sub": "door it can open", "ref": f"D:{did}"} for did, d in L.doors.items()
                     if (cam["checkpoint"] or "").lower() in [x.strip().lower() for x in (d["checkpoints"] or "").split(",")]]
            cpn = L.cps.get((cam["checkpoint"] or "").lower())
        wiring = ([{"label": cam["checkpoint"], "sub": "check-point it watches", "ref": f"C:{cpn['id']}"}] if cpn else []) + doors + [
            {"label": "events table", "sub": "every recognition is written here", "ref": None},
            {"label": "attendance table", "sub": "first sighting of the day = arrival", "ref": None}]
        return {"type": "camera", "id": nid, "title": cam["name"],
                "facts": {"Type": _cam_kind(cam["url"]), "Address": (_host(cam["url"]) if staff and not hide else "hidden"),
                          "Status": stt["status"] + (" · no picture for 10 s+" if stt["stale"] else ""), "Problem": stt["error"] or None,
                          "Speed": f"{stt['fps']} frames/s" if stt["fps"] else None, "Recognitions today": today_n},
                "location": loc, "editable": {"ttype": "camera", "tkey": str(cam["id"])}, "things": wiring,
                "recent": [{"label": (_initials(r["name"]) if hide else (r["name"] or "Unknown face")), "sub": f"{_hms(r['ts'])} · {r['type']}",
                            "ref": f"EV:{r['id']}"} for r in recent],
                "stored": [{"table": "cameras", "ids": f"#{cam['id']}"}, {"table": "events", "rows": today_n}], "page": "cameras"}
    if kind in ("F", "K", "D"):
        with core.db() as c:
            L = Loc(c)
            i = int(key)
            if kind == "F" and i in L.devs:
                d = L.devs[i]
                n = c.execute("SELECT COUNT(*) FROM device_punches WHERE device_id=? AND ts LIKE ?", (i, f"{day}%")).fetchone()[0] if "device_punches" in L.T else 0
                return {"type": "device", "id": nid, "title": d["name"], "facts": {"Brand": d["brand"], "Address": d["host"] if staff else "hidden", "Punches today": n},
                        "location": L.device(i), "editable": {"ttype": "device", "tkey": str(i)}, "page": "devices",
                        "stored": [{"table": "face_devices", "ids": f"#{i}"}, {"table": "device_punches", "rows": n}]}
            if kind == "K" and i in L.kiosks:
                k = L.kiosks[i]
                return {"type": "kiosk", "id": nid, "title": k["name"], "facts": {"Last seen": k["last_seen"], "Battery": k["battery"], "Address": k["last_ip"] if staff else "hidden"},
                        "location": L.kiosk(i), "editable": {"ttype": "kiosk", "tkey": str(i)}, "page": "devices", "stored": [{"table": "kiosks", "ids": f"#{i}"}]}
            if kind == "D" and i in L.doors:
                d = L.doors[i]
                return {"type": "door", "id": nid, "title": d["name"], "facts": {"Kind": d["kind"], "Opens at": d["checkpoints"], "Enabled": "yes" if d["enabled"] else "no"},
                        "location": L.door(i), "editable": {"ttype": "door", "tkey": str(i)}, "page": "doors", "stored": [{"table": "doors", "ids": f"#{i}"}]}
        raise HTTPException(404, "Not found")
    if kind in ("EV", "PS", "DP", "AT"):
        with core.db() as c:
            L = Loc(c)
            i = int(key)
            tbl = {"EV": "events", "PS": "passages", "DP": "device_punches", "AT": "attendance"}[kind]
            r = c.execute(f"SELECT * FROM {tbl} WHERE id=?", (i,)).fetchone()
            if not r:
                raise HTTPException(404, "Not found")
            r = dict(r)
            pid = r.get("person_id")
            p = _people(c, [pid]).get(pid) if pid else None
            if kind == "EV":
                loc, ts, what = L.by_name(r["camera"]), r["ts"], (r["type"] or "").replace("_", " ")
            elif kind == "PS":
                loc, ts, what = L.checkpoint(r["checkpoint"]), r["ts"], f"{r['action']} {r['direction'] or ''}".strip()
            elif kind == "DP":
                loc, ts, what = L.device(r["device_id"]), r["ts"], f"terminal {r.get('direction') or ''} {r.get('result') or ''}".strip()
            else:
                loc, ts, what = L.by_name(r["camera"]), r["check_in"], "arrived" + (" (late)" if r["late"] else "")
        who = _pname(p, hide) if p else ("Unknown face" if kind == "EV" else r.get("name") or "Someone")
        return {"type": "sighting", "id": nid, "title": f"{who}: {what}", "location": loc, "when": ts,
                "facts": {"Who": who, "What": what, "Exact time": ts, "Match": f"{round(r['confidence'] * 100)} %" if kind == "EV" and r.get("confidence") else None},
                "snap": bool(kind == "EV" and r.get("snapshot") and not hide), "snap_url": f"/api/events/{i}/snapshot" if kind == "EV" and r.get("snapshot") and not hide else None,
                "person": f"P:{pid}" if pid else None, "stored": [{"table": tbl, "ids": f"#{i}"}]}
    if kind == "M":
        rows = messages(user, 25, key if key in ("sms", "whatsapp", "email", "instagram", "assistant") else None)
        return {"type": "channel", "id": nid, "title": {"sms": "SMS", "whatsapp": "WhatsApp", "email": "E-mail", "instagram": "Instagram DMs",
                                                         "assistant": "Assistant"}.get(key, key), "messages": rows["messages"], "can_read": rows["can_read"],
                "page": "instagram" if key == "instagram" else "messages"}
    return {"type": "other", "id": nid, "title": nid}


# ---------------------------------------------------------------- places (exact locations) API
class PlaceIn(BaseModel):
    ttype: str
    tkey: str
    building: str = ""
    floor: str = ""
    room: str = ""
    note: str = ""
    lat: Optional[float] = None
    lon: Optional[float] = None
    acc: Optional[float] = None


def _staff_only(user=Depends(core.current_user)):
    if not _staff(user):
        raise HTTPException(403, "Only admins and operators can set places")
    return user


@router.get("/api/places")
def list_places(user=Depends(core.current_user)):
    with core.db() as c:
        L = Loc(c)
    out = []
    for k, cp in sorted(L.cps.items()):
        out.append({"ttype": "checkpoint", "tkey": str(cp["id"]), "name": cp["name"], "sub": f"check-point · {cp['kind']}", "node": f"C:{cp['id']}",
                    "own": L.place("checkpoint", cp["id"]), "loc": L.checkpoint(cp["name"])})
    for cid, cam in L.cams.items():
        out.append({"ttype": "camera", "tkey": str(cid), "name": cam["name"], "sub": f"camera at {cam['checkpoint'] or '—'}", "node": f"V:{cid}",
                    "own": L.place("camera", cid), "loc": L.camera(cid)})
    for did, d in L.devs.items():
        out.append({"ttype": "device", "tkey": str(did), "name": d["name"], "sub": f"face terminal at {d['checkpoint'] or '—'}", "node": f"F:{did}",
                    "own": L.place("device", did), "loc": L.device(did)})
    for kid, k in L.kiosks.items():
        out.append({"ttype": "kiosk", "tkey": str(kid), "name": k["name"], "sub": f"gate tablet at {k['checkpoint'] or '—'}", "node": f"K:{kid}",
                    "own": L.place("kiosk", kid), "loc": L.kiosk(kid)})
    for did, d in L.doors.items():
        out.append({"ttype": "door", "tkey": str(did), "name": d["name"], "sub": f"door at {d['checkpoints'] or '—'}", "node": f"D:{did}",
                    "own": L.place("door", did), "loc": L.door(did)})
    s = core.get_settings()
    return {"places": out, "can_edit": _staff(user), "site": {"name": s.get("org_name") or "", "lat": s.get("site_lat"), "lon": s.get("site_lon")}}


@router.put("/api/places")
def put_place(b: PlaceIn, user=Depends(_staff_only)):
    if b.ttype not in TTYPES:
        raise HTTPException(400, "Unknown kind of place")
    if (b.lat is None) != (b.lon is None):
        raise HTTPException(400, "Give both latitude and longitude, or neither")
    if b.lat is not None and not (-90 <= b.lat <= 90 and -180 <= b.lon <= 180):
        raise HTTPException(400, "That map position is not valid")
    clip = lambda v: (v or "").strip()[:80]
    with core.db() as c:
        c.execute("""INSERT INTO places(ttype,tkey,building,floor,room,note,lat,lon,acc,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(ttype,tkey) DO UPDATE SET building=excluded.building, floor=excluded.floor, room=excluded.room, note=excluded.note,
                     lat=excluded.lat, lon=excluded.lon, acc=excluded.acc, updated_at=excluded.updated_at, updated_by=excluded.updated_by""",
                  (b.ttype, str(b.tkey), clip(b.building), clip(b.floor), clip(b.room), (b.note or "").strip()[:200], b.lat, b.lon, b.acc,
                   core.now_iso(), user.get("username") or ""))
    try:
        from app import pro
        pro.audit(user.get("username"), user.get("role"), "place_set", f"{b.ttype} {b.tkey}: {clip(b.building)} {clip(b.floor)} {clip(b.room)} {b.lat or ''},{b.lon or ''}")
    except Exception:
        pass
    return {"ok": True}


@router.delete("/api/places/{ttype}/{tkey}")
def del_place(ttype: str, tkey: str, user=Depends(_staff_only)):
    with core.db() as c:
        c.execute("DELETE FROM places WHERE ttype=? AND tkey=?", (ttype, tkey))
    return {"ok": True}


# ---------------------------------------------------------------- powers API
def _day(day):
    if not day:
        return _today()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(400, "Day must look like 2026-11-21")
    return day


@router.get("/api/brain/node")
def api_node(id: str = Query(..., max_length=60), user=Depends(core.current_user)):
    return node_detail(user, id)


@router.get("/api/brain/footsteps")
def api_footsteps(pid: int, day: str = "", user=Depends(core.current_user)):
    return footsteps(user, pid, _day(day))


@router.get("/api/brain/timeline")
def api_timeline(day: str = "", user=Depends(core.current_user)):
    return timeline(user, _day(day))


@router.get("/api/brain/messages")
def api_messages(limit: int = Query(60, ge=1, le=300), channel: str = "", user=Depends(core.current_user)):
    return messages(user, limit, channel or None)


@router.get("/api/brain/message")
def api_message(ref: str = Query(..., max_length=40), user=Depends(core.current_user)):
    return message_detail(user, ref)


@router.get("/api/brain/xray")
def api_xray(user=Depends(core.current_user)):
    return xray(user)


@router.get("/api/brain/sense")
def api_sense(day: str = "", user=Depends(core.current_user)):
    return sense(user, _day(day))


@router.get("/api/brain/foresight")
def api_foresight(day: str = "", user=Depends(core.current_user)):
    return foresight(user, _day(day))


class AskIn(BaseModel):
    q: str


@router.post("/api/brain/ask")
def api_ask(b: AskIn, user=Depends(core.current_user)):
    return ask(user, b.q)


core.app.include_router(router)
