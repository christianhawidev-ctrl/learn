"""AuraScan for schools: lesson (period) register, exam-room identity check, safe pick-up, end-of-year
class promotion and school-holiday ranges. All of it reuses the normal recognition: nothing new is
captured, and faces are still enrolled only by live scan."""
import secrets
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
core.DEFAULT_SETTINGS.update({
    "pickup_sms": "1",
    "tpl_pickup": "{name} was picked up from {org} by {by} at {time}.",
})


def init_db():
    with core.db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, group_name TEXT, subject TEXT, teacher TEXT, checkpoint TEXT,
            weekday INTEGER, start TEXT, end TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS lesson_attendance(id INTEGER PRIMARY KEY, lesson_id INTEGER, person_id INTEGER, day TEXT, ts TEXT,
            source TEXT DEFAULT 'camera', UNIQUE(lesson_id, person_id, day));
        CREATE TABLE IF NOT EXISTS exams(id INTEGER PRIMARY KEY, name TEXT, day TEXT, start TEXT, end TEXT, checkpoint TEXT,
            groups TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS exam_candidates(exam_id INTEGER, person_id INTEGER, seat TEXT, PRIMARY KEY(exam_id, person_id));
        CREATE TABLE IF NOT EXISTS exam_checks(id INTEGER PRIMARY KEY, exam_id INTEGER, person_id INTEGER, ts TEXT, result TEXT, by TEXT);
        CREATE TABLE IF NOT EXISTS pickup_auth(id INTEGER PRIMARY KEY, child_id INTEGER, adult_id INTEGER, name TEXT, phone TEXT,
            relation TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS pickups(id INTEGER PRIMARY KEY, child_id INTEGER, adult_id INTEGER, adult_name TEXT, method TEXT,
            ts TEXT, by TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS pickup_codes(child_id INTEGER, code TEXT, expires REAL, phone TEXT);
        """)
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def _hm(s):
    h, m = [int(x) for x in str(s).split(":")[:2]]
    return h * 60 + m


# =============================================================================
# Lesson register (classroom check-points + timetable)
# =============================================================================
class LessonIn(BaseModel):
    group_name: str
    subject: str
    teacher: str = ""
    checkpoint: str = ""
    weekday: int
    start: str
    end: str


@router.get("/api/lessons")
def list_lessons(group: str = "", user=Depends(core.current_user)):
    sql, args = "SELECT * FROM lessons", []
    if group:
        sql += " WHERE group_name=?"
        args.append(group)
    with core.db() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY weekday, start, group_name", args)]


@router.post("/api/lessons")
def add_lesson(b: LessonIn, user=Depends(pro.staff_only)):
    try:
        assert _hm(b.end) > _hm(b.start) and 0 <= b.weekday <= 6
    except Exception:
        raise HTTPException(400, "Check the day and times (end after start, e.g. 08:00 - 08:40)")
    with core.db() as c:
        lid = c.execute("INSERT INTO lessons(group_name,subject,teacher,checkpoint,weekday,start,end,created_at) VALUES(?,?,?,?,?,?,?,?)",
                        (b.group_name, b.subject, b.teacher, b.checkpoint, b.weekday, b.start, b.end, core.now_iso())).lastrowid
    return {"id": lid}


@router.put("/api/lessons/{lid}")
def edit_lesson(lid: int, b: LessonIn, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("UPDATE lessons SET group_name=?,subject=?,teacher=?,checkpoint=?,weekday=?,start=?,end=? WHERE id=?",
                  (b.group_name, b.subject, b.teacher, b.checkpoint, b.weekday, b.start, b.end, lid))
    return {"ok": True}


@router.delete("/api/lessons/{lid}")
def del_lesson(lid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("DELETE FROM lessons WHERE id=?", (lid,))
    return {"ok": True}


def _lesson_now(camera, now, group):
    """The lesson happening now at this camera's check-point (10 min early allowed)."""
    m = now.hour * 60 + now.minute
    with core.db() as c:
        rows = c.execute("SELECT * FROM lessons WHERE weekday=? AND lower(trim(checkpoint))=lower(trim(?))", (now.weekday(), camera)).fetchall()
    for r in rows:
        if _hm(r["start"]) - 10 <= m <= _hm(r["end"]) and (not r["group_name"] or r["group_name"] == group):
            return r
    return None


def lesson_hook(ctx):
    if ctx.get("type") != "granted" or not ctx.get("person_id"):
        return
    p = ctx.get("person") or {}
    now = datetime.now()
    les = _lesson_now(ctx.get("camera") or "", now, p.get("group_name") or "")
    if not les:
        return
    with core.db() as c:
        c.execute("INSERT OR IGNORE INTO lesson_attendance(lesson_id,person_id,day,ts,source) VALUES(?,?,?,?,?)",
                  (les["id"], ctx["person_id"], now.date().isoformat(), core.now_iso(), ctx.get("source") or "camera"))


core.EVENT_HOOKS.append(lesson_hook)


@router.get("/api/lessons/{lid}/register")
def lesson_register(lid: int, day: str = "", user=Depends(core.current_user)):
    day = day or date.today().isoformat()
    with core.db() as c:
        les = c.execute("SELECT * FROM lessons WHERE id=?", (lid,)).fetchone()
        if not les:
            raise HTTPException(404, "Lesson not found")
        people = [dict(r) for r in c.execute("SELECT id, name, person_code FROM people WHERE active=1 AND group_name=? ORDER BY name", (les["group_name"],))]
        seen = {r[0]: (r[1], r[2]) for r in c.execute("SELECT person_id, ts, source FROM lesson_attendance WHERE lesson_id=? AND day=?", (lid, day))}
        gate = {r[0] for r in c.execute("SELECT person_id FROM attendance WHERE day=?", (day,))}
    for p in people:
        p["present"] = p["id"] in seen
        p["ts"] = seen[p["id"]][0][11:16] if p["id"] in seen else ""
        p["source"] = seen[p["id"]][1] if p["id"] in seen else ""
        p["in_school"] = p["id"] in gate
        p["flag"] = "skipping?" if p["in_school"] and not p["present"] else ""
    return {"lesson": dict(les), "day": day, "people": people, "present": sum(p["present"] for p in people), "total": len(people)}


class MarkIn(BaseModel):
    person_id: int
    present: bool
    day: str = ""


@router.post("/api/lessons/{lid}/mark")
def lesson_mark(lid: int, b: MarkIn, user=Depends(pro.staff_only)):
    day = b.day or date.today().isoformat()
    with core.db() as c:
        if b.present:
            c.execute("INSERT OR IGNORE INTO lesson_attendance(lesson_id,person_id,day,ts,source) VALUES(?,?,?,?,?)",
                      (lid, b.person_id, day, core.now_iso(), "teacher:" + user["username"]))
        else:
            c.execute("DELETE FROM lesson_attendance WHERE lesson_id=? AND person_id=? AND day=?", (lid, b.person_id, day))
    return {"ok": True}


@router.get("/api/lessons/today")
def lessons_today(user=Depends(core.current_user)):
    d = date.today()
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT l.*, (SELECT COUNT(*) FROM lesson_attendance a WHERE a.lesson_id=l.id AND a.day=?) AS present, "
                                           "(SELECT COUNT(*) FROM people p WHERE p.active=1 AND p.group_name=l.group_name) AS total "
                                           "FROM lessons l WHERE weekday=? ORDER BY start, group_name", (d.isoformat(), d.weekday()))]
    return rows


# =============================================================================
# Exams: is this the registered candidate?
# =============================================================================
class ExamIn(BaseModel):
    name: str
    day: str
    start: str = "08:00"
    end: str = "10:00"
    checkpoint: str = ""
    groups: str = ""                       # comma separated classes; their members become candidates
    person_ids: list = []


@router.get("/api/exams")
def list_exams(user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT e.*, (SELECT COUNT(*) FROM exam_candidates x WHERE x.exam_id=e.id) AS candidates, "
                                           "(SELECT COUNT(DISTINCT person_id) FROM exam_checks k WHERE k.exam_id=e.id AND k.result='ok') AS verified "
                                           "FROM exams e ORDER BY day DESC, start LIMIT 200")]


@router.post("/api/exams")
def add_exam(b: ExamIn, user=Depends(pro.staff_only)):
    with core.db() as c:
        eid = c.execute("INSERT INTO exams(name,day,start,end,checkpoint,groups,created_at) VALUES(?,?,?,?,?,?,?)",
                        (b.name, b.day, b.start, b.end, b.checkpoint, b.groups, core.now_iso())).lastrowid
        ids = list(b.person_ids)
        for g in [x.strip() for x in b.groups.split(",") if x.strip()]:
            ids += [r[0] for r in c.execute("SELECT id FROM people WHERE active=1 AND group_name=? ORDER BY name", (g,))]
        for i, pid in enumerate(dict.fromkeys(ids)):
            c.execute("INSERT OR IGNORE INTO exam_candidates(exam_id,person_id,seat) VALUES(?,?,?)", (eid, pid, str(i + 1)))
    return {"id": eid, "candidates": len(set(ids))}


@router.delete("/api/exams/{eid}")
def del_exam(eid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        for t in ("exam_candidates", "exam_checks"):
            c.execute(f"DELETE FROM {t} WHERE exam_id=?", (eid,))
        c.execute("DELETE FROM exams WHERE id=?", (eid,))
    return {"ok": True}


@router.get("/api/exams/{eid}")
def exam_detail(eid: int, user=Depends(core.current_user)):
    with core.db() as c:
        e = c.execute("SELECT * FROM exams WHERE id=?", (eid,)).fetchone()
        if not e:
            raise HTTPException(404, "Exam not found")
        cands = [dict(r) for r in c.execute(
            "SELECT p.id, p.name, p.person_code, p.group_name, x.seat, (SELECT id FROM faces f WHERE f.person_id=p.id ORDER BY id LIMIT 1) AS face_id, "
            "(SELECT MAX(ts) FROM exam_checks k WHERE k.exam_id=x.exam_id AND k.person_id=p.id AND k.result='ok') AS verified_at "
            "FROM exam_candidates x JOIN people p ON p.id=x.person_id WHERE x.exam_id=? ORDER BY CAST(x.seat AS INTEGER)", (eid,))]
        alerts = [dict(r) for r in c.execute("SELECT k.*, p.name FROM exam_checks k LEFT JOIN people p ON p.id=k.person_id "
                                             "WHERE k.exam_id=? AND k.result<>'ok' ORDER BY k.id DESC LIMIT 50", (eid,))]
    return {"exam": dict(e), "candidates": cands, "alerts": alerts}


class ScanIn(BaseModel):
    image: str


@router.post("/api/exams/{eid}/scan")
def exam_scan(eid: int, b: ScanIn, user=Depends(pro.staff_only)):
    """Invigilator's phone / laptop: point it at the candidate. Uses the normal recognition with the liveness check."""
    with core.db() as c:
        e = c.execute("SELECT * FROM exams WHERE id=?", (eid,)).fetchone()
    if not e:
        raise HTTPException(404, "Exam not found")
    img = core.decode_data_url(b.image)
    res = core.process_frame(img, f"Exam: {e['name']}", log=False, source="exam")
    out = []
    for it in res.get("faces", []) if isinstance(res, dict) else []:
        st = it.get("status")
        if st in ("verifying", "challenge", "too_far"):
            out.append({"result": "wait", "prompt": it.get("prompt") or ("Come closer" if st == "too_far" else "Hold still…")})
            continue
        if st == "spoof":
            out.append({"result": "spoof", "name": "Fake face (photo / screen)"})
            _log_check(eid, None, "spoof", user)
            continue
        pid = it.get("person_id")
        if not pid:
            out.append({"result": "unknown", "name": "Not registered in AuraScan"})
            _log_check(eid, None, "unknown", user)
            continue
        with core.db() as c:
            cand = c.execute("SELECT seat FROM exam_candidates WHERE exam_id=? AND person_id=?", (eid, pid)).fetchone()
            face = c.execute("SELECT id FROM faces WHERE person_id=? ORDER BY id LIMIT 1", (pid,)).fetchone()
        r = {"person_id": pid, "name": it.get("name"), "group": it.get("group"), "person_code": it.get("person_code"),
             "face_id": face[0] if face else None, "confidence": it.get("confidence")}
        if cand:
            r.update(result="ok", seat=cand[0])
            _log_check(eid, pid, "ok", user)
        else:
            r["result"] = "not_candidate"
            _log_check(eid, pid, "not_candidate", user)
        out.append(r)
    return {"results": out}


_last_check = {}


def _log_check(eid, pid, result, user):
    k = (eid, pid, result)
    if time.time() - _last_check.get(k, 0) < 20:
        return
    _last_check[k] = time.time()
    with core.db() as c:
        c.execute("INSERT INTO exam_checks(exam_id,person_id,ts,result,by) VALUES(?,?,?,?,?)", (eid, pid, core.now_iso(), result, user["username"]))


@router.get("/api/exams/{eid}/sheet.pdf")
def exam_sheet(eid: int, user=Depends(core.current_user)):
    d = exam_detail(eid, user)
    from fpdf import FPDF
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, 14)
    pdf.add_page()
    t = lambda s: str(s or "").encode("latin-1", "replace").decode("latin-1")
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, t(f"{core.setting('org_name')} - {d['exam']['name']}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, t(f"{d['exam']['day']}  {d['exam']['start']}-{d['exam']['end']}   Room: {d['exam']['checkpoint'] or '-'}   "
                     f"Verified by face: {sum(1 for x in d['candidates'] if x['verified_at'])}/{len(d['candidates'])}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 9)
    for w, h in ((14, "Seat"), (70, "Name"), (30, "ID"), (30, "Class"), (24, "Face check"), (22, "Signature")):
        pdf.cell(w, 7, h, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 9)
    for x in d["candidates"]:
        for w, v in ((14, x["seat"]), (70, x["name"]), (30, x["person_code"]), (30, x["group_name"]), (24, (x["verified_at"] or "")[11:16]), (22, "")):
            pdf.cell(w, 7, t(v)[:40], border=1)
        pdf.ln()
    return Response(bytes(pdf.output()), media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="exam-attendance.pdf"'})


# =============================================================================
# Safe pick-up
# =============================================================================
class AuthIn(BaseModel):
    child_id: int
    adult_id: Optional[int] = None     # an adult registered in AuraScan (live face scan) -> verified by face
    name: str = ""
    phone: str = ""
    relation: str = ""


@router.get("/api/pickup/authorised/{child_id}")
def list_auth(child_id: int, user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT a.*, p.name AS adult_name, (SELECT id FROM faces f WHERE f.person_id=a.adult_id ORDER BY id LIMIT 1) AS face_id "
                                           "FROM pickup_auth a LEFT JOIN people p ON p.id=a.adult_id WHERE child_id=?", (child_id,))]


@router.post("/api/pickup/authorised")
def add_auth(b: AuthIn, user=Depends(pro.staff_only)):
    if not b.adult_id and not b.name.strip():
        raise HTTPException(400, "Choose a registered adult or type a name")
    with core.db() as c:
        aid = c.execute("INSERT INTO pickup_auth(child_id,adult_id,name,phone,relation,created_at) VALUES(?,?,?,?,?,?)",
                        (b.child_id, b.adult_id, b.name, b.phone, b.relation, core.now_iso())).lastrowid
    pro.audit(user["username"], user["role"], "Authorised a pick-up person", f"child #{b.child_id}")
    return {"id": aid}


@router.delete("/api/pickup/authorised/{aid}")
def del_auth(aid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("DELETE FROM pickup_auth WHERE id=?", (aid,))
    return {"ok": True}


def _record_pickup(child, adult_id, adult_name, method, user, note=""):
    with core.db() as c:
        c.execute("INSERT INTO pickups(child_id,adult_id,adult_name,method,ts,by,note) VALUES(?,?,?,?,?,?,?)",
                  (child["id"], adult_id, adult_name, method, core.now_iso(), user["username"], note))
        a = c.execute("SELECT id, check_out FROM attendance WHERE person_id=? AND day=?", (child["id"], date.today().isoformat())).fetchone()
        if a and not a["check_out"]:
            c.execute("UPDATE attendance SET check_out=? WHERE id=?", (core.now_iso(), a["id"]))
    try:
        from app import plus_msg as pm
        s = core.get_settings()
        if s.get("pickup_sms") == "1":
            for ph in pm.guardian_targets(s, child):
                pm.queue(ph[0] if isinstance(ph, (list, tuple)) else ph, pm.fill(s.get("tpl_pickup") or "", name=child["name"], by=adult_name),
                         "pickup", "sms", child["id"], dedupe=f"pickup{child['id']}{int(time.time() // 60)}")
    except Exception as e:
        print("[AuraScan] pickup SMS:", e)
    pro.audit(user["username"], user["role"], "Pick-up", f"{child['name']} by {adult_name} ({method})")


class PickScanIn(BaseModel):
    child_id: int
    image: str


@router.post("/api/pickup/verify-face")
def pickup_face(b: PickScanIn, user=Depends(pro.staff_only)):
    with core.db() as c:
        child = c.execute("SELECT * FROM people WHERE id=?", (b.child_id,)).fetchone()
    if not child:
        raise HTTPException(404, "Child not found")
    child = dict(child)
    res = core.process_frame(core.decode_data_url(b.image), "Pick-up", log=False, source="pickup")
    for it in res.get("faces", []):
        st = it.get("status")
        if st in ("verifying", "challenge", "too_far"):
            return {"result": "wait", "prompt": it.get("prompt") or "Hold still…"}
        if st == "spoof":
            return {"result": "spoof", "message": "Fake face (photo / screen). Do NOT release the child."}
        pid = it.get("person_id")
        if not pid:
            return {"result": "unknown", "message": "This adult is not registered. Use the one-time code or call the parent."}
        with core.db() as c:
            ok = c.execute("SELECT relation FROM pickup_auth WHERE child_id=? AND adult_id=?", (b.child_id, pid)).fetchone()
        if not ok:
            return {"result": "not_authorised", "name": it.get("name"), "message": f"{it.get('name')} is NOT on {child['name']}'s pick-up list."}
        _record_pickup(child, pid, it.get("name"), "face", user)
        return {"result": "ok", "name": it.get("name"), "relation": ok[0], "message": f"Release {child['name']} to {it.get('name')} ({ok[0] or 'authorised'})."}
    return {"result": "none", "message": "No face seen: look at the camera."}


class CodeIn(BaseModel):
    child_id: int
    code: str = ""


@router.post("/api/pickup/send-code")
def pickup_send_code(b: CodeIn, user=Depends(pro.staff_only)):
    """Texts a 6-digit code to the parent; whoever collects the child must show it."""
    from app import plus_msg as pm
    with core.db() as c:
        child = c.execute("SELECT * FROM people WHERE id=?", (b.child_id,)).fetchone()
    if not child:
        raise HTTPException(404, "Child not found")
    child = dict(child)
    s = core.get_settings()
    targets = pm.guardian_targets(s, child)
    if not targets:
        raise HTTPException(400, "No parent phone saved for this child")
    code = f"{secrets.randbelow(900000) + 100000}"
    with core.db() as c:
        c.execute("DELETE FROM pickup_codes WHERE child_id=?", (b.child_id,))
        c.execute("INSERT INTO pickup_codes(child_id,code,expires,phone) VALUES(?,?,?,?)", (b.child_id, code, time.time() + 4 * 3600, ""))
    for t in targets:
        pm.queue(t[0] if isinstance(t, (list, tuple)) else t, f"{s.get('org_name')}: pick-up code for {child['name']} is {code}. Give it only to the person "
                 "collecting your child. Valid 4 hours.", "pickup_code", "sms", child["id"])
    return {"ok": True, "sent_to": len(targets)}


@router.post("/api/pickup/verify-code")
def pickup_code(b: CodeIn, adult_name: str = "", user=Depends(pro.staff_only)):
    with core.db() as c:
        r = c.execute("SELECT * FROM pickup_codes WHERE child_id=? AND code=? AND expires>?", (b.child_id, b.code.strip(), time.time())).fetchone()
        child = c.execute("SELECT * FROM people WHERE id=?", (b.child_id,)).fetchone()
        if r:
            c.execute("DELETE FROM pickup_codes WHERE child_id=?", (b.child_id,))
    if not r or not child:
        return {"result": "bad_code", "message": "Wrong or expired code. Do NOT release the child."}
    _record_pickup(dict(child), None, adult_name or "code holder", "code", user)
    return {"result": "ok", "message": f"Code correct. Release {child['name']}."}


@router.get("/api/pickup/log")
def pickup_log(day: str = "", user=Depends(core.current_user)):
    day = day or date.today().isoformat()
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT k.*, p.name AS child, p.group_name FROM pickups k JOIN people p ON p.id=k.child_id "
                                           "WHERE substr(k.ts,1,10)=? ORDER BY k.id DESC", (day,))]


# =============================================================================
# End-of-year class promotion + school holidays
# =============================================================================
class PromoteIn(BaseModel):
    moves: dict                  # {"Grade 7": "Grade 8", "Form 4": "__leave__"}
    dry_run: bool = True


@router.post("/api/school/promote")
def promote(b: PromoteIn, user=Depends(core.admin_only)):
    plan = []
    with core.db() as c:
        for frm, to in b.moves.items():
            n = c.execute("SELECT COUNT(*) FROM people WHERE active=1 AND group_name=? AND COALESCE(kind,'')<>'visitor'", (frm,)).fetchone()[0]
            plan.append({"from": frm, "to": to, "people": n})
        if not b.dry_run:
            stamp = f"__promo_{int(time.time())}__"
            for frm, to in b.moves.items():          # two steps so Grade 7->8 and 8->9 don't collide
                c.execute("UPDATE people SET group_name=? WHERE active=1 AND group_name=? AND COALESCE(kind,'')<>'visitor'", (stamp + frm, frm))
            for frm, to in b.moves.items():
                if to == "__leave__":
                    c.execute("UPDATE people SET active=0, group_name=? WHERE group_name=?", (frm + " (left " + str(date.today().year) + ")", stamp + frm))
                else:
                    c.execute("UPDATE people SET group_name=? WHERE group_name=?", (to, stamp + frm))
    if not b.dry_run:
        core.engine.reload()
        pro.audit(user["username"], user["role"], "Promoted classes", ", ".join(f"{p['from']}→{p['to']} ({p['people']})" for p in plan))
    return {"plan": plan, "done": not b.dry_run}


class RangeIn(BaseModel):
    start: str
    end: str
    name: str = "School holiday"


@router.post("/api/holidays/range")
def holiday_range(b: RangeIn, user=Depends(core.admin_only)):
    try:
        d, e = date.fromisoformat(b.start), date.fromisoformat(b.end)
    except ValueError:
        raise HTTPException(400, "Dates must be YYYY-MM-DD")
    if (e - d).days > 120 or e < d:
        raise HTTPException(400, "Choose a range of up to 120 days")
    n = 0
    with core.db() as c:
        while d <= e:
            c.execute("INSERT OR IGNORE INTO holidays(day,name) VALUES(?,?)", (d.isoformat(), b.name))
            d += timedelta(days=1)
            n += 1
    return {"added": n}


core.app.include_router(router)


@core.app.on_event("startup")
def _school_startup():
    init_db()
