"""Fast mass registration + imports.

* Registration queue: walk a class / department list and live-scan one person after another
  (the scan itself is the normal live scan: photos are still refused).
* Face re-learning: when someone is recognised with a confirmed LIVE face, AuraScan occasionally keeps
  that capture as an extra face sample (capped, oldest learned sample replaced), so recognition keeps
  up with growing children, beards, glasses, new hairstyles.
* Imports from Excel / CSV, a Google Sheets link, and NEMIS / KEMIS learner lists. Existing people
  are updated (blank cells never erase anything); nobody is deleted.
"""
import csv
import io
import json
import re
import secrets
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()

core.DEFAULT_SETTINGS.update({
    "relearn_on": "1",          # keep fresh live captures as extra face samples
    "relearn_days": "14",       # at most one new sample per person per this many days
    "relearn_max": "4",         # learned samples kept per person (enrolment scans are never replaced)
})


def init_db():
    with core.db() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(faces)")]
        if "learned" not in cols:
            c.execute("ALTER TABLE faces ADD COLUMN learned INTEGER DEFAULT 0")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


# =============================================================================
# Face re-learning
# =============================================================================
_learn_last = {}
_learn_lock = threading.Lock()


def _learn(pid, img, face, score):
    from app import integration as integ
    s = core.get_settings()
    thr = float(s.get("match_threshold") or 0.36)
    feat, _ = core.engine.embed(img, face)
    mpid, mscore = core.engine.match(feat)
    if mpid != pid or mscore < thr + 0.05 or mscore > 0.93:     # not clearly them, or nothing new to learn
        return False
    days = max(1, int(s.get("relearn_days") or 14))
    with core.db() as c:
        last = c.execute("SELECT MAX(created_at) FROM faces WHERE person_id=? AND learned=1", (pid,)).fetchone()[0]
    if last and last > (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S"):
        return False
    fid = integ.save_face(pid, img, face, feat)
    keep = max(1, int(s.get("relearn_max") or 4))
    with core.db() as c:
        c.execute("UPDATE faces SET learned=1 WHERE id=?", (fid,))
        old = c.execute("SELECT id, image_path FROM faces WHERE person_id=? AND learned=1 ORDER BY id DESC LIMIT -1 OFFSET ?", (pid, keep)).fetchall()
        for r in old:
            c.execute("DELETE FROM faces WHERE id=?", (r[0],))
            try:
                (core.DATA / r[1]).unlink(missing_ok=True)
            except Exception:
                pass
    core.engine.reload()
    return True


def relearn_hook(ctx):
    if ctx.get("type") != "granted" or not ctx.get("live") or ctx.get("img") is None or ctx.get("face") is None:
        return
    pid = ctx.get("person_id")
    if not pid or core.setting("relearn_on") != "1":
        return
    p = ctx.get("person") or {}
    if p.get("kind") == "visitor":
        return
    if core.setting("require_consent") == "1" and (p.get("consent_status") or "") != "given":
        return
    with _learn_lock:
        if time.time() - _learn_last.get(pid, 0) < 3600:
            return
        _learn_last[pid] = time.time()
    img, face, score = ctx["img"].copy(), ctx["face"].copy(), ctx.get("confidence") or 0
    threading.Thread(target=lambda: _safe_learn(pid, img, face, score), daemon=True).start()


def _safe_learn(pid, img, face, score):
    try:
        _learn(pid, img, face, score)
    except Exception as e:
        print("[AuraScan] re-learning:", e)


core.EVENT_HOOKS.append(relearn_hook)


# =============================================================================
# Registration queue
# =============================================================================
@router.get("/api/reg/progress")
def reg_progress(user=Depends(core.current_user)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT COALESCE(NULLIF(group_name,''),'(no group)') AS grp, COUNT(*) AS total, "
            "SUM(CASE WHEN EXISTS(SELECT 1 FROM faces f WHERE f.person_id=p.id) THEN 1 ELSE 0 END) AS enrolled "
            "FROM people p WHERE active=1 AND COALESCE(kind,'')<>'visitor' GROUP BY grp ORDER BY grp")]
    return {"groups": rows, "total": sum(r["total"] for r in rows), "enrolled": sum(r["enrolled"] for r in rows)}


@router.get("/api/reg/queue")
def reg_queue(group: str = "", missing_only: bool = True, user=Depends(pro.staff_only)):
    sql = ("SELECT id, name, person_code, group_name, role, consent_status, "
           "(SELECT COUNT(*) FROM faces f WHERE f.person_id=p.id) AS faces FROM people p WHERE active=1 AND COALESCE(kind,'')<>'visitor'")
    args = []
    if group:
        if group == "(no group)":
            sql += " AND COALESCE(group_name,'')=''"
        else:
            sql += " AND group_name=?"
            args.append(group)
    with core.db() as c:
        try:
            rows = [dict(r) for r in c.execute(sql + " ORDER BY name", args)]
        except Exception:      # consent column not there yet
            rows = [dict(r) for r in c.execute(sql.replace("consent_status, ", ""), args)]
    if missing_only:
        rows = [r for r in rows if not r["faces"]]
    need = core.setting("require_consent") == "1"
    for r in rows:
        r["blocked"] = need and (r.get("consent_status") or "") != "given"
    return rows


# =============================================================================
# Imports
# =============================================================================
FIELDS = {
    "name": ["name", "full name", "fullname", "learner name", "learner's name", "student name", "pupil name", "employee name", "staff name", "names", "jina", "majina"],
    "first_name": ["first name", "firstname", "given name", "fname"],
    "middle_name": ["middle name", "other names", "other name", "second name"],
    "last_name": ["last name", "surname", "family name", "lname"],
    "person_code": ["upi", "learner upi", "nemis upi", "upi number", "upi no", "assessment number", "assessment no", "admission no", "admission number",
                    "adm no", "adm", "adm number", "reg no", "registration number", "student id", "student no", "staff no", "staff number",
                    "employee no", "employee number", "employee id", "payroll no", "payroll number", "pf no", "personal number", "id code", "code"],
    "group": ["class", "grade", "form", "class name", "level", "department", "dept", "group", "unit", "darasa"],
    "stream": ["stream", "section", "division", "class stream"],
    "role": ["role", "category", "type", "designation", "position", "job title", "title", "cadre"],
    "phone": ["phone", "mobile", "telephone", "phone number", "mobile number", "tel", "cell", "simu"],
    "email": ["email", "e-mail", "email address"],
    "guardian_name": ["parent name", "guardian name", "parent/guardian name", "parent / guardian", "parent", "guardian", "mother name", "father name", "next of kin", "mzazi"],
    "guardian_phone": ["parent phone", "guardian phone", "parent contact", "guardian contact", "parent/guardian contact", "parent mobile", "contact",
                       "parent phone number", "guardian phone number", "mother phone", "father phone", "parent tel", "next of kin phone", "simu ya mzazi"],
    "guardian2_phone": ["parent phone 2", "guardian 2 phone", "second contact", "alternative contact", "other contact", "father phone 2"],
    "external_id": ["external id", "system id"],
    "gender": ["gender", "sex", "jinsia"],
    "dob": ["date of birth", "dob", "birth date", "d.o.b"],
    "birth_cert": ["birth cert no", "birth certificate", "birth certificate no", "birth certificate number", "bc no"],
    "national_id": ["national id", "id number", "id no", "national id no", "kra pin"],
    "notes": ["notes", "remarks", "comment", "comments"],
}
META_FIELDS = ("gender", "dob", "birth_cert", "national_id")
_imports = {}


def _norm(h):
    return re.sub(r"[^a-z0-9/' ]", "", str(h or "").strip().lower().replace("_", " ").replace(".", " ")).strip()


def guess_mapping(headers):
    m = {}
    used = set()
    hn = [_norm(h) for h in headers]
    for field, syn in FIELDS.items():          # exact matches first
        for i, h in enumerate(hn):
            if i not in used and h in syn:
                m[field] = headers[i]
                used.add(i)
                break
    for field, syn in FIELDS.items():          # then "contains" matches
        if field in m:
            continue
        for i, h in enumerate(hn):
            if i not in used and h and any(s in h for s in syn if len(s) > 3):
                m[field] = headers[i]
                used.add(i)
                break
    return m


def _rows_from_table(table):
    """table: list of lists -> (headers, rows as dicts). Header = first row (in the first 15) with >= 2 known columns."""
    allsyn = {s for v in FIELDS.values() for s in v}
    hi = 0
    for i, row in enumerate(table[:15]):
        if sum(1 for x in row if _norm(x) in allsyn) >= 2:
            hi = i
            break
    headers = [str(x).strip() if x not in (None, "") else f"Column {j + 1}" for j, x in enumerate(table[hi])] if table else []
    rows = []
    for row in table[hi + 1:]:
        if not any(str(x or "").strip() for x in row):
            continue
        rows.append({headers[j]: ("" if v is None else (v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else
                                                      (str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)).strip()))
                     for j, v in enumerate(row[:len(headers)])})
    return headers, rows


def parse_bytes(data: bytes, filename: str):
    fn = (filename or "").lower()
    if fn.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        best = None
        for ws in wb.worksheets[:6]:
            t = [list(r) for r in ws.iter_rows(values_only=True)]
            h, rows = _rows_from_table(t)
            if rows and (best is None or len(guess_mapping(h)) > len(guess_mapping(best[0]))):
                best = (h, rows)
        if not best:
            raise HTTPException(400, "The spreadsheet looks empty")
        return best
    if fn.endswith(".xls"):
        raise HTTPException(400, "Old .xls files are not supported: open it in Excel and 'Save As' .xlsx or .csv")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text.lstrip().lower().startswith(("<!doctype html", "<html")):
        raise HTTPException(400, "That link returned a web page, not a sheet. In Google Sheets click Share → 'Anyone with the link' → Viewer, then try again.")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return _rows_from_table([r for r in csv.reader(io.StringIO(text), dialect)])


def sheet_csv_url(url):
    m = re.search(r"docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")


def _fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "AuraScan"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read(20_000_000)


@router.post("/api/import/preview")
async def import_preview(file: UploadFile = File(None), url: str = Form(""), user=Depends(pro.staff_only)):
    if file is not None and file.filename:
        data, name = await file.read(), file.filename
    elif url.strip():
        u = sheet_csv_url(url.strip())
        if not u.startswith(("http://", "https://")):
            raise HTTPException(400, "Paste a full link starting with https://")
        try:
            data, name = _fetch(u), "sheet.csv"
        except Exception as e:
            raise HTTPException(400, f"Could not open the link ({str(e)[:80]}). For Google Sheets: Share → 'Anyone with the link' → Viewer.")
    else:
        raise HTTPException(400, "Choose a file or paste a Google Sheets link")
    headers, rows = parse_bytes(data, name)
    if not rows:
        raise HTTPException(400, "No rows found under the header row")
    mapping = guess_mapping(headers)
    hn = {_norm(h) for h in headers}
    kind = "NEMIS / KEMIS learner list" if ({"upi", "learner upi", "nemis upi", "assessment number", "upi number"} & hn) else "spreadsheet"
    token = secrets.token_urlsafe(12)
    for k in [k for k, v in _imports.items() if time.time() - v["t"] > 3600]:
        _imports.pop(k, None)
    _imports[token] = {"t": time.time(), "headers": headers, "rows": rows}
    default_role = "Student" if kind.startswith("NEMIS") or "learner" in " ".join(hn) or "admission no" in hn else ""
    return {"token": token, "headers": headers, "mapping": mapping, "sample": rows[:8], "total": len(rows), "kind": kind,
            "default_role": default_role, "fields": list(FIELDS)}


class CommitIn(BaseModel):
    token: str
    mapping: dict
    default_role: str = ""
    default_group: str = ""
    update_existing: bool = True


def _val(row, mapping, field):
    h = mapping.get(field)
    return (row.get(h) or "").strip() if h else ""


@router.post("/api/import/commit")
def import_commit(b: CommitIn, user=Depends(pro.staff_only)):
    from app import plus_msg as pm
    job = _imports.get(b.token)
    if not job:
        raise HTTPException(400, "This import expired: choose the file again")
    created = updated = skipped = 0
    errors = []
    with core.db() as c:
        for n, row in enumerate(job["rows"], start=2):
            name = _val(row, b.mapping, "name") or " ".join(x for x in (_val(row, b.mapping, "first_name"), _val(row, b.mapping, "middle_name"),
                                                                      _val(row, b.mapping, "last_name")) if x)
            name = re.sub(r"\s+", " ", name).strip()
            if not name:
                skipped += 1
                continue
            name = name.title() if name.isupper() else name
            code = _val(row, b.mapping, "person_code")
            grp = " ".join(x for x in (_val(row, b.mapping, "group"), _val(row, b.mapping, "stream")) if x) or b.default_group
            rec = {"name": name, "person_code": code, "group_name": grp, "role": _val(row, b.mapping, "role") or b.default_role,
                   "phone": _val(row, b.mapping, "phone"), "email": _val(row, b.mapping, "email"),
                   "guardian_name": _val(row, b.mapping, "guardian_name"),
                   "guardian_phone": pm.norm_phone(_val(row, b.mapping, "guardian_phone")) if _val(row, b.mapping, "guardian_phone") else "",
                   "guardian2_phone": pm.norm_phone(_val(row, b.mapping, "guardian2_phone")) if _val(row, b.mapping, "guardian2_phone") else "",
                   "external_id": _val(row, b.mapping, "external_id"), "notes": _val(row, b.mapping, "notes")}
            meta = {k: _val(row, b.mapping, k) for k in META_FIELDS if _val(row, b.mapping, k)}
            ex = None
            if code:
                ex = c.execute("SELECT * FROM people WHERE person_code=? AND COALESCE(kind,'')<>'visitor'", (code,)).fetchone()
            if not ex:
                ex = c.execute("SELECT * FROM people WHERE lower(name)=lower(?) AND COALESCE(group_name,'')=? AND COALESCE(kind,'')<>'visitor'"
                               + (" AND COALESCE(person_code,'')=''" if code else ""), (name, grp)).fetchone()
            try:
                if ex:
                    if not b.update_existing:
                        skipped += 1
                        continue
                    sets = {k: v for k, v in rec.items() if v and k != "name" or (k == "name" and v != ex["name"] and code)}
                    if meta:
                        try:
                            m0 = json.loads(ex["metadata"] or "{}")
                        except Exception:
                            m0 = {}
                        m0.update(meta)
                        sets["metadata"] = json.dumps(m0)
                    sets = {k: v for k, v in sets.items() if str(ex[k] or "") != str(v)}
                    if sets:
                        c.execute(f"UPDATE people SET {', '.join(f'{k}=?' for k in sets)} WHERE id=?", (*sets.values(), ex["id"]))
                        updated += 1
                    else:
                        skipped += 1
                else:
                    c.execute("INSERT INTO people(name,person_code,role,group_name,email,phone,notes,access_allowed,active,created_at,external_id,"
                              "guardian_name,guardian_phone,guardian2_phone,metadata) VALUES(?,?,?,?,?,?,?,1,1,?,?,?,?,?,?)",
                              (name, code or None, rec["role"], grp, rec["email"], rec["phone"], rec["notes"], core.now_iso(), rec["external_id"] or None,
                               rec["guardian_name"], rec["guardian_phone"], rec["guardian2_phone"], json.dumps(meta) if meta else None))
                    created += 1
            except Exception as e:
                errors.append(f"Row {n} ({name}): {str(e)[:80]}")
    core.engine.reload()
    _imports.pop(b.token, None)
    pro.audit(user["username"], user["role"], "Imported people", f"{created} new, {updated} updated")
    return {"created": created, "updated": updated, "skipped": skipped, "errors": errors[:50]}


@router.get("/api/import/template.csv")
def import_template(user=Depends(core.current_user)):
    from fastapi.responses import Response
    t = ("Name,Admission No,Class,Stream,Role,Parent Name,Parent Phone,Parent Phone 2,Email\r\n"
         "Achieng Otieno,1024,Grade 7,East,Student,Mary Otieno,0712345678,,\r\n"
         "Kamau Njoroge,T-015,Staff,,Teacher,,,,kamau@example.com\r\n")
    return Response(t, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="AuraScan-people-template.csv"'})


core.app.include_router(router)


@core.app.on_event("startup")
def _reg_startup():
    init_db()
