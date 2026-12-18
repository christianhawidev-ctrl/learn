"""AuraScan Plus, Phase C (firms & schools): shifts, leave, holidays, visitors + watchlist, payroll export."""
import csv
import io
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
LEAVE_TYPES = ["annual", "sick", "maternity", "paternity", "compassionate", "study", "unpaid", "school activity", "other"]

core.DEFAULT_SETTINGS.update({
    "visitor_host_sms": "1",          # text the host when their visitor arrives
    "tpl_visitor": "{name} has arrived at {org} reception to see you ({time}).",
    "tpl_watch": "AuraScan WATCHLIST {org}: {name} seen at {camera} at {time}. {reason}",
})


def init_db():
    with core.db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY, name TEXT, start TEXT, end TEXT, grace_min INTEGER DEFAULT 10,
            days TEXT DEFAULT '0,1,2,3,4', break_min INTEGER DEFAULT 60, ot_after_min INTEGER DEFAULT 30, created_at TEXT);
        CREATE TABLE IF NOT EXISTS shift_assign(id INTEGER PRIMARY KEY, shift_id INTEGER, target_type TEXT, target TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS leave_requests(id INTEGER PRIMARY KEY, person_id INTEGER, start_day TEXT, end_day TEXT, type TEXT,
            status TEXT DEFAULT 'pending', reason TEXT, approved_by TEXT, decided_at TEXT, created_by TEXT, created_at TEXT);
        CREATE INDEX IF NOT EXISTS idx_leave_p ON leave_requests(person_id, start_day);
        CREATE TABLE IF NOT EXISTS holidays(day TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE IF NOT EXISTS visits(id INTEGER PRIMARY KEY, person_id INTEGER, host_id INTEGER, host_name TEXT, purpose TEXT,
            company TEXT, id_number TEXT, phone TEXT, vehicle TEXT, expected_day TEXT, checked_in_at TEXT, checked_out_at TEXT,
            status TEXT DEFAULT 'expected', badge_code TEXT, created_by TEXT, created_at TEXT);
        CREATE INDEX IF NOT EXISTS idx_visits_day ON visits(expected_day);
        """)
        cols = [r[1] for r in c.execute("PRAGMA table_info(people)")]
        for col, typ in (("valid_until", "TEXT"), ("watchlist", "INTEGER DEFAULT 0"), ("watch_reason", "TEXT")):
            if col not in cols:
                c.execute(f"ALTER TABLE people ADD COLUMN {col} {typ}")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def _hm(s):
    h, m = [int(x) for x in str(s).split(":")[:2]]
    return h * 60 + m


def _person(pid):
    with core.db() as c:
        r = c.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else None


# =============================================================================
# Shifts
# =============================================================================
_shift_cache = {"t": 0, "shifts": {}, "assign": []}


def _load_shifts():
    if time.time() - _shift_cache["t"] > 30:
        with core.db() as c:
            _shift_cache["shifts"] = {r["id"]: dict(r) for r in c.execute("SELECT * FROM shifts")}
            _shift_cache["assign"] = [dict(r) for r in c.execute("SELECT * FROM shift_assign")]
        _shift_cache["t"] = time.time()
    return _shift_cache["shifts"], _shift_cache["assign"]


def _bust():
    _shift_cache["t"] = 0


def shift_for(person, d: date):
    """The shift that applies to this person on this date (person > group > role), or None."""
    shifts, assign = _load_shifts()
    if not shifts or not person:
        return None
    pri = {"person": 0, "group": 1, "role": 2}
    cands = []
    for a in assign:
        sh = shifts.get(a["shift_id"])
        if not sh:
            continue
        t, v = a["target_type"], (a["target"] or "").strip().lower()
        if (t == "person" and v == str(person["id"])) or (t == "group" and v and v == (person.get("group_name") or "").strip().lower()) \
                or (t == "role" and v and v == (person.get("role") or "").strip().lower()):
            cands.append((pri.get(t, 9), sh))
    if not cands:
        return None
    best = min(c[0] for c in cands)
    for p, sh in cands:
        if p == best and str(d.weekday()) in (sh["days"] or "").split(","):
            return sh
    return False if any(p == best for p, _ in cands) else None    # False = assigned, but a day off


def _overnight(sh):
    return _hm(sh["end"]) <= _hm(sh["start"])


def shift_rule(pid, camera, now):
    p = _person(pid)
    if not p:
        return {}
    if p.get("kind") == "visitor":
        return {"skip": "skip"}              # visitors are logged as visits, not attendance
    yest = now.date() - timedelta(days=1)
    sy = shift_for(p, yest)
    if sy and _overnight(sy) and now.hour * 60 + now.minute <= _hm(sy["end"]) + 240:
        with core.db() as c:
            open_ = c.execute("SELECT 1 FROM attendance WHERE person_id=? AND day=?", (pid, yest.isoformat())).fetchone()
        if open_:
            return {"day": yest.isoformat(), "late": False}     # night shift finishing this morning
    sh = shift_for(p, now.date())
    if sh:
        return {"late": (now.hour * 60 + now.minute) > _hm(sh["start"]) + int(sh["grace_min"] or 0)}
    return {}


core.ATTENDANCE_RULES.append(shift_rule)


class ShiftIn(BaseModel):
    name: str
    start: str
    end: str
    grace_min: int = 10
    days: str = "0,1,2,3,4"
    break_min: int = 60
    ot_after_min: int = 30
    assign: list = []          # [{"target_type": "group", "target": "Night guards"}]


def _check_shift(b):
    try:
        _hm(b.start), _hm(b.end)
    except Exception:
        raise HTTPException(400, "Times must look like 08:00")
    if not b.name.strip():
        raise HTTPException(400, "Give the shift a name")


def _save_assign(c, sid, assign):
    c.execute("DELETE FROM shift_assign WHERE shift_id=?", (sid,))
    for a in assign or []:
        t, v = a.get("target_type"), str(a.get("target") or "").strip()
        if t in ("person", "group", "role") and v:
            c.execute("INSERT INTO shift_assign(shift_id,target_type,target,created_at) VALUES(?,?,?,?)", (sid, t, v, core.now_iso()))


@router.get("/api/shifts")
def list_shifts(user=Depends(core.current_user)):
    with core.db() as c:
        sh = [dict(r) for r in c.execute("SELECT * FROM shifts ORDER BY start")]
        for s in sh:
            s["assign"] = [dict(r) for r in c.execute("SELECT target_type, target FROM shift_assign WHERE shift_id=?", (s["id"],))]
            s["overnight"] = _overnight(s)
    return sh


@router.post("/api/shifts")
def add_shift(b: ShiftIn, user=Depends(core.admin_only)):
    _check_shift(b)
    with core.db() as c:
        sid = c.execute("INSERT INTO shifts(name,start,end,grace_min,days,break_min,ot_after_min,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (b.name.strip(), b.start, b.end, b.grace_min, b.days, b.break_min, b.ot_after_min, core.now_iso())).lastrowid
        _save_assign(c, sid, b.assign)
    _bust()
    pro.audit(user["username"], user["role"], f"Added shift {b.name}", f"{b.start}-{b.end}")
    return {"id": sid}


@router.put("/api/shifts/{sid}")
def update_shift(sid: int, b: ShiftIn, user=Depends(core.admin_only)):
    _check_shift(b)
    with core.db() as c:
        c.execute("UPDATE shifts SET name=?, start=?, end=?, grace_min=?, days=?, break_min=?, ot_after_min=? WHERE id=?",
                  (b.name.strip(), b.start, b.end, b.grace_min, b.days, b.break_min, b.ot_after_min, sid))
        _save_assign(c, sid, b.assign)
    _bust()
    return {"ok": True}


@router.delete("/api/shifts/{sid}")
def delete_shift(sid: int, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("DELETE FROM shift_assign WHERE shift_id=?", (sid,))
        c.execute("DELETE FROM shifts WHERE id=?", (sid,))
    _bust()
    return {"ok": True}


# =============================================================================
# Leave + holidays
# =============================================================================
class LeaveIn(BaseModel):
    person_id: int
    start_day: str
    end_day: str
    type: str = "annual"
    reason: str = ""
    status: str = "approved"     # staff entering it on behalf = approved straight away (or "pending")


@router.get("/api/leave")
def list_leave(status: str = "", person_id: int = 0, user=Depends(core.current_user)):
    sql = "SELECT l.*, p.name, p.group_name, p.role FROM leave_requests l LEFT JOIN people p ON p.id=l.person_id WHERE 1=1"
    args = []
    if status:
        sql += " AND l.status=?"; args.append(status)  # noqa: E702
    if person_id:
        sql += " AND l.person_id=?"; args.append(person_id)  # noqa: E702
    with core.db() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY l.start_day DESC, l.id DESC LIMIT 500", args)]


@router.post("/api/leave")
def add_leave(b: LeaveIn, user=Depends(pro.staff_only)):
    try:
        s, e = date.fromisoformat(b.start_day), date.fromisoformat(b.end_day)
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if e < s:
        raise HTTPException(400, "The end date is before the start date")
    if not _person(b.person_id):
        raise HTTPException(404, "Person not found")
    st = b.status if b.status in ("pending", "approved") else "approved"
    with core.db() as c:
        lid = c.execute("INSERT INTO leave_requests(person_id,start_day,end_day,type,status,reason,approved_by,decided_at,created_by,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)", (b.person_id, b.start_day, b.end_day, b.type, st, b.reason[:500],
                                                       user["username"] if st == "approved" else None, core.now_iso() if st == "approved" else None,
                                                       user["username"], core.now_iso())).lastrowid
    pro.audit(user["username"], user["role"], f"Leave {st}", f"person #{b.person_id} {b.start_day}..{b.end_day}")
    return {"id": lid, "status": st}


class DecideIn(BaseModel):
    status: str


@router.put("/api/leave/{lid}")
def decide_leave(lid: int, b: DecideIn, user=Depends(pro.staff_only)):
    if b.status not in ("approved", "rejected", "cancelled", "pending"):
        raise HTTPException(400, "Unknown status")
    with core.db() as c:
        c.execute("UPDATE leave_requests SET status=?, approved_by=?, decided_at=? WHERE id=?", (b.status, user["username"], core.now_iso(), lid))
    pro.audit(user["username"], user["role"], f"Leave {b.status}", f"#{lid}")
    return {"ok": True}


@router.delete("/api/leave/{lid}")
def delete_leave(lid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("DELETE FROM leave_requests WHERE id=?", (lid,))
    return {"ok": True}


class HolidayIn(BaseModel):
    day: str
    name: str


@router.get("/api/holidays")
def list_holidays(user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM holidays ORDER BY day")]


@router.post("/api/holidays")
def add_holiday(b: HolidayIn, user=Depends(core.admin_only)):
    try:
        date.fromisoformat(b.day)
    except ValueError:
        raise HTTPException(400, "Date must be YYYY-MM-DD")
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO holidays(day,name) VALUES(?,?)", (b.day, b.name.strip() or "Holiday"))
    return {"ok": True}


@router.post("/api/holidays/kenya")
def add_kenya_holidays(year: int = 0, user=Depends(core.admin_only)):
    """Fixed-date Kenyan public holidays (Easter / Idd dates vary: add those yourself)."""
    y = year or date.today().year
    fixed = [("01-01", "New Year's Day"), ("05-01", "Labour Day"), ("06-01", "Madaraka Day"), ("10-10", "Mazingira Day"),
             ("10-20", "Mashujaa Day"), ("12-12", "Jamhuri Day"), ("12-25", "Christmas Day"), ("12-26", "Boxing Day")]
    with core.db() as c:
        for md, n in fixed:
            c.execute("INSERT OR IGNORE INTO holidays(day,name) VALUES(?,?)", (f"{y}-{md}", n))
    return {"added": len(fixed), "note": "Add Good Friday, Easter Monday and Idd-ul-Fitr for this year yourself (dates change)."}


@router.delete("/api/holidays/{day}")
def delete_holiday(day: str, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("DELETE FROM holidays WHERE day=?", (day,))
    return {"ok": True}


def leave_map(start, end):
    """{(pid, day): type} for approved leave between start and end (YYYY-MM-DD)."""
    out = {}
    with core.db() as c:
        rows = c.execute("SELECT person_id, start_day, end_day, type FROM leave_requests WHERE status='approved' AND start_day<=? AND end_day>=?",
                         (end, start)).fetchall()
    for r in rows:
        d, e = max(date.fromisoformat(r[1]), date.fromisoformat(start)), min(date.fromisoformat(r[2]), date.fromisoformat(end))
        while d <= e:
            out[(r[0], d.isoformat())] = r[3]
            d += timedelta(days=1)
    return out


def holiday_set(start, end):
    with core.db() as c:
        return {r[0]: r[1] for r in c.execute("SELECT day, name FROM holidays WHERE day BETWEEN ? AND ?", (start, end))}


def excused_hook(start, end):
    out = set(leave_map(start, end))
    hol = holiday_set(start, end)
    if hol:
        with core.db() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM people WHERE active=1")]
        out |= {(i, d) for i in ids for d in hol}
    return out


def row_hook(rows, day):
    lv = leave_map(day, day)
    hol = holiday_set(day, day)
    d = date.fromisoformat(day)
    for r in rows:
        if r["status"] != "absent":
            continue
        if (r["person_id"], day) in lv:
            r["status"] = "leave"
            r["leave_type"] = lv[(r["person_id"], day)]
        elif day in hol:
            r["status"] = "holiday"
        elif shift_for({"id": r["person_id"], "group_name": r.get("group_name"), "role": r.get("role")}, d) is False:
            r["status"] = "off"


pro.EXCUSED_HOOKS.append(excused_hook)
core.ATTENDANCE_ROW_HOOKS.append(row_hook)


# =============================================================================
# Visitors + watchlist
# =============================================================================
class VisitIn(BaseModel):
    name: str
    phone: str = ""
    id_number: str = ""
    company: str = ""
    purpose: str = ""
    host_id: Optional[int] = None
    host_name: str = ""
    expected_day: str = ""
    vehicle: str = ""
    valid_hours: int = 12
    person_id: Optional[int] = None       # a returning visitor (already has a face)


def _visit_rows(where, args):
    with core.db() as c:
        return [dict(r) for r in c.execute(
            "SELECT v.*, p.name, p.phone AS person_phone, p.valid_until, (SELECT id FROM faces f WHERE f.person_id=v.person_id ORDER BY id LIMIT 1) AS face_id, "
            "h.name AS host FROM visits v JOIN people p ON p.id=v.person_id LEFT JOIN people h ON h.id=v.host_id WHERE " + where + " ORDER BY v.id DESC LIMIT 500", args)]


@router.get("/api/visits")
def list_visits(day: str = "", status: str = "", user=Depends(core.current_user)):
    day = day or date.today().isoformat()
    if status == "in":
        return _visit_rows("v.status='in'", [])
    return _visit_rows("(v.expected_day=? OR substr(COALESCE(v.checked_in_at,''),1,10)=? OR v.status='in')", [day, day])


@router.post("/api/visits")
def add_visit(b: VisitIn, user=Depends(pro.staff_only)):
    if not b.name.strip() and not b.person_id:
        raise HTTPException(400, "Type the visitor's name")
    day = b.expected_day or date.today().isoformat()
    until = ((datetime.now() + timedelta(hours=max(1, b.valid_hours))).strftime("%Y-%m-%d %H:%M:%S")
             if day <= date.today().isoformat() else f"{day} 23:59:59")
    with core.db() as c:
        pid = b.person_id
        if pid:
            c.execute("UPDATE people SET valid_until=?, access_allowed=1, active=1 WHERE id=? AND kind='visitor'", (until, pid))
        else:
            pid = c.execute("INSERT INTO people(name,role,group_name,phone,notes,access_allowed,active,created_at,kind,valid_until) "
                            "VALUES(?,?,?,?,?,1,1,?,?,?)", (b.name.strip(), "Visitor", b.company or "Visitors", b.phone, b.purpose, core.now_iso(),
                                                            "visitor", until)).lastrowid
        code = f"V{secrets.randbelow(900000) + 100000}"
        vid = c.execute("INSERT INTO visits(person_id,host_id,host_name,purpose,company,id_number,phone,vehicle,expected_day,status,badge_code,created_by,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, b.host_id, b.host_name, b.purpose, b.company, b.id_number, b.phone, b.vehicle, day,
                                                            "expected", code, user["username"], core.now_iso())).lastrowid
    core.engine.reload()
    pro.audit(user["username"], user["role"], "Pre-registered a visitor", b.name or f"#{pid}")
    return {"id": vid, "person_id": pid, "badge_code": code}


def _host_sms(v):
    try:
        from app import plus_msg as pm
        s = core.get_settings()
        if s.get("visitor_host_sms") != "1" or not v.get("host_id"):
            return
        h = _person(v["host_id"]) or {}
        if h.get("phone"):
            pm.queue(h["phone"], pm.fill(s.get("tpl_visitor") or DEFAULT_VISITOR_TPL, name=v.get("name") or "Your visitor"), "visitor",
                     "sms", v["host_id"], dedupe=f"visit{v['id']}in")
    except Exception as e:
        print("[AuraScan] host SMS:", e)


DEFAULT_VISITOR_TPL = "{name} has arrived at {org} reception to see you ({time})."


def check_in_visit(vid, by="desk"):
    with core.db() as c:
        c.execute("UPDATE visits SET status='in', checked_in_at=COALESCE(checked_in_at,?) WHERE id=? AND status IN ('expected','out')", (core.now_iso(), vid))
    v = (_visit_rows("v.id=?", [vid]) or [None])[0]
    if v:
        _host_sms(v)
    return v


def check_out_visit(vid):
    with core.db() as c:
        c.execute("UPDATE visits SET status='out', checked_out_at=? WHERE id=? AND status='in'", (core.now_iso(), vid))
        pid = c.execute("SELECT person_id FROM visits WHERE id=?", (vid,)).fetchone()
        if pid:
            c.execute("UPDATE people SET valid_until=? WHERE id=? AND kind='visitor'", (core.now_iso(), pid[0]))
    core.engine.reload()
    return {"ok": True}


@router.post("/api/visits/{vid}/check-in")
def visit_in(vid: int, user=Depends(pro.staff_only)):
    v = check_in_visit(vid, user["username"])
    if not v:
        raise HTTPException(404, "Visit not found")
    return v


@router.post("/api/visits/{vid}/check-out")
def visit_out(vid: int, user=Depends(pro.staff_only)):
    return check_out_visit(vid)


@router.delete("/api/visits/{vid}")
def cancel_visit(vid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("UPDATE visits SET status='cancelled' WHERE id=? AND status='expected'", (vid,))
    return {"ok": True}


@router.get("/api/visits/{vid}/badge")
def visit_badge(vid: int, user=Depends(core.current_user)):
    v = (_visit_rows("v.id=?", [vid]) or [None])[0]
    if not v:
        raise HTTPException(404, "Visit not found")
    org = core.setting("org_name")
    esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;")
    html = f"""<!doctype html><meta charset="utf-8"><title>Visitor badge</title>
<style>@page{{size:86mm 54mm;margin:0}}body{{margin:0;font-family:system-ui,Arial,sans-serif}}
.b{{width:86mm;height:54mm;box-sizing:border-box;padding:4mm 5mm;border:1px solid #ccc;display:flex;flex-direction:column;justify-content:space-between}}
.t{{display:flex;justify-content:space-between;align-items:center}}.v{{background:#e11d48;color:#fff;font-weight:800;padding:1mm 3mm;border-radius:2mm;font-size:11pt;letter-spacing:1px}}
h1{{margin:1mm 0 0;font-size:16pt}}.m{{font-size:8.5pt;color:#333;line-height:1.4}}.c{{font:700 13pt monospace;letter-spacing:2px}}</style>
<body onload="print()"><div class="b"><div class="t"><b style="font-size:10pt">{esc(org)}</b><span class="v">VISITOR</span></div>
<div><h1>{esc(v['name'])}</h1><div class="m">{esc(v.get('company') or '')}{' · ' if v.get('company') else ''}To see: <b>{esc(v.get('host') or v.get('host_name') or '-')}</b><br>
{esc(v.get('purpose') or '')}<br>Valid: {esc((v.get('expected_day') or '')[:10])} until {esc((v.get('valid_until') or '')[11:16] or '23:59')}</div></div>
<div class="t"><span class="c">{esc(v['badge_code'])}</span><span class="m">Return this badge when leaving</span></div></div></body>"""
    from fastapi.responses import HTMLResponse
    return HTMLResponse(html)


class WatchIn(BaseModel):
    on: bool
    reason: str = ""


@router.put("/api/people/{pid}/watchlist")
def set_watch(pid: int, b: WatchIn, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("UPDATE people SET watchlist=?, watch_reason=? WHERE id=?", (int(b.on), b.reason[:200], pid))
    core.engine.reload()
    pro.audit(user["username"], user["role"], "Watchlist " + ("added" if b.on else "removed"), f"#{pid}")
    return {"ok": True}


@router.get("/api/watchlist")
def get_watch(user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT id, name, person_code, role, group_name, watch_reason, access_allowed, "
                                           "(SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS face_id FROM people p WHERE watchlist=1")]


_watch_last = {}


def hr_hook(ctx):
    pid = ctx.get("person_id")
    if not pid:
        return
    p = ctx.get("person") or _person(pid) or {}
    if p.get("watchlist") or (_person(pid) or {}).get("watchlist"):
        p = _person(pid) or p
        if time.time() - _watch_last.get(pid, 0) > 600:
            _watch_last[pid] = time.time()
            try:
                from app import plus_msg as pm
                s = core.get_settings()
                body = pm.fill(s.get("tpl_watch") or "", name=p.get("name"), camera=ctx.get("camera"), reason=p.get("watch_reason") or "")
                for ph in pm.split_phones(s.get("alert_phones") or ""):
                    pm.queue(ph, body, "watchlist", "sms", pid)
                with core.db() as c:
                    c.execute("INSERT INTO events(person_id,name,type,confidence,camera,snapshot,ts) VALUES(?,?,?,?,?,?,?)",
                              (pid, p.get("name"), "watchlist", ctx.get("confidence") or 0, ctx.get("camera"), ctx.get("snapshot"), core.now_iso()))
            except Exception as e:
                print("[AuraScan] watchlist alert:", e)
    if p.get("kind") == "visitor" and ctx.get("type") == "granted":
        today = date.today().isoformat()
        with core.db() as c:
            v = c.execute("SELECT id, status FROM visits WHERE person_id=? AND status IN ('expected','in') AND (expected_day<=?) ORDER BY id DESC LIMIT 1",
                          (pid, today)).fetchone()
        if not v:
            return
        rule = None
        try:
            rule = core.CHECKPOINT_RULE[0](ctx.get("camera") or "")
        except Exception:
            pass
        if v["status"] == "expected":
            check_in_visit(v["id"], "face")
        elif v["status"] == "in" and (rule or {}).get("direction") == "out":
            check_out_visit(v["id"])


core.EVENT_HOOKS.append(hr_hook)


def _expire_loop():
    while True:
        time.sleep(300)
        try:
            with core.db() as c:
                n = c.execute("UPDATE people SET access_allowed=0 WHERE kind='visitor' AND access_allowed=1 AND valid_until IS NOT NULL AND valid_until<?",
                              (core.now_iso(),)).rowcount
            if n:
                core.engine.reload()
        except Exception as e:
            print("[AuraScan] visitor expiry:", e)


def onsite_visitors():
    with core.db() as c:
        return [{"id": r["person_id"], "name": r["name"], "person_code": r["badge_code"], "role": "Visitor", "group_name": r["company"] or "Visitors",
                 "check_in": r["checked_in_at"]} for r in c.execute(
            "SELECT v.*, p.name FROM visits v JOIN people p ON p.id=v.person_id WHERE v.status='in'")]


def rollcall_exclude():
    today = date.today().isoformat()
    return {pid for (pid, _d) in leave_map(today, today)}


try:
    from app import plus_ops
    plus_ops.ONSITE_HOOKS.append(onsite_visitors)
    plus_ops.ROLLCALL_EXCLUDE.append(rollcall_exclude)
except Exception as e:
    print("[AuraScan] plus_ops hooks:", e)


# =============================================================================
# Payroll / timesheet export
# =============================================================================
def payroll(start, end, role="", group=""):
    s = core.get_settings()
    work = {int(x) for x in (s.get("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()}
    late_t = _hm(s.get("late_time") or "08:00")
    sql, args = "SELECT * FROM people WHERE active=1 AND COALESCE(kind,'')<>'visitor'", []
    if role:
        sql += " AND role=?"; args.append(role)  # noqa: E702
    if group:
        sql += " AND group_name=?"; args.append(group)  # noqa: E702
    with core.db() as c:
        people = [dict(r) for r in c.execute(sql + " ORDER BY group_name, name COLLATE NOCASE", args)]
        att = {(r["person_id"], r["day"]): dict(r) for r in c.execute("SELECT * FROM attendance WHERE day BETWEEN ? AND ?", (start, end))}
    lv, hol = leave_map(start, end), holiday_set(start, end)
    d0, d1 = date.fromisoformat(start), min(date.fromisoformat(end), date.today())
    summary, detail = [], []
    for p in people:
        tot = {"days_worked": 0, "hours": 0.0, "late_days": 0, "late_min": 0, "overtime_h": 0.0, "absent": 0, "leave": 0, "holidays": 0, "off": 0}
        d = d0
        since = (p.get("created_at") or "0000")[:10]
        while d <= d1:
            ds = d.isoformat()
            sh = shift_for(p, d)
            a = att.get((p["id"], ds))
            exp_work = (sh is not False) and (bool(sh) or d.weekday() in work) and ds >= since
            row = {"person": p["name"], "code": p.get("person_code") or "", "day": ds, "weekday": DOW[d.weekday()], "shift": sh["name"] if sh else "",
                   "in": "", "out": "", "hours": 0, "late_min": 0, "overtime_h": 0, "status": ""}
            if a and a.get("check_in"):
                ci = datetime.strptime(a["check_in"], "%Y-%m-%d %H:%M:%S")
                row["in"] = a["check_in"][11:16]
                hrs = 0.0
                if a.get("check_out"):
                    co = datetime.strptime(a["check_out"], "%Y-%m-%d %H:%M:%S")
                    row["out"] = a["check_out"][11:16]
                    mins = max(0, (co - ci).total_seconds() / 60)
                    brk = int(sh["break_min"] or 0) if sh else 0
                    if mins > 6 * 60:
                        mins -= brk
                    hrs = round(mins / 60, 2)
                    if sh:
                        length = (_hm(sh["end"]) - _hm(sh["start"])) % (24 * 60) - brk
                        ot = mins - length
                        if ot >= int(sh["ot_after_min"] or 0) and ot > 0:
                            row["overtime_h"] = round(ot / 60, 2)
                arr = ci.hour * 60 + ci.minute
                if sh and not _overnight(sh):
                    ref, grace = _hm(sh["start"]), int(sh["grace_min"] or 0)
                elif sh:
                    ref, grace = None, 0
                else:
                    ref, grace = late_t, 0
                if ref is not None and arr > ref + grace:
                    row["late_min"] = arr - ref
                    tot["late_days"] += 1
                elif a.get("late") and not sh:
                    tot["late_days"] += 1
                row.update(hours=hrs, status="worked")
                tot["days_worked"] += 1
                tot["hours"] += hrs
                tot["late_min"] += row["late_min"]
                tot["overtime_h"] += row["overtime_h"]
            elif (p["id"], ds) in lv:
                row["status"] = f"leave ({lv[(p['id'], ds)]})"
                tot["leave"] += 1 if exp_work else 0
            elif ds in hol:
                row["status"] = f"holiday ({hol[ds]})"
                tot["holidays"] += 1 if exp_work else 0
            elif exp_work:
                row["status"] = "absent"
                tot["absent"] += 1
            else:
                row["status"] = "off"
                tot["off"] += 1
            detail.append(row)
            d += timedelta(days=1)
        summary.append({"person": p["name"], "code": p.get("person_code") or "", "role": p.get("role") or "", "group": p.get("group_name") or "",
                        **{k: (round(v, 2) if isinstance(v, float) else v) for k, v in tot.items()}})
    return summary, detail


@router.get("/api/payroll")
def payroll_json(start: str, end: str, role: str = "", group: str = "", user=Depends(core.current_user)):
    summary, _ = payroll(start, end, role, group)
    return summary


@router.get("/api/payroll/export")
def payroll_export(start: str, end: str, fmt: str = "xlsx", role: str = "", group: str = "", user=Depends(core.current_user)):
    summary, detail = payroll(start, end, role, group)
    heads = [("person", "Name"), ("code", "ID"), ("role", "Role"), ("group", "Department / group"), ("days_worked", "Days worked"), ("hours", "Hours"),
             ("overtime_h", "Overtime hours"), ("late_days", "Late days"), ("late_min", "Late minutes"), ("absent", "Absent days"),
             ("leave", "Leave days"), ("holidays", "Public holidays"), ("off", "Days off")]
    dheads = [("person", "Name"), ("code", "ID"), ("day", "Date"), ("weekday", "Day"), ("shift", "Shift"), ("in", "In"), ("out", "Out"),
              ("hours", "Hours"), ("late_min", "Late min"), ("overtime_h", "Overtime h"), ("status", "Status")]
    pro.audit(user["username"], user["role"], "Exported payroll / timesheet", f"{start}..{end}")
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([h for _, h in heads])
        for r in summary:
            w.writerow([r[k] for k, _ in heads])
        return Response(buf.getvalue().encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="payroll-{start}-to-{end}.csv"'})
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    for title, hs, rows in (("Summary", heads, summary), ("Daily timesheet", dheads, detail)):
        ws = wb.active if title == "Summary" else wb.create_sheet(title)
        ws.title = title
        ws.append([f"{core.setting('org_name')} - {title} {start} to {end}"])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([h for _, h in hs])
        for cell in ws[2]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="4F46E5")
        for r in rows:
            ws.append([r[k] for k, _ in hs])
        for col in ws.columns:
            ws.column_dimensions[col[1].column_letter].width = max(10, min(32, max(len(str(c.value or "")) for c in col[1:]) + 2))
        ws.freeze_panes = "A3"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="payroll-{start}-to-{end}.xlsx"'})


core.app.include_router(router)


@core.app.on_event("startup")
def _hr_startup():
    init_db()
    threading.Thread(target=_expire_loop, daemon=True, name="aurascan-visitors").start()
