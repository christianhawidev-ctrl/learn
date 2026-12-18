"""AuraScan 3.8: Delete data (admins only).

One place where an administrator can delete data on purpose:

  1. People: one person, several people, a whole group, everyone who has left, or all visitors.
     "Completely" deletes the person and EVERYTHING about them (face scans and photos, attendance,
     sightings, gate passes, GPS / check-ins / live location, messages, leave, visits, pick-ups, payments).
  2. Kinds of data, for everyone or for those people: sightings + photos, attendance, gate passes,
     locations, phone check-ins, messages, Ask AuraScan chats, visitors + leave, M-Pesa records,
     face scans, the audit log — for all time, older than N days, or between two dates.
  3. Leftovers: records that still point at people who were deleted earlier.
  4. Wipe everything (factory reset of the data): all people and records go; the program, the licence,
     the admin logins and the settings stay. Optionally also the setup (cameras, check-points, doors…)
     and the backup files.

Safety, every time:
  * admins only; the admin types their own password AND the word DELETE (or DELETE EVERYTHING);
  * a preview shows exactly how many records and files will go, before anything happens;
  * the admin chooses each time whether to keep an UNDO copy for 7 days (then it is destroyed for good);
  * after deleting, the database is compacted with secure-delete on, so the deleted rows are really
    gone from the file (not just hidden);
  * every delete, undo and destroy is written to the audit log and to the delete history.

Nothing else in AuraScan changes. External face devices remove the deleted faces at their next sync
(the device sync list is kept for that). Backup zips made BEFORE the delete still contain the old data:
the screen says so and can delete them too.
"""
import base64
import gzip
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app import main as core
from app import pro

router = APIRouter()
UNDO_DIR = core.DATA / "erase_undo"
UNDO_DAYS = 7
_lock = threading.Lock()

# ---------------------------------------------------------------------------------------------------
# What exists. (table, date column, person column[, extra where]) — tables that are missing are skipped.
# ---------------------------------------------------------------------------------------------------
KINDS = {
    "sightings": {"label": "Sightings and their photos", "icon": "👁️", "help": "Access Log: every face seen by a camera, kiosk or phone, with the snapshot photo.",
                  "tables": [("events", "ts", "person_id")]},
    "attendance": {"label": "Attendance", "icon": "📅", "help": "Arrival / leaving times, lesson attendance, roll-call marks, exam checks.",
                   "tables": [("attendance", "day", "person_id"), ("lesson_attendance", "day", "person_id"),
                              ("rollcall_marks", "marked_at", "person_id"), ("exam_checks", "ts", "person_id")]},
    "gates": {"label": "Gate passes and device scans", "icon": "🚪", "help": "Check-point passes, door / terminal scans, school pick-ups.",
              "tables": [("passages", "ts", "person_id"), ("device_punches", "ts", "person_id"), ("pickups", "ts", "child_id")]},
    "locations": {"label": "Locations (GPS)", "icon": "📍", "help": "Saved places of every record, GPS readings from phones and devices, live-location sessions.",
                  "tables": [("geo_stamps", "ts", "person_id"), ("geo_fixes", "ts", "@geo_person"), ("shift_sessions", "started", "person_id")]},
    "checkins": {"label": "Phone check-ins", "icon": "📲", "help": "Self check-ins from people's phones, with their GPS and face photo.",
                 "tables": [("checkins", "ts", "person_id")]},
    "messages": {"label": "Messages", "icon": "💬", "help": "SMS / WhatsApp messages to parents and staff, Instagram DMs, WhatsApp assistant questions.",
                 "tables": [("messages", "ts", "person_id"), ("ig_messages", "ts", None), ("assistant_log", "ts", None)]},
    "chats": {"label": "Ask AuraScan chats", "icon": "✨", "help": "Questions staff asked the assistant, and its prepared actions.",
              "tables": [("aide_chats", "ts", None), ("aide_actions", "ts", None)]},
    "visits": {"label": "Visitor log and leave", "icon": "🪪", "help": "Visitor sign-ins and leave / time-off requests.",
               "tables": [("visits", "created_at", "person_id"), ("leave_requests", "created_at", "person_id")]},
    "payments": {"label": "M-Pesa payment records", "icon": "💳", "help": "Payment requests and receipts kept by AuraScan (M-Pesa keeps its own).",
                 "tables": [("payments", "ts", "person_id")]},
    "faces": {"label": "Face scans", "icon": "🙂", "help": "Face templates and photos. The people stay, but must scan their face again to be recognised.",
              "tables": [("faces", "created_at", "person_id")]},
    "audit": {"label": "Audit log", "icon": "🧾", "help": "Who did what in AuraScan. One new line always records this delete.",
              "tables": [("audit", "ts", None)]},
}
# extra person links that are not a "kind" (only removed when a person is deleted completely)
PERSON_ONLY = [("checkin_links", "person_id"), ("exam_candidates", "person_id"), ("pickup_auth", "child_id"), ("pickup_auth", "adult_id"),
               ("pickup_codes", "child_id"), ("pickups", "adult_id"), ("device_users", "person_id"), ("device_cmds", "person_id")]
# files that belong to a row
FILE_COLS = {"events": "snapshot", "checkins": "snapshot", "faces": "image_path"}
# geo_stamps rows that hang off another record
STAMP_OF = {"attendance": "AT", "events": "EV", "messages": "MSG", "passages": "PS"}
# where a deleted person's NAME can still be written as text: replaced by "[deleted person]"
SCRUB = [("audit", "detail"), ("audit", "action"), ("audit", "username"), ("aide_chats", "question"), ("aide_chats", "answer"), ("aide_actions", "title"),
         ("aide_actions", "plan"), ("assistant_log", "question"), ("assistant_log", "answer"), ("ig_messages", "text"), ("messages", "body")]
GONE = "[deleted person]"
# setup (only with "wipe everything" + include setup)
SETUP_TABLES = ["cameras", "checkpoints", "doors", "face_devices", "kiosks", "places", "checkin_sites", "shifts", "shift_assign", "lessons",
                "exams", "holidays", "geo_devices", "geo_links", "rollcalls", "device_sync"]
NEVER = {"settings", "users", "api_keys", "oidc_clients", "trust_kv", "licences_issued", "cloud_sites", "cloud_days", "cloud_people_days",
         "cloud_backups", "erase_log", "sqlite_sequence"}


def init():
    with core.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS erase_log(id INTEGER PRIMARY KEY, ts TEXT, username TEXT, what TEXT, counts TEXT,
                     rows INTEGER, files INTEGER, undo_id TEXT, undo_until TEXT, status TEXT, done_at TEXT, done_by TEXT)""")
    UNDO_DIR.mkdir(parents=True, exist_ok=True)


def _tables(c):
    return {r[0]: [x[1] for x in c.execute(f"PRAGMA table_info('{r[0]}')")] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


# ---------------------------------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------------------------------
class Scope(BaseModel):
    type: str = Field("all", pattern="^(all|person|group|left|visitors|orphans)$")
    ids: List[int] = Field(default_factory=list, max_length=5000)
    group: str = Field("", max_length=120)


class Range(BaseModel):
    mode: str = Field("all", pattern="^(all|older|between)$")
    days: int = Field(0, ge=0, le=36500)
    frm: str = Field("", max_length=10)
    to: str = Field("", max_length=10)


class EraseIn(BaseModel):
    scope: Scope = Field(default_factory=Scope)
    kinds: List[str] = Field(default_factory=list, max_length=20)
    range: Range = Field(default_factory=Range)
    completely: bool = False          # delete the people themselves + everything about them
    password: str = Field("", max_length=200)
    confirm: str = Field("", max_length=40)
    undo: bool = True


class WipeIn(BaseModel):
    include_setup: bool = False
    include_backups: bool = False
    password: str = Field("", max_length=200)
    confirm: str = Field("", max_length=40)
    undo: bool = True


class PwIn(BaseModel):
    password: str = Field("", max_length=200)


def _check_pw(user, pw):
    with core.db() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (user.get("username"),)).fetchone()
    if not u or not pw or not hmac.compare_digest(u["password_hash"], core.hash_pw(pw, u["salt"])):
        pro.audit(user.get("username"), user.get("role"), "Delete data: wrong password", "")
        time.sleep(1.0)
        raise HTTPException(403, "Wrong password. Type YOUR admin password to confirm.")


def _date_sql(col, rg: Range):
    if rg.mode == "older":
        if rg.days <= 0:
            raise HTTPException(400, "Give the number of days")
        cut = (datetime.now() - timedelta(days=rg.days)).strftime("%Y-%m-%d")
        return f" AND substr({col},1,10) < ?", [cut]
    if rg.mode == "between":
        if not rg.frm or not rg.to:
            raise HTTPException(400, "Give both dates")
        a, b = sorted([rg.frm, rg.to])
        return f" AND substr({col},1,10) BETWEEN ? AND ?", [a, b]
    return "", []


def _people_ids(c, sc: Scope):
    if sc.type == "person":
        ids = sorted({int(i) for i in sc.ids})
        if not ids:
            raise HTTPException(400, "Choose at least one person")
        return [r[0] for r in c.execute(f"SELECT id FROM people WHERE id IN ({','.join('?' * len(ids))})", ids)]
    if sc.type == "group":
        if not sc.group:
            raise HTTPException(400, "Choose a group")
        return [r[0] for r in c.execute("SELECT id FROM people WHERE group_name=?", (sc.group,))]
    if sc.type == "left":
        return [r[0] for r in c.execute("SELECT id FROM people WHERE active=0")]
    if sc.type == "visitors":
        return [r[0] for r in c.execute("SELECT id FROM people WHERE kind='visitor'")]
    return None


def _in(ids):
    return "(" + ",".join(str(int(i)) for i in ids) + ")" if ids else "(NULL)"


def plan(c, b: EraseIn):
    """List of selections: (table, where, args, kind). Nothing is changed here."""
    T = _tables(c)
    sel = []
    sc = b.scope
    pids = _people_ids(c, sc)
    if b.completely and sc.type in ("all", "orphans"):
        raise HTTPException(400, "'Completely' needs chosen people. To delete everyone use Wipe everything.")
    kinds = list(KINDS) if b.completely else [k for k in b.kinds if k in KINDS]
    if not kinds:
        raise HTTPException(400, "Choose what to delete")
    rg = Range() if b.completely else b.range
    for k in kinds:
        for (t, dcol, pcol) in KINDS[k]["tables"]:
            if t not in T:
                continue
            w, a = "1=1", []
            if dcol and dcol in T[t]:
                ds, da = _date_sql(dcol, rg)
                w += ds; a += da
            elif rg.mode != "all":
                continue
            if sc.type != "all":
                if pcol is None:
                    continue                        # cannot be tied to a person
                if pcol == "@geo_person":
                    w += f" AND dtype='person' AND dkey IN ({','.join(repr(str(i)) for i in pids)})" if sc.type != "orphans" else \
                        " AND dtype='person' AND CAST(dkey AS INTEGER) NOT IN (SELECT id FROM people)"
                    if sc.type != "orphans" and not pids:
                        continue
                elif sc.type == "orphans":
                    w += f" AND {pcol} IS NOT NULL AND {pcol} NOT IN (SELECT id FROM people)"
                else:
                    if not pids:
                        continue
                    w += f" AND {pcol} IN {_in(pids)}"
            if t in STAMP_OF and "geo_stamps" in T:      # their saved places go first (they point at these rows)
                sel.append(("geo_stamps", f"rtype='{STAMP_OF[t]}' AND rid IN (SELECT id FROM {t} WHERE {w})", list(a), k))
            sel.append((t, w, a, k))
    if b.completely and pids:
        for (t, col) in PERSON_ONLY:
            if t in T and col in T[t]:
                sel.append((t, f"{col} IN {_in(pids)}", [], "person"))
        if "visits" in T and "host_id" in T["visits"]:
            sel.append(("@visits_host", f"host_id IN {_in(pids)}", [], "person"))
        names = [r[0] for r in c.execute(f"SELECT name FROM people WHERE id IN {_in(pids)}") if r[0] and len(r[0].strip()) >= 4]
        if names:
            sel.append(("@scrub", "", names, "person"))
        sel.append(("people", f"id IN {_in(pids)}", [], "person"))
    return sel, pids


def plan_wipe(c, w: WipeIn):
    T = _tables(c)
    skip = set(NEVER) | (set() if w.include_setup else set(SETUP_TABLES))
    if not w.include_setup:
        skip.add("device_sync")
    order = [t for t in T if t not in skip and not t.startswith("sqlite_")]
    # children first so foreign keys never block
    order.sort(key=lambda t: (t == "people", t))
    return [(t, "1=1", [], "wipe") for t in order]


def _count(c, sel):
    out, files, rows = {}, 0, 0
    for (t, w, a, k) in sel:
        if t == "@scrub":
            T = _tables(c)
            n = 0
            for (tt, col) in SCRUB:
                if tt in T and col in T[tt]:
                    for nm in a:
                        n += c.execute(f"SELECT COUNT(*) FROM {tt} WHERE {col} LIKE ?", (f"%{nm}%",)).fetchone()[0]
            if n:
                out.setdefault("person", {})["name removed from logs / chats"] = n
            continue
        if t == "@visits_host":
            n = c.execute(f"SELECT COUNT(*) FROM visits WHERE {w}", a).fetchone()[0]
            out.setdefault("person", {}).setdefault("visits (as host: name removed)", 0)
            out["person"]["visits (as host: name removed)"] += n
            continue
        n = c.execute(f"SELECT COUNT(*) FROM {t} WHERE {w}", a).fetchone()[0]
        rows += n
        out.setdefault(k, {}).setdefault(t, 0)
        out[k][t] += n
        if t in FILE_COLS:
            files += c.execute(f"SELECT COUNT(*) FROM {t} WHERE ({w}) AND {FILE_COLS[t]} IS NOT NULL AND {FILE_COLS[t]}<>''", a).fetchone()[0]
    return out, rows, files


# ---------------------------------------------------------------------------------------------------
# Doing it
# ---------------------------------------------------------------------------------------------------
def _enc(v):
    return {"$b": base64.b64encode(v).decode()} if isinstance(v, (bytes, bytearray, memoryview)) else v


def _dec(v):
    return base64.b64decode(v["$b"]) if isinstance(v, dict) and "$b" in v else v


def _shred(p: Path):
    """Overwrite then delete (best effort: SSDs may keep old copies; full-disk encryption covers that)."""
    try:
        if p.is_file():
            n = p.stat().st_size
            with open(p, "r+b") as f:
                f.write(secrets.token_bytes(min(n, 4 * 1024 * 1024)) if n else b"")
                f.flush(); os.fsync(f.fileno())
            p.unlink(missing_ok=True)
            return True
    except Exception:
        try:
            p.unlink(missing_ok=True)
        except Exception:
            pass
    return False


def _safe_rel(rel):
    p = (core.DATA / str(rel)).resolve()
    return p if str(p).startswith(str(core.DATA)) and p != core.DATA else None


def execute(sel, user, what, undo, extra_files=None):
    """Delete the selections in ONE transaction; keep an undo copy if asked; then really erase."""
    uid = (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)) if undo else ""
    udir = UNDO_DIR / uid if undo else None
    bundle = {"tables": {}, "updates": [], "files": []}
    file_list = []
    counts = {}
    total = 0
    with _lock:
        conn = core.db()
        try:
            conn.execute("PRAGMA secure_delete=ON")
            conn.execute("BEGIN IMMEDIATE")
            for (t, w, a, k) in sel:
                if t == "@scrub":
                    T = _tables(conn)
                    for (tt, col) in SCRUB:
                        if tt not in T or col not in T[tt] or "id" not in T[tt]:
                            continue
                        for nm in a:
                            for r in conn.execute(f"SELECT id, {col} FROM {tt} WHERE {col} LIKE ?", (f"%{nm}%",)).fetchall():
                                old_v = r[col]
                                new_v = old_v.replace(nm, GONE) if isinstance(old_v, str) else old_v
                                if new_v == old_v:      # different upper/lower case
                                    import re as _re
                                    new_v = _re.sub(_re.escape(nm), GONE, old_v, flags=_re.I)
                                bundle["updates"].append({"table": tt, "id": r["id"], "set": {col: old_v}})
                                conn.execute(f"UPDATE {tt} SET {col}=? WHERE id=?", (new_v, r["id"]))
                                counts.setdefault(k, {}).setdefault("name removed from logs / chats", 0)
                                counts[k]["name removed from logs / chats"] += 1
                    continue
                if t == "@visits_host":
                    rows = conn.execute(f"SELECT id, host_id, host_name FROM visits WHERE {w}", a).fetchall()
                    for r in rows:
                        bundle["updates"].append({"table": "visits", "id": r["id"], "set": {"host_id": r["host_id"], "host_name": r["host_name"]}})
                    conn.execute(f"UPDATE visits SET host_id=NULL, host_name='(deleted)' WHERE {w}", a)
                    continue
                rows = conn.execute(f"SELECT * FROM {t} WHERE {w}", a).fetchall()
                if not rows:
                    continue
                if t in FILE_COLS:
                    for r in rows:
                        v = r[FILE_COLS[t]]
                        if v:
                            file_list.append(v)
                if undo:
                    cols = list(rows[0].keys())
                    tb = bundle["tables"].setdefault(t, {"cols": cols, "rows": []})
                    if tb["cols"] != cols:
                        cols = tb["cols"]
                    tb["rows"] += [[_enc(r[cc]) for cc in cols] for r in rows]
                n = conn.execute(f"DELETE FROM {t} WHERE {w}", a).rowcount
                counts.setdefault(k, {}).setdefault(t, 0)
                counts[k][t] += n
                total += n
            # files of rows that are gone
            files = []
            for rel in dict.fromkeys(file_list):
                still = False
                for t, col in FILE_COLS.items():
                    try:
                        if conn.execute(f"SELECT 1 FROM {t} WHERE {col}=? LIMIT 1", (rel,)).fetchone():
                            still = True; break
                    except sqlite3.OperationalError:
                        pass
                if not still:
                    files.append(rel)
            files += list(extra_files or [])
            if undo:
                udir.mkdir(parents=True, exist_ok=True)
                (udir / "files").mkdir(exist_ok=True)
            moved = 0
            for rel in files:
                p = _safe_rel(rel)
                if not p or not p.exists():
                    continue
                if undo:
                    dst = udir / "files" / str(rel)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(p), str(dst))
                    bundle["files"].append(str(rel))
                    moved += 1
                else:
                    if p.is_dir():
                        for q in p.rglob("*"):
                            if q.is_file():
                                _shred(q)
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        _shred(p)
                    moved += 1
            until = (datetime.now() + timedelta(days=UNDO_DAYS)).strftime("%Y-%m-%d %H:%M:%S") if undo else ""
            if undo:
                with gzip.open(udir / "rows.json.gz", "wt", encoding="utf-8") as f:
                    json.dump(bundle, f)
                (udir / "meta.json").write_text(json.dumps({"id": uid, "ts": core.now_iso(), "by": user.get("username"), "what": what,
                                                            "rows": total, "files": moved, "until": until}), encoding="utf-8")
            conn.execute("""INSERT INTO erase_log(ts, username, what, counts, rows, files, undo_id, undo_until, status)
                            VALUES(?,?,?,?,?,?,?,?,?)""", (core.now_iso(), user.get("username"), what, json.dumps(counts), total, moved,
                                                         uid, until, "undo kept" if undo else "permanent"))
            conn.execute("INSERT INTO audit(ts,username,role,action,detail,ip) VALUES(?,?,?,?,?,?)",
                         (core.now_iso(), user.get("username") or "", user.get("role") or "", "Data deleted",
                          f"{what}: {total} records, {moved} files" + (f" · undo copy until {until[:16]}" if undo else " · permanent"), ""))
            conn.commit()
        except Exception:
            conn.rollback()
            # put moved files back if the database part failed
            if undo and udir and (udir / "files").exists():
                for q in (udir / "files").rglob("*"):
                    if q.is_file():
                        dst = core.DATA / q.relative_to(udir / "files")
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(q), str(dst))
                shutil.rmtree(udir, ignore_errors=True)
            raise
        finally:
            conn.close()
        _compact()
    _after()
    return {"ok": True, "rows": total, "files": moved, "counts": counts, "undo_id": uid, "undo_until": until}


def _compact():
    """Make deleted rows really disappear from the database file."""
    try:
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        conn.isolation_level = None
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("VACUUM")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.close()
    except Exception as e:
        print("[AuraScan] erase compact:", e)


def _after():
    try:
        core.engine.reload()
    except Exception:
        pass


def _undo_meta(uid):
    if not uid or "/" in uid or "\\" in uid or ".." in uid:
        raise HTTPException(400, "Bad undo id")
    d = UNDO_DIR / uid
    if not (d / "meta.json").exists():
        raise HTTPException(404, "This undo copy no longer exists (it is destroyed after 7 days)")
    return d, json.loads((d / "meta.json").read_text(encoding="utf-8"))


def destroy_undo(d: Path):
    for q in d.rglob("*"):
        if q.is_file():
            _shred(q)
    shutil.rmtree(d, ignore_errors=True)


def purge_expired():
    n = 0
    if not UNDO_DIR.exists():
        return 0
    now = core.now_iso()
    for d in UNDO_DIR.iterdir():
        try:
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            if m.get("until") and m["until"] < now:
                destroy_undo(d)
                with core.db() as c:
                    c.execute("UPDATE erase_log SET status='undo destroyed (7 days passed)', done_at=? WHERE undo_id=?", (now, m["id"]))
                n += 1
        except Exception:
            if d.is_dir() and not (d / "meta.json").exists() and time.time() - d.stat().st_mtime > 3600:
                shutil.rmtree(d, ignore_errors=True)
    if n:
        pro.audit("system", "", "Undo copies destroyed", f"{n} (older than {UNDO_DAYS} days)")
    return n


def _loop():
    time.sleep(90)
    while True:
        try:
            purge_expired()
        except Exception as e:
            print("[AuraScan] erase purge:", e)
        time.sleep(3600)


def _describe(b: EraseIn, pids, c):
    sc = b.scope
    if sc.type == "person":
        names = [r[0] for r in c.execute(f"SELECT name FROM people WHERE id IN {_in(pids[:3])}")]
        who = ", ".join(names) + (f" +{len(pids) - 3} more" if len(pids) > 3 else "")
    else:
        who = {"all": "everyone", "group": f"group {sc.group}", "left": "people who left", "visitors": "visitors",
               "orphans": "leftovers of deleted people"}[sc.type]
    if b.completely:     # no names kept about people who were erased
        if sc.type == "person":
            who = f"{len(pids)} person" + ("s" if len(pids) != 1 else "") + " (record no. " + ", ".join(f"#{i}" for i in pids[:5]) + (" …" if len(pids) > 5 else "") + ")"
        return f"Deleted completely: {who}"
    rg = b.range
    when = {"all": "all time", "older": f"older than {rg.days} days", "between": f"{rg.frm} to {rg.to}"}[rg.mode]
    return f"{', '.join(KINDS[k]['label'] for k in b.kinds if k in KINDS)} · {who} · {when}"


# ---------------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------------
@router.get("/api/erase/info")
def info(user=Depends(core.admin_only)):
    with core.db() as c:
        T = _tables(c)
        groups = [r[0] for r in c.execute("SELECT DISTINCT group_name FROM people WHERE group_name IS NOT NULL AND group_name<>'' ORDER BY group_name")]
        left = c.execute("SELECT COUNT(*) FROM people WHERE active=0").fetchone()[0]
        vis = c.execute("SELECT COUNT(*) FROM people WHERE kind='visitor'").fetchone()[0]
        kinds = []
        for k, v in KINDS.items():
            n = sum(c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for (t, _, _) in v["tables"] if t in T)
            kinds.append({"key": k, "label": v["label"], "icon": v["icon"], "help": v["help"], "count": n,
                          "per_person": any(p for (t, _, p) in v["tables"] if t in T)})
        people = c.execute("SELECT COUNT(*) FROM people").fetchone()[0]
        orphans = 0
        for v in KINDS.values():
            for (t, _, pc) in v["tables"]:
                if t in T and pc and not pc.startswith("@") and pc in T[t]:
                    orphans += c.execute(f"SELECT COUNT(*) FROM {t} WHERE {pc} IS NOT NULL AND {pc} NOT IN (SELECT id FROM people)").fetchone()[0]
        if "geo_fixes" in T:
            orphans += c.execute("SELECT COUNT(*) FROM geo_fixes WHERE dtype='person' AND CAST(dkey AS INTEGER) NOT IN (SELECT id FROM people)").fetchone()[0]
        undo_live = c.execute("SELECT COUNT(*) FROM erase_log WHERE status='undo kept'").fetchone()[0]
    backups = sorted([p.name for p in (core.DATA / "backups").glob("*") if p.is_file()]) if (core.DATA / "backups").exists() else []
    return {"groups": groups, "left": left, "visitors": vis, "kinds": kinds, "people": people, "undo_days": UNDO_DAYS, "orphans": orphans, "undo_live": undo_live,
            "backups": len(backups), "backup_names": backups[-5:]}


@router.post("/api/erase/preview")
def preview(b: EraseIn, user=Depends(core.admin_only)):
    with core.db() as c:
        sel, pids = plan(c, b)
        counts, rows, files = _count(c, sel)
        desc = _describe(b, pids or [], c)
        names = [r[0] for r in c.execute(f"SELECT name FROM people WHERE id IN {_in((pids or [])[:8])}")] if pids else []
    return {"what": desc, "counts": counts, "rows": rows, "files": files, "people": len(pids) if pids is not None else None,
            "names": names, "confirm_word": "DELETE"}


@router.post("/api/erase/run")
def run(b: EraseIn, request: Request, user=Depends(core.admin_only)):
    if b.confirm.strip().upper() != "DELETE":
        raise HTTPException(400, "Type the word DELETE to confirm")
    _check_pw(user, b.password)
    with core.db() as c:
        sel, pids = plan(c, b)
        desc = _describe(b, pids or [], c)
    r = execute(sel, user, desc, b.undo)
    r["what"] = desc
    return r


@router.post("/api/erase/wipe/preview")
def wipe_preview(w: WipeIn, user=Depends(core.admin_only)):
    with core.db() as c:
        sel = plan_wipe(c, w)
        counts, rows, files = _count(c, sel)
    extra = _wipe_files(w)
    kept = ["the program", "the licence", "admin / staff logins", "settings and branding"] + ([] if w.include_setup else ["cameras, check-points, doors, devices and places (setup)"]) \
        + ([] if w.include_backups else ["backup files (they still hold the old data)"])
    return {"rows": rows, "files": files + len(extra), "tables": counts.get("wipe", {}), "kept": kept, "confirm_word": "DELETE EVERYTHING"}


def _wipe_files(w: WipeIn):
    out = []
    for d in ("faces", "snapshots"):
        p = core.DATA / d
        if p.exists():
            out += [str(q.relative_to(core.DATA)).replace("\\", "/") for q in p.rglob("*") if q.is_file()]
    if w.include_backups and (core.DATA / "backups").exists():
        out += [str(q.relative_to(core.DATA)).replace("\\", "/") for q in (core.DATA / "backups").glob("*") if q.is_file()]
    return out


@router.post("/api/erase/wipe")
def wipe(w: WipeIn, request: Request, user=Depends(core.admin_only)):
    if w.confirm.strip().upper() != "DELETE EVERYTHING":
        raise HTTPException(400, "Type DELETE EVERYTHING to confirm")
    _check_pw(user, w.password)
    with core.db() as c:
        sel = plan_wipe(c, w)
    what = "WIPE EVERYTHING" + (" + setup" if w.include_setup else "") + (" + backups" if w.include_backups else "")
    r = execute(sel, user, what, w.undo, extra_files=_wipe_files(w))
    r["what"] = what
    return r


@router.get("/api/erase/history")
def history(user=Depends(core.admin_only)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM erase_log ORDER BY id DESC LIMIT 100")]
    for r in rows:
        r["counts"] = json.loads(r["counts"] or "{}")
        r["can_undo"] = bool(r["undo_id"]) and (UNDO_DIR / r["undo_id"] / "meta.json").exists()
    return rows


@router.post("/api/erase/undo/{uid}/restore")
def restore(uid: str, b: PwIn, user=Depends(core.admin_only)):
    _check_pw(user, b.password)
    d, meta = _undo_meta(uid)
    with gzip.open(d / "rows.json.gz", "rt", encoding="utf-8") as f:
        bundle = json.load(f)
    put, skipped = 0, 0
    with _lock:
        conn = core.db()
        try:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("BEGIN IMMEDIATE")
            T = _tables(conn)
            order = sorted(bundle["tables"], key=lambda t: (t != "people", t))      # people first
            for t in order:
                tb = bundle["tables"][t]
                if t not in T:
                    skipped += len(tb["rows"]); continue
                cols = [cc for cc in tb["cols"] if cc in T[t]]
                idx = [tb["cols"].index(cc) for cc in cols]
                q = f"INSERT OR IGNORE INTO {t}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
                q2 = None
                if t in ("audit", "aide_chats", "assistant_log", "retention_log") and "id" in cols:   # log lines: a new number is fine
                    c2 = [cc for cc in cols if cc != "id"]
                    q2 = (f"INSERT INTO {t}({','.join(c2)}) VALUES({','.join('?' * len(c2))})", [tb["cols"].index(cc) for cc in c2])
                for row in tb["rows"]:
                    n = conn.execute(q, [_dec(row[i]) for i in idx]).rowcount
                    if not n and q2:
                        n = conn.execute(q2[0], [_dec(row[i]) for i in q2[1]]).rowcount
                    put += n; skipped += (1 - n)
            for u in bundle.get("updates", []):
                sets = ", ".join(f"{k}=?" for k in u["set"])
                conn.execute(f"UPDATE {u['table']} SET {sets} WHERE id=?", list(u["set"].values()) + [u["id"]])
            conn.execute("UPDATE erase_log SET status='undone', done_at=?, done_by=? WHERE undo_id=?", (core.now_iso(), user.get("username"), uid))
            conn.execute("INSERT INTO audit(ts,username,role,action,detail,ip) VALUES(?,?,?,?,?,?)",
                         (core.now_iso(), user.get("username") or "", user.get("role") or "", "Delete undone", f"{meta.get('what')}: {put} records back", ""))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        files = 0
        for rel in bundle.get("files", []):
            src = d / "files" / rel
            dst = _safe_rel(rel)
            if src.exists() and dst:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                files += 1
        shutil.rmtree(d, ignore_errors=True)
    _after()
    return {"ok": True, "rows": put, "skipped": skipped, "files": files}


@router.post("/api/erase/undo/{uid}/destroy")
def destroy(uid: str, b: PwIn, user=Depends(core.admin_only)):
    _check_pw(user, b.password)
    d, meta = _undo_meta(uid)
    destroy_undo(d)
    with core.db() as c:
        c.execute("UPDATE erase_log SET status='undo destroyed', done_at=?, done_by=? WHERE undo_id=?", (core.now_iso(), user.get("username"), uid))
    pro.audit(user.get("username"), user.get("role"), "Undo copy destroyed", meta.get("what") or uid)
    return {"ok": True}


@router.post("/api/erase/backups/delete")
def delete_backups(b: PwIn, user=Depends(core.admin_only)):
    """Backup zips made before a delete still hold the old data: delete them all on request."""
    _check_pw(user, b.password)
    n = 0
    bd = core.DATA / "backups"
    if bd.exists():
        for q in bd.glob("*"):
            if q.is_file():
                _shred(q); n += 1
    pro.audit(user.get("username"), user.get("role"), "Backup files deleted", f"{n} files")
    return {"ok": True, "deleted": n}


init()
core.app.include_router(router)


@core.app.on_event("startup")
def _erase_startup():
    init()
    threading.Thread(target=_loop, daemon=True, name="aurascan-erase-purge").start()
