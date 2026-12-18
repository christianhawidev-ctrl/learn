"""AuraScan 3.6: precise location CAPTURE + "find a person" in the Organisation Brain.

PRECISE LOCATION CAPTURE  (adds to 3.5 "places"; nothing is removed)
  * Devices report their own GPS:
      - Live Recognition (laptop / phone browser) sends the device GPS while the camera runs,
        labelled with the "Location" name typed on that page (the same name the sightings get).
      - Gate tablets (kiosk) send their GPS with the tablet's check-point name.
      - Any camera / DroidCam phone / face terminal / door / check-point can be located with a
        one-tap link (/locate?t=...) opened on a phone standing at that spot. Keep the page open on a
        moving device (e.g. a tablet on a school bus) and it keeps sending its position.
  * Every NEW record gets its precise place frozen next to it in table `geo_stamps`:
      sightings (events), arrivals (attendance), gate passes (passages), terminal punches
      (device_punches) and automatic messages (messages, from the sighting that caused them).
    A stamp keeps: latitude, longitude, accuracy, how it was captured (live GPS / place pin),
    the raw GPS reading, building, floor, room, check-point, device and the full place text, so the
    history stays true even if a pin is moved later.
  * Smart accuracy: a GPS reading is used when it is accurate enough (default 30 m); otherwise the
    check-point / device pin is used and the GPS reading is kept for reference. With no pin at all a
    rough GPS reading is still better than nothing and is used (marked "rough").
  * Auto-pin: the first good GPS reading of a device pins that device (and its check-point if that
    has no pin yet). Later, more accurate readings refine automatic pins. Pins set by hand are never
    overwritten automatically.
  * Sixth sense warns when a fixed device reports a position far from its pin ("device moved").
    Devices marked "moving" are followed instead and their route is shown.

FIND A PERSON  (the brain searches the database)
  * /api/brain/find: name, member code, phone (any format: 07.., +2547.., 2547..), e-mail,
    guardian name / phone, group, role, username, notes, plus filters (in now, not in, late, on leave).
    Every result shows the person's last PRECISE location (from the frozen stamps) and the time.
  * /api/brain/find/photo: search by a picture (pictures are used ONLY for searching, as before),
    admins / operators only, written to the audit log like Member Lookup.
  * Oracle understands "find ...", "search ...", "tafuta ...".

New tables only: geo_fixes, geo_stamps, geo_devices, geo_links. No existing table is changed.
"""
from __future__ import annotations

import math
import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import main as core
from . import plus_powers as pp

try:
    from . import pro as _pro
except Exception:          # pragma: no cover
    _pro = None

router = APIRouter()

GEO_DEFAULTS = {"geo_capture": "1", "geo_max_acc": "30", "geo_window_min": "10", "geo_move_alert_m": "150"}
for _k, _v in GEO_DEFAULTS.items():
    core.DEFAULT_SETTINGS.setdefault(_k, _v)

# record kinds that get a frozen place: ref prefix -> (table, time column)
SOURCES = {"EV": ("events", "ts"), "AT": ("attendance", "check_in"), "PS": ("passages", "ts"),
           "DP": ("device_punches", "ts"), "MSG": ("messages", "ts")}
DTYPES = {"V": "camera", "K": "kiosk", "F": "device", "D": "door", "C": "checkpoint"}
TTYPE_PREFIX = {v: k for k, v in DTYPES.items()}


# ============================================================================ database
def init_db():
    with core.db() as c:
        c.executescript("""
            CREATE TABLE IF NOT EXISTS geo_fixes(
                id INTEGER PRIMARY KEY, ts TEXT, dtype TEXT, dkey TEXT, label TEXT,
                lat REAL, lon REAL, acc REAL, alt REAL, speed REAL, heading REAL,
                source TEXT, by_user TEXT, ip TEXT);
            CREATE INDEX IF NOT EXISTS ix_geo_fixes_label ON geo_fixes(label, ts);
            CREATE INDEX IF NOT EXISTS ix_geo_fixes_dev ON geo_fixes(dtype, dkey, ts);
            CREATE TABLE IF NOT EXISTS geo_stamps(
                id INTEGER PRIMARY KEY, rtype TEXT, rid INTEGER, ts TEXT, day TEXT, person_id INTEGER,
                lat REAL, lon REAL, acc REAL, method TEXT,
                gps_lat REAL, gps_lon REAL, gps_acc REAL, gps_age INTEGER, fix_id INTEGER,
                building TEXT, floor TEXT, room TEXT, checkpoint TEXT, device TEXT, node TEXT,
                place_text TEXT, created_at TEXT, UNIQUE(rtype, rid));
            CREATE INDEX IF NOT EXISTS ix_geo_stamps_day ON geo_stamps(day, person_id);
            CREATE INDEX IF NOT EXISTS ix_geo_stamps_person ON geo_stamps(person_id, ts);
            CREATE TABLE IF NOT EXISTS geo_devices(
                dtype TEXT, dkey TEXT, moving INTEGER DEFAULT 0, note TEXT DEFAULT '', updated_at TEXT,
                PRIMARY KEY(dtype, dkey));
            CREATE TABLE IF NOT EXISTS geo_links(
                token TEXT PRIMARY KEY, dtype TEXT, dkey TEXT, label TEXT, created_by TEXT,
                created_at TEXT, expires REAL, used_at TEXT);
        """)
        T = pp._tables(c)
        if "settings" not in T:          # brand-new database: the startup hook runs this again later
            return
        for k, v in GEO_DEFAULTS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        # Only records created from now on are stamped (older ones keep following the current pins).
        for rt, (tbl, _) in SOURCES.items():
            if tbl in T:
                mx = c.execute(f"SELECT COALESCE(MAX(id),0) FROM {tbl}").fetchone()[0]
                c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (f"geo_hwm_{rt}", str(mx)))


init_db()


def _cfg():
    s = core.get_settings()

    def num(k, lo, hi):
        try:
            return max(lo, min(hi, float(s.get(k, GEO_DEFAULTS[k]))))
        except Exception:
            return float(GEO_DEFAULTS[k])
    return {"capture": str(s.get("geo_capture", "1")) != "0", "max_acc": num("geo_max_acc", 5, 500),
            "window_min": num("geo_window_min", 1, 120), "move_alert_m": num("geo_move_alert_m", 30, 50000)}


def _audit(user, action, detail=""):
    if _pro:
        try:
            _pro.audit(user.get("username") if user else "", user.get("role") if user else "", action, detail)
        except Exception:
            pass


def _ts_shift(ts, seconds):
    try:
        return (datetime.strptime(ts[:19], "%Y-%m-%d %H:%M:%S") + timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts


def _secs_between(a, b):
    try:
        return int(abs((datetime.strptime(a[:19], "%Y-%m-%d %H:%M:%S") - datetime.strptime(b[:19], "%Y-%m-%d %H:%M:%S")).total_seconds()))
    except Exception:
        return None


def _dist(a_lat, a_lon, b_lat, b_lon):
    if None in (a_lat, a_lon, b_lat, b_lon):
        return None
    R = 6371000.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp, dl = p2 - p1, math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


# ============================================================================ capture: GPS readings
def _valid(lat, lon, acc):
    try:
        lat, lon = float(lat), float(lon)
    except Exception:
        return False
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (abs(lat) < 1e-6 and abs(lon) < 1e-6):
        return False
    if acc is not None and (acc < 0 or acc > 5000):
        return False
    return True


def _moving(c, dtype, dkey):
    r = c.execute("SELECT moving FROM geo_devices WHERE dtype=? AND dkey=?", (dtype, str(dkey))).fetchone()
    return bool(r and r["moving"])


def _target_for(c, L, dtype, dkey, label):
    """Which `places` entry a reading belongs to: (ttype, tkey, checkpoint_name)."""
    if dtype in ("camera", "kiosk", "device", "door", "checkpoint"):
        cp = None
        try:
            i = int(dkey)
        except Exception:
            i = None
        if dtype == "camera" and i in L.cams:
            cp = L.cams[i]["checkpoint"]
        elif dtype == "kiosk" and i in L.kiosks:
            cp = L.kiosks[i]["checkpoint"]
        elif dtype == "device" and i in L.devs:
            cp = L.devs[i]["checkpoint"]
        elif dtype == "door" and i in L.doors:
            cp = ([x.strip() for x in (L.doors[i]["checkpoints"] or "").split(",") if x.strip()] or [None])[0]
        return dtype, str(dkey), cp
    k = (label or "").lower().strip()
    if k in L.cam_by_name:
        cam = L.cam_by_name[k]
        return "camera", str(cam["id"]), cam["checkpoint"]
    if k in L.cps:
        return "checkpoint", str(L.cps[k]["id"]), None
    return None, None, None


def _auto_pin(c, L, ttype, tkey, lat, lon, acc, why):
    """Pin a place from a good GPS reading if it has no pin (or only a less accurate automatic one)."""
    if not ttype:
        return False
    p = L.place(ttype, tkey)
    now = core.now_iso()
    if p and p.get("lat") is not None:
        auto = (p.get("updated_by") or "").startswith("auto")
        if not auto:
            return False
        d = _dist(p["lat"], p["lon"], lat, lon)
        if not (acc is not None and (p.get("acc") is None or acc < p["acc"] - 1) and d is not None and d <= 60):
            return False
        c.execute("UPDATE places SET lat=?, lon=?, acc=?, updated_at=?, updated_by=? WHERE ttype=? AND tkey=?",
                  (lat, lon, acc, now, f"auto ({why})", ttype, tkey))
        return True
    if p:
        c.execute("UPDATE places SET lat=?, lon=?, acc=?, updated_at=?, updated_by=? WHERE ttype=? AND tkey=?",
                  (lat, lon, acc, now, f"auto ({why})", ttype, tkey))
    else:
        c.execute("INSERT INTO places(ttype,tkey,building,floor,room,note,lat,lon,acc,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (ttype, tkey, "", "", "", "", lat, lon, acc, now, f"auto ({why})"))
    return True


def add_fix(dtype, dkey, label, lat, lon, acc=None, source="", by_user="", ip="", alt=None, speed=None, heading=None, ts=None):
    """Store one GPS reading from a device. Returns info about what was done."""
    if not _valid(lat, lon, acc):
        raise HTTPException(400, "That location is not valid.")
    lat, lon = round(float(lat), 7), round(float(lon), 7)
    acc = None if acc is None else round(float(acc), 1)
    cfg = _cfg()
    now = ts or core.now_iso()
    with core.db() as c:
        last = c.execute("SELECT * FROM geo_fixes WHERE dtype=? AND dkey=? ORDER BY id DESC LIMIT 1", (dtype, str(dkey))).fetchone()
        stored = True
        if last:
            age = _secs_between(last["ts"], now)
            moved = _dist(last["lat"], last["lon"], lat, lon) or 0
            better = acc is not None and (last["acc"] is None or acc < last["acc"] - 2)
            if age is not None and age < 20 and moved < 5 and not better and (last["label"] or "") == (label or ""):
                stored = False
        fid = None
        if stored:
            cur = c.execute("""INSERT INTO geo_fixes(ts,dtype,dkey,label,lat,lon,acc,alt,speed,heading,source,by_user,ip)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (now, dtype, str(dkey), (label or "")[:120], lat, lon, acc, alt, speed, heading, source[:40], (by_user or "")[:60], (ip or "")[:60]))
            fid = cur.lastrowid
        pinned = False
        if acc is not None and acc <= cfg["max_acc"]:
            L = pp.Loc(c)
            ttype, tkey, cp = _target_for(c, L, dtype, dkey, label)
            if ttype and not _moving(c, ttype, tkey):
                pinned = _auto_pin(c, L, ttype, tkey, lat, lon, acc, "GPS of " + (source or dtype))
                if cp and ttype != "checkpoint":
                    cpr = L.cps.get((cp or "").lower())
                    if cpr:
                        cpp = L.place("checkpoint", cpr["id"])
                        if not cpp or cpp.get("lat") is None:
                            pinned = _auto_pin(c, L, "checkpoint", str(cpr["id"]), lat, lon, acc, "GPS of " + (source or dtype)) or pinned
    return {"ok": True, "stored": stored, "id": fid, "acc": acc, "good": acc is not None and acc <= cfg["max_acc"], "auto_pinned": pinned}


def _best_fix(c, label, dev, ts, cfg):
    """The GPS reading closest in time to a record (from the same device / location name)."""
    if not ts:
        return None
    lo, hi = _ts_shift(ts, -int(cfg["window_min"] * 60)), _ts_shift(ts, 120)
    conds, args = [], []
    if label:
        conds.append("LOWER(label)=?")
        args.append(label.lower().strip())
    if dev and dev[0]:
        conds.append("(dtype=? AND dkey=?)")
        args += [dev[0], str(dev[1])]
    if not conds:
        return None
    rows = c.execute(f"SELECT * FROM geo_fixes WHERE ({' OR '.join(conds)}) AND ts BETWEEN ? AND ? ORDER BY id DESC LIMIT 60",
                     args + [lo, hi]).fetchall()
    if not rows:
        return None
    good = [r for r in rows if r["acc"] is not None and r["acc"] <= cfg["max_acc"]]
    pool = good or rows
    best = min(pool, key=lambda r: (_secs_between(r["ts"], ts) or 0, r["acc"] if r["acc"] is not None else 9999))
    d = dict(best)
    d["age"] = _secs_between(best["ts"], ts)
    return d


def _dev_of(loc):
    n = (loc or {}).get("node") or ""
    k, _, v = n.partition(":")
    if k in DTYPES and v and v != "browser":
        return DTYPES[k], v
    return None


def _make_stamp(loc, fix, cfg):
    loc = loc or {}
    st = {"building": loc.get("building") or "", "floor": loc.get("floor") or "", "room": loc.get("room") or "",
          "checkpoint": loc.get("checkpoint") or "", "device": loc.get("device_label") or "", "node": loc.get("node") or "",
          "place_text": loc.get("text") or "", "lat": None, "lon": None, "acc": None, "method": "none",
          "gps_lat": None, "gps_lon": None, "gps_acc": None, "gps_age": None, "fix_id": None}
    if fix:
        st.update(gps_lat=fix["lat"], gps_lon=fix["lon"], gps_acc=fix["acc"], gps_age=fix.get("age"), fix_id=fix["id"])
    good = fix and fix["acc"] is not None and fix["acc"] <= cfg["max_acc"]
    if good:
        st.update(lat=fix["lat"], lon=fix["lon"], acc=fix["acc"], method="gps")
    elif loc.get("lat") is not None:
        st.update(lat=loc["lat"], lon=loc["lon"], acc=loc.get("acc"), method="pin")
    elif fix:
        st.update(lat=fix["lat"], lon=fix["lon"], acc=fix["acc"], method="gps-rough")
    elif loc.get("exact"):
        st["method"] = "place"
    return st


_stamp_lock = threading.Lock()
_last_stamp = [0.0]


def stamp_pending(force=False):
    """Freeze the precise place of every new record. Cheap when there is nothing new."""
    if not force and time.time() - _last_stamp[0] < 1.0:
        return 0
    if not _stamp_lock.acquire(blocking=force):
        return 0
    n = 0
    try:
        _last_stamp[0] = time.time()
        cfg = _cfg()
        with core.db() as c:
            T = pp._tables(c)
            if "geo_stamps" not in T:
                return 0
            S = {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings WHERE key LIKE 'geo_hwm_%'")}
            L = None
            now = core.now_iso()
            for rt, (tbl, tcol) in SOURCES.items():
                if tbl not in T:
                    continue
                hwm = int(S.get(f"geo_hwm_{rt}") or 0)
                rows = c.execute(f"SELECT * FROM {tbl} WHERE id>? ORDER BY id LIMIT 500", (hwm,)).fetchall()
                if not rows:
                    continue
                if L is None:
                    L = pp.Loc(c)
                top = hwm
                for r in rows:
                    r = dict(r)
                    top = max(top, r["id"])
                    ts = r.get(tcol)
                    if not ts:
                        continue
                    pid = r.get("person_id")
                    if rt == "MSG":
                        if not pid:
                            continue
                        trig = pp._trigger(c, L, pid, ts)
                        if not trig:
                            continue
                        tl = trig["loc"]
                        st = {"building": tl.get("building") or "", "floor": tl.get("floor") or "", "room": tl.get("room") or "",
                              "checkpoint": tl.get("checkpoint") or "", "device": tl.get("device_label") or "", "node": tl.get("node") or "",
                              "place_text": tl.get("text") or "", "lat": tl.get("lat"), "lon": tl.get("lon"), "acc": tl.get("acc"),
                              "method": "from-sighting:" + (tl.get("method") or ("pin" if tl.get("lat") is not None else "none")),
                              "gps_lat": (tl.get("gps") or {}).get("lat"), "gps_lon": (tl.get("gps") or {}).get("lon"),
                              "gps_acc": (tl.get("gps") or {}).get("acc"), "gps_age": None, "fix_id": None}
                    else:
                        if rt in ("EV", "AT"):
                            label = r.get("camera") or ""
                            loc = L.by_name(label)
                        elif rt == "PS":
                            label = r.get("checkpoint") or ""
                            loc = L.checkpoint(label)
                        else:
                            label = ""
                            loc = L.device(r.get("device_id"))
                        fix = _best_fix(c, label, _dev_of(loc), ts, cfg)
                        st = _make_stamp(loc, fix, cfg)
                    c.execute("""INSERT OR IGNORE INTO geo_stamps(rtype,rid,ts,day,person_id,lat,lon,acc,method,gps_lat,gps_lon,gps_acc,gps_age,fix_id,
                                 building,floor,room,checkpoint,device,node,place_text,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (rt, r["id"], ts, ts[:10], pid, st["lat"], st["lon"], st["acc"], st["method"], st["gps_lat"], st["gps_lon"],
                               st["gps_acc"], st["gps_age"], st["fix_id"], st["building"], st["floor"], st["room"], st["checkpoint"],
                               st["device"], st["node"], st["place_text"], now))
                    n += 1
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (f"geo_hwm_{rt}", str(top)))
    except Exception as e:      # never break the brain or the scanners
        print("[geo] stamping skipped:", e)
    finally:
        _stamp_lock.release()
    return n


def _how(st):
    m = st["method"] or "none"
    base = m.split(":", 1)[1] if m.startswith("from-sighting:") else m
    pre = "From the sighting that sent it: " if m.startswith("from-sighting:") else ""
    acc = f"±{round(st['acc'])} m" if st.get("acc") is not None else ""
    if base == "gps":
        age = st.get("gps_age")
        return pre + f"Live GPS of the scanning device at that moment ({acc}" + (f", {age} s from the scan)" if age is not None else ")")
    if base == "gps-rough":
        return pre + f"Rough GPS at that moment ({acc}). Pin this place for better accuracy."
    if base == "pin":
        extra = f"; the device GPS was only ±{round(st['gps_acc'])} m" if st.get("gps_acc") is not None else ""
        return pre + "Place pin, saved with the record" + extra
    if base == "place":
        return pre + "Building / room saved with the record (no map pin yet)"
    return pre + "Saved with the record (no exact place was set then)"


def frozen_loc(live, st):
    """Merge a stored stamp over the live location: the stamp wins (it is what was true at that moment)."""
    out = dict(live or {})
    for k in ("building", "floor", "room"):
        if st.get(k):
            out[k] = st[k]
    if st.get("checkpoint") and not out.get("checkpoint"):
        out["checkpoint"] = st["checkpoint"]
    if st.get("lat") is not None:
        out["lat"], out["lon"], out["acc"] = st["lat"], st["lon"], st["acc"]
        out.pop("pin_from", None)
    out["method"] = (st.get("method") or "none")
    out["how"] = _how(st)
    out["frozen"] = True
    out["captured_at"] = st.get("created_at")
    if st.get("gps_lat") is not None:
        out["gps"] = {"lat": st["gps_lat"], "lon": st["gps_lon"], "acc": st["gps_acc"], "age": st.get("gps_age")}
    try:
        pp.Loc._finish(None, out)
    except Exception:
        pass
    return out


def _stamps_for(c, keys):
    """keys: iterable of (rtype, rid) -> {key: stamp}"""
    out = {}
    by = {}
    for rt, rid in keys:
        by.setdefault(rt, set()).add(int(rid))
    for rt, ids in by.items():
        ids = list(ids)
        for i in range(0, len(ids), 500):
            ch = ids[i:i + 500]
            for r in c.execute(f"SELECT * FROM geo_stamps WHERE rtype=? AND rid IN ({','.join('?' * len(ch))})", [rt] + ch):
                out[(rt, r["rid"])] = dict(r)
    return out


def _split_ref(ref):
    k, _, v = (ref or "").partition(":")
    if k in SOURCES and v.isdigit():
        return k, int(v)
    return None


# ============================================================================ brain hooks (wrap 3.5 functions; nothing removed)
_orig = {name: getattr(pp, name) for name in ("_sightings", "node_detail", "footsteps", "timeline", "sense", "ask", "message_detail", "messages")}


def _sightings(c, L, day, pid=None, limit=pp.MAX_TIMELINE):
    res = _orig["_sightings"](c, L, day, pid, limit)
    try:
        if res and "geo_stamps" in L.T:
            keys = [k for k in (_split_ref(s.get("ref")) for s in res) if k]
            if keys:
                S = _stamps_for(c, keys)
                for s in res:
                    k = _split_ref(s.get("ref"))
                    if k and k in S:
                        s["loc"] = frozen_loc(s["loc"], S[k])
    except Exception as e:
        print("[geo] stamps not applied:", e)
    return res


def _pre(name):
    f = _orig[name]

    def w(*a, **kw):
        stamp_pending()
        return f(*a, **kw)
    w.__name__ = name
    return w


def _last_known(c, L, pids, hide=False):
    """Last precise place of each person (any day): newest of frozen stamp / sighting / gate pass."""
    pids = [p for p in pids if p]
    out = {}
    if not pids:
        return out
    for i in range(0, len(pids), 400):
        ch = pids[i:i + 400]
        q = ",".join("?" * len(ch))
        for r in c.execute(f"""SELECT s.* FROM geo_stamps s JOIN (SELECT person_id, MAX(ts) m FROM geo_stamps
                               WHERE person_id IN ({q}) AND rtype!='MSG' GROUP BY person_id) x ON x.person_id=s.person_id AND x.m=s.ts
                               WHERE s.rtype!='MSG'""", ch):
            if r["person_id"] in out:
                continue
            r = dict(r)
            live = {"node": r["node"], "checkpoint": r["checkpoint"], "device_label": r["device"]}
            out[r["person_id"]] = {"loc": frozen_loc(live, r), "when": r["ts"], "ref": f"{r['rtype']}:{r['rid']}",
                                   "what": {"EV": "Recognised", "AT": "Arrived", "PS": "Gate pass", "DP": "Terminal punch"}.get(r["rtype"], "Seen")}
        for r in c.execute(f"""SELECT e.id, e.person_id, e.camera, e.ts, e.type FROM events e JOIN (SELECT person_id, MAX(id) m FROM events
                               WHERE person_id IN ({q}) AND type NOT IN ('search','signup','login_failed') GROUP BY person_id) x ON x.m=e.id""", ch):
            cur = out.get(r["person_id"])
            if not cur or (r["ts"] or "") > (cur["when"] or ""):
                out[r["person_id"]] = {"loc": L.by_name(r["camera"]), "when": r["ts"], "ref": f"EV:{r['id']}",
                                       "what": (r["type"] or "seen").replace("_", " ").capitalize()}
        if "passages" in L.T:
            for r in c.execute(f"""SELECT p.id, p.person_id, p.checkpoint, p.ts, p.action, p.direction FROM passages p JOIN (SELECT person_id, MAX(id) m
                                   FROM passages WHERE person_id IN ({q}) GROUP BY person_id) x ON x.m=p.id""", ch):
                cur = out.get(r["person_id"])
                if not cur or (r["ts"] or "") > (cur["when"] or ""):
                    out[r["person_id"]] = {"loc": L.checkpoint(r["checkpoint"]), "when": r["ts"], "ref": f"PS:{r['id']}",
                                           "what": "Gate pass " + (r["direction"] or r["action"] or "")}
    # use the frozen stamp of that exact record when there is one
    keys = [k for k in (_split_ref(v["ref"]) for v in out.values()) if k]
    if keys:
        S = _stamps_for(c, keys)
        for v in out.values():
            k = _split_ref(v["ref"])
            if k and k in S and not v["loc"].get("frozen"):
                v["loc"] = frozen_loc(v["loc"], S[k])
    return out


def _dev_geo(c, L, kind, key, staff):
    """Live-location facts for a device / check-point drawer."""
    dtype = DTYPES[kind]
    labels = []
    try:
        i = int(key)
    except Exception:
        return None
    if kind == "V" and i in L.cams:
        labels = [L.cams[i]["name"]]
        loc = L.camera(i)
    elif kind == "K" and i in L.kiosks:
        labels = [L.kiosks[i]["checkpoint"] or L.kiosks[i]["name"]]
        loc = L.kiosk(i)
    elif kind == "F" and i in L.devs:
        loc = L.device(i)
    elif kind == "D" and i in L.doors:
        loc = L.door(i)
    elif kind == "C":
        cp = next((x for x in L.cps.values() if x["id"] == i), None)
        if not cp:
            return None
        labels = [cp["name"]]
        loc = L.checkpoint(cp["name"])
    else:
        return None
    labels = [x.lower() for x in labels if x]
    conds, args = ["(dtype=? AND dkey=?)"], [dtype, str(i)]
    if labels:
        conds.append(f"LOWER(label) IN ({','.join('?' * len(labels))})")
        args += labels
    day = pp._today()
    rows = c.execute(f"SELECT * FROM geo_fixes WHERE ({' OR '.join(conds)}) AND ts LIKE ? ORDER BY id LIMIT 2000", args + [f"{day}%"]).fetchall()
    last = c.execute(f"SELECT * FROM geo_fixes WHERE ({' OR '.join(conds)}) ORDER BY id DESC LIMIT 1", args).fetchone()
    moving = _moving(c, dtype, i)
    cfg = _cfg()
    out = {"dtype": dtype, "dkey": str(i), "moving": moving, "fixes_today": len(rows), "can_edit": staff,
           "max_acc": cfg["max_acc"], "path": [], "last": None, "moved_m": None}
    p = L.place(dtype, i)
    if p:
        out["pinned_by"] = p.get("updated_by") or ""
        out["pinned_at"] = p.get("updated_at") or ""
    if last:
        out["last"] = {"ts": last["ts"], "lat": last["lat"], "lon": last["lon"], "acc": last["acc"], "source": last["source"],
                       "good": last["acc"] is not None and last["acc"] <= cfg["max_acc"]}
        if loc.get("lat") is not None and out["last"]["good"]:
            out["moved_m"] = round(_dist(loc["lat"], loc["lon"], last["lat"], last["lon"]) or 0)
    good = [r for r in rows if r["acc"] is not None and r["acc"] <= max(cfg["max_acc"], 60)]
    step = max(1, len(good) // 300)
    out["path"] = [[r["lat"], r["lon"], r["ts"][11:19]] for r in good[::step]]
    return out


def node_detail(user, nid):
    stamp_pending()
    d = _orig["node_detail"](user, nid)
    try:
        kind, _, key = nid.partition(":")
        hide, staff = pp._hide(user), pp._staff(user)
        with core.db() as c:
            L = pp.Loc(c)
            if kind in ("EV", "PS", "DP", "AT") and key.isdigit():
                S = _stamps_for(c, [(kind, int(key))])
                st = S.get((kind, int(key)))
                if st and d.get("location") is not None:
                    d["location"] = frozen_loc(d["location"], st)
                    d.setdefault("facts", {})["Location saved"] = "yes, at the moment it happened"
                elif d.get("location") is not None:
                    d.setdefault("facts", {})["Location saved"] = "no (recorded before 3.6) · showing today's pin"
            elif kind == "P" and key.isdigit():
                pid = int(key)
                lk = _last_known(c, L, [pid]).get(pid)
                if lk and not d.get("location"):
                    d["last_known"] = lk
                rows = c.execute("""SELECT * FROM geo_stamps WHERE person_id=? AND rtype!='MSG' AND day>=? ORDER BY ts DESC LIMIT 400""",
                                 (pid, (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d"))).fetchall()
                hist, seen = [], set()
                for r in rows:
                    r = dict(r)
                    k = (r["day"], (r["checkpoint"] or r["place_text"] or "").lower())
                    if k in seen:
                        continue
                    seen.add(k)
                    live = {"node": r["node"], "checkpoint": r["checkpoint"], "device_label": r["device"]}
                    fl = frozen_loc(live, r)
                    hist.append({"label": fl.get("text") or "?", "sub": f"{r['day']} · {r['ts'][11:19]} · " + fl["how"].split(" (")[0],
                                 "right": "📡" if (r["method"] or "").endswith("gps") else "📌" if r["method"] == "pin" else "",
                                 "ref": f"{r['rtype']}:{r['rid']}", "lat": fl.get("lat"), "lon": fl.get("lon"), "t": r["ts"]})
                    if len(hist) >= 25:
                        break
                d["saved_places"] = hist
                d["saved_count"] = c.execute("SELECT COUNT(*) FROM geo_stamps WHERE person_id=?", (pid,)).fetchone()[0]
                if d.get("stored") is not None and d["saved_count"]:
                    d["stored"].append({"table": "geo_stamps", "rows": d["saved_count"]})
            elif kind in DTYPES and key.isdigit():
                g = _dev_geo(c, L, kind, key, staff and not hide)
                if g:
                    d["geo"] = g
    except Exception as e:
        print("[geo] node extras skipped:", e)
    return d


def sense(user, day):
    stamp_pending()
    r = _orig["sense"](user, day)
    try:
        cfg = _cfg()
        extra = []
        with core.db() as c:
            L = pp.Loc(c)
            groups = {}
            for f in c.execute("SELECT * FROM geo_fixes WHERE ts LIKE ? ORDER BY id", (f"{day}%",)):
                if f["acc"] is None or f["acc"] > cfg["max_acc"]:
                    continue
                groups[(f["dtype"], f["dkey"], (f["label"] or "").lower())] = dict(f)     # last good fix per device
            for (dtype, dkey, label), f in groups.items():
                ttype, tkey, _ = _target_for(c, L, dtype, dkey, label)
                if not ttype or _moving(c, ttype, tkey) or _moving(c, dtype, dkey):
                    continue
                if ttype == "camera":
                    loc = L.camera(int(tkey))
                elif ttype == "kiosk":
                    loc = L.kiosk(int(tkey))
                elif ttype == "device":
                    loc = L.device(int(tkey))
                elif ttype == "door":
                    loc = L.door(int(tkey))
                else:
                    cp = next((x for x in L.cps.values() if str(x["id"]) == str(tkey)), None)
                    loc = L.checkpoint(cp["name"]) if cp else {}
                if loc.get("lat") is None:
                    continue
                d = _dist(loc["lat"], loc["lon"], f["lat"], f["lon"]) or 0
                if d - (f["acc"] or 0) - (loc.get("acc") or 0) > cfg["move_alert_m"]:
                    name = f["label"] or loc.get("device_label") or loc.get("checkpoint") or dtype
                    node = f"{TTYPE_PREFIX.get(ttype, 'C')}:{tkey}"
                    if dtype == "browser":
                        title = f"Scanner far from its place: {name}"
                        text = (f"At {f['ts'][11:19]} a Live Recognition screen named \"{f['label']}\" ({f['by_user'] or 'a user'}) was {round(d)} m from "
                                f"the pin of {loc.get('text')}. Check the Location name typed on that screen, or re-pin the place.")
                    else:
                        title = f"Device moved: {name}"
                        text = (f"At {f['ts'][11:19]} it reported a position {round(d)} m from its pinned place ({loc.get('text')}). "
                                f"If it was moved on purpose, re-pin it in Places, or mark it as a moving device.")
                    extra.append({"sev": 2, "kind": "moved", "icon": "📍", "title": title, "text": text,
                                  "ts": f["ts"], "t": f["ts"][11:19], "refs": [node],
                                  "loc": {"lat": f["lat"], "lon": f["lon"], "acc": f["acc"], "text": f"Reported position of {name}", "map": True, "exact": True}})
        if extra:
            r["alerts"] = (extra + r["alerts"])[:150]
            r["count"] += len(extra)
            r["alerts"].sort(key=lambda a: (-a["sev"], "".join(chr(255 - ord(ch)) for ch in (a.get("ts") or ""))))
    except Exception as e:
        print("[geo] move alerts skipped:", e)
    return r


_FIND_RE = re.compile(r"^\s*(?:please\s+)?(?:find|search(?:\s+for)?|look\s*up|lookup|locate|tafuta|nitafutie|mtafute|show\s+me)\s+(.+?)\s*\??\s*$", re.I)


def ask(user, q):
    stamp_pending()
    m = _FIND_RE.match(q or "")
    if m:
        term = m.group(1).strip().strip("\"'“”")
        sw = bool(re.match(r"^\s*(tafuta|nitafutie|mtafute)", q, re.I))
        res = find(user, term, limit=8)
        n = res["total"]
        if n:
            ans = (f"Nimepata {n} wanaolingana na \"{term}\"." if sw else f"Found {n} matching \"{term}\".")
            top = res["people"][0]
            if top.get("last") and top["last"].get("loc"):
                ans += (f" {top['name']} alionekana mara ya mwisho {top['last']['loc'].get('text')} saa {top['last']['when'][11:19]}."
                        if sw else f" {top['name']} was last seen at {top['last']['loc'].get('text')} at {top['last']['when'][11:19]} ({top['last']['when'][:10]}).")
        else:
            ans = f"Sikupata mtu \"{term}\" kwenye database." if sw else f"Nobody matching \"{term}\" in the database."
        return {"answer": ans, "refs": [f"P:{p['id']}" for p in res["people"][:8]],
                "items": [{"label": p["name"], "sub": " · ".join(x for x in (p.get("code"), p.get("group"), p.get("status_text")) if x),
                           "right": (p["last"]["when"][11:16] if p.get("last") else ""), "ref": f"P:{p['id']}"} for p in res["people"][:8]],
                "loc": (res["people"][0]["last"]["loc"] if n == 1 and res["people"][0].get("last") else None),
                "power": {"name": "find", "q": term}}
    return _orig["ask"](user, q)


pp._sightings = _sightings
pp.node_detail = node_detail
pp.sense = sense
pp.ask = ask
for _n in ("footsteps", "timeline", "message_detail", "messages"):
    setattr(pp, _n, _pre(_n))

# X-ray knows the new tables
pp.GROUP.update({"geo_fixes": "access", "geo_stamps": "access", "geo_devices": "access", "geo_links": "access"})
pp.NICE.update({"geo_fixes": "Live GPS readings (devices)", "geo_stamps": "Frozen precise locations (one per record)",
                "geo_devices": "Moving devices", "geo_links": "Location links"})
pp.RELATIONS.extend([
    ("geo_stamps", "person_id", "people", "precise places of"), ("geo_stamps", "rid", "events", "frozen place of sighting"),
    ("geo_stamps", "rid", "attendance", "frozen place of arrival"), ("geo_stamps", "rid", "passages", "frozen place of gate pass"),
    ("geo_stamps", "rid", "messages", "place behind message"), ("geo_stamps", "fix_id", "geo_fixes", "GPS used"),
    ("geo_fixes", "dkey", "cameras", "GPS of camera"), ("geo_fixes", "dkey", "kiosks", "GPS of tablet"),
    ("geo_fixes", "label", "checkpoints", "GPS at"), ("geo_devices", "dkey", "cameras", "moving camera"),
])


# ============================================================================ find a person
_PHONE_COLS = ("phone", "guardian_phone", "guardian2_phone")
_TEXT_COLS = [("name", "name"), ("person_code", "code"), ("email", "e-mail"), ("group_name", "group"), ("role", "role"),
              ("username", "username"), ("external_id", "external id"), ("guardian_name", "guardian"), ("guardian_email", "guardian e-mail"),
              ("notes", "notes"), ("kind", "kind")]


def _digits(s):
    return re.sub(r"\D", "", str(s or ""))


def _phone_hit(tok, val):
    t, v = _digits(tok), _digits(val)
    if len(t) < 4 or not v:
        return False
    t9, v9 = t[-9:], v[-9:]
    return t9 == v9 if len(t) >= 9 else t in v


def find(user, q="", status="", group="", role="", limit=40):
    hide, staff = pp._hide(user), pp._staff(user)
    q = (q or "").strip()[:100]
    toks = [t for t in re.split(r"\s+", q.lower()) if t]
    day = pp._today()
    with core.db() as c:
        T = pp._tables(c)
        cols = {r[1] for r in c.execute("PRAGMA table_info(people)")}
        sel = ["id", "name", "person_code", "role", "group_name", "phone", "email", "access_allowed", "active"]
        sel += [x for x, _ in _TEXT_COLS if x in cols and x not in sel] + [x for x in _PHONE_COLS if x in cols and x not in sel]
        rows = [dict(r) for r in c.execute(f"SELECT {', '.join(sel)} FROM people WHERE COALESCE(active,1)=1")]
        att = {r["person_id"]: dict(r) for r in c.execute("SELECT person_id, check_in, check_out, late, camera FROM attendance WHERE day=?", (day,))}
        leave = set()
        if "leave_requests" in T:
            leave = {r[0] for r in c.execute("SELECT person_id FROM leave_requests WHERE status='approved' AND start_day<=? AND end_day>=?", (day, day))}
        groups = sorted({r["group_name"] for r in rows if r.get("group_name")})
        roles = sorted({r["role"] for r in rows if r.get("role")})
        hits = []
        for p in rows:
            if group and (p.get("group_name") or "").lower() != group.lower():
                continue
            if role and (p.get("role") or "").lower() != role.lower():
                continue
            a = att.get(p["id"])
            inside = bool(a and a["check_in"] and not a["check_out"])
            if status == "in" and not inside:
                continue
            if status == "out" and (a and a["check_in"]):
                continue
            if status == "late" and not (a and a["late"]):
                continue
            if status == "left" and not (a and a["check_out"]):
                continue
            if status == "leave" and p["id"] not in leave:
                continue
            score, why = 0, []
            ok = True
            name = (p.get("name") or "").lower()
            for t in toks:
                best, bw = 0, None
                if (p.get("person_code") or "").lower() == t:
                    best, bw = 100, "code"
                elif name == t:
                    best, bw = 90, "name"
                elif name.startswith(t):
                    best, bw = 70, "name"
                elif any(w.startswith(t) for w in re.split(r"[\s\-']+", name)):
                    best, bw = 55, "name"
                elif t in name:
                    best, bw = 35, "name"
                if staff and not hide and best < 80:
                    for col in _PHONE_COLS:
                        if col in p and _phone_hit(t, p.get(col)):
                            best, bw = 85, col.replace("_", " ").replace("2", " 2")
                            break
                if best == 0:
                    for col, nice in _TEXT_COLS[1:]:
                        if col not in p:
                            continue
                        if hide and col not in ("person_code", "group_name", "role"):
                            continue
                        if not staff and col in ("email", "guardian_name", "guardian_email", "notes", "username", "external_id"):
                            continue
                        v = str(p.get(col) or "").lower()
                        if v and (v == t or t in v):
                            best, bw = (40 if v == t else 20), nice
                            break
                if best == 0:
                    ok = False
                    break
                score += best
                if bw and bw not in why:
                    why.append(bw)
            if not ok:
                continue
            if inside:
                score += 3
            hits.append((score, p, why, a))
        hits.sort(key=lambda x: (-x[0], x[1].get("name") or ""))
        total = len(hits)
        hits = hits[:max(1, min(int(limit or 40), 200))]
        L = pp.Loc(c)
        last = _last_known(c, L, [p["id"] for _, p, _, _ in hits])
        face = {}
        if staff and not hide and hits:
            ids = [p["id"] for _, p, _, _ in hits]
            for r in c.execute(f"SELECT person_id, MIN(id) fid FROM faces WHERE person_id IN ({','.join('?' * len(ids))}) GROUP BY person_id", ids):
                face[r["person_id"]] = r["fid"]
    out = []
    for score, p, why, a in hits:
        if a and a["check_in"]:
            st = ("left at " + a["check_out"][11:16]) if a["check_out"] else ("in since " + a["check_in"][11:16] + (" (late)" if a["late"] else ""))
            stc = "left" if a["check_out"] else ("late" if a["late"] else "in")
        elif p["id"] in leave:
            st, stc = "on leave today", "leave"
        else:
            st, stc = "not in today", "out"
        lk = last.get(p["id"])
        out.append({"id": p["id"], "ref": f"P:{p['id']}", "name": pp._pname(p, hide), "code": None if hide else p.get("person_code"),
                    "role": p.get("role"), "group": p.get("group_name"), "status": stc, "status_text": st,
                    "phone": (p.get("phone") if staff and not hide else None), "matched": why, "score": score,
                    "access": bool(p.get("access_allowed", 1)), "face": face.get(p["id"]),
                    "last": ({"loc": lk["loc"], "when": lk["when"], "what": lk["what"], "ref": lk["ref"]} if lk else None)})
    return {"q": q, "total": total, "people": out, "groups": groups, "roles": roles, "hidden_names": hide}


# ============================================================================ API
class FixIn(BaseModel):
    label: str = Field("", max_length=120)
    lat: float
    lon: float
    acc: Optional[float] = None
    alt: Optional[float] = None
    speed: Optional[float] = None
    heading: Optional[float] = None


def _ip(request: Request):
    return request.client.host if request.client else ""


@router.get("/api/geo/config")
def geo_config(user=Depends(core.current_user)):
    c = _cfg()
    return {**c, "secure_needed": True}


@router.post("/api/geo/fix")
def geo_fix(b: FixIn, request: Request, user=Depends(core.current_user)):
    """GPS of a browser running Live Recognition (labelled with its Location name)."""
    if not _cfg()["capture"]:
        return {"ok": False, "off": True}
    r = add_fix("browser", f"user:{user.get('username')}", b.label.strip() or "Camera", b.lat, b.lon, b.acc, "scanner",
                user.get("username"), _ip(request), b.alt, b.speed, b.heading)
    return r


@router.post("/api/kiosk/geo")
def kiosk_geo(b: FixIn, request: Request, x_kiosk_token: str = Header("")):
    """GPS of a paired gate tablet."""
    from . import plus_dev
    k = plus_dev._kiosk(x_kiosk_token)
    if not _cfg()["capture"]:
        return {"ok": False, "off": True}
    return add_fix("kiosk", k["id"], k["checkpoint"] or k["name"], b.lat, b.lon, b.acc, "tablet", f"tablet {k['name']}", _ip(request),
                   b.alt, b.speed, b.heading)


class GeoSettingsIn(BaseModel):
    capture: Optional[bool] = None
    max_acc: Optional[float] = None
    window_min: Optional[float] = None
    move_alert_m: Optional[float] = None


def _staff_only(user=Depends(core.current_user)):
    if user.get("role") not in ("admin", "operator"):
        raise HTTPException(403, "Only admins and operators can do this.")
    return user


def _admin_only(user=Depends(core.current_user)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Only admins can change this.")
    return user


@router.put("/api/geo/settings")
def geo_settings(b: GeoSettingsIn, user=Depends(_admin_only)):
    m = {"geo_capture": None if b.capture is None else ("1" if b.capture else "0"),
         "geo_max_acc": None if b.max_acc is None else str(max(5, min(500, b.max_acc))),
         "geo_window_min": None if b.window_min is None else str(max(1, min(120, b.window_min))),
         "geo_move_alert_m": None if b.move_alert_m is None else str(max(30, min(50000, b.move_alert_m)))}
    with core.db() as c:
        for k, v in m.items():
            if v is not None:
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, v))
    _audit(user, "geo settings", str({k: v for k, v in m.items() if v is not None}))
    return _cfg()


@router.get("/api/geo/status")
def geo_status(user=Depends(core.current_user)):
    stamp_pending()
    day = pp._today()
    with core.db() as c:
        by = {r["method"] or "none": r["n"] for r in c.execute("SELECT method, COUNT(*) n FROM geo_stamps WHERE day=? GROUP BY method", (day,))}
        total = c.execute("SELECT COUNT(*) FROM geo_stamps").fetchone()[0]
        devs = [dict(r) for r in c.execute("""SELECT dtype, dkey, label, source, COUNT(*) n, MAX(ts) last, MIN(acc) best
                                              FROM geo_fixes WHERE ts LIKE ? AND dtype!='person' GROUP BY dtype, dkey, label ORDER BY last DESC LIMIT 50""", (f"{day}%",))]
        moving = [dict(r) for r in c.execute("SELECT dtype, dkey FROM geo_devices WHERE moving=1")]
        auto = c.execute("SELECT COUNT(*) FROM places WHERE updated_by LIKE 'auto%'").fetchone()[0]
    hide = pp._hide(user)
    for d in devs:
        if hide:
            d["dkey"] = ""
        d["what"] = {"browser": "Live Recognition screen", "kiosk": "Gate tablet", "camera": "Camera phone", "device": "Face terminal",
                     "door": "Door", "checkpoint": "Check-point"}.get(d["dtype"], d["dtype"])
    gps = sum(v for k, v in by.items() if k.endswith("gps"))
    return {"config": _cfg(), "today": {"stamped": sum(by.values()), "gps": gps, "pin": sum(v for k, v in by.items() if k.endswith("pin")),
                                        "other": sum(v for k, v in by.items() if not (k.endswith("gps") or k.endswith("pin"))), "by": by},
            "total_stamped": total, "reporting": devs, "moving": moving, "auto_pins": auto}


class DeviceIn(BaseModel):
    ttype: str
    tkey: str = Field(..., max_length=20)
    moving: bool


@router.put("/api/geo/device")
def geo_device(b: DeviceIn, user=Depends(_staff_only)):
    if b.ttype not in DTYPES.values():
        raise HTTPException(400, "Unknown kind")
    with core.db() as c:
        c.execute("INSERT INTO geo_devices(dtype,dkey,moving,updated_at) VALUES(?,?,?,?) ON CONFLICT(dtype,dkey) DO UPDATE SET moving=excluded.moving, updated_at=excluded.updated_at",
                  (b.ttype, b.tkey, 1 if b.moving else 0, core.now_iso()))
    _audit(user, "geo device", f"{b.ttype} {b.tkey} moving={b.moving}")
    return {"ok": True, "moving": b.moving}


class LinkIn(BaseModel):
    ttype: str
    tkey: str = Field(..., max_length=20)
    days: int = Field(7, ge=1, le=90)


def _thing_name(c, L, ttype, tkey):
    try:
        i = int(tkey)
    except Exception:
        return None, None, None
    if ttype == "camera" and i in L.cams:
        return L.cams[i]["name"], "camera", L.camera(i)
    if ttype == "kiosk" and i in L.kiosks:
        return L.kiosks[i]["name"], "gate tablet", L.kiosk(i)
    if ttype == "device" and i in L.devs:
        return L.devs[i]["name"], "face terminal", L.device(i)
    if ttype == "door" and i in L.doors:
        return L.doors[i]["name"], "door", L.door(i)
    if ttype == "checkpoint":
        cp = next((x for x in L.cps.values() if x["id"] == i), None)
        if cp:
            return cp["name"], "check-point", L.checkpoint(cp["name"])
    return None, None, None


@router.post("/api/geo/links")
def geo_link_new(b: LinkIn, request: Request, user=Depends(_staff_only)):
    with core.db() as c:
        L = pp.Loc(c)
        name, what, _ = _thing_name(c, L, b.ttype, b.tkey)
        if not name:
            raise HTTPException(404, "Not found")
        tok = secrets.token_urlsafe(12)
        c.execute("INSERT INTO geo_links(token,dtype,dkey,label,created_by,created_at,expires) VALUES(?,?,?,?,?,?,?)",
                  (tok, b.ttype, b.tkey, name, user.get("username"), core.now_iso(), time.time() + b.days * 86400))
        c.execute("DELETE FROM geo_links WHERE expires<?", (time.time() - 86400,))
    _audit(user, "geo link", f"{what} {name}")
    return {"token": tok, "path": f"/locate?t={tok}", "name": name, "what": what, "days": b.days}


def _link(c, t):
    r = c.execute("SELECT * FROM geo_links WHERE token=?", ((t or "")[:40],)).fetchone()
    if not r or r["expires"] < time.time():
        raise HTTPException(404, "This location link has expired. Ask the admin for a new one.")
    return dict(r)


@router.get("/api/geo/link")
def geo_link_info(t: str = Query(..., max_length=40)):
    with core.db() as c:
        k = _link(c, t)
        L = pp.Loc(c)
        name, what, loc = _thing_name(c, L, k["dtype"], k["dkey"])
        org = core.setting("org_name")
        own = L.place(k["dtype"], k["dkey"]) or {}
        mv = _moving(c, k["dtype"], k["dkey"])
    return {"name": name or k["label"], "what": what or k["dtype"], "org": org or "", "moving": mv,
            "place": {"building": own.get("building") or (loc or {}).get("building") or "", "floor": own.get("floor") or (loc or {}).get("floor") or "",
                      "room": own.get("room") or (loc or {}).get("room") or "", "text": (loc or {}).get("text") or "",
                      "lat": (loc or {}).get("lat"), "lon": (loc or {}).get("lon"), "acc": (loc or {}).get("acc")},
            "max_acc": _cfg()["max_acc"]}


class LinkFixIn(FixIn):
    t: str = Field(..., max_length=40)
    save: bool = False
    building: Optional[str] = Field(None, max_length=80)
    floor: Optional[str] = Field(None, max_length=40)
    room: Optional[str] = Field(None, max_length=80)


@router.post("/api/geo/link/fix")
def geo_link_fix(b: LinkFixIn, request: Request):
    with core.db() as c:
        k = _link(c, b.t)
        c.execute("UPDATE geo_links SET used_at=? WHERE token=?", (core.now_iso(), b.t))
    r = add_fix(k["dtype"], k["dkey"], k["label"], b.lat, b.lon, b.acc, "locate link", f"link by {k['created_by']}", _ip(request),
                b.alt, b.speed, b.heading)
    if b.save:
        now = core.now_iso()
        with core.db() as c:
            ex = c.execute("SELECT * FROM places WHERE ttype=? AND tkey=?", (k["dtype"], k["dkey"])).fetchone()
            vals = {"building": b.building, "floor": b.floor, "room": b.room}
            if ex:
                sets = ["lat=?", "lon=?", "acc=?", "updated_at=?", "updated_by=?"]
                args = [round(b.lat, 7), round(b.lon, 7), b.acc, now, f"phone GPS (link from {k['created_by']})"]
                for col, v in vals.items():
                    if v is not None:
                        sets.append(f"{col}=?")
                        args.append(v.strip())
                c.execute(f"UPDATE places SET {', '.join(sets)} WHERE ttype=? AND tkey=?", args + [k["dtype"], k["dkey"]])
            else:
                c.execute("INSERT INTO places(ttype,tkey,building,floor,room,note,lat,lon,acc,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (k["dtype"], k["dkey"], (b.building or "").strip(), (b.floor or "").strip(), (b.room or "").strip(), "",
                           round(b.lat, 7), round(b.lon, 7), b.acc, now, f"phone GPS (link from {k['created_by']})"))
        _audit({"username": k["created_by"], "role": "link"}, "place set by phone GPS", f"{k['dtype']} {k['label']} ±{b.acc} m")
        r["saved"] = True
    return r


@router.get("/locate", include_in_schema=False)
def locate_page():
    return core._versioned_html("locate.html")


@router.get("/api/brain/find")
def api_find(q: str = Query("", max_length=100), status: str = Query("", max_length=10), group: str = Query("", max_length=80),
             role: str = Query("", max_length=40), limit: int = Query(40, ge=1, le=200), user=Depends(core.current_user)):
    stamp_pending()
    return find(user, q, status, group, role, limit)


class PhotoIn(BaseModel):
    image: str = Field(..., max_length=12_000_000)


@router.post("/api/brain/find/photo")
def api_find_photo(b: PhotoIn, user=Depends(_staff_only)):
    from . import integration as integ
    img = core.decode_data_url(b.image)
    res = integ._search(img, integ.SearchIn(image="x", top_k=6, reason="Organisation Brain search"), integ.Caller("admin", user.get("username")))
    cands = []
    for f in res.get("faces", [])[:1]:
        cands = f.get("candidates") or []
    if not cands:
        return {"total": 0, "people": [], "message": res.get("message") or "No matching person in the database.", "faces": len(res.get("faces", []))}
    with core.db() as c:
        L = pp.Loc(c)
        ids = [x["person"]["id"] for x in cands]
        last = _last_known(c, L, ids)
        P = pp._people(c, ids)
        day = pp._today()
        att = {r["person_id"]: dict(r) for r in c.execute(f"SELECT person_id, check_in, check_out, late FROM attendance WHERE day=? AND person_id IN ({','.join('?' * len(ids))})", [day] + ids)}
        face = {r["person_id"]: r["fid"] for r in c.execute(f"SELECT person_id, MIN(id) fid FROM faces WHERE person_id IN ({','.join('?' * len(ids))}) GROUP BY person_id", ids)}
    out = []
    for x in cands:
        pid = x["person"]["id"]
        p = P.get(pid) or {}
        a = att.get(pid)
        st = (("left at " + a["check_out"][11:16]) if a["check_out"] else ("in since " + a["check_in"][11:16] + (" (late)" if a["late"] else ""))) if a and a["check_in"] else "not in today"
        lk = last.get(pid)
        out.append({"id": pid, "ref": f"P:{pid}", "name": p.get("name") or x["person"].get("name"), "code": p.get("person_code"), "role": p.get("role"),
                    "group": p.get("group_name"), "status_text": st, "status": "in" if a and a["check_in"] and not a["check_out"] else "out",
                    "score": x["score"], "confidence": x["confidence"], "matched": ["face " + x["confidence"]], "face": face.get(pid),
                    "last": ({"loc": lk["loc"], "when": lk["when"], "what": lk["what"], "ref": lk["ref"]} if lk else None)})
    return {"total": len(out), "people": out}


core.app.include_router(router)


# ============================================================================ background stamper
def _loop():
    n = 0
    while True:
        try:
            stamp_pending(force=True)
            n += 1
            if n % 1200 == 1:      # about once an hour: forget raw GPS readings older than 120 days (stamps are kept)
                with core.db() as c:
                    c.execute("DELETE FROM geo_fixes WHERE ts<?", ((datetime.now() - timedelta(days=120)).strftime("%Y-%m-%d"),))
        except Exception as e:
            print("[geo] loop:", e)
        time.sleep(3)


_started = [False]


@core.app.on_event("startup")
def _geo_startup():
    init_db()
    if not _started[0]:
        _started[0] = True
        threading.Thread(target=_loop, daemon=True, name="aurascan-geo-stamper").start()
