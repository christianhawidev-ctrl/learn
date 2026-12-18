"""AuraScan 3.6: EXACT person location (GPS coordinates) from the person's own phone.

Adds to 3.6 "precise location capture" (scanning devices send their GPS); nothing is removed.

1. PHONE CHECK-IN (the person's own phone)
   * Staff create a personal check-in link for a person (or for a whole group) and send it by
     WhatsApp / SMS / e-mail. The person opens /checkin?t=... on their phone.
   * The phone gets its exact GPS position: high-accuracy GPS, several readings combined (weighted
     by accuracy) until it is better than the required accuracy (default ±50 m; ±5-15 m outdoors is normal).
   * Then a LIVE face scan with the head-turn anti-photo check. The face must be the link's owner;
     another person's face, a photo or a screen is refused and logged.
   * Saved: check-in / check-out / "I am here" (visit) with latitude, longitude (7 decimals),
     accuracy in metres, altitude, number of GPS readings, nearest work place and the distance to it,
     on-site / off-site, a photo of that moment (setting), and flags (off-site, rough GPS,
     impossible jump). Attendance is recorded like at a gate and messages (guardians etc.) fire as usual.
   * The exact coordinates are frozen into geo_stamps for that sighting and that arrival, so the
     Organisation Brain shows them everywhere (Footsteps, Find, person drawer, Time travel...).
   * Work places: every pinned check-point / camera / tablet / terminal / door, plus extra
     "check-in places" (e.g. a client site, a branch, a bus stop). Off-site rule: allow / flag / block,
     with a per-person "may check in anywhere" switch (field staff, drivers).

2. LIVE LOCATION DURING A SHIFT (opt-in by the person, after a face check-in)
   * After checking in the person may switch on "share my live location until I check out".
     The page keeps the screen awake and sends the GPS position every minute (or after moving 25 m)
     with a visible "sharing" banner and a Stop button. It ends at check-out, Stop, after the maximum
     shift length (default 12 h), or when staff revoke the link.
   * Staff see the live position, the route and "signal lost" in the Brain.

Privacy (Kenya Data Protection Act): the person sees what is collected and agrees once (time saved);
sharing during a shift is always their choice and always visible; raw shift readings are deleted
after 120 days with the other raw GPS readings; only admins / operators see people's coordinates.

New tables only: checkin_links, checkins, checkin_sites, shift_sessions. No existing table is changed.
"""
from __future__ import annotations

import csv
import io
import math
import secrets
import threading
import time
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from . import main as core
from . import plus_geo as geo
from . import plus_powers as pp

try:
    from . import pro as _pro
except Exception:          # pragma: no cover
    _pro = None

router = APIRouter()

CHECKIN_DEFAULTS = {
    "checkin_enabled": "1",
    "checkin_max_acc": "50",          # metres: the GPS must be at least this good (unless "rough" is allowed)
    "checkin_allow_rough": "1",       # allow a check-in with worse GPS (flagged "rough")
    "checkin_radius_m": "300",        # within this distance of a work place = on site
    "checkin_offsite": "flag",        # allow | flag | block
    "checkin_liveness": "strict",     # strict (head turn always) | standard
    "checkin_require_live": "1",      # refuse when the anti-photo check is not available on the server
    "checkin_photo": "1",             # keep a photo of each phone check-in (evidence)
    "checkin_link_days": "365",
    "checkin_camera": "Phone check-in",
    "shift_enabled": "1",
    "shift_interval_s": "60",
    "shift_max_hours": "12",
}
for _k, _v in CHECKIN_DEFAULTS.items():
    core.DEFAULT_SETTINGS.setdefault(_k, _v)

MAX_IMAGE = 4_000_000
OLC = "23456789CFGHJMPQRVWX"


# ============================================================================ database
def init_db():
    with core.db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS checkin_links(
                token TEXT PRIMARY KEY, person_id INTEGER, created_by TEXT, created_at TEXT, expires REAL,
                revoked INTEGER DEFAULT 0, revoked_at TEXT, last_used TEXT, uses INTEGER DEFAULT 0,
                consent_at TEXT, allow_offsite INTEGER DEFAULT 0, note TEXT DEFAULT '');
            CREATE INDEX IF NOT EXISTS ix_checkin_links_person ON checkin_links(person_id);
            CREATE TABLE IF NOT EXISTS checkins(
                id INTEGER PRIMARY KEY, ts TEXT, day TEXT, person_id INTEGER, kind TEXT, action TEXT,
                lat REAL, lon REAL, acc REAL, alt REAL, samples INTEGER, gps_age INTEGER,
                on_site INTEGER, site TEXT, site_node TEXT, dist_m REAL, flags TEXT DEFAULT '',
                token TEXT, event_id INTEGER, att_id INTEGER, liveness TEXT, confidence REAL,
                snapshot TEXT, ip TEXT, ua TEXT);
            CREATE INDEX IF NOT EXISTS ix_checkins_day ON checkins(day, person_id);
            CREATE INDEX IF NOT EXISTS ix_checkins_person ON checkins(person_id, ts);
            CREATE TABLE IF NOT EXISTS checkin_sites(
                id INTEGER PRIMARY KEY, name TEXT, lat REAL, lon REAL, radius_m REAL, note TEXT DEFAULT '',
                created_by TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS shift_sessions(
                sid TEXT PRIMARY KEY, token TEXT, person_id INTEGER, checkin_id INTEGER, started TEXT, ends_at TEXT,
                ended TEXT, end_reason TEXT, last_ts TEXT, last_lat REAL, last_lon REAL, last_acc REAL,
                battery TEXT, fixes INTEGER DEFAULT 0);
            CREATE INDEX IF NOT EXISTS ix_shift_person ON shift_sessions(person_id, started);
        """)
        if "settings" not in pp._tables(c):
            return
        for k, v in CHECKIN_DEFAULTS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


init_db()


# ============================================================================ helpers
def _cfg():
    s = core.get_settings()

    def num(k, lo, hi):
        try:
            return min(max(float(s.get(k) or CHECKIN_DEFAULTS[k]), lo), hi)
        except (TypeError, ValueError):
            return float(CHECKIN_DEFAULTS[k])
    off = (s.get("checkin_offsite") or "flag").lower()
    return {
        "enabled": (s.get("checkin_enabled") or "1") == "1",
        "max_acc": num("checkin_max_acc", 5, 1000),
        "allow_rough": (s.get("checkin_allow_rough") or "1") == "1",
        "radius": num("checkin_radius_m", 20, 50000),
        "offsite": off if off in ("allow", "flag", "block") else "flag",
        "liveness": "standard" if (s.get("checkin_liveness") or "strict") == "standard" else "strict",
        "require_live": (s.get("checkin_require_live") or "1") == "1",
        "photo": (s.get("checkin_photo") or "1") == "1",
        "link_days": int(num("checkin_link_days", 1, 3650)),
        "camera": (s.get("checkin_camera") or "Phone check-in").strip()[:60] or "Phone check-in",
        "shift": (s.get("shift_enabled") or "1") == "1",
        "interval": int(num("shift_interval_s", 15, 900)),
        "max_hours": num("shift_max_hours", 1, 24),
        "org": s.get("org_name") or "AuraScan",
    }


def plus_code(lat, lon):
    """Open Location Code (Google "Plus Code"), 11 digits (about 3 m x 3 m). Works offline."""
    lat = min(max(float(lat), -90.0), 90.0)
    if lat == 90.0:
        lat -= 1e-9
    lon = ((float(lon) + 180.0) % 360.0) - 180.0
    la = int(math.floor(round((lat + 90.0) * 8000 * 5, 6)))
    lo = int(math.floor(round((lon + 180.0) * 8000 * 4, 6)))
    grid = OLC[(la % 5) * 4 + (lo % 4)]
    la //= 5
    lo //= 4
    pairs = ""
    for _ in range(5):
        pairs = OLC[la % 20] + OLC[lo % 20] + pairs
        la //= 20
        lo //= 20
    return pairs[:8] + "+" + pairs[8:] + grid


def dms(lat, lon):
    def one(v, pos, neg):
        h = pos if v >= 0 else neg
        v = abs(v)
        d = int(v)
        m = int((v - d) * 60)
        s = (v - d - m / 60) * 3600
        return f"{d}°{m:02d}'{s:04.1f}\"{h}"
    return f"{one(lat, 'N', 'S')} {one(lon, 'E', 'W')}"


def coords_info(lat, lon, acc=None):
    if lat is None or lon is None:
        return None
    return {"lat": round(lat, 7), "lon": round(lon, 7), "acc": None if acc is None else round(acc, 1),
            "decimal": f"{lat:.6f}, {lon:.6f}", "dms": dms(lat, lon), "plus_code": plus_code(lat, lon),
            "maps": f"{lat:.6f}, {lon:.6f}",
            "google": f"https://www.google.com/maps/search/?api=1&query={lat:.6f}%2C{lon:.6f}",
            "osm": f"https://www.openstreetmap.org/?mlat={lat:.7f}&mlon={lon:.7f}#map=19/{lat:.6f}/{lon:.6f}"}


def _audit(user, action, detail=""):
    if _pro is not None:
        try:
            _pro.audit(user or "phone", "checkin", action, detail)
        except Exception:
            pass


def _ip(request: Request):
    return (request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else ""))[:60]


def _person(c, pid):
    r = c.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else None


def _link(c, t, need_active=True):
    if not t or len(t) > 64:
        raise HTTPException(404, "This check-in link is not valid. Ask for a new one.")
    r = c.execute("SELECT * FROM checkin_links WHERE token=?", (t,)).fetchone()
    if not r:
        raise HTTPException(404, "This check-in link is not valid. Ask for a new one.")
    r = dict(r)
    if need_active:
        if r["revoked"]:
            raise HTTPException(410, "This check-in link was switched off. Ask for a new one.")
        if r["expires"] and r["expires"] < time.time():
            raise HTTPException(410, "This check-in link has expired. Ask for a new one.")
    p = _person(c, r["person_id"])
    if not p or not p.get("active", 1):
        raise HTTPException(410, "This person is no longer active in AuraScan.")
    return r, p


def sites(c, L=None):
    """Every place a person may check in at: pinned check-points / cameras / tablets / terminals / doors + extra places."""
    L = L or pp.Loc(c)
    out = []
    for (ttype, tkey), p in L.places.items():
        if p.get("lat") is None:
            continue
        name, what, _ = geo._thing_name(c, L, ttype, tkey)
        if not name:
            continue
        out.append({"name": name, "what": what, "lat": p["lat"], "lon": p["lon"], "radius": None,
                    "node": f"{geo.TTYPE_PREFIX.get(ttype, 'C')}:{tkey}", "building": p.get("building") or "",
                    "floor": p.get("floor") or "", "room": p.get("room") or ""})
    for r in c.execute("SELECT * FROM checkin_sites ORDER BY name"):
        out.append({"id": r["id"], "name": r["name"], "what": "check-in place", "lat": r["lat"], "lon": r["lon"],
                    "radius": r["radius_m"], "node": None, "building": "", "floor": "", "room": "", "note": r["note"]})
    return out


def nearest_site(c, lat, lon, acc, cfg, L=None):
    best = None
    for s in sites(c, L):
        d = geo._dist(lat, lon, s["lat"], s["lon"])
        if d is None:
            continue
        if best is None or d < best[0]:
            best = (d, s)
    if not best:
        return None, None, None
    d, s = best
    radius = s.get("radius") or cfg["radius"]
    # inside if the reading (with half its uncertainty, at most 100 m) can be inside the circle
    on = d - min((acc or 0) * 0.5, 100) <= radius
    return s, round(d, 1), on


def _fmt_dist(m):
    if m is None:
        return ""
    return f"{round(m)} m" if m < 1000 else f"{m / 1000:.1f} km"


# --- per-link rate limiting (frames) and per-link cooldown after a check-in
_rl = {}
_rl_lock = threading.Lock()
_mismatch = {}


def _rate(key, per_sec=4, burst=12):
    now = time.time()
    with _rl_lock:
        tokens, last = _rl.get(key, (burst, now))
        tokens = min(burst, tokens + (now - last) * per_sec)
        if tokens < 1:
            _rl[key] = (tokens, now)
            return False
        _rl[key] = (tokens - 1, now)
        if len(_rl) > 20000:
            _rl.clear()
    return True


# ============================================================================ the person's phone
class GpsIn(BaseModel):
    lat: float
    lon: float
    acc: Optional[float] = None
    alt: Optional[float] = None
    speed: Optional[float] = None
    heading: Optional[float] = None
    samples: int = 1
    age_ms: Optional[int] = None


class FrameIn(BaseModel):
    t: str = Field(..., max_length=64)
    image: str = Field(..., max_length=MAX_IMAGE)
    mode: str = "in"              # in | out | visit
    gps: Optional[GpsIn] = None
    rough: bool = False           # the person chose to continue with rough GPS


class TokIn(BaseModel):
    t: str = Field(..., max_length=64)


@router.get("/checkin", include_in_schema=False)
def checkin_page():
    return FileResponse(core.STATIC / "checkin.html", headers={"Cache-Control": "no-store"})


def _today_row(c, pid):
    r = c.execute("SELECT * FROM attendance WHERE person_id=? AND day=? ORDER BY id DESC LIMIT 1", (pid, pp._today())).fetchone()
    return dict(r) if r else None


def _active_session(c, pid):
    r = c.execute("SELECT * FROM shift_sessions WHERE person_id=? AND ended IS NULL ORDER BY started DESC LIMIT 1", (pid,)).fetchone()
    if not r:
        return None
    r = dict(r)
    if r["ends_at"] and r["ends_at"] < core.now_iso():
        c.execute("UPDATE shift_sessions SET ended=?, end_reason='time is up' WHERE sid=?", (core.now_iso(), r["sid"]))
        return None
    return r


@router.get("/api/checkin/info")
def checkin_info(t: str = Query(..., max_length=64)):
    cfg = _cfg()
    with core.db() as c:
        lk, p = _link(c, t)
        if not cfg["enabled"]:
            raise HTTPException(403, "Phone check-in is switched off by the organisation.")
        a = _today_row(c, p["id"])
        last = c.execute("SELECT ts, kind, site, on_site, dist_m FROM checkins WHERE person_id=? AND kind IN ('in','out','visit') ORDER BY id DESC LIMIT 1",
                         (p["id"],)).fetchone()
        ses = _active_session(c, p["id"])
        n_sites = len(sites(c))
    return {"org": cfg["org"], "name": p["name"], "first": (p["name"] or "").split(" ")[0], "code": p.get("person_code") or "",
            "group": p.get("group_name") or "", "consent": bool(lk["consent_at"]), "consent_at": lk["consent_at"],
            "max_acc": cfg["max_acc"], "allow_rough": cfg["allow_rough"], "radius": cfg["radius"],
            "offsite": "allow" if lk["allow_offsite"] else cfg["offsite"], "anywhere": bool(lk["allow_offsite"]), "sites": n_sites,
            "liveness": cfg["liveness"], "photo": cfg["photo"],
            "shift": {"enabled": cfg["shift"], "interval": cfg["interval"], "max_hours": cfg["max_hours"]},
            "today": {"check_in": a["check_in"] if a else None, "check_out": a["check_out"] if a else None},
            "last": dict(last) if last else None,
            "sharing": ({"sid": ses["sid"], "since": ses["started"], "ends_at": ses["ends_at"], "fixes": ses["fixes"]} if ses else None)}


@router.post("/api/checkin/consent")
def checkin_consent(b: TokIn, request: Request):
    with core.db() as c:
        lk, p = _link(c, b.t)
        if not lk["consent_at"]:
            c.execute("UPDATE checkin_links SET consent_at=? WHERE token=?", (core.now_iso(), b.t))
    _audit("phone", f"Location consent given: {p['name']}", _ip(request))
    return {"ok": True}


def _log_attempt(c, pid, kind, token, img, face, request, gps, cfg, conf=None, note=""):
    snap = None
    try:
        if img is not None and face is not None:
            snap = core.save_snapshot(img, face, "checkin_" + kind)
    except Exception:
        snap = None
    c.execute("""INSERT INTO checkins(ts,day,person_id,kind,action,lat,lon,acc,flags,token,confidence,snapshot,ip,ua)
                 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (core.now_iso(), pp._today(), pid, kind, note, gps.lat if gps else None, gps.lon if gps else None,
               gps.acc if gps else None, kind, token, conf, snap, _ip(request), (request.headers.get("user-agent") or "")[:200]))


@router.post("/api/checkin/frame")
def checkin_frame(b: FrameIn, request: Request):
    cfg = _cfg()
    if not cfg["enabled"]:
        raise HTTPException(403, "Phone check-in is switched off by the organisation.")
    if not _rate("f" + b.t):
        raise HTTPException(429, "Too fast. Hold the phone still.")
    mode = b.mode if b.mode in ("in", "out", "visit") else "in"
    with core.db() as c:
        lk, p = _link(c, b.t)
    if not lk["consent_at"]:
        raise HTTPException(409, "Please read and accept the location notice first.")
    pid = p["id"]
    first = (p["name"] or "").split(" ")[0] or "the owner"

    # ---- location first: the exact place is the point of this page
    g = b.gps
    if g is None or not geo._valid(g.lat, g.lon, g.acc):
        return {"state": "need_location", "prompt": "Allow location so your exact place can be saved."}
    if g.age_ms is not None and g.age_ms > 120000:
        return {"state": "need_location", "prompt": "Your location reading is old. Wait for a fresh reading."}
    rough = g.acc is None or g.acc > cfg["max_acc"]
    if rough and not (cfg["allow_rough"] and b.rough):
        return {"state": "need_better_location", "acc": g.acc, "max_acc": cfg["max_acc"], "allow_rough": cfg["allow_rough"],
                "prompt": f"Your location is only accurate to ±{round(g.acc or 0)} m. Go outside or near a window and wait a few seconds."}

    # ---- live face
    try:
        img = core.decode_data_url(b.image)
    except Exception:
        raise HTTPException(400, "The camera picture could not be read.")
    s = core.get_settings()
    thr, min_size = float(s["match_threshold"]), int(s["min_face_size"])
    faces = list(core.engine.detect(img))
    if not faces:
        return {"state": "no_face", "prompt": "Look straight at the camera, with your face in the circle."}
    face = max(faces, key=lambda f: f[2] * f[3])
    if min(face[2], face[3]) < min_size * 0.6:
        return {"state": "too_far", "prompt": "Bring the phone a little closer to your face."}
    feat, _ = core.engine.embed(img, face)
    mpid, score = core.engine.match(feat)
    if mpid != pid or score < thr:
        n = _mismatch.get(b.t, 0) + 1
        _mismatch[b.t] = n
        if n in (4, 25):             # a few misses can be a bad frame; keep evidence of a real mismatch
            with core.db() as c:
                _log_attempt(c, pid, "mismatch", b.t, img, face, request, g, cfg, round(max(score, 0), 3),
                             "someone else" if mpid and mpid != pid and score >= thr else "not recognised")
            _audit("phone", f"Phone check-in refused (face does not match): link of {p['name']}", _ip(request))
        return {"state": "not_you", "prompt": f"This face does not match {first}. Only {first} can use this link. Good light on your face helps."}
    _mismatch.pop(b.t, None)

    from app import liveness as lv
    lcfg = dict(lv.settings(s))
    lcfg["mode"] = cfg["liveness"]
    live = lv.gate_check("phone-checkin:" + b.t[:10], pid, img, face, lcfg)
    st = live.get("state")
    live_txt = "head turn confirmed" if live.get("reason") == "head turn confirmed" else (live.get("reason") or st or "")
    if st == "off":
        if cfg["require_live"]:
            return {"state": "unavailable", "prompt": "The anti-photo check is not ready on the AuraScan server. Ask the admin (it downloads its models on first start)."}
        live_txt = "anti-photo check not available"
    elif st == "spoof":
        with core.db() as c:
            _log_attempt(c, pid, "spoof", b.t, img, face, request, g, cfg, round(score, 3), live.get("reason") or "")
        _audit("phone", f"Phone check-in refused (photo or screen): link of {p['name']}", _ip(request))
        return {"state": "spoof", "prompt": "That looked like a photo or a screen. Use your real face, then try again."}
    elif st != "pass":
        return {"state": st or "verifying", "prompt": live.get("prompt") or "Hold still", "seconds_left": live.get("seconds_left")}

    # ---- passed: record it
    return _record(lk, p, mode, g, rough, img, face, round(score, 3), live_txt, request, cfg)


def _record(lk, p, mode, g, rough, img, face, conf, live_txt, request, cfg):
    pid, name = p["id"], p["name"]
    now = datetime.now()
    ts, day = now.strftime("%Y-%m-%d %H:%M:%S"), now.strftime("%Y-%m-%d")
    with core.db() as c:
        L = pp.Loc(c)
        site, dist, on = nearest_site(c, g.lat, g.lon, g.acc, cfg, L)
        flags = []
        if rough:
            flags.append("rough-gps")
        offsite_rule = "allow" if lk["allow_offsite"] else cfg["offsite"]
        if site is not None and not on:
            if offsite_rule == "block" and mode != "visit":
                _log_attempt(c, pid, "blocked", lk["token"], img, face, request, g, cfg, conf, f"{_fmt_dist(dist)} from {site['name']}")
                return {"state": "offsite_blocked", "dist_m": dist, "site": site["name"],
                        "prompt": f"You are {_fmt_dist(dist)} from {site['name']}. Check-in is only allowed at a work place."}
            if offsite_rule == "flag":
                flags.append("off-site")
        # impossible jump since the person's previous GPS position
        prev = c.execute("""SELECT ts, lat, lon, acc FROM geo_fixes WHERE dtype='person' AND dkey=? ORDER BY id DESC LIMIT 1""", (str(pid),)).fetchone()
        if prev:
            secs = geo._secs_between(prev["ts"], ts) or 0
            d = (geo._dist(prev["lat"], prev["lon"], g.lat, g.lon) or 0) - (prev["acc"] or 0) - (g.acc or 0)
            if d > 2000 and d / max(secs, 1) * 3.6 > 300:
                flags.append("impossible-jump")
        recent = c.execute("SELECT ts, lat, lon FROM checkins WHERE token=? AND kind=? AND ts>=? ORDER BY id DESC LIMIT 1",
                           (lk["token"], mode, (now - timedelta(seconds=45)).strftime("%Y-%m-%d %H:%M:%S"))).fetchone()
        if recent and (geo._dist(recent["lat"], recent["lon"], g.lat, g.lon) or 0) > 25:
            recent = None                      # a new place: a real new report, not a double tap
    if recent:
        return {"state": "done", "repeat": True, "kind": mode, "time": recent["ts"][11:19],
                "message": "Already saved a moment ago.", "coords": coords_info(g.lat, g.lon, g.acc)}

    camera = cfg["camera"]
    action = None
    if mode in ("in", "out"):
        action = core.record_attendance(pid, camera, at=now, direction=mode)
        if action == "skip":
            action = "passage"
    snap = None
    if cfg["photo"]:
        try:
            snap = core.save_snapshot(img, face, "checkin")
        except Exception:
            snap = None
    gps_fix = geo.add_fix("person", str(pid), f"Phone of {name}", g.lat, g.lon, g.acc, source="checkin", by_user=name,
                          ip=_ip(request), alt=g.alt, speed=g.speed, heading=g.heading, ts=ts)
    method = "phone-gps" if not rough else "phone-gps-rough"
    if site is not None and on:
        place_text = f"{site['name']} ({_fmt_dist(dist)} away)"
    elif site is not None:
        place_text = f"Off-site · {_fmt_dist(dist)} from {site['name']}"
    else:
        place_text = "Phone GPS"
    stamp_cols = dict(lat=round(g.lat, 7), lon=round(g.lon, 7), acc=g.acc, method=method, gps_lat=round(g.lat, 7), gps_lon=round(g.lon, 7),
                      gps_acc=g.acc, gps_age=int((g.age_ms or 0) / 1000), fix_id=gps_fix.get("id"),
                      building=(site or {}).get("building", "") if on else "", floor=(site or {}).get("floor", "") if on else "",
                      room=(site or {}).get("room", "") if on else "", checkpoint=(site["name"] if site is not None and on else "Phone check-in"),
                      device=f"Phone of {name}", node=(site or {}).get("node") or "" if on else "", place_text=place_text)
    kind_txt = {"in": "checked in", "out": "checked out", "visit": "reported their location"}[mode]
    with core.db() as c:
        cur = c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                        (pid, name, "granted", conf, camera, snap, ts))
        eid = cur.lastrowid
        _stamp(c, "EV", eid, ts, day, pid, stamp_cols)
        att_id = None
        if action in ("check_in", "check_out", "back_in", "seen"):
            a = c.execute("SELECT id, check_in FROM attendance WHERE person_id=? AND day=? ORDER BY id DESC LIMIT 1", (pid, day)).fetchone()
            if a:
                att_id = a["id"]
                if action == "check_in" or (a["check_in"] == ts):
                    _stamp(c, "AT", att_id, ts, day, pid, stamp_cols, replace=True)
        cur = c.execute("""INSERT INTO checkins(ts,day,person_id,kind,action,lat,lon,acc,alt,samples,gps_age,on_site,site,site_node,dist_m,flags,
                           token,event_id,att_id,liveness,confidence,snapshot,ip,ua) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (ts, day, pid, mode, action or "", round(g.lat, 7), round(g.lon, 7), g.acc, g.alt, max(1, int(g.samples or 1)),
                         int((g.age_ms or 0) / 1000), None if site is None else int(bool(on)), (site or {}).get("name"), (site or {}).get("node"),
                         dist, ",".join(flags), lk["token"], eid, att_id, live_txt, conf, snap, _ip(request),
                         (request.headers.get("user-agent") or "")[:200]))
        cid = cur.lastrowid
        c.execute("UPDATE checkin_links SET last_used=?, uses=uses+1 WHERE token=?", (ts, lk["token"]))
        ended = None
        if mode == "out":
            ses = _active_session(c, pid)
            if ses:
                c.execute("UPDATE shift_sessions SET ended=?, end_reason='checked out' WHERE sid=?", (ts, ses["sid"]))
                ended = ses["sid"]
        a = _today_row(c, pid)
    # the same hooks as a gate: guardian messages, webhooks, door rules ...
    with core.db() as c:
        ps_before = c.execute("SELECT COALESCE(MAX(id),0) FROM passages").fetchone()[0] if "passages" in pp._tables(c) else None
    try:
        person = dict(core.engine.people.get(pid, {})) or p
        core._run_hooks({"type": "granted", "person_id": pid, "person": person, "camera": camera, "action": action if mode != "visit" else None,
                         "confidence": conf, "img": img, "face": face, "snapshot": snap, "source": "phone-checkin",
                         "item": {"person_id": pid, "name": name, "status": "granted", "action": action}, "live": True})
    except Exception as e:
        print("[checkin] hooks:", e)
    if ps_before is not None:          # gate passes made by those hooks get the same exact phone position
        try:
            with core.db() as c:
                for r in c.execute("SELECT id, ts FROM passages WHERE id>? AND person_id=?", (ps_before, pid)).fetchall():
                    _stamp(c, "PS", r["id"], r["ts"] or ts, (r["ts"] or ts)[:10], pid, stamp_cols, replace=True)
        except Exception as e:
            print("[checkin] passage stamp:", e)
    _audit(name, f"Phone {kind_txt}: {name}", f"{g.lat:.6f},{g.lon:.6f} ±{round(g.acc or 0)} m · {place_text}" + (f" · {','.join(flags)}" if flags else ""))
    msg = {"check_in": "Checked in", "check_out": "Checked out", "back_in": "Welcome back, checked in again",
           "seen": "Already checked in today, your location was updated", "passage": "Location saved"}.get(action or "", "Location saved")
    return {"state": "done", "id": cid, "kind": mode, "action": action, "message": msg, "time": ts[11:19], "day": day,
            "coords": coords_info(g.lat, g.lon, g.acc), "site": (site or {}).get("name"), "dist_m": dist,
            "on_site": None if site is None else bool(on), "flags": flags, "liveness": live_txt,
            "today": {"check_in": a["check_in"] if a else None, "check_out": a["check_out"] if a else None},
            "shift_offer": cfg["shift"] and mode in ("in", "visit"), "shift_ended": bool(ended),
            "shift": {"interval": cfg["interval"], "max_hours": cfg["max_hours"]}}


def _stamp(c, rtype, rid, ts, day, pid, cols, replace=False):
    verb = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
    c.execute(f"""{verb} INTO geo_stamps(rtype,rid,ts,day,person_id,lat,lon,acc,method,gps_lat,gps_lon,gps_acc,gps_age,fix_id,
                  building,floor,room,checkpoint,device,node,place_text,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (rtype, rid, ts, day, pid, cols["lat"], cols["lon"], cols["acc"], cols["method"], cols["gps_lat"], cols["gps_lon"],
               cols["gps_acc"], cols["gps_age"], cols["fix_id"], cols["building"], cols["floor"], cols["room"], cols["checkpoint"],
               cols["device"], cols["node"], cols["place_text"], core.now_iso()))


# ---- live location during a shift
class ShiftStartIn(BaseModel):
    t: str = Field(..., max_length=64)
    checkin_id: int


class ShiftFixIn(BaseModel):
    sid: str = Field(..., max_length=64)
    lat: float
    lon: float
    acc: Optional[float] = None
    alt: Optional[float] = None
    speed: Optional[float] = None
    heading: Optional[float] = None
    battery: str = Field("", max_length=20)


class ShiftStopIn(BaseModel):
    sid: str = Field("", max_length=64)
    t: str = Field("", max_length=64)


@router.post("/api/checkin/shift/start")
def shift_start(b: ShiftStartIn, request: Request):
    cfg = _cfg()
    if not cfg["shift"]:
        raise HTTPException(403, "Live location sharing is switched off by the organisation.")
    with core.db() as c:
        lk, p = _link(c, b.t)
        ci = c.execute("SELECT * FROM checkins WHERE id=? AND token=? AND kind IN ('in','visit')", (b.checkin_id, b.t)).fetchone()
        if not ci or (geo._secs_between(ci["ts"], core.now_iso()) or 0) > 900:
            raise HTTPException(409, "Check in with your face first (sharing starts right after a check-in).")
        ses = _active_session(c, p["id"])
        if ses:
            return {"sid": ses["sid"], "interval": cfg["interval"], "ends_at": ses["ends_at"], "already": True}
        sid = secrets.token_urlsafe(24)
        ends = (datetime.now() + timedelta(hours=cfg["max_hours"])).strftime("%Y-%m-%d %H:%M:%S")
        c.execute("""INSERT INTO shift_sessions(sid,token,person_id,checkin_id,started,ends_at,last_ts,last_lat,last_lon,last_acc,fixes)
                     VALUES(?,?,?,?,?,?,?,?,?,?,0)""", (sid, b.t, p["id"], b.checkin_id, core.now_iso(), ends, ci["ts"], ci["lat"], ci["lon"], ci["acc"]))
    _audit(p["name"], f"Live location sharing started by {p['name']}", f"until {ends[11:16]}")
    return {"sid": sid, "interval": cfg["interval"], "ends_at": ends}


@router.post("/api/checkin/shift/fix")
def shift_fix(b: ShiftFixIn, request: Request):
    if not _rate("s" + b.sid, per_sec=0.5, burst=6):
        return {"ok": False, "active": True, "next_s": 30}
    cfg = _cfg()
    with core.db() as c:
        r = c.execute("SELECT * FROM shift_sessions WHERE sid=?", (b.sid,)).fetchone()
        if not r:
            raise HTTPException(404, "Sharing session not found.")
        r = dict(r)
        if r["ended"]:
            return {"ok": False, "active": False, "reason": r["end_reason"] or "stopped"}
        lk = c.execute("SELECT * FROM checkin_links WHERE token=?", (r["token"],)).fetchone()
        if not cfg["shift"] or not lk or lk["revoked"]:
            c.execute("UPDATE shift_sessions SET ended=?, end_reason=? WHERE sid=?", (core.now_iso(), "switched off by the organisation", b.sid))
            return {"ok": False, "active": False, "reason": "switched off by the organisation"}
        if r["ends_at"] and r["ends_at"] < core.now_iso():
            c.execute("UPDATE shift_sessions SET ended=?, end_reason='time is up' WHERE sid=?", (core.now_iso(), b.sid))
            return {"ok": False, "active": False, "reason": "the maximum sharing time is over"}
        p = _person(c, r["person_id"]) or {"name": "?"}
    if not geo._valid(b.lat, b.lon, b.acc):
        raise HTTPException(400, "That location is not valid.")
    res = geo.add_fix("person", str(r["person_id"]), f"Phone of {p['name']}", b.lat, b.lon, b.acc, source="shift", by_user=p["name"],
                      ip=_ip(request), alt=b.alt, speed=b.speed, heading=b.heading)
    with core.db() as c:
        c.execute("""UPDATE shift_sessions SET last_ts=?, last_lat=?, last_lon=?, last_acc=?, battery=?, fixes=fixes+? WHERE sid=?""",
                  (core.now_iso(), round(b.lat, 7), round(b.lon, 7), b.acc, b.battery, 1 if res.get("stored") else 0, b.sid))
    return {"ok": True, "active": True, "next_s": cfg["interval"], "ends_at": r["ends_at"]}


@router.post("/api/checkin/shift/stop")
def shift_stop(b: ShiftStopIn):
    with core.db() as c:
        if b.sid:
            r = c.execute("SELECT * FROM shift_sessions WHERE sid=?", (b.sid,)).fetchone()
        else:
            lk, p = _link(c, b.t, need_active=False)
            r = c.execute("SELECT * FROM shift_sessions WHERE token=? AND ended IS NULL ORDER BY started DESC LIMIT 1", (b.t,)).fetchone()
        if not r:
            return {"ok": True}
        if not r["ended"]:
            c.execute("UPDATE shift_sessions SET ended=?, end_reason='stopped by the person' WHERE sid=?", (core.now_iso(), r["sid"]))
            p = _person(c, r["person_id"]) or {"name": "?"}
            _audit(p["name"], f"Live location sharing stopped by {p['name']}")
    return {"ok": True}


# ============================================================================ staff
def _staff_only(user=Depends(core.current_user)):
    if user.get("role") not in ("admin", "operator"):
        raise HTTPException(403, "Only admins and operators can see people's exact locations.")
    return user


def _session_view(r, cfg, names=None):
    r = dict(r)
    age = geo._secs_between(r["last_ts"], core.now_iso()) if r.get("last_ts") else None
    lost = age is not None and age > max(3 * cfg["interval"], 300)
    return {"sid": r["sid"], "person_id": r["person_id"], "name": (names or {}).get(r["person_id"]), "ref": f"P:{r['person_id']}",
            "since": r["started"], "ends_at": r["ends_at"], "ended": r["ended"], "end_reason": r["end_reason"], "fixes": r["fixes"],
            "battery": r.get("battery") or "", "last": coords_info(r["last_lat"], r["last_lon"], r["last_acc"]) if r.get("last_lat") is not None else None,
            "last_ts": r["last_ts"], "age_s": age, "status": "ended" if r["ended"] else ("signal lost" if lost else "live")}


def _ci_view(r, names=None):
    r = dict(r)
    return {"id": r["id"], "ts": r["ts"], "person_id": r["person_id"], "name": (names or {}).get(r["person_id"]), "ref": f"P:{r['person_id']}",
            "event_ref": f"EV:{r['event_id']}" if r.get("event_id") else None, "kind": r["kind"], "action": r["action"],
            "coords": coords_info(r["lat"], r["lon"], r["acc"]), "samples": r["samples"], "site": r["site"], "dist_m": r["dist_m"],
            "on_site": None if r["on_site"] is None else bool(r["on_site"]), "flags": [f for f in (r["flags"] or "").split(",") if f],
            "liveness": r["liveness"], "confidence": r["confidence"], "photo": bool(r["snapshot"])}


def _names(c, ids):
    ids = list({i for i in ids if i})
    if not ids:
        return {}
    return {r["id"]: r["name"] for r in c.execute(f"SELECT id, name FROM people WHERE id IN ({','.join('?' * len(ids))})", ids)}


def link_bases(request: Request):
    """Addresses a phone can open (best first): the public link (anywhere, https), the computer's https
    network address (same Wi-Fi), then the address in use now."""
    import os
    out = []
    pub = (core.setting("public_url") or "").strip().rstrip("/")
    if pub.startswith("https://"):
        out.append({"url": pub, "label": "Public link (works anywhere)", "https": True})
    try:
        ips = _pro.lan_addresses() if _pro is not None else []
    except Exception:
        ips = []
    hp = os.environ.get("AURASCAN_HTTPS_PORT")
    if hp:
        out += [{"url": f"https://{ip}:{hp}", "label": "Same Wi-Fi (secure)", "https": True} for ip in ips]
    cur = str(request.base_url).rstrip("/")
    host = request.url.hostname or ""
    if not any(o["url"] == cur for o in out):
        local = host in ("localhost", "127.0.0.1", "::1")
        out.append({"url": cur, "label": "This address" + (" (this computer only)" if local else "" if request.url.scheme == "https" else " (no GPS on phones: not https)"),
                    "https": request.url.scheme == "https" and not local})
    if not hp and not pub:
        port = request.url.port or 80
        out += [{"url": f"http://{ip}:{port}", "label": "Same Wi-Fi (not secure: phones will not share GPS)", "https": False}
                for ip in ips if f"http://{ip}:{port}" != cur]
    return out


@router.get("/api/checkin/overview")
def overview(request: Request, user=Depends(_staff_only)):
    cfg = _cfg()
    day = pp._today()
    with core.db() as c:
        rec = c.execute("SELECT * FROM checkins ORDER BY id DESC LIMIT 60").fetchall()
        ses = c.execute("SELECT * FROM shift_sessions WHERE ended IS NULL OR ended>=? ORDER BY started DESC LIMIT 80", (day,)).fetchall()
        names = _names(c, [r["person_id"] for r in rec] + [r["person_id"] for r in ses])
        cnt = {k: n for k, n in c.execute("SELECT kind, COUNT(*) FROM checkins WHERE day=? GROUP BY kind", (day,))}
        offsite = c.execute("SELECT COUNT(*) FROM checkins WHERE day=? AND flags LIKE '%off-site%'", (day,)).fetchone()[0]
        links = c.execute("SELECT COUNT(*) FROM checkin_links WHERE revoked=0 AND (expires IS NULL OR expires>?)", (time.time(),)).fetchone()[0]
        st = sites(c)
        for r in ses:          # expire overdue sessions on read
            if not r["ended"] and r["ends_at"] and r["ends_at"] < core.now_iso():
                c.execute("UPDATE shift_sessions SET ended=?, end_reason='time is up' WHERE sid=?", (core.now_iso(), r["sid"]))
    s = core.get_settings()
    return {"settings": {k: s.get(k, v) for k, v in CHECKIN_DEFAULTS.items()}, "config": cfg,
            "today": {"in": cnt.get("in", 0), "out": cnt.get("out", 0), "visit": cnt.get("visit", 0), "offsite": offsite,
                      "refused": sum(cnt.get(k, 0) for k in ("mismatch", "spoof", "blocked"))},
            "recent": [_ci_view(r, names) for r in rec], "sharing": [_session_view(r, cfg, names) for r in ses],
            "sites": st, "links": links, "bases": link_bases(request)}


class LinksIn(BaseModel):
    person_ids: List[int] = []
    group: str = Field("", max_length=80)
    days: int = 0
    allow_offsite: bool = False
    renew: bool = False


@router.get("/api/checkin/links")
def list_links(q: str = Query("", max_length=80), user=Depends(_staff_only)):
    with core.db() as c:
        rows = c.execute("""SELECT l.*, p.name, p.person_code, p.group_name, p.phone FROM checkin_links l JOIN people p ON p.id=l.person_id
                            WHERE l.revoked=0 AND (?='' OR p.name LIKE ? OR p.person_code LIKE ? OR p.group_name LIKE ?)
                            ORDER BY p.name LIMIT 500""", (q, f"%{q}%", f"%{q}%", f"%{q}%")).fetchall()
    return {"links": [{"token": r["token"], "path": f"/checkin?t={r['token']}", "person_id": r["person_id"], "ref": f"P:{r['person_id']}",
                       "name": r["name"], "code": r["person_code"], "group": r["group_name"], "phone": r["phone"] or "",
                       "created_at": r["created_at"], "expires": datetime.fromtimestamp(r["expires"]).strftime("%Y-%m-%d") if r["expires"] else None,
                       "expired": bool(r["expires"] and r["expires"] < time.time()), "last_used": r["last_used"], "uses": r["uses"],
                       "consent": bool(r["consent_at"]), "anywhere": bool(r["allow_offsite"])} for r in rows]}


@router.post("/api/checkin/links")
def make_links(b: LinksIn, user=Depends(_staff_only)):
    cfg = _cfg()
    days = b.days or cfg["link_days"]
    days = min(max(int(days), 1), 3650)
    with core.db() as c:
        ids = [int(i) for i in b.person_ids][:2000]
        if b.group:
            ids += [r["id"] for r in c.execute("SELECT id FROM people WHERE group_name=? AND COALESCE(active,1)=1", (b.group,))]
        ids = list(dict.fromkeys(ids))
        if not ids:
            raise HTTPException(400, "Choose a person or a group.")
        out = []
        for pid in ids:
            p = _person(c, pid)
            if not p:
                continue
            cur = c.execute("SELECT * FROM checkin_links WHERE person_id=? AND revoked=0 AND (expires IS NULL OR expires>?) ORDER BY created_at DESC LIMIT 1",
                            (pid, time.time())).fetchone()
            if cur and not b.renew:
                tok = cur["token"]
                if b.allow_offsite and not cur["allow_offsite"]:
                    c.execute("UPDATE checkin_links SET allow_offsite=1 WHERE token=?", (tok,))
                new = False
            else:
                if cur:
                    c.execute("UPDATE checkin_links SET revoked=1, revoked_at=? WHERE person_id=? AND revoked=0", (core.now_iso(), pid))
                    c.execute("UPDATE shift_sessions SET ended=?, end_reason='link renewed' WHERE person_id=? AND ended IS NULL", (core.now_iso(), pid))
                tok = secrets.token_urlsafe(18)
                c.execute("""INSERT INTO checkin_links(token,person_id,created_by,created_at,expires,allow_offsite) VALUES(?,?,?,?,?,?)""",
                          (tok, pid, user.get("username"), core.now_iso(), time.time() + days * 86400, int(b.allow_offsite)))
                new = True
            out.append({"person_id": pid, "name": p["name"], "phone": p.get("phone") or "", "token": tok, "path": f"/checkin?t={tok}", "new": new})
    _audit(user.get("username"), f"Phone check-in links made for {len(out)} people", b.group or ", ".join(x["name"] for x in out[:5]))
    return {"links": out, "days": days, "org": cfg["org"]}


class LinkEditIn(BaseModel):
    allow_offsite: bool


@router.put("/api/checkin/links/{lt}")
def edit_link(lt: str, b: LinkEditIn, user=Depends(_staff_only)):
    with core.db() as c:
        if not c.execute("UPDATE checkin_links SET allow_offsite=? WHERE token=?", (int(b.allow_offsite), lt)).rowcount:
            raise HTTPException(404, "Link not found")
    return {"ok": True}


@router.delete("/api/checkin/links/{lt}")
def revoke_link(lt: str, user=Depends(_staff_only)):
    with core.db() as c:
        r = c.execute("SELECT person_id FROM checkin_links WHERE token=?", (lt,)).fetchone()
        if not r:
            raise HTTPException(404, "Link not found")
        c.execute("UPDATE checkin_links SET revoked=1, revoked_at=? WHERE token=?", (core.now_iso(), lt))
        c.execute("UPDATE shift_sessions SET ended=?, end_reason='link switched off by staff' WHERE token=? AND ended IS NULL", (core.now_iso(), lt))
        n = (_person(c, r["person_id"]) or {}).get("name")
    _audit(user.get("username"), f"Phone check-in link switched off: {n}")
    return {"ok": True}


class SiteIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    lat: float
    lon: float
    radius_m: float = 0
    note: str = Field("", max_length=200)


@router.post("/api/checkin/sites")
def add_site(b: SiteIn, user=Depends(_staff_only)):
    if not geo._valid(b.lat, b.lon, None):
        raise HTTPException(400, "Those coordinates are not valid.")
    with core.db() as c:
        cur = c.execute("INSERT INTO checkin_sites(name,lat,lon,radius_m,note,created_by,created_at) VALUES(?,?,?,?,?,?,?)",
                        (b.name.strip(), round(b.lat, 7), round(b.lon, 7), (min(max(b.radius_m, 20), 50000) if b.radius_m else None),
                         b.note, user.get("username"), core.now_iso()))
    _audit(user.get("username"), f"Check-in place added: {b.name}", f"{b.lat:.6f},{b.lon:.6f}")
    return {"ok": True, "id": cur.lastrowid}


@router.delete("/api/checkin/sites/{sid}")
def del_site(sid: int, user=Depends(_staff_only)):
    with core.db() as c:
        c.execute("DELETE FROM checkin_sites WHERE id=?", (sid,))
    return {"ok": True}


class CheckinSettingsIn(BaseModel):
    checkin_enabled: Optional[bool] = None
    checkin_max_acc: Optional[float] = None
    checkin_allow_rough: Optional[bool] = None
    checkin_radius_m: Optional[float] = None
    checkin_offsite: Optional[str] = None
    checkin_liveness: Optional[str] = None
    checkin_require_live: Optional[bool] = None
    checkin_photo: Optional[bool] = None
    checkin_link_days: Optional[int] = None
    shift_enabled: Optional[bool] = None
    shift_interval_s: Optional[int] = None
    shift_max_hours: Optional[float] = None


@router.put("/api/checkin/settings")
def save_settings(b: CheckinSettingsIn, user=Depends(core.admin_only)):
    vals = {}
    for k, v in b.dict(exclude_none=True).items():
        if isinstance(v, bool):
            v = "1" if v else "0"
        elif k == "checkin_offsite":
            v = v if v in ("allow", "flag", "block") else "flag"
        elif k == "checkin_liveness":
            v = v if v in ("strict", "standard") else "strict"
        vals[k] = str(v)
    with core.db() as c:
        for k, v in vals.items():
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, v))
    _audit(user.get("username"), "Phone check-in settings changed", ", ".join(f"{k}={v}" for k, v in vals.items()))
    return {"ok": True, "config": _cfg()}


@router.post("/api/checkin/sharing/{sid}/stop")
def staff_stop(sid: str, user=Depends(_staff_only)):
    with core.db() as c:
        c.execute("UPDATE shift_sessions SET ended=?, end_reason=? WHERE sid=? AND ended IS NULL",
                  (core.now_iso(), f"stopped by {user.get('username')}", sid))
    _audit(user.get("username"), "Live location sharing stopped by staff", sid[:8])
    return {"ok": True}


@router.get("/api/checkin/track")
def track(pid: int, day: str = Query("", max_length=10), user=Depends(_staff_only)):
    day = day or pp._today()
    with core.db() as c:
        pts = [{"lat": r["lat"], "lon": r["lon"], "acc": r["acc"], "ts": r["ts"], "source": r["source"]}
               for r in c.execute("SELECT * FROM geo_fixes WHERE dtype='person' AND dkey=? AND ts LIKE ? ORDER BY id", (str(pid), f"{day}%"))]
        cis = [_ci_view(r) for r in c.execute("SELECT * FROM checkins WHERE person_id=? AND day=? ORDER BY id", (pid, day))]
        ses = c.execute("SELECT * FROM shift_sessions WHERE person_id=? ORDER BY started DESC LIMIT 1", (pid,)).fetchone()
    km = 0.0
    for a, b2 in zip(pts, pts[1:]):
        km += (geo._dist(a["lat"], a["lon"], b2["lat"], b2["lon"]) or 0) / 1000
    return {"day": day, "points": pts, "checkins": cis, "km": round(km, 2),
            "sharing": _session_view(ses, _cfg()) if ses else None}


@router.get("/api/checkin/export.csv")
def export_csv(frm: str = Query("", max_length=10), to: str = Query("", max_length=10), user=Depends(_staff_only)):
    frm = frm or (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    to = to or pp._today()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Time", "Name", "ID number", "Group", "What", "Attendance", "Latitude", "Longitude", "Accuracy (m)",
                "Plus Code", "Degrees", "Nearest place", "Distance (m)", "On site", "Flags", "Face check", "Map", "Google Maps (paste this)"])
    with core.db() as c:
        rows = c.execute("""SELECT k.*, p.name, p.person_code, p.group_name FROM checkins k LEFT JOIN people p ON p.id=k.person_id
                            WHERE k.day BETWEEN ? AND ? ORDER BY k.ts""", (frm, to)).fetchall()
    for r in rows:
        ci = coords_info(r["lat"], r["lon"], r["acc"]) or {}
        w.writerow([r["day"], r["ts"][11:19], r["name"], r["person_code"], r["group_name"],
                    {"in": "Check-in", "out": "Check-out", "visit": "I am here", "mismatch": "REFUSED: face did not match",
                     "spoof": "REFUSED: photo/screen", "blocked": "REFUSED: off-site"}.get(r["kind"], r["kind"]),
                    r["action"], ci.get("lat", ""), ci.get("lon", ""), r["acc"] if r["acc"] is not None else "", ci.get("plus_code", ""),
                    ci.get("dms", ""), r["site"] or "", r["dist_m"] if r["dist_m"] is not None else "",
                    "" if r["on_site"] is None else ("yes" if r["on_site"] else "no"), r["flags"] or "", r["liveness"] or "", ci.get("google", ""), ci.get("maps", "")])
    _audit(user.get("username"), "Phone check-ins exported", f"{frm} to {to}")
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="aurascan-phone-checkins-{frm}-to-{to}.csv"'})


@router.get("/api/geo/coords")
def api_coords(lat: float, lon: float, user=Depends(core.current_user)):
    """Plus Code / degrees-minutes-seconds / map links for any coordinates (used by the drawers)."""
    if not geo._valid(lat, lon, None):
        raise HTTPException(400, "Not valid coordinates")
    return coords_info(lat, lon)


core.app.include_router(router)


# ============================================================================ Organisation Brain
_g_orig = {"_how": geo._how, "_last_known": geo._last_known, "node_detail": pp.node_detail, "sense": pp.sense}


def _how(st):
    m = st.get("method") or ""
    acc = f"±{round(st['acc'])} m" if st.get("acc") is not None else ""
    if m == "phone-gps":
        return f"GPS of the person's own phone at a face-verified check-in ({acc})"
    if m == "phone-gps-rough":
        return f"Rough GPS of the person's own phone at a face-verified check-in ({acc})"
    if m == "shift-gps":
        return f"Live location shared from the person's phone ({acc})"
    return _g_orig["_how"](st)


geo._how = _how


def _live_loc(r):
    loc = {"lat": r["lat"], "lon": r["lon"], "acc": r["acc"], "method": "shift-gps", "frozen": True, "map": True, "exact": True,
           "checkpoint": "Live location (phone)", "text": "Live location from their phone"}
    loc["how"] = _how({"method": "shift-gps", "acc": r["acc"]})
    loc["coords"] = coords_info(r["lat"], r["lon"], r["acc"])
    return loc


def _last_known(c, L, pids, hide=False):
    out = _g_orig["_last_known"](c, L, pids, hide)
    pids = [p for p in pids if p]
    if not pids or hide:
        return out
    for i in range(0, len(pids), 400):
        ch = [str(p) for p in pids[i:i + 400]]
        q = ",".join("?" * len(ch))
        for r in c.execute(f"""SELECT f.* FROM geo_fixes f JOIN (SELECT dkey, MAX(id) m FROM geo_fixes WHERE dtype='person' AND source='shift'
                               AND dkey IN ({q}) GROUP BY dkey) x ON x.m=f.id""", ch):
            pid = int(r["dkey"])
            cur = out.get(pid)
            if not cur or (r["ts"] or "") > (cur.get("when") or ""):
                out[pid] = {"loc": _live_loc(r), "when": r["ts"], "ref": f"P:{pid}", "what": "Live location shared from their phone"}
    for v in out.values():
        lo = v.get("loc") or {}
        if lo.get("lat") is not None and "coords" not in lo:
            lo["coords"] = coords_info(lo["lat"], lo["lon"], lo.get("acc"))
    return out


geo._last_known = _last_known


def node_detail(user, nid):
    d = _g_orig["node_detail"](user, nid)
    try:
        kind, _, key = nid.partition(":")
        # "Precise location now": use the place frozen with that exact record (phone GPS / scanner GPS)
        if kind == "P" and d.get("location") and d.get("last_ref") and not d["location"].get("frozen"):
            sk = geo._split_ref(d["last_ref"])
            if sk:
                with core.db() as c:
                    S = geo._stamps_for(c, [sk])
                if sk in S:
                    d["location"] = geo.frozen_loc(d["location"], S[sk])
        for k in ("location", "last_known"):
            lo = d.get(k) if k == "location" else (d.get(k) or {}).get("loc")
            if lo and lo.get("lat") is not None:
                lo["coords"] = coords_info(lo["lat"], lo["lon"], lo.get("acc"))
        if kind == "P" and key.isdigit() and pp._staff(user) and not pp._hide(user):
            pid = int(key)
            cfg = _cfg()
            day = pp._today()
            with core.db() as c:
                lk = c.execute("SELECT token, last_used, consent_at, allow_offsite FROM checkin_links WHERE person_id=? AND revoked=0 ORDER BY created_at DESC LIMIT 1",
                               (pid,)).fetchone()
                ses = c.execute("SELECT * FROM shift_sessions WHERE person_id=? ORDER BY started DESC LIMIT 1", (pid,)).fetchone()
                cis = [_ci_view(r) for r in c.execute("SELECT * FROM checkins WHERE person_id=? ORDER BY id DESC LIMIT 12", (pid,))]
                path = [{"lat": r["lat"], "lon": r["lon"], "acc": r["acc"], "ts": r["ts"]}
                        for r in c.execute("SELECT lat, lon, acc, ts FROM geo_fixes WHERE dtype='person' AND dkey=? AND ts LIKE ? ORDER BY id DESC LIMIT 300",
                                           (str(pid), f"{day}%"))][::-1]
            sv = _session_view(ses, cfg) if ses else None
            d["phone"] = {"has_link": bool(lk), "token": lk["token"] if lk else None, "last_used": lk["last_used"] if lk else None,
                          "anywhere": bool(lk and lk["allow_offsite"]), "sharing": sv, "checkins": cis, "path": path}
            if sv and sv["status"] != "ended" and sv["last"]:
                if True:                       # shown while sharing is on, next to the latest sighting
                    d["live_gps"] = {"loc": {**_live_loc({"lat": sv["last"]["lat"], "lon": sv["last"]["lon"], "acc": sv["last"]["acc"]}),
                                             "text": "Live location from their phone" + (" (signal lost)" if sv["status"] == "signal lost" else ""), "frozen": False},
                                     "when": sv["last_ts"], "status": sv["status"]}
            if cis and d.get("stored") is not None:
                with core.db() as c:
                    n = c.execute("SELECT COUNT(*) FROM checkins WHERE person_id=?", (pid,)).fetchone()[0]
                d["stored"].append({"table": "checkins", "rows": n})
    except Exception as e:
        print("[checkin] node extras skipped:", e)
    return d


pp.node_detail = node_detail


def sense(user, day):
    r = _g_orig["sense"](user, day)
    try:
        if not pp._staff(user):
            return r
        cfg = _cfg()
        extra = []
        with core.db() as c:
            rows = c.execute("SELECT * FROM checkins WHERE day=? AND (flags!='' OR kind IN ('mismatch','spoof','blocked')) ORDER BY id DESC LIMIT 60", (day,)).fetchall()
            names = _names(c, [x["person_id"] for x in rows])
            for x in rows:
                n = names.get(x["person_id"]) or "Someone"
                loc = {"lat": x["lat"], "lon": x["lon"], "acc": x["acc"], "text": f"Phone of {n}", "map": x["lat"] is not None, "exact": True}
                base = {"ts": x["ts"], "t": x["ts"][11:19], "refs": [f"P:{x['person_id']}"] + ([f"EV:{x['event_id']}"] if x["event_id"] else []), "loc": loc}
                k, fl = x["kind"], (x["flags"] or "")
                if k == "mismatch":
                    extra.append({**base, "sev": 3, "kind": "checkin", "icon": "🎭", "title": f"Someone else tried {n}'s phone check-in link",
                                  "text": f"At {x['ts'][11:19]} a face that is not {n} was used on {n}'s personal check-in link. Nothing was recorded. A photo was kept."})
                elif k == "spoof":
                    extra.append({**base, "sev": 3, "kind": "checkin", "icon": "🖼", "title": f"Photo or screen used on {n}'s phone check-in",
                                  "text": f"At {x['ts'][11:19]} the anti-photo check refused a check-in on {n}'s link. Nothing was recorded."})
                elif k == "blocked":
                    extra.append({**base, "sev": 2, "kind": "checkin", "icon": "🚫", "title": f"{n} tried to check in away from work",
                                  "text": f"At {x['ts'][11:19]}: {x['action'] or 'off-site'}. Refused (off-site check-in is blocked)."})
                elif "impossible-jump" in fl:
                    extra.append({**base, "sev": 3, "kind": "checkin", "icon": "⚠️", "title": f"Impossible jump in {n}'s phone location",
                                  "text": f"At {x['ts'][11:19]} {n}'s phone was too far from its previous position for the time passed. The phone may be faking its location."})
                elif "off-site" in fl:
                    extra.append({**base, "sev": 2, "kind": "checkin", "icon": "📍", "title": f"{n} checked in off-site",
                                  "text": f"At {x['ts'][11:19]} by phone, {_fmt_dist(x['dist_m'])} from {x['site'] or 'the nearest work place'} (±{round(x['acc'] or 0)} m)."})
            for s_ in c.execute("SELECT * FROM shift_sessions WHERE ended IS NULL").fetchall():
                sv = _session_view(s_, cfg)
                if sv["status"] == "signal lost" and (sv["last_ts"] or "")[:10] == day:
                    n = _names(c, [s_["person_id"]]).get(s_["person_id"]) or "Someone"
                    extra.append({"sev": 1, "kind": "checkin", "icon": "📶", "title": f"{n}'s live location stopped arriving",
                                  "text": f"Last position at {sv['last_ts'][11:19]} ({round((sv['age_s'] or 0) / 60)} min ago). The phone may be off, out of signal, or the page was closed.",
                                  "ts": sv["last_ts"], "t": sv["last_ts"][11:19], "refs": [f"P:{s_['person_id']}"],
                                  "loc": {"lat": s_["last_lat"], "lon": s_["last_lon"], "acc": s_["last_acc"], "text": f"Last position of {n}", "map": True, "exact": True}})
        if extra:
            r["alerts"] = extra[:60] + r["alerts"]          # added on top: nothing the brain already noticed is pushed out
            r["count"] += len(extra)
            r["alerts"].sort(key=lambda a: (-a["sev"], "".join(chr(255 - ord(ch)) for ch in (a.get("ts") or ""))))
    except Exception as e:
        print("[checkin] alerts skipped:", e)
    return r


pp.sense = sense


# X-ray knows the new tables
pp.GROUP.update({"checkin_links": "people", "checkins": "access", "checkin_sites": "access", "shift_sessions": "access"})
pp.NICE.update({"checkin_links": "Phone check-in links", "checkins": "Phone check-ins (exact GPS)", "checkin_sites": "Check-in places",
                "shift_sessions": "Live location sharing"})
pp.RELATIONS.extend([
    ("checkin_links", "person_id", "people", "check-in link of"), ("checkins", "person_id", "people", "phone check-in of"),
    ("checkins", "event_id", "events", "sighting of check-in"), ("checkins", "att_id", "attendance", "arrival by phone"),
    ("shift_sessions", "person_id", "people", "live location of"), ("geo_fixes", "dkey", "people", "phone GPS of"),
])


def _loop():
    while True:
        try:
            with core.db() as c:
                c.execute("UPDATE shift_sessions SET ended=?, end_reason='time is up' WHERE ended IS NULL AND ends_at<?", (core.now_iso(), core.now_iso()))
        except Exception as e:
            print("[checkin] loop:", e)
        time.sleep(60)


_started = [False]


@core.app.on_event("startup")
def _checkin_startup():
    init_db()
    if not _started[0]:
        _started[0] = True
        threading.Thread(target=_loop, daemon=True, name="aurascan-checkin").start()
