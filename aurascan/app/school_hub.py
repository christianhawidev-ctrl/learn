"""Multi-school Learning + AuraScan hub.

This module is deliberately separate from AuraScan's original organisation console.  It adds
school-scoped control-plane accounts and data to the School Hub database, while every query
checks the school and the signed-in user's current role.  Optional AuraScan synchronization
uses a separate data directory and SQLite database for each school; face images remain in
that school's protected AuraScan storage.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

from app import main as core

router = APIRouter(prefix="/api/school-hub", tags=["School hub"])
page_router = APIRouter()
UPLOAD_DIR = core.DATA / "school-uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD = 8 * 1024 * 1024
# Each school has a separate AuraScan data directory and SQLite database.  Sync is
# enabled per school by its administrator; the old global shared-database switch is
# deliberately not used.  The root can be relocated by the server operator.
AURASCAN_SCHOOL_ROOT = Path(
    os.environ.get("SCHOOL_HUB_AURASCAN_ROOT") or (core.DATA / "school-instances")
).resolve()
# In-memory signaling rooms are for the two accepted participants only.  The
# meeting token and school session are both checked before a socket is accepted.
MEETING_PEERS = {}

ROLE_LABELS = {
    "school_admin": "School Administrator",
    "principal": "Principal",
    "deputy_welfare": "Deputy — Student Welfare",
    "deputy_academics_discipline": "Deputy — Academics & Discipline",
    "head_of_studies": "Head of Studies",
    "head_of_subject": "Head of Subject",
    "head_of_department": "Head of Department",
    "class_teacher": "Class Teacher",
    "subject_teacher": "Subject Teacher",
    "teacher": "Teacher",
    "staff": "Staff",
    "student": "Student",
}
LEADERSHIP = {
    "school_admin", "principal", "deputy_welfare", "deputy_academics_discipline",
    "head_of_studies", "head_of_subject", "head_of_department",
}
MANAGE_ALL = {"school_admin", "principal", "head_of_studies"}
HEAD_ROLES = {"school_admin", "principal", "deputy_welfare", "deputy_academics_discipline", "head_of_studies", "head_of_subject", "head_of_department"}
TEACHER_ROLES = {"class_teacher", "subject_teacher", "teacher"}
ALLOWED_FILE_EXT = {
    ".pdf", ".txt", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".mov", ".mp3", ".wav", ".zip",
}


def init_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS sh_schools(
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
                active INTEGER DEFAULT 1, created_at TEXT,
                aurascan_sync_enabled INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sh_users(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, username TEXT NOT NULL,
                password_hash TEXT NOT NULL, salt TEXT NOT NULL, full_name TEXT NOT NULL,
                role TEXT NOT NULL, position TEXT NOT NULL, active INTEGER DEFAULT 1,
                created_at TEXT, UNIQUE(school_id, username));
            CREATE TABLE IF NOT EXISTS sh_sessions(
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL,
                expires_at REAL NOT NULL, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_classes(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                class_teacher_id INTEGER, active INTEGER DEFAULT 1, created_at TEXT,
                UNIQUE(school_id, name));
            CREATE TABLE IF NOT EXISTS sh_enrollments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, active INTEGER DEFAULT 1, created_at TEXT,
                UNIQUE(class_id, student_id));
            CREATE TABLE IF NOT EXISTS sh_teacher_assignments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                teacher_id INTEGER NOT NULL, subject TEXT NOT NULL,
                is_class_teacher INTEGER DEFAULT 0, active INTEGER DEFAULT 1, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_timetables(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                status TEXT DEFAULT 'draft', created_by INTEGER, published_at TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_timetable_entries(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, timetable_id INTEGER NOT NULL,
                class_id INTEGER NOT NULL, teacher_id INTEGER NOT NULL, subject TEXT NOT NULL,
                weekday INTEGER NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
                room TEXT DEFAULT '', class_teacher INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sh_assignments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                teacher_id INTEGER NOT NULL, subject TEXT NOT NULL, title TEXT NOT NULL,
                description TEXT DEFAULT '', due_date TEXT DEFAULT '', max_points REAL DEFAULT 100,
                created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_submissions(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, assignment_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, content TEXT DEFAULT '', file_name TEXT DEFAULT '',
                file_path TEXT DEFAULT '', content_type TEXT DEFAULT '', file_size INTEGER DEFAULT 0,
                status TEXT DEFAULT 'submitted', grade REAL, feedback TEXT DEFAULT '',
                submitted_at TEXT, graded_at TEXT, graded_by INTEGER);
            CREATE TABLE IF NOT EXISTS sh_announcements(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, author_id INTEGER,
                title TEXT NOT NULL, body TEXT NOT NULL, audience TEXT DEFAULT 'all',
                class_id INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_assemblies(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, created_by INTEGER,
                title TEXT NOT NULL, body TEXT DEFAULT '', starts_at TEXT DEFAULT '',
                audience TEXT DEFAULT 'all', class_id INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_assembly_attendance(
                id INTEGER PRIMARY KEY, assembly_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                status TEXT DEFAULT 'invited', joined_at TEXT, UNIQUE(assembly_id, user_id));
            CREATE TABLE IF NOT EXISTS sh_groups(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                purpose TEXT DEFAULT '', created_by INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_group_members(
                id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                UNIQUE(group_id, user_id));
            CREATE TABLE IF NOT EXISTS sh_group_messages(
                id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, sender_id INTEGER NOT NULL,
                body TEXT NOT NULL, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_requests(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, sender_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL, kind TEXT NOT NULL, mode TEXT DEFAULT 'physical',
                reason TEXT DEFAULT '', status TEXT DEFAULT 'pending', meeting_token TEXT,
                created_at TEXT, responded_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_attendance(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL,
                marked_by INTEGER, updated_at TEXT, UNIQUE(class_id, student_id, day));
            CREATE TABLE IF NOT EXISTS sh_notifications(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                title TEXT NOT NULL, body TEXT DEFAULT '', link TEXT DEFAULT '',
                created_at TEXT, read_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_aurascan_people(
                user_id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL, school_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS sh_audit(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, user_id INTEGER,
                action TEXT NOT NULL, detail TEXT DEFAULT '', created_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_sh_users_school ON sh_users(school_id, active);
            CREATE INDEX IF NOT EXISTS idx_sh_sessions_user ON sh_sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_sh_entries_timetable ON sh_timetable_entries(timetable_id);
            CREATE INDEX IF NOT EXISTS idx_sh_notifications_user ON sh_notifications(user_id, read_at);
            """
        )
        # CREATE TABLE IF NOT EXISTS does not add columns to an existing school hub.
        school_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_schools)")}
        if "aurascan_sync_enabled" not in school_columns:
            c.execute("ALTER TABLE sh_schools ADD COLUMN aurascan_sync_enabled INTEGER DEFAULT 0")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _public_user(row) -> dict:
    d = dict(row)
    d.pop("password_hash", None)
    d.pop("salt", None)
    d["role_label"] = ROLE_LABELS.get(d.get("role", ""), d.get("position", "Staff"))
    return d


def _user_by_id(c, user_id: int, school_id: Optional[int] = None):
    sql = """SELECT u.*, s.name AS school_name, s.slug AS school_slug
             FROM sh_users u JOIN sh_schools s ON s.id=u.school_id
             WHERE u.id=?"""
    args = [user_id]
    if school_id is not None:
        sql += " AND u.school_id=?"
        args.append(school_id)
    return c.execute(sql, args).fetchone()


def _user_for_token(raw: str):
    if not raw:
        return None
    with core.db() as c:
        row = c.execute(
            """SELECT u.*, s.name AS school_name, s.slug AS school_slug
               FROM sh_sessions ss JOIN sh_users u ON u.id=ss.user_id
               JOIN sh_schools s ON s.id=u.school_id
               WHERE ss.token_hash=? AND ss.expires_at>? AND u.active=1 AND s.active=1""",
            (_hash_token(raw), time.time()),
        ).fetchone()
    return _public_user(row) if row else None


def _request_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-auth-token") or request.query_params.get("token") or "").strip()


def school_user(request: Request):
    user = _user_for_token(_request_token(request))
    if not user:
        raise HTTPException(401, "Please sign in to the school portal")
    return user


def _new_session(c, user_id: int) -> str:
    raw = secrets.token_urlsafe(36)
    c.execute(
        "INSERT INTO sh_sessions(user_id,token_hash,expires_at,created_at) VALUES(?,?,?,?)",
        (user_id, _hash_token(raw), time.time() + 7 * 86400, core.now_iso()),
    )
    return raw


def _password_ok(value: str) -> bool:
    return isinstance(value, str) and 8 <= len(value) <= 128


def _username_ok(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.@-]{3,40}", value or ""))


def _slugify(value: str) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return value[:60] or "school"


def _school_aurascan_dir(school) -> Path:
    """Return the one and only AuraScan data directory owned by this school."""
    root = AURASCAN_SCHOOL_ROOT.resolve()
    slug = _slugify(str(school["slug"]))
    path = (root / f"{int(school['id'])}-{slug}").resolve()
    # Do not allow a database path to escape the per-school storage root.
    if path.parent != root:
        raise HTTPException(500, "Invalid AuraScan school data directory")
    return path


def _aurascan_settings(c, school_id: int) -> dict:
    school = c.execute(
        "SELECT id,slug,aurascan_sync_enabled FROM sh_schools WHERE id=?", (school_id,),
    ).fetchone()
    if not school:
        raise HTTPException(404, "School not found")
    path = _school_aurascan_dir(school)
    try:
        data_dir = str(path.relative_to(core.DATA.resolve()))
        database = str((path / "facerec.db").relative_to(core.DATA.resolve()))
    except ValueError:
        data_dir = str(path)
        database = str(path / "facerec.db")
    return {
        "enabled": bool(school["aurascan_sync_enabled"]),
        "data_dir": data_dir,
        "database": database,
        "synced_people": c.execute(
            "SELECT COUNT(*) FROM sh_aurascan_people WHERE school_id=?", (school_id,),
        ).fetchone()[0],
    }


def _init_school_aurascan_db(conn) -> None:
    """Create the AuraScan base schema without creating a shared default admin.

    AuraScan's own startup adds its optional tables and settings when a dedicated
    instance is launched with this directory as AURASCAN_DATA.
    """
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT, salt TEXT,
            role TEXT DEFAULT 'admin', created_at TEXT);
        CREATE TABLE IF NOT EXISTS people(
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, person_code TEXT, role TEXT,
            group_name TEXT, email TEXT, phone TEXT, notes TEXT,
            access_allowed INTEGER DEFAULT 1, active INTEGER DEFAULT 1, created_at TEXT,
            username TEXT DEFAULT '', external_id TEXT DEFAULT '', metadata TEXT DEFAULT '',
            password_hash TEXT DEFAULT '', pw_salt TEXT DEFAULT '', kind TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS faces(
            id INTEGER PRIMARY KEY, person_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
            embedding BLOB, image_path TEXT, quality REAL, created_at TEXT);
        CREATE TABLE IF NOT EXISTS attendance(
            id INTEGER PRIMARY KEY, person_id INTEGER REFERENCES people(id) ON DELETE CASCADE,
            day TEXT, check_in TEXT, check_out TEXT, camera TEXT, late INTEGER DEFAULT 0,
            UNIQUE(person_id, day));
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY, person_id INTEGER, name TEXT, type TEXT, confidence REAL,
            camera TEXT, snapshot TEXT, ts TEXT);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS api_keys(
            id INTEGER PRIMARY KEY, name TEXT, kind TEXT, key_hash TEXT UNIQUE, prefix TEXT,
            active INTEGER DEFAULT 1, created_at TEXT, last_used TEXT,
            login_mode TEXT DEFAULT 'face_or_password');
        CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
        CREATE INDEX IF NOT EXISTS idx_att_day ON attendance(day);
        """
    )
    # Existing dedicated instances may predate the integration columns.
    columns = {r[1] for r in conn.execute("PRAGMA table_info(people)")}
    for column in ("username", "external_id", "metadata", "password_hash", "pw_salt", "kind"):
        if column not in columns:
            conn.execute(f"ALTER TABLE people ADD COLUMN {column} TEXT DEFAULT ''")
    for key, value in core.DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (key, value))


@contextmanager
def _school_aurascan_connection(school):
    """Open and commit only the selected school's AuraScan database."""
    directory = _school_aurascan_dir(school)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "faces").mkdir(exist_ok=True)
    (directory / "snapshots").mkdir(exist_ok=True)
    conn = sqlite3.connect(directory / "facerec.db", timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        _init_school_aurascan_db(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _audit(c, user: dict, action: str, detail: str = ""):
    c.execute(
        "INSERT INTO sh_audit(school_id,user_id,action,detail,created_at) VALUES(?,?,?,?,?)",
        (user["school_id"], user["id"], action, (detail or "")[:800], core.now_iso()),
    )


def _notify(c, school_id: int, user_ids, title: str, body: str = "", link: str = ""):
    for uid in dict.fromkeys(int(x) for x in user_ids if x):
        c.execute(
            "INSERT INTO sh_notifications(school_id,user_id,title,body,link,created_at) VALUES(?,?,?,?,?,?)",
            (school_id, uid, title[:160], (body or "")[:500], link[:300], core.now_iso()),
        )


def _is_leadership(user: dict) -> bool:
    return user["role"] in LEADERSHIP


def _can_manage_all(user: dict) -> bool:
    return user["role"] in MANAGE_ALL


def _can_manage_users(user: dict) -> bool:
    return _can_manage_all(user)


def _class_row(c, school_id: int, class_id: int):
    row = c.execute("SELECT * FROM sh_classes WHERE id=? AND school_id=? AND active=1", (class_id, school_id)).fetchone()
    if not row:
        raise HTTPException(404, "Class not found")
    return row


def _user_row(c, school_id: int, user_id: int, active_only: bool = True):
    sql = "SELECT * FROM sh_users WHERE id=? AND school_id=?"
    args = [user_id, school_id]
    if active_only:
        sql += " AND active=1"
    row = c.execute(sql, args).fetchone()
    if not row:
        raise HTTPException(404, "User not found in this school")
    return row


def _enrolled(c, school_id: int, class_id: int, student_id: int) -> bool:
    return bool(c.execute(
        "SELECT 1 FROM sh_enrollments WHERE school_id=? AND class_id=? AND student_id=? AND active=1",
        (school_id, class_id, student_id),
    ).fetchone())


def _assigned(c, school_id: int, class_id: int, teacher_id: int) -> bool:
    return bool(c.execute(
        "SELECT 1 FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND teacher_id=? AND active=1",
        (school_id, class_id, teacher_id),
    ).fetchone()) or bool(c.execute(
        "SELECT 1 FROM sh_classes WHERE id=? AND school_id=? AND class_teacher_id=? AND active=1",
        (class_id, school_id, teacher_id),
    ).fetchone())


def _can_view_class(c, user: dict, class_id: int) -> bool:
    if _is_leadership(user):
        return True
    if user["role"] == "student":
        return _enrolled(c, user["school_id"], class_id, user["id"])
    return _assigned(c, user["school_id"], class_id, user["id"])


def _can_manage_class(c, user: dict, class_id: int) -> bool:
    if _can_manage_all(user):
        return True
    return user["role"] in TEACHER_ROLES and _assigned(c, user["school_id"], class_id, user["id"])


def _visible_class_ids(c, user: dict) -> list[int]:
    if _is_leadership(user):
        return [r[0] for r in c.execute("SELECT id FROM sh_classes WHERE school_id=? AND active=1", (user["school_id"],))]
    if user["role"] == "student":
        return [r[0] for r in c.execute(
            "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1",
            (user["school_id"], user["id"]),
        )]
    ids = {r[0] for r in c.execute(
        "SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1",
        (user["school_id"], user["id"]),
    )}
    ids.update(r[0] for r in c.execute(
        "SELECT id FROM sh_classes WHERE school_id=? AND class_teacher_id=? AND active=1",
        (user["school_id"], user["id"]),
    ))
    return sorted(ids)


def _class_dict(c, row) -> dict:
    d = dict(row)
    d["class_teacher_name"] = ""
    if row["class_teacher_id"]:
        teacher = c.execute("SELECT full_name FROM sh_users WHERE id=? AND school_id=?", (row["class_teacher_id"], row["school_id"])).fetchone()
        d["class_teacher_name"] = teacher[0] if teacher else ""
    d["student_count"] = c.execute(
        "SELECT COUNT(*) FROM sh_enrollments WHERE class_id=? AND active=1", (row["id"],),
    ).fetchone()[0]
    d["subjects"] = [r[0] for r in c.execute(
        "SELECT DISTINCT subject FROM sh_teacher_assignments WHERE class_id=? AND active=1 ORDER BY subject",
        (row["id"],),
    )]
    return d


def _audience_visible(user: dict, audience: str, class_id=None, visible_class_ids=None) -> bool:
    if user["role"] in MANAGE_ALL:
        return True
    if audience == "all":
        return True
    if audience == "teachers":
        return user["role"] != "student"
    if audience == "students":
        return user["role"] == "student"
    if audience == "class":
        return class_id in (visible_class_ids or [])
    return False


def _target_user_ids(c, school_id: int, audience: str, class_id=None) -> list[int]:
    if audience == "all":
        return [r[0] for r in c.execute("SELECT id FROM sh_users WHERE school_id=? AND active=1", (school_id,))]
    if audience == "teachers":
        return [r[0] for r in c.execute("SELECT id FROM sh_users WHERE school_id=? AND active=1 AND role<>'student'", (school_id,))]
    if audience == "students":
        return [r[0] for r in c.execute("SELECT id FROM sh_users WHERE school_id=? AND active=1 AND role='student'", (school_id,))]
    if audience == "class" and class_id:
        return [r[0] for r in c.execute(
            "SELECT student_id AS id FROM sh_enrollments WHERE school_id=? AND class_id=? AND active=1 "
            "UNION SELECT teacher_id AS id FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND active=1",
            (school_id, class_id, school_id, class_id),
        )]
    return []


def _sync_aura_person(c, user_row, class_name: str = "", attendance: Optional[dict] = None):
    """Sync one school user to that school's dedicated AuraScan database only.

    The School Hub database remains the control plane.  No SQL in this function uses
    AuraScan's shared ``people`` or ``attendance`` tables.  Faces are never copied or
    enrolled here; a dedicated AuraScan instance can enrol them through its own API.
    """
    school = c.execute(
        "SELECT id,slug,aurascan_sync_enabled FROM sh_schools WHERE id=?",
        (user_row["school_id"],),
    ).fetchone()
    if not school or not school["aurascan_sync_enabled"]:
        return None

    external_id = f"school-hub:{user_row['school_id']}:{user_row['id']}"
    with _school_aurascan_connection(school) as aura:
        mapped = c.execute(
            "SELECT person_id FROM sh_aurascan_people WHERE user_id=? AND school_id=?",
            (user_row["id"], user_row["school_id"]),
        ).fetchone()
        person_id = mapped[0] if mapped else None
        if person_id is not None:
            # Person IDs are local to each SQLite database and may be identical in
            # different schools.  Verify the external ID before updating the row.
            current = aura.execute(
                "SELECT external_id FROM people WHERE id=?", (person_id,),
            ).fetchone()
            if not current or current["external_id"] != external_id:
                person_id = None
        if person_id is None:
            old = aura.execute(
                "SELECT id FROM people WHERE external_id=?", (external_id,),
            ).fetchone()
            person_id = old[0] if old else None

        role = "Student" if user_row["role"] == "student" else "Teacher"
        kind = "student" if user_row["role"] == "student" else "staff"
        active = 1 if user_row["active"] else 0
        if person_id is None:
            person_id = aura.execute(
                """INSERT INTO people(name,person_code,role,group_name,email,external_id,kind,active,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (user_row["full_name"], f"SH-{user_row['school_id']}-{user_row['id']}", role, class_name,
                 user_row["username"], external_id, kind, active, core.now_iso()),
            ).lastrowid
        else:
            aura.execute(
                """UPDATE people SET name=?,person_code=?,role=?,group_name=?,email=?,kind=?,active=?
                   WHERE id=? AND external_id=?""",
                (user_row["full_name"], f"SH-{user_row['school_id']}-{user_row['id']}", role, class_name,
                 user_row["username"], kind, active, person_id, external_id),
            )

        if attendance:
            day = attendance["day"]
            status = attendance["status"]
            if status == "absent":
                aura.execute("DELETE FROM attendance WHERE person_id=? AND day=?", (person_id, day))
            else:
                aura.execute(
                    """INSERT INTO attendance(person_id,day,check_in,check_out,camera,late) VALUES(?,?,?,?,?,?)
                       ON CONFLICT(person_id,day) DO UPDATE SET check_in=excluded.check_in,late=excluded.late""",
                    (person_id, day, core.now_iso() if day == date.today().isoformat() else day + " 08:00",
                     "", "school-hub", 1 if status == "late" else 0),
                )
        c.execute(
            "INSERT OR REPLACE INTO sh_aurascan_people(user_id,person_id,school_id) VALUES(?,?,?)",
            (user_row["id"], person_id, user_row["school_id"]),
        )
    return person_id


def _class_name(c, class_id: int) -> str:
    row = c.execute("SELECT name FROM sh_classes WHERE id=?", (class_id,)).fetchone()
    return row[0] if row else ""


def _user_class_name(c, user_row) -> str:
    if user_row["role"] == "student":
        row = c.execute(
            """SELECT cl.name FROM sh_enrollments e JOIN sh_classes cl
               ON cl.id=e.class_id AND cl.school_id=e.school_id
               WHERE e.student_id=? AND e.school_id=? AND e.active=1 ORDER BY e.id LIMIT 1""",
            (user_row["id"], user_row["school_id"]),
        ).fetchone()
    else:
        row = c.execute(
            """SELECT cl.name FROM sh_teacher_assignments ta JOIN sh_classes cl
               ON cl.id=ta.class_id AND cl.school_id=ta.school_id
               WHERE ta.teacher_id=? AND ta.school_id=? AND ta.active=1 ORDER BY ta.id LIMIT 1""",
            (user_row["id"], user_row["school_id"]),
        ).fetchone()
    return row[0] if row else ""


def _set_class_teacher(c, class_id: int, teacher_id=None):
    """Keep the class pointer and timetable flags in sync."""
    c.execute("UPDATE sh_teacher_assignments SET is_class_teacher=0 WHERE class_id=?", (class_id,))
    if teacher_id:
        c.execute("UPDATE sh_teacher_assignments SET is_class_teacher=1 WHERE class_id=? AND teacher_id=?", (class_id, teacher_id))
        c.execute("UPDATE sh_classes SET class_teacher_id=? WHERE id=?", (teacher_id, class_id))
    else:
        c.execute("UPDATE sh_classes SET class_teacher_id=NULL WHERE id=?", (class_id,))


def _validate_entries(c, school_id: int, entries) -> list[dict]:
    if not isinstance(entries, list):
        raise HTTPException(400, "Timetable entries must be a list")
    clean = []
    for item in entries:
        try:
            class_id = int(item.get("class_id"))
            teacher_id = int(item.get("teacher_id"))
            weekday = int(item.get("weekday"))
        except (TypeError, ValueError, AttributeError):
            raise HTTPException(400, "Each timetable entry needs a class, teacher and weekday")
        _class_row(c, school_id, class_id)
        teacher = _user_row(c, school_id, teacher_id)
        if teacher["role"] == "student":
            raise HTTPException(400, "A student cannot be assigned to teach")
        start, end = str(item.get("start", "")), str(item.get("end", ""))
        if not re.fullmatch(r"\d{2}:\d{2}", start) or not re.fullmatch(r"\d{2}:\d{2}", end) or end <= start:
            raise HTTPException(400, "Use valid 24-hour times, with end after start")
        if not 0 <= weekday <= 6:
            raise HTTPException(400, "Weekday must be between 0 and 6")
        clean.append({
            "class_id": class_id, "teacher_id": teacher_id,
            "subject": str(item.get("subject") or "General").strip()[:100] or "General",
            "weekday": weekday, "start": start, "end": end,
            "room": str(item.get("room") or "").strip()[:120],
            "class_teacher": 1 if item.get("class_teacher") else 0,
        })
    return clean


def _submission_access(c, user: dict, submission_id: int):
    row = c.execute(
        """SELECT s.*, a.class_id, a.teacher_id, a.title, a.max_points, a.school_id AS assignment_school_id
           FROM sh_submissions s JOIN sh_assignments a ON a.id=s.assignment_id WHERE s.id=?""",
        (submission_id,),
    ).fetchone()
    if not row or row["school_id"] != user["school_id"]:
        raise HTTPException(404, "Submission not found")
    if user["role"] == "student":
        if row["student_id"] != user["id"]:
            raise HTTPException(403, "You can only open your own submission")
    elif not _can_manage_all(user) and not _can_view_class(c, user, row["class_id"]):
        raise HTTPException(403, "You do not have access to this class")
    return row


def _request_dict(c, row) -> dict:
    d = dict(row)
    d["sender_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (row["sender_id"],)).fetchone()[0]
    d["recipient_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (row["recipient_id"],)).fetchone()[0]
    d["sender_role"] = c.execute("SELECT role FROM sh_users WHERE id=?", (row["sender_id"],)).fetchone()[0]
    d["recipient_role"] = c.execute("SELECT role FROM sh_users WHERE id=?", (row["recipient_id"],)).fetchone()[0]
    d["meeting_url"] = f"/school-hub/online?room={row['meeting_token']}" if row["meeting_token"] else ""
    return d


# --------------------------------------------------------------------- public auth
@router.get("/health")
def health():
    return {"ok": True, "service": "school-hub"}


@router.post("/register-school")
def register_school(payload: dict = Body(...)):
    name = str(payload.get("name") or "").strip()
    admin_name = str(payload.get("admin_name") or payload.get("full_name") or "").strip()
    username = str(payload.get("username") or "").strip()
    password = payload.get("password")
    slug = _slugify(str(payload.get("slug") or name))
    if len(name) < 2 or len(admin_name) < 2:
        raise HTTPException(400, "Enter the school name and administrator name")
    if not _username_ok(username) or not _password_ok(password):
        raise HTTPException(400, "Username must be 3–40 valid characters; password must be at least 8 characters")
    with core.db() as c:
        if c.execute("SELECT 1 FROM sh_schools WHERE slug=?", (slug,)).fetchone():
            slug = f"{slug}-{secrets.token_hex(2)}"
        school_id = c.execute(
            "INSERT INTO sh_schools(name,slug,created_at) VALUES(?,?,?)", (name[:120], slug, core.now_iso()),
        ).lastrowid
        salt = secrets.token_hex(16)
        user_id = c.execute(
            """INSERT INTO sh_users(school_id,username,password_hash,salt,full_name,role,position,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (school_id, username, core.hash_pw(password, salt), salt, admin_name[:120],
             "school_admin", "School Administrator", core.now_iso()),
        ).lastrowid
        token = _new_session(c, user_id)
        _audit(c, {"school_id": school_id, "id": user_id}, "School registered", name)
    with core.db() as c:
        user = _public_user(_user_by_id(c, user_id, school_id))
    return {"token": token, "user": user, "school": {"id": school_id, "name": name, "slug": slug}}


@router.post("/login")
def login(payload: dict = Body(...)):
    slug = str(payload.get("school_slug") or payload.get("slug") or "").strip().lower()
    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    with core.db() as c:
        school = c.execute("SELECT * FROM sh_schools WHERE slug=? AND active=1", (slug,)).fetchone()
        if not school:
            raise HTTPException(401, "School or username is incorrect")
        row = c.execute(
            "SELECT * FROM sh_users WHERE school_id=? AND username=? AND active=1", (school["id"], username),
        ).fetchone()
        if not row or not hmac.compare_digest(row["password_hash"], core.hash_pw(password, row["salt"])):
            raise HTTPException(401, "School or username is incorrect")
        token = _new_session(c, row["id"])
        user = _public_user(_user_by_id(c, row["id"], school["id"]))
    return {"token": token, "user": user, "school": {"id": school["id"], "name": school["name"], "slug": school["slug"]}}


@router.post("/logout")
def logout(request: Request, user=Depends(school_user)):
    with core.db() as c:
        c.execute("DELETE FROM sh_sessions WHERE token_hash=?", (_hash_token(_request_token(request)),))
    return {"ok": True}


@router.get("/me")
def me(user=Depends(school_user)):
    return {"user": user, "school": {"id": user["school_id"], "name": user["school_name"], "slug": user["school_slug"]}}


def _require_school_admin(user: dict):
    if user["role"] != "school_admin":
        raise HTTPException(403, "Only the school administrator can manage AuraScan sync")


@router.get("/aurascan")
def get_aurascan_settings(user=Depends(school_user)):
    _require_school_admin(user)
    with core.db() as c:
        return _aurascan_settings(c, user["school_id"])


@router.put("/aurascan")
def update_aurascan_settings(payload: dict = Body(...), user=Depends(school_user)):
    _require_school_admin(user)
    enabled = payload.get("enabled", payload.get("sync_enabled"))
    if not isinstance(enabled, bool):
        raise HTTPException(400, "Choose whether AuraScan sync is enabled")
    with core.db() as c:
        school = c.execute(
            "SELECT id,slug,aurascan_sync_enabled FROM sh_schools WHERE id=? AND active=1",
            (user["school_id"],),
        ).fetchone()
        if not school:
            raise HTTPException(404, "School not found")
        # Initialize only this school's directory.  Disabling never deletes its data.
        if enabled:
            with _school_aurascan_connection(school):
                pass
        c.execute(
            "UPDATE sh_schools SET aurascan_sync_enabled=? WHERE id=?",
            (1 if enabled else 0, user["school_id"]),
        )
        _audit(c, user, "Changed AuraScan sync", f"enabled={enabled}; dedicated school instance only")
        return _aurascan_settings(c, user["school_id"])


# --------------------------------------------------------------------- bootstrap
@router.get("/bootstrap")
def bootstrap(user=Depends(school_user)):
    with core.db() as c:
        school_id = user["school_id"]
        class_ids = _visible_class_ids(c, user)
        aurascan = _aurascan_settings(c, school_id) if user["role"] == "school_admin" else None
        classes = [_class_dict(c, r) for r in c.execute(
            "SELECT * FROM sh_classes WHERE school_id=? AND active=1 ORDER BY name", (school_id,),
        ) if r["id"] in class_ids]
        staff = [_public_user(r) for r in c.execute(
            "SELECT * FROM sh_users WHERE school_id=? AND active=1 AND role<>'student' ORDER BY full_name", (school_id,),
        )]
        if _is_leadership(user):
            students = [_public_user(r) for r in c.execute(
                "SELECT * FROM sh_users WHERE school_id=? AND active=1 AND role='student' ORDER BY full_name", (school_id,),
            )]
        elif user["role"] == "student":
            students = [_public_user(_user_by_id(c, user["id"], school_id))]
        elif class_ids:
            marks = ",".join("?" for _ in class_ids)
            students = [_public_user(r) for r in c.execute(
                f"""SELECT DISTINCT u.* FROM sh_users u JOIN sh_enrollments e ON e.student_id=u.id
                    WHERE u.school_id=? AND u.role='student' AND u.active=1 AND e.school_id=? AND e.active=1 AND e.class_id IN ({marks})""",
                [school_id, school_id, *class_ids],
            )]
        else:
            students = []
        for student in students:
            student["class_ids"] = [r[0] for r in c.execute(
                "SELECT class_id FROM sh_enrollments WHERE student_id=? AND active=1", (student["id"],),
            )]

        published = c.execute(
            "SELECT * FROM sh_timetables WHERE school_id=? AND status='published' ORDER BY published_at DESC LIMIT 1", (school_id,),
        ).fetchone()
        timetable = None
        if published:
            entries = [dict(r) for r in c.execute(
                """SELECT e.*, c.name AS class_name, u.full_name AS teacher_name
                   FROM sh_timetable_entries e LEFT JOIN sh_classes c ON c.id=e.class_id
                   LEFT JOIN sh_users u ON u.id=e.teacher_id
                   WHERE e.timetable_id=? ORDER BY e.weekday,e.start""", (published["id"],),
            ) if r["class_id"] in class_ids]
            timetable = {**dict(published), "entries": entries}
        timetables = []
        if _can_manage_all(user):
            for t in c.execute("SELECT * FROM sh_timetables WHERE school_id=? ORDER BY id DESC", (school_id,)):
                timetables.append({**dict(t), "entries": [dict(r) for r in c.execute(
                    """SELECT e.*, c.name AS class_name, u.full_name AS teacher_name
                       FROM sh_timetable_entries e LEFT JOIN sh_classes c ON c.id=e.class_id
                       LEFT JOIN sh_users u ON u.id=e.teacher_id WHERE e.timetable_id=? ORDER BY e.weekday,e.start""",
                    (t["id"],),
                )]})

        announcements = []
        for r in c.execute("SELECT * FROM sh_announcements WHERE school_id=? ORDER BY id DESC LIMIT 100", (school_id,)):
            if _audience_visible(user, r["audience"], r["class_id"], class_ids):
                d = dict(r)
                d["author_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (r["author_id"],)).fetchone()
                d["author_name"] = d["author_name"][0] if d["author_name"] else "School"
                d["class_name"] = _class_name(c, r["class_id"]) if r["class_id"] else ""
                announcements.append(d)

        assemblies = []
        for r in c.execute("SELECT * FROM sh_assemblies WHERE school_id=? ORDER BY id DESC LIMIT 100", (school_id,)):
            if _audience_visible(user, r["audience"], r["class_id"], class_ids):
                d = dict(r)
                d["class_name"] = _class_name(c, r["class_id"]) if r["class_id"] else ""
                d["joined"] = bool(c.execute(
                    "SELECT 1 FROM sh_assembly_attendance WHERE assembly_id=? AND user_id=? AND status IN ('joined','present')",
                    (r["id"], user["id"]),
                ).fetchone())
                d["present"] = c.execute(
                    "SELECT COUNT(*) FROM sh_assembly_attendance WHERE assembly_id=? AND status='present'", (r["id"],),
                ).fetchone()[0]
                assemblies.append(d)

        assignments = []
        for r in c.execute("SELECT * FROM sh_assignments WHERE school_id=? ORDER BY id DESC", (school_id,)):
            if r["class_id"] not in class_ids:
                continue
            d = dict(r)
            d["class_name"] = _class_name(c, r["class_id"])
            d["teacher_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (r["teacher_id"],)).fetchone()[0]
            d["submission_count"] = c.execute("SELECT COUNT(*) FROM sh_submissions WHERE assignment_id=?", (r["id"],)).fetchone()[0]
            assignments.append(d)

        submissions = []
        for r in c.execute(
            """SELECT s.*, a.title, a.class_id, a.max_points, u.full_name AS student_name, c.name AS class_name
               FROM sh_submissions s JOIN sh_assignments a ON a.id=s.assignment_id
               JOIN sh_users u ON u.id=s.student_id LEFT JOIN sh_classes c ON c.id=a.class_id
               WHERE s.school_id=? ORDER BY s.id DESC""", (school_id,),
        ):
            if user["role"] == "student" and r["student_id"] != user["id"]:
                continue
            if user["role"] != "student" and not _is_leadership(user) and r["class_id"] not in class_ids:
                continue
            d = dict(r)
            d["has_file"] = bool(r["file_path"])
            d.pop("file_path", None)
            submissions.append(d)

        requests = []
        for r in c.execute(
            "SELECT * FROM sh_requests WHERE school_id=? AND (sender_id=? OR recipient_id=?) ORDER BY id DESC LIMIT 100",
            (school_id, user["id"], user["id"]),
        ):
            requests.append(_request_dict(c, r))

        groups = []
        for g in c.execute(
            """SELECT g.* FROM sh_groups g JOIN sh_group_members m ON m.group_id=g.id
               WHERE g.school_id=? AND m.user_id=? ORDER BY g.id DESC""", (school_id, user["id"]),
        ):
            d = dict(g)
            d["messages"] = [dict(r) for r in c.execute(
                """SELECT m.*, u.full_name AS sender_name FROM sh_group_messages m
                   JOIN sh_users u ON u.id=m.sender_id WHERE m.group_id=? ORDER BY m.id LIMIT 100""", (g["id"],),
            )]
            d["member_count"] = c.execute("SELECT COUNT(*) FROM sh_group_members WHERE group_id=?", (g["id"],)).fetchone()[0]
            groups.append(d)

        notifications = [dict(r) for r in c.execute(
            "SELECT * FROM sh_notifications WHERE school_id=? AND user_id=? ORDER BY id DESC LIMIT 40", (school_id, user["id"]),
        )]
        attendance = []
        if class_ids:
            marks = ",".join("?" for _ in class_ids)
            attendance = [dict(r) for r in c.execute(
                f"""SELECT a.*, c.name AS class_name, u.full_name AS student_name
                    FROM sh_attendance a JOIN sh_classes c ON c.id=a.class_id JOIN sh_users u ON u.id=a.student_id
                    WHERE a.school_id=? AND a.class_id IN ({marks}) ORDER BY a.id DESC LIMIT 100""", [school_id, *class_ids],
            )]
        audit = []
        if _can_manage_all(user):
            audit = [dict(r) for r in c.execute(
                "SELECT * FROM sh_audit WHERE school_id=? ORDER BY id DESC LIMIT 200", (school_id,),
            )]
        return {
            "me": user,
            "school": {"id": school_id, "name": user["school_name"], "slug": user["school_slug"]},
            "permissions": {
                "manage_school": _can_manage_all(user), "manage_users": _can_manage_users(user),
                "manage_timetable": _can_manage_all(user), "is_staff": user["role"] != "student",
                "is_leadership": _is_leadership(user),
                "manage_aurascan": user["role"] == "school_admin",
            },
            "classes": classes, "staff": staff, "students": students,
            "timetable": timetable, "timetables": timetables,
            "announcements": announcements, "assemblies": assemblies,
            "assignments": assignments, "submissions": submissions, "requests": requests,
            "groups": groups, "notifications": notifications, "attendance": attendance, "audit": audit,
            "aurascan": aurascan,
        }


# --------------------------------------------------------------------- people and classes
@router.post("/users")
def create_user(payload: dict = Body(...), user=Depends(school_user)):
    role = str(payload.get("role") or "teacher")
    if role not in ROLE_LABELS:
        raise HTTPException(400, "Unknown school position")
    if not _can_manage_users(user) and not (user["role"] in TEACHER_ROLES and role == "student"):
        raise HTTPException(403, "You cannot create this type of account")
    full_name = str(payload.get("full_name") or "").strip()
    username = str(payload.get("username") or "").strip()
    password = payload.get("password")
    if len(full_name) < 2 or not _username_ok(username) or not _password_ok(password):
        raise HTTPException(400, "Enter a name, valid username and password of at least 8 characters")
    class_id = payload.get("class_id")
    class_id = int(class_id) if class_id else None
    with core.db() as c:
        if role == "student":
            if not class_id:
                raise HTTPException(400, "Choose the class for this student")
            _class_row(c, user["school_id"], class_id)
            if not _can_manage_class(c, user, class_id):
                raise HTTPException(403, "You can only register students in your assigned classes")
        elif not _can_manage_users(user) and role not in TEACHER_ROLES:
            raise HTTPException(403, "You cannot create this position")
        if role in {"school_admin", "principal"} and not user["role"] == "school_admin":
            raise HTTPException(403, "Only a school administrator can create this position")
        salt = secrets.token_hex(16)
        try:
            uid = c.execute(
                """INSERT INTO sh_users(school_id,username,password_hash,salt,full_name,role,position,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (user["school_id"], username, core.hash_pw(password, salt), salt, full_name[:120], role,
                 str(payload.get("position") or ROLE_LABELS[role])[:120], core.now_iso()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(400, "That username already exists in this school")
        new_user = _user_by_id(c, uid, user["school_id"])
        if role == "student":
            c.execute(
                "INSERT INTO sh_enrollments(school_id,class_id,student_id,created_at) VALUES(?,?,?,?)",
                (user["school_id"], class_id, uid, core.now_iso()),
            )
            _sync_aura_person(c, new_user, _class_name(c, class_id))
        elif class_id:
            _class_row(c, user["school_id"], class_id)
            c.execute(
                """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (user["school_id"], class_id, uid, str(payload.get("subject") or "General")[:100],
                 1 if role == "class_teacher" else 0, core.now_iso()),
            )
            if role == "class_teacher":
                _set_class_teacher(c, class_id, uid)
        _audit(c, user, "Created school user", f"{full_name} ({role})")
    return {"ok": True, "id": uid, "user": _public_user(new_user)}


@router.put("/users/{uid}")
def update_user(uid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "Only school administrators or the Head of Studies can change positions")
    with core.db() as c:
        target = _user_row(c, user["school_id"], uid, active_only=False)
        role = str(payload.get("role") or target["role"])
        if role not in ROLE_LABELS:
            raise HTTPException(400, "Unknown school position")
        active = 1 if payload.get("active", target["active"]) else 0
        if target["role"] == "school_admin" and (role != "school_admin" or not active):
            admins = c.execute("SELECT COUNT(*) FROM sh_users WHERE school_id=? AND role='school_admin' AND active=1", (user["school_id"],)).fetchone()[0]
            if admins <= 1:
                raise HTTPException(400, "Keep at least one active school administrator")
        c.execute(
            "UPDATE sh_users SET full_name=?,role=?,position=?,active=? WHERE id=?",
            (str(payload.get("full_name") or target["full_name"])[:120], role,
             str(payload.get("position") or ROLE_LABELS[role])[:120], active, uid),
        )
        if role != target["role"] or not active:
            c.execute("DELETE FROM sh_sessions WHERE user_id=?", (uid,))
        if target["role"] == "class_teacher" and (role != "class_teacher" or not active):
            for row in c.execute("SELECT id FROM sh_classes WHERE school_id=? AND class_teacher_id=?", (user["school_id"], uid)):
                _set_class_teacher(c, row[0], None)
        if role == "class_teacher" and active and target["role"] != "class_teacher":
            assignment = c.execute(
                "SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1 ORDER BY id LIMIT 1",
                (user["school_id"], uid),
            ).fetchone()
            if assignment:
                _set_class_teacher(c, assignment[0], uid)
        updated_user = _user_by_id(c, uid, user["school_id"])
        already_synced = c.execute(
            "SELECT 1 FROM sh_aurascan_people WHERE user_id=? AND school_id=?",
            (uid, user["school_id"]),
        ).fetchone()
        if updated_user["role"] == "student" or already_synced:
            _sync_aura_person(c, updated_user, _user_class_name(c, updated_user))
        _audit(c, user, "Changed school position", f"user #{uid}: {target['role']} → {role}; active={active}")
    return {"ok": True}


@router.post("/classes")
def create_class(payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "Only school administrators or the Head of Studies can create classes")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Class name is required")
    teacher_id = payload.get("class_teacher_id") or payload.get("teacher_id")
    with core.db() as c:
        if teacher_id:
            teacher = _user_row(c, user["school_id"], int(teacher_id))
            if teacher["role"] == "student":
                raise HTTPException(400, "Choose a staff member as class teacher")
        try:
            cid = c.execute(
                "INSERT INTO sh_classes(school_id,name,class_teacher_id,created_at) VALUES(?,?,?,?)",
                (user["school_id"], name[:120], int(teacher_id) if teacher_id else None, core.now_iso()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(400, "That class already exists")
        if teacher_id:
            c.execute(
                """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (user["school_id"], cid, int(teacher_id), str(payload.get("subject") or "General")[:100], 1, core.now_iso()),
            )
            _set_class_teacher(c, cid, int(teacher_id))
        _audit(c, user, "Created class", name)
    return {"ok": True, "id": cid}


@router.put("/classes/{cid}")
def update_class(cid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "You cannot change this class")
    with core.db() as c:
        old = _class_row(c, user["school_id"], cid)
        name = str(payload.get("name") or old["name"]).strip()
        teacher_id = payload.get("class_teacher_id", old["class_teacher_id"])
        if teacher_id:
            teacher = _user_row(c, user["school_id"], int(teacher_id))
            if teacher["role"] == "student":
                raise HTTPException(400, "Choose a staff member as class teacher")
        c.execute("UPDATE sh_classes SET name=?,class_teacher_id=? WHERE id=?", (name[:120], int(teacher_id) if teacher_id else None, cid))
        if teacher_id and int(teacher_id) != old["class_teacher_id"]:
            c.execute(
                """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (user["school_id"], cid, int(teacher_id), str(payload.get("subject") or "General")[:100], 1, core.now_iso()),
            )
            _set_class_teacher(c, cid, int(teacher_id))
            _audit(c, user, "Changed class teacher", f"class #{cid}")
    return {"ok": True}


@router.post("/classes/{cid}/teachers")
def assign_teacher(cid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "You cannot assign teachers")
    with core.db() as c:
        _class_row(c, user["school_id"], cid)
        teacher = _user_row(c, user["school_id"], int(payload.get("teacher_id")))
        if teacher["role"] == "student":
            raise HTTPException(400, "Choose a staff member")
        is_ct = bool(payload.get("is_class_teacher"))
        c.execute(
            """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,created_at)
               VALUES(?,?,?,?,?,?)""",
            (user["school_id"], cid, teacher["id"], str(payload.get("subject") or "General")[:100], 1 if is_ct else 0, core.now_iso()),
        )
        if is_ct:
            _set_class_teacher(c, cid, teacher["id"])
        _audit(c, user, "Assigned teacher", f"class #{cid}: {teacher['full_name']}")
    return {"ok": True}


@router.post("/classes/{cid}/enroll")
def enroll_student(cid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        _class_row(c, user["school_id"], cid)
        if not _can_manage_class(c, user, cid):
            raise HTTPException(403, "You can only enrol students in your assigned classes")
        student = _user_row(c, user["school_id"], int(payload.get("student_id")))
        if student["role"] != "student":
            raise HTTPException(400, "Choose a student account")
        c.execute(
            "INSERT OR IGNORE INTO sh_enrollments(school_id,class_id,student_id,created_at) VALUES(?,?,?,?)",
            (user["school_id"], cid, student["id"], core.now_iso()),
        )
        _sync_aura_person(c, student, _class_name(c, cid))
        _audit(c, user, "Enrolled student", f"class #{cid}: {student['full_name']}")
    return {"ok": True}


# --------------------------------------------------------------------- timetables
@router.post("/timetables")
def create_timetable(payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_all(user):
        raise HTTPException(403, "Only school administrators or the Head of Studies can manage timetables")
    name = str(payload.get("name") or "School timetable").strip()
    with core.db() as c:
        entries = _validate_entries(c, user["school_id"], payload.get("entries") or [])
        tid = c.execute(
            "INSERT INTO sh_timetables(school_id,name,created_by,created_at) VALUES(?,?,?,?)",
            (user["school_id"], name[:120] or "School timetable", user["id"], core.now_iso()),
        ).lastrowid
        for e in entries:
            c.execute(
                """INSERT INTO sh_timetable_entries(school_id,timetable_id,class_id,teacher_id,subject,weekday,start,end,room,class_teacher)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (user["school_id"], tid, e["class_id"], e["teacher_id"], e["subject"], e["weekday"], e["start"], e["end"], e["room"], e["class_teacher"]),
            )
        _audit(c, user, "Created timetable draft", name)
    return {"ok": True, "id": tid}


@router.put("/timetables/{tid}")
def update_timetable(tid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_all(user):
        raise HTTPException(403, "You cannot manage timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        if t["status"] != "draft":
            raise HTTPException(400, "Create a new draft to change a published timetable")
        entries = _validate_entries(c, user["school_id"], payload.get("entries") or [])
        c.execute("DELETE FROM sh_timetable_entries WHERE timetable_id=?", (tid,))
        for e in entries:
            c.execute(
                """INSERT INTO sh_timetable_entries(school_id,timetable_id,class_id,teacher_id,subject,weekday,start,end,room,class_teacher)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (user["school_id"], tid, e["class_id"], e["teacher_id"], e["subject"], e["weekday"], e["start"], e["end"], e["room"], e["class_teacher"]),
            )
        c.execute("UPDATE sh_timetables SET name=? WHERE id=?", (str(payload.get("name") or t["name"])[:120], tid))
    return {"ok": True}


@router.post("/timetables/{tid}/publish")
def publish_timetable(tid: int, user=Depends(school_user)):
    if not _can_manage_all(user):
        raise HTTPException(403, "You cannot publish timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        c.execute("UPDATE sh_timetables SET status='archived' WHERE school_id=? AND status='published'", (user["school_id"],))
        c.execute("UPDATE sh_timetables SET status='published',published_at=? WHERE id=?", (core.now_iso(), tid))
        entries = [dict(r) for r in c.execute("SELECT * FROM sh_timetable_entries WHERE timetable_id=?", (tid,))]
        affected = set()
        for e in entries:
            affected.add(e["teacher_id"])
            affected.update(r[0] for r in c.execute(
                "SELECT student_id FROM sh_enrollments WHERE class_id=? AND active=1", (e["class_id"],),
            ))
            if e["class_teacher"]:
                _set_class_teacher(c, e["class_id"], e["teacher_id"])
        for uid in affected:
            recipient = _user_row(c, user["school_id"], uid)
            _notify(c, user["school_id"], [uid], "Timetable updated", f"{t['name']} is now published.", "/student" if recipient["role"] == "student" else "/teacher")
        _audit(c, user, "Published timetable", t["name"])
    return {"ok": True, "affected_users": len(affected)}


@router.delete("/timetables/{tid}")
def delete_timetable(tid: int, user=Depends(school_user)):
    if not _can_manage_all(user):
        raise HTTPException(403, "You cannot manage timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        if t["status"] != "draft":
            raise HTTPException(400, "Only draft timetables can be deleted")
        c.execute("DELETE FROM sh_timetable_entries WHERE timetable_id=?", (tid,))
        c.execute("DELETE FROM sh_timetables WHERE id=?", (tid,))
    return {"ok": True}


# --------------------------------------------------------------------- learning
@router.post("/assignments")
def create_assignment(payload: dict = Body(...), user=Depends(school_user)):
    class_id = int(payload.get("class_id") or 0)
    with core.db() as c:
        _class_row(c, user["school_id"], class_id)
        if not _can_manage_class(c, user, class_id):
            raise HTTPException(403, "You can only assign work in your assigned classes")
        title = str(payload.get("title") or "").strip()
        if not title:
            raise HTTPException(400, "Assignment title is required")
        aid = c.execute(
            """INSERT INTO sh_assignments(school_id,class_id,teacher_id,subject,title,description,due_date,max_points,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (user["school_id"], class_id, user["id"], str(payload.get("subject") or "General")[:100], title[:160],
             str(payload.get("description") or "")[:5000], str(payload.get("due_date") or "")[:30],
             max(0, float(payload.get("max_points") or 100)), core.now_iso()),
        ).lastrowid
        students = [r[0] for r in c.execute("SELECT student_id FROM sh_enrollments WHERE class_id=? AND active=1", (class_id,))]
        _notify(c, user["school_id"], students, "New assignment: " + title, str(payload.get("due_date") or ""), "/student")
        _audit(c, user, "Created assignment", title)
    return {"ok": True, "id": aid}


@router.put("/assignments/{aid}")
def update_assignment(aid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        a = c.execute("SELECT * FROM sh_assignments WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
        if not a:
            raise HTTPException(404, "Assignment not found")
        if not _can_manage_class(c, user, a["class_id"]):
            raise HTTPException(403, "You cannot edit this assignment")
        c.execute(
            "UPDATE sh_assignments SET title=?,description=?,due_date=?,max_points=? WHERE id=?",
            (str(payload.get("title") or a["title"])[:160], str(payload.get("description") or a["description"])[:5000],
             str(payload.get("due_date") or a["due_date"])[:30], max(0, float(payload.get("max_points") or a["max_points"])), aid),
        )
    return {"ok": True}


@router.post("/submissions")
def create_submission(payload: dict = Body(...), user=Depends(school_user)):
    if user["role"] != "student":
        raise HTTPException(403, "Only students can submit work")
    aid = int(payload.get("assignment_id") or 0)
    content = str(payload.get("content") or "")
    file_name = Path(str(payload.get("file_name") or "")).name
    file_b64 = str(payload.get("file_base64") or "")
    with core.db() as c:
        a = c.execute("SELECT * FROM sh_assignments WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
        if not a or not _enrolled(c, user["school_id"], a["class_id"], user["id"]):
            raise HTTPException(403, "You are not enrolled in this assignment's class")
        if not content.strip() and not file_b64:
            raise HTTPException(400, "Write something or attach a project file")
        stored = ""
        content_type = str(payload.get("content_type") or "application/octet-stream")
        size = 0
        if file_b64:
            ext = Path(file_name).suffix.lower()
            if ext not in ALLOWED_FILE_EXT:
                raise HTTPException(400, "This file type is not allowed")
            try:
                raw = base64.b64decode(file_b64, validate=True)
            except Exception:
                raise HTTPException(400, "The uploaded file could not be read")
            size = len(raw)
            if size > MAX_UPLOAD:
                raise HTTPException(413, "Files must be 8 MB or smaller")
            stored = f"{user['school_id']}-{secrets.token_hex(16)}{ext}"
            path = UPLOAD_DIR / stored
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
        old = c.execute(
            "SELECT * FROM sh_submissions WHERE assignment_id=? AND student_id=?", (aid, user["id"]),
        ).fetchone()
        if old:
            c.execute(
                """UPDATE sh_submissions SET content=?,file_name=?,file_path=?,content_type=?,file_size=?,status='submitted',
                   grade=NULL,feedback='',submitted_at=?,graded_at=NULL,graded_by=NULL WHERE id=?""",
                (content[:10000], file_name[:180], stored, content_type, size, core.now_iso(), old["id"]),
            )
            sid = old["id"]
        else:
            sid = c.execute(
                """INSERT INTO sh_submissions(school_id,assignment_id,student_id,content,file_name,file_path,content_type,file_size,submitted_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (user["school_id"], aid, user["id"], content[:10000], file_name[:180], stored, content_type, size, core.now_iso()),
            ).lastrowid
        teachers = [r[0] for r in c.execute(
            "SELECT teacher_id FROM sh_teacher_assignments WHERE class_id=? AND active=1 UNION SELECT class_teacher_id FROM sh_classes WHERE id=? AND class_teacher_id IS NOT NULL",
            (a["class_id"], a["class_id"]),
        )]
        _notify(c, user["school_id"], teachers, "New submission: " + a["title"], user["full_name"], "/teacher")
    return {"ok": True, "id": sid}


@router.put("/submissions/{sid}")
def grade_submission(sid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        s = _submission_access(c, user, sid)
        if user["role"] == "student" or not _can_manage_class(c, user, s["class_id"]):
            raise HTTPException(403, "You cannot mark this submission")
        grade = payload.get("grade")
        if grade is None or not 0 <= float(grade) <= float(s["max_points"] or 100):
            raise HTTPException(400, "Grade must be between zero and the assignment's maximum")
        c.execute(
            "UPDATE sh_submissions SET grade=?,feedback=?,status='graded',graded_at=?,graded_by=? WHERE id=?",
            (float(grade), str(payload.get("feedback") or "")[:5000], core.now_iso(), user["id"], sid),
        )
        _notify(c, user["school_id"], [s["student_id"]], "Your work was graded: " + s["title"],
                f"Score: {float(grade)} / {s['max_points'] or 100}", "/student")
        _audit(c, user, "Graded submission", f"submission #{sid}")
    return {"ok": True}


@router.get("/submissions/{sid}/file")
def submission_file(sid: int, user=Depends(school_user)):
    with core.db() as c:
        s = _submission_access(c, user, sid)
        if not s["file_path"]:
            raise HTTPException(404, "No file attached")
        path = (UPLOAD_DIR / Path(s["file_path"]).name).resolve()
        if UPLOAD_DIR.resolve() not in path.parents or not path.is_file():
            raise HTTPException(404, "File not found")
        return FileResponse(path, filename=s["file_name"] or path.name, media_type=s["content_type"] or "application/octet-stream",
                            headers={"X-Content-Type-Options": "nosniff"})


# --------------------------------------------------------------------- announcements and assemblies
@router.post("/announcements")
def create_announcement(payload: dict = Body(...), user=Depends(school_user)):
    audience = str(payload.get("audience") or "all")
    if audience not in {"all", "teachers", "students", "class"}:
        raise HTTPException(400, "Unknown announcement audience")
    class_id = int(payload.get("class_id")) if payload.get("class_id") else None
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(400, "Announcement title is required")
    with core.db() as c:
        if audience == "class":
            if not class_id:
                raise HTTPException(400, "Choose a class")
            _class_row(c, user["school_id"], class_id)
            if not _can_manage_class(c, user, class_id):
                raise HTTPException(403, "You can only announce to your assigned classes")
        elif not _is_leadership(user):
            raise HTTPException(403, "Only school leadership can send school-wide announcements")
        aid = c.execute(
            "INSERT INTO sh_announcements(school_id,author_id,title,body,audience,class_id,created_at) VALUES(?,?,?,?,?,?,?)",
            (user["school_id"], user["id"], title[:160], str(payload.get("body") or payload.get("content") or "")[:5000], audience, class_id, core.now_iso()),
        ).lastrowid
        _notify(c, user["school_id"], _target_user_ids(c, user["school_id"], audience, class_id), title,
                str(payload.get("body") or payload.get("content") or "")[:180], "/student" if audience == "students" else "/teacher")
        _audit(c, user, "Published announcement", title)
    return {"ok": True, "id": aid}


@router.delete("/announcements/{aid}")
def delete_announcement(aid: int, user=Depends(school_user)):
    with core.db() as c:
        a = c.execute("SELECT * FROM sh_announcements WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
        if not a:
            raise HTTPException(404, "Announcement not found")
        if a["author_id"] != user["id"] and not _can_manage_all(user):
            raise HTTPException(403, "You cannot delete this announcement")
        c.execute("DELETE FROM sh_announcements WHERE id=?", (aid,))
    return {"ok": True}


@router.post("/assemblies")
def create_assembly(payload: dict = Body(...), user=Depends(school_user)):
    if not _is_leadership(user):
        raise HTTPException(403, "Only school leadership can create assemblies")
    audience = str(payload.get("audience") or "all")
    if audience not in {"all", "students", "teachers", "class"}:
        raise HTTPException(400, "Unknown assembly audience")
    class_id = int(payload.get("class_id")) if payload.get("class_id") else None
    title = str(payload.get("title") or "").strip()
    if not title or (audience == "class" and not class_id):
        raise HTTPException(400, "Enter a title and, for a class assembly, a class")
    with core.db() as c:
        if class_id:
            _class_row(c, user["school_id"], class_id)
        aid = c.execute(
            "INSERT INTO sh_assemblies(school_id,created_by,title,body,starts_at,audience,class_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (user["school_id"], user["id"], title[:160], str(payload.get("body") or "")[:5000],
             str(payload.get("starts_at") or "")[:40], audience, class_id, core.now_iso()),
        ).lastrowid
        targets = _target_user_ids(c, user["school_id"], audience, class_id)
        for uid in targets:
            c.execute("INSERT OR IGNORE INTO sh_assembly_attendance(assembly_id,user_id,status) VALUES(?,?, 'invited')", (aid, uid))
        _notify(c, user["school_id"], targets, "Assembly: " + title, str(payload.get("starts_at") or ""), "/student" if audience == "students" else "/teacher")
        _audit(c, user, "Created assembly", title)
    return {"ok": True, "id": aid}


@router.post("/assemblies/{aid}/join")
def join_assembly(aid: int, user=Depends(school_user)):
    with core.db() as c:
        a = c.execute("SELECT * FROM sh_assemblies WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
        if not a or not _audience_visible(user, a["audience"], a["class_id"], _visible_class_ids(c, user)):
            raise HTTPException(403, "You are not invited to this assembly")
        c.execute(
            "INSERT INTO sh_assembly_attendance(assembly_id,user_id,status,joined_at) VALUES(?,?, 'joined',?) "
            "ON CONFLICT(assembly_id,user_id) DO UPDATE SET status='joined',joined_at=excluded.joined_at",
            (aid, user["id"], core.now_iso()),
        )
    return {"ok": True}


@router.put("/assemblies/{aid}/attendance/{uid}")
def assembly_attendance(aid: int, uid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _is_leadership(user):
        raise HTTPException(403, "Only school leadership can mark assembly attendance")
    status = str(payload.get("status") or "present")
    if status not in {"present", "absent", "invited", "joined"}:
        raise HTTPException(400, "Unknown attendance status")
    with core.db() as c:
        a = c.execute("SELECT * FROM sh_assemblies WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
        if not a:
            raise HTTPException(404, "Assembly not found")
        _user_row(c, user["school_id"], uid)
        c.execute(
            "INSERT INTO sh_assembly_attendance(assembly_id,user_id,status,joined_at) VALUES(?,?,?,?) "
            "ON CONFLICT(assembly_id,user_id) DO UPDATE SET status=excluded.status",
            (aid, uid, status, core.now_iso() if status in {"joined", "present"} else None),
        )
    return {"ok": True}


# --------------------------------------------------------------------- groups and requests
@router.post("/groups")
def create_group(payload: dict = Body(...), user=Depends(school_user)):
    if user["role"] == "student":
        raise HTTPException(403, "Teacher groups are for staff")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Group name is required")
    with core.db() as c:
        gid = c.execute(
            "INSERT INTO sh_groups(school_id,name,purpose,created_by,created_at) VALUES(?,?,?,?,?)",
            (user["school_id"], name[:120], str(payload.get("purpose") or "")[:500], user["id"], core.now_iso()),
        ).lastrowid
        member_ids = {user["id"], *[int(x) for x in (payload.get("member_ids") or [])]}
        for uid in member_ids:
            member = _user_row(c, user["school_id"], uid)
            if member["role"] == "student":
                raise HTTPException(400, "Teacher group chats are for staff only")
            c.execute("INSERT OR IGNORE INTO sh_group_members(group_id,user_id) VALUES(?,?)", (gid, uid))
        _audit(c, user, "Created teacher group", name)
    return {"ok": True, "id": gid}


@router.post("/groups/{gid}/members")
def add_group_members(gid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        g = c.execute("SELECT * FROM sh_groups WHERE id=? AND school_id=?", (gid, user["school_id"])).fetchone()
        if not g or (g["created_by"] != user["id"] and not _can_manage_all(user)):
            raise HTTPException(403, "You cannot manage this group")
        for uid in payload.get("member_ids") or []:
            member = _user_row(c, user["school_id"], int(uid))
            if member["role"] == "student":
                raise HTTPException(400, "Teacher group chats are for staff only")
            c.execute("INSERT OR IGNORE INTO sh_group_members(group_id,user_id) VALUES(?,?)", (gid, member["id"]))
    return {"ok": True}


@router.get("/groups/{gid}/messages")
def group_messages(gid: int, user=Depends(school_user)):
    with core.db() as c:
        if not c.execute("SELECT 1 FROM sh_group_members WHERE group_id=? AND user_id=?", (gid, user["id"])).fetchone():
            raise HTTPException(403, "You are not a member of this group")
        return [dict(r) for r in c.execute(
            """SELECT m.*, u.full_name AS sender_name FROM sh_group_messages m JOIN sh_users u ON u.id=m.sender_id
               WHERE m.group_id=? ORDER BY m.id LIMIT 300""", (gid,),
        )]


@router.post("/groups/{gid}/messages")
def send_group_message(gid: int, payload: dict = Body(...), user=Depends(school_user)):
    body = str(payload.get("body") or payload.get("content") or "").strip()
    if not body or len(body) > 2000:
        raise HTTPException(400, "Message must be between 1 and 2000 characters")
    with core.db() as c:
        if not c.execute("SELECT 1 FROM sh_group_members WHERE group_id=? AND user_id=?", (gid, user["id"])).fetchone():
            raise HTTPException(403, "You are not a member of this group")
        mid = c.execute("INSERT INTO sh_group_messages(group_id,sender_id,body,created_at) VALUES(?,?,?,?)",
                        (gid, user["id"], body, core.now_iso())).lastrowid
    return {"ok": True, "id": mid}


@router.post("/requests")
def create_request(payload: dict = Body(...), user=Depends(school_user)):
    recipient_id = int(payload.get("recipient_id") or 0)
    if recipient_id == user["id"]:
        raise HTTPException(400, "Choose another person")
    mode = str(payload.get("mode") or "physical")
    if mode not in {"physical", "online"}:
        raise HTTPException(400, "Choose physical or online")
    with core.db() as c:
        recipient = _user_row(c, user["school_id"], recipient_id)
        if user["role"] == "student":
            if recipient["role"] == "student":
                raise HTTPException(400, "Students can request staff, not other students")
            kind = "student_meet"
        elif recipient["role"] == "student":
            kind = "student_call"
        elif user["role"] in HEAD_ROLES:
            kind = "head_summons"
        else:
            kind = "teacher_meet"
        # The kind is derived from the verified sender and recipient roles; a browser
        # cannot escalate itself into a leadership summons by posting a JSON field.
        if kind == "head_summons" and user["role"] not in HEAD_ROLES:
            raise HTTPException(403, "Only school leadership can summon teachers")
        rid = c.execute(
            """INSERT INTO sh_requests(school_id,sender_id,recipient_id,kind,mode,reason,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (user["school_id"], user["id"], recipient_id, kind, mode, str(payload.get("reason") or "")[:1000], core.now_iso()),
        ).lastrowid
        _notify(c, user["school_id"], [recipient_id], "New school request", f"{user['full_name']} sent a {kind.replace('_', ' ')} request.", "/teacher" if recipient["role"] != "student" else "/student")
        _audit(c, user, "Sent meeting request", f"request #{rid} to {recipient['full_name']}")
    return {"ok": True, "id": rid}


@router.post("/requests/{rid}/respond")
def respond_request(rid: int, payload: dict = Body(...), user=Depends(school_user)):
    status = str(payload.get("status") or "")
    if status not in {"accepted", "declined"}:
        raise HTTPException(400, "Choose accepted or declined")
    with core.db() as c:
        r = c.execute("SELECT * FROM sh_requests WHERE id=? AND school_id=?", (rid, user["school_id"])).fetchone()
        if not r or r["recipient_id"] != user["id"]:
            raise HTTPException(404, "Request not found for you")
        if r["status"] != "pending":
            raise HTTPException(400, "This request has already been answered")
        meeting_token = r["meeting_token"]
        if status == "accepted" and r["mode"] == "online" and not meeting_token:
            meeting_token = secrets.token_urlsafe(24)
        if status == "declined":
            meeting_token = None
        c.execute(
            "UPDATE sh_requests SET status=?,responded_at=?,meeting_token=? WHERE id=?",
            (status, core.now_iso(), meeting_token, rid),
        )
        _notify(c, user["school_id"], [r["sender_id"]], "Request " + status, f"{user['full_name']} {status} your request.",
                f"/school-hub/online?room={meeting_token}" if meeting_token else "/teacher")
    return {"ok": True, "meeting_url": f"/school-hub/online?room={meeting_token}" if meeting_token else ""}


@router.get("/requests/{rid}/meeting")
def meeting_details(rid: int, user=Depends(school_user)):
    with core.db() as c:
        r = c.execute("SELECT * FROM sh_requests WHERE id=? AND school_id=?", (rid, user["school_id"])).fetchone()
        if not r or user["id"] not in {r["sender_id"], r["recipient_id"]}:
            raise HTTPException(404, "Meeting not found")
        if not r["meeting_token"]:
            raise HTTPException(404, "The meeting has not been accepted yet")
        return _request_dict(c, r)


@router.get("/meeting/{token}")
def meeting_by_token(token: str, user=Depends(school_user)):
    with core.db() as c:
        r = c.execute("SELECT * FROM sh_requests WHERE school_id=? AND meeting_token=?", (user["school_id"], token)).fetchone()
        if not r or user["id"] not in {r["sender_id"], r["recipient_id"]}:
            raise HTTPException(404, "Meeting not found")
        return _request_dict(c, r)


# --------------------------------------------------------------------- online meeting signaling
@router.websocket("/ws/meeting/{token}")
async def meeting_socket(websocket: WebSocket, token: str):
    """Relay WebRTC offers/answers/ICE between the two accepted participants.

    The URL token identifies the meeting; the separate school session token identifies
    the user.  No camera frames or recordings pass through this signaling server.
    """
    session_token = websocket.query_params.get("token", "")
    auth = websocket.headers.get("authorization", "")
    if not session_token and auth.lower().startswith("bearer "):
        session_token = auth[7:].strip()
    user = _user_for_token(session_token)
    if not user:
        await websocket.close(code=4401)
        return
    with core.db() as c:
        meeting = c.execute(
            """SELECT * FROM sh_requests WHERE school_id=? AND meeting_token=?
               AND status='accepted' AND mode='online'""",
            (user["school_id"], token),
        ).fetchone()
        peer_names = {}
        if meeting:
            peer_names = {r["id"]: r["full_name"] for r in c.execute(
                "SELECT id,full_name FROM sh_users WHERE school_id=? AND id IN (?,?)",
                (user["school_id"], meeting["sender_id"], meeting["recipient_id"]),
            )}
    if not meeting or user["id"] not in {meeting["sender_id"], meeting["recipient_id"]}:
        await websocket.close(code=4403)
        return
    peers = MEETING_PEERS.setdefault(token, {})
    if user["id"] not in peers and len(peers) >= 2:
        await websocket.close(code=4403)
        return
    await websocket.accept()
    peers[user["id"]] = websocket
    try:
        await websocket.send_json({"type": "joined", "user_id": user["id"], "peers": [
            {"id": uid, "name": peer_names.get(uid, "Participant")} for uid in peers if uid != user["id"]
        ]})
        for uid, peer in list(peers.items()):
            if uid != user["id"]:
                await peer.send_json({"type": "peer-joined", "user_id": user["id"], "name": user["full_name"]})
        while True:
            message = await websocket.receive_json()
            kind = message.get("type")
            if kind not in {"offer", "answer", "ice", "ready"}:
                continue
            for uid, peer in list(peers.items()):
                if uid != user["id"]:
                    await peer.send_json({"type": kind, "user_id": user["id"], "name": user["full_name"], "data": message.get("data")})
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if MEETING_PEERS.get(token, {}).get(user["id"]) is websocket:
            MEETING_PEERS.get(token, {}).pop(user["id"], None)
            for peer in list(MEETING_PEERS.get(token, {}).values()):
                try:
                    await peer.send_json({"type": "peer-left", "user_id": user["id"]})
                except RuntimeError:
                    pass
            if not MEETING_PEERS.get(token):
                MEETING_PEERS.pop(token, None)


# --------------------------------------------------------------------- attendance and audit
@router.post("/attendance")
def mark_attendance(payload: dict = Body(...), user=Depends(school_user)):
    class_id = int(payload.get("class_id") or 0)
    student_id = int(payload.get("student_id") or 0)
    day = str(payload.get("day") or date.today().isoformat())
    status = str(payload.get("status") or "present")
    if status not in {"present", "absent", "late"}:
        raise HTTPException(400, "Unknown attendance status")
    with core.db() as c:
        _class_row(c, user["school_id"], class_id)
        if not _can_manage_class(c, user, class_id):
            raise HTTPException(403, "You can only mark attendance in your assigned classes")
        student = _user_row(c, user["school_id"], student_id)
        if student["role"] != "student" or not _enrolled(c, user["school_id"], class_id, student_id):
            raise HTTPException(400, "Choose a student enrolled in this class")
        c.execute(
            """INSERT INTO sh_attendance(school_id,class_id,student_id,day,status,marked_by,updated_at) VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(class_id,student_id,day) DO UPDATE SET status=excluded.status,marked_by=excluded.marked_by,updated_at=excluded.updated_at""",
            (user["school_id"], class_id, student_id, day, status, user["id"], core.now_iso()),
        )
        _sync_aura_person(
            c, student, _class_name(c, class_id), attendance={"day": day, "status": status},
        )
        _audit(c, user, "Marked attendance", f"class #{class_id}, student #{student_id}, {day}: {status}")
    return {"ok": True}


@router.get("/audit")
def audit_log(user=Depends(school_user)):
    if not _can_manage_all(user):
        raise HTTPException(403, "Only school administrators or the Head of Studies can view the audit log")
    with core.db() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM sh_audit WHERE school_id=? ORDER BY id DESC LIMIT 200", (user["school_id"],),
        )]


@router.post("/notifications/read")
def read_notifications(payload: dict = Body(default={}), user=Depends(school_user)):
    ids = payload.get("ids") or []
    with core.db() as c:
        for nid in ids:
            c.execute("UPDATE sh_notifications SET read_at=? WHERE id=? AND school_id=? AND user_id=?",
                      (core.now_iso(), int(nid), user["school_id"], user["id"]))
    return {"ok": True}


# The portal is a small vanilla JS application served by AuraScan.  All API calls are
# same-origin, so the combined Node server proxies them without exposing internal URLs.
@page_router.get("/school-hub")
@page_router.get("/school-hub/")
@page_router.get("/school")
@page_router.get("/teacher")
@page_router.get("/student")
@page_router.get("/school-hub/online")
@page_router.get("/principal")
@page_router.get("/deputy-welfare")
@page_router.get("/deputy-academics-discipline")
@page_router.get("/head-of-studies")
@page_router.get("/head-of-subject")
@page_router.get("/head-of-department")
@page_router.get("/class-teacher")
@page_router.get("/subject-teacher")
def school_portal():
    return FileResponse(core.STATIC / "school-hub.html", media_type="text/html", headers={"Cache-Control": "no-cache"})


core.app.include_router(router)
core.app.include_router(page_router)


@core.app.on_event("startup")
def _school_hub_startup():
    init_db()
