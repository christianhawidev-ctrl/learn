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
import json
import os
import re
import secrets
import smtplib
import sqlite3
import time
from contextlib import contextmanager
from email.message import EmailMessage
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from app import main as core
from app.school_mpesa import DarajaClient, DarajaError, normalize_phone

router = APIRouter(prefix="/api/school-hub", tags=["School hub"])
page_router = APIRouter()
UPLOAD_DIR = core.DATA / "school-uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
try:
    # Quarantine privacy: only the application user may list or read this
    # directory (stored files are already sealed, directory names are random).
    UPLOAD_DIR.chmod(0o700)
except OSError:
    pass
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
    "deputy_principal": "Deputy Principal",
    "deputy_welfare": "Deputy — Student Welfare",
    "deputy_academics_discipline": "Deputy — Academics & Discipline",
    "head_of_studies": "Head of Studies",
    "head_of_subject": "Head of Subject",
    "head_of_department": "Head of Department",
    "class_teacher": "Class Teacher",
    "subject_teacher": "Subject Teacher",
    "teacher": "Teacher",
    "staff": "Staff",
    "custom_admin": "Custom Administrator",
    "custom": "Custom Position",
    "student": "Student",
    "parent": "Parent / Guardian",
    "guardian": "Parent / Guardian",
}
PARENT_ROLES = {"parent", "guardian"}
LEADERSHIP = {
    "school_admin", "principal", "deputy_principal", "deputy_welfare", "deputy_academics_discipline",
    "head_of_studies", "head_of_subject", "head_of_department",
}
MANAGE_ALL = {"school_admin", "principal", "deputy_principal", "head_of_studies"}
HEAD_ROLES = {"school_admin", "principal", "deputy_principal", "deputy_welfare", "deputy_academics_discipline", "head_of_studies", "head_of_subject", "head_of_department"}
TEACHER_ROLES = {"class_teacher", "subject_teacher", "teacher"}
CUSTOM_PERMISSIONS = {
    "view_all", "manage_users", "manage_classes", "manage_timetable", "manage_settings",
    "manage_finance", "manage_reports", "manage_grading", "manage_aurascan",
}
PERMISSION_LABELS = {
    "view_all": "View all school classes and records",
    "manage_users": "Manage people and enrolment",
    "manage_classes": "Manage classes and teacher allocations",
    "manage_timetable": "Manage timetables",
    "manage_settings": "Manage school settings and academic terms",
    "manage_finance": "Manage school finance",
    "manage_reports": "View leadership reports and audit history",
    "manage_grading": "Approve and edit marks",
    "manage_aurascan": "Manage this school's AuraScan synchronization",
}
# Role defaults are deliberately separate from per-user grants.  In particular,
# a custom position never inherits leadership rights merely because it is staff.
# The school administrator and principal can grant additional permissions to any
# staff position through the explicit permission list.
ROLE_PERMISSIONS = {
    "school_admin": frozenset(CUSTOM_PERMISSIONS),
    "principal": frozenset(CUSTOM_PERMISSIONS - {"manage_aurascan"}),
    "deputy_principal": frozenset(CUSTOM_PERMISSIONS - {"manage_aurascan"}),
    "head_of_studies": frozenset({
        "view_all", "manage_users", "manage_classes", "manage_timetable",
        "manage_settings", "manage_reports", "manage_grading",
    }),
    "deputy_welfare": frozenset({"view_all"}),
    "deputy_academics_discipline": frozenset({
        "view_all", "manage_classes", "manage_timetable", "manage_reports", "manage_grading",
    }),
    "head_of_subject": frozenset({"view_all", "manage_reports", "manage_grading"}),
    "head_of_department": frozenset({"view_all", "manage_reports", "manage_grading"}),
}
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
                email TEXT DEFAULT '', role TEXT NOT NULL, position TEXT NOT NULL, active INTEGER DEFAULT 1,
                created_at TEXT, UNIQUE(school_id, username));
            CREATE TABLE IF NOT EXISTS sh_sessions(
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL,
                expires_at REAL NOT NULL, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_user_permissions(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                permission TEXT NOT NULL, granted_by INTEGER, created_at TEXT,
                UNIQUE(school_id, user_id, permission));
            CREATE TABLE IF NOT EXISTS sh_login_attempts(
                identifier TEXT PRIMARY KEY, window_start REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                locked_until REAL NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS sh_password_resets(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
                token_hash TEXT UNIQUE NOT NULL, expires_at REAL NOT NULL, used_at TEXT,
                created_at TEXT, created_by INTEGER);
            CREATE TABLE IF NOT EXISTS sh_classes(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                class_teacher_id INTEGER, active INTEGER DEFAULT 1, created_at TEXT,
                UNIQUE(school_id, name));
            CREATE TABLE IF NOT EXISTS sh_enrollments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, active INTEGER DEFAULT 1, created_at TEXT,
                UNIQUE(class_id, student_id));
            CREATE TABLE IF NOT EXISTS sh_school_settings(
                school_id INTEGER PRIMARY KEY, brand_name TEXT DEFAULT '', logo_url TEXT DEFAULT '',
                primary_color TEXT DEFAULT '#4f46e5', academic_year TEXT DEFAULT '',
                current_term TEXT DEFAULT '', timezone TEXT DEFAULT 'Africa/Nairobi',
                updated_at TEXT, updated_by INTEGER);
            CREATE TABLE IF NOT EXISTS sh_subjects(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                class_id INTEGER, active INTEGER DEFAULT 1, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_terms(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                academic_year TEXT NOT NULL, start_date TEXT DEFAULT '', end_date TEXT DEFAULT '',
                active INTEGER DEFAULT 1, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_parent_links(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, parent_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, relationship TEXT DEFAULT 'Parent/Guardian',
                active INTEGER DEFAULT 1, created_at TEXT, UNIQUE(parent_id, student_id));
            CREATE TABLE IF NOT EXISTS sh_teacher_assignments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                teacher_id INTEGER NOT NULL, subject TEXT NOT NULL,
                is_class_teacher INTEGER DEFAULT 0, active INTEGER DEFAULT 1, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_timetables(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                status TEXT DEFAULT 'draft', created_by INTEGER, published_at TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_timetable_substitutions(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, timetable_id INTEGER NOT NULL,
                entry_id INTEGER NOT NULL, old_teacher_id INTEGER, new_teacher_id INTEGER NOT NULL,
                reason TEXT DEFAULT '', created_by INTEGER, created_at TEXT);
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
                submitted_at TEXT, graded_at TEXT, graded_by INTEGER, late INTEGER DEFAULT 0,
                attachment_status TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS sh_submission_grade_events(
                id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                old_grade REAL, new_grade REAL, old_feedback TEXT DEFAULT '', new_feedback TEXT DEFAULT '',
                edited_by INTEGER, reason TEXT DEFAULT '', created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_submission_versions(
                id INTEGER PRIMARY KEY, submission_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                version INTEGER NOT NULL, content TEXT DEFAULT '', file_name TEXT DEFAULT '',
                file_path TEXT DEFAULT '', content_type TEXT DEFAULT '', file_size INTEGER DEFAULT 0,
                status TEXT DEFAULT 'submitted', grade REAL, feedback TEXT DEFAULT '', graded_at TEXT,
                late INTEGER DEFAULT 0, submitted_at TEXT, created_at TEXT,
                attachment_status TEXT DEFAULT '', UNIQUE(submission_id, version));
            CREATE TABLE IF NOT EXISTS sh_school_mpesa(
                school_id INTEGER PRIMARY KEY, environment TEXT DEFAULT 'sandbox', shortcode TEXT DEFAULT '',
                till_number TEXT DEFAULT '', account_reference TEXT DEFAULT 'School Fees', public_url TEXT DEFAULT '',
                consumer_key_encrypted TEXT DEFAULT '', consumer_secret_encrypted TEXT DEFAULT '',
                passkey_encrypted TEXT DEFAULT '', callback_secret_encrypted TEXT DEFAULT '',
                callback_token_hash TEXT DEFAULT '', callback_token_encrypted TEXT DEFAULT '',
                updated_at TEXT, updated_by INTEGER);
            CREATE TABLE IF NOT EXISTS sh_fee_structures(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                class_id INTEGER, term_id INTEGER DEFAULT 0, academic_year TEXT DEFAULT '',
                amount REAL NOT NULL, due_date TEXT DEFAULT '', active INTEGER DEFAULT 1,
                created_by INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_invoices(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
                fee_structure_id INTEGER, invoice_number TEXT UNIQUE NOT NULL, description TEXT NOT NULL,
                amount REAL NOT NULL, due_date TEXT DEFAULT '', status TEXT DEFAULT 'issued',
                issued_by INTEGER, issued_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_invoice_items(
                id INTEGER PRIMARY KEY, invoice_id INTEGER NOT NULL, description TEXT NOT NULL, amount REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS sh_payments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, invoice_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, amount REAL NOT NULL, currency TEXT DEFAULT 'KES', phone TEXT NOT NULL,
                reference TEXT NOT NULL, idempotency_key TEXT NOT NULL, checkout_request_id TEXT DEFAULT '',
                merchant_request_id TEXT DEFAULT '', status TEXT DEFAULT 'pending', result_code TEXT DEFAULT '',
                result_desc TEXT DEFAULT '', receipt_number TEXT DEFAULT '', paid_at TEXT, requested_by INTEGER,
                created_at TEXT, updated_at TEXT, last_error TEXT DEFAULT '',
                UNIQUE(school_id, idempotency_key));
            CREATE TABLE IF NOT EXISTS sh_payment_events(
                id INTEGER PRIMARY KEY, payment_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                event_hash TEXT NOT NULL, event_type TEXT NOT NULL, result TEXT DEFAULT '', received_at TEXT,
                UNIQUE(payment_id, event_hash));
            CREATE TABLE IF NOT EXISTS sh_receipts(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, payment_id INTEGER NOT NULL,
                receipt_number TEXT NOT NULL, amount REAL NOT NULL, issued_at TEXT,
                UNIQUE(school_id, receipt_number));
            CREATE TABLE IF NOT EXISTS sh_finance_adjustments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, invoice_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, kind TEXT NOT NULL, amount REAL NOT NULL,
                reason TEXT NOT NULL, status TEXT DEFAULT 'approved', approved_by INTEGER,
                provider_reference TEXT DEFAULT '', created_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_sh_payments_school ON sh_payments(school_id, status);
            CREATE INDEX IF NOT EXISTS idx_sh_invoices_student ON sh_invoices(school_id, student_id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_sh_payments_checkout ON sh_payments(school_id, checkout_request_id)
                WHERE checkout_request_id IS NOT NULL AND checkout_request_id<>'';
            CREATE UNIQUE INDEX IF NOT EXISTS idx_sh_payments_reference ON sh_payments(school_id, reference);
            CREATE TABLE IF NOT EXISTS sh_grading_schemes(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL,
                pass_mark REAL DEFAULT 50, bands TEXT NOT NULL DEFAULT '[]', active INTEGER DEFAULT 1,
                created_by INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_exams(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                term_id INTEGER DEFAULT 0, academic_year TEXT DEFAULT '', subject TEXT NOT NULL,
                title TEXT NOT NULL, exam_date TEXT NOT NULL, start_time TEXT DEFAULT '', end_time TEXT DEFAULT '',
                room TEXT DEFAULT '', max_marks REAL NOT NULL, grading_scheme_id INTEGER,
                status TEXT DEFAULT 'draft', created_by INTEGER, created_at TEXT, published_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_exam_results(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, exam_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL, marks REAL, grade TEXT DEFAULT '', feedback TEXT DEFAULT '',
                approved INTEGER DEFAULT 0, approved_by INTEGER, approved_at TEXT, updated_at TEXT,
                UNIQUE(exam_id, student_id));
            CREATE TABLE IF NOT EXISTS sh_mark_edit_history(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, result_type TEXT NOT NULL,
                result_id INTEGER NOT NULL, old_marks REAL, new_marks REAL, old_grade TEXT DEFAULT '',
                new_grade TEXT DEFAULT '', reason TEXT DEFAULT '', edited_by INTEGER, created_at TEXT);
            CREATE TABLE IF NOT EXISTS sh_report_cards(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, student_id INTEGER NOT NULL,
                term_id INTEGER NOT NULL DEFAULT 0, academic_year TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
                status TEXT DEFAULT 'draft', generated_by INTEGER, generated_at TEXT, published_at TEXT,
                UNIQUE(school_id, student_id, term_id, academic_year, version));
            CREATE TABLE IF NOT EXISTS sh_report_card_entries(
                id INTEGER PRIMARY KEY, report_card_id INTEGER NOT NULL, exam_id INTEGER NOT NULL,
                subject TEXT NOT NULL, marks REAL NOT NULL, max_marks REAL NOT NULL,
                grade TEXT DEFAULT '', feedback TEXT DEFAULT '', approved INTEGER DEFAULT 1);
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
                created_at TEXT, read_at TEXT, event_key TEXT);
            CREATE TABLE IF NOT EXISTS sh_aurascan_people(
                user_id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL, school_id INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS sh_audit(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, user_id INTEGER,
                action TEXT NOT NULL, detail TEXT DEFAULT '', created_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_sh_users_school ON sh_users(school_id, active);
            CREATE INDEX IF NOT EXISTS idx_sh_sessions_user ON sh_sessions(user_id);
            CREATE INDEX IF NOT EXISTS idx_sh_entries_timetable ON sh_timetable_entries(timetable_id);
            CREATE INDEX IF NOT EXISTS idx_sh_notifications_user ON sh_notifications(user_id, read_at);
            CREATE UNIQUE INDEX IF NOT EXISTS ux_sh_notifications_event_key ON sh_notifications(event_key);
            CREATE TABLE IF NOT EXISTS sh_identity_links(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, sh_user_id INTEGER NOT NULL,
                ll_user_id TEXT NOT NULL, ll_email TEXT DEFAULT '', linked_at TEXT, unlinked_at TEXT,
                UNIQUE(school_id, sh_user_id));
            CREATE UNIQUE INDEX IF NOT EXISTS ux_sh_identity_links_active
                ON sh_identity_links(school_id, ll_user_id) WHERE unlinked_at IS NULL;
            CREATE TABLE IF NOT EXISTS sh_bridge_grants(
                jti TEXT PRIMARY KEY, user_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                purpose TEXT NOT NULL DEFAULT 'bridge', expires_at REAL NOT NULL,
                created_at TEXT, used_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_sh_bridge_grants_user ON sh_bridge_grants(user_id, created_at);
            CREATE TABLE IF NOT EXISTS sh_admissions(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL,
                applicant_name TEXT NOT NULL, dob TEXT DEFAULT '',
                guardian_name TEXT DEFAULT '', guardian_phone TEXT DEFAULT '',
                guardian_email TEXT DEFAULT '', previous_school TEXT DEFAULT '',
                class_applying INTEGER DEFAULT 0, notes TEXT DEFAULT '',
                status TEXT DEFAULT 'submitted', submitted_at TEXT,
                updated_at TEXT, updated_by INTEGER);
            CREATE INDEX IF NOT EXISTS idx_sh_admissions_school ON sh_admissions(school_id, status);
            CREATE TABLE IF NOT EXISTS sh_lesson_plans(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, class_id INTEGER NOT NULL,
                subject TEXT NOT NULL, term_id INTEGER DEFAULT 0, academic_year TEXT DEFAULT '',
                week_label TEXT DEFAULT '', objective TEXT DEFAULT '', activities TEXT DEFAULT '',
                reflection TEXT DEFAULT '', status TEXT DEFAULT 'draft',
                created_by INTEGER, created_at TEXT, updated_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_sh_lesson_plans_school ON sh_lesson_plans(school_id, class_id, status);
            """
        )
        # CREATE TABLE IF NOT EXISTS does not add columns to an existing school hub.
        school_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_schools)")}
        if "aurascan_sync_enabled" not in school_columns:
            c.execute("ALTER TABLE sh_schools ADD COLUMN aurascan_sync_enabled INTEGER DEFAULT 0")
        user_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_users)")}
        if "email" not in user_columns:
            c.execute("ALTER TABLE sh_users ADD COLUMN email TEXT DEFAULT ''")
        mpesa_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_school_mpesa)")}
        if "callback_token_encrypted" not in mpesa_columns:
            c.execute("ALTER TABLE sh_school_mpesa ADD COLUMN callback_token_encrypted TEXT DEFAULT ''")
        submission_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_submissions)")}
        if "late" not in submission_columns:
            c.execute("ALTER TABLE sh_submissions ADD COLUMN late INTEGER DEFAULT 0")
        if "attachment_status" not in submission_columns:
            c.execute("ALTER TABLE sh_submissions ADD COLUMN attachment_status TEXT DEFAULT ''")
        version_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_submission_versions)")}
        if "late" not in version_columns:
            c.execute("ALTER TABLE sh_submission_versions ADD COLUMN late INTEGER DEFAULT 0")
        if "attachment_status" not in version_columns:
            c.execute("ALTER TABLE sh_submission_versions ADD COLUMN attachment_status TEXT DEFAULT ''")
        # Durable notification idempotency: one row per (event, recipient).
        # Legacy rows keep a NULL event_key and are unaffected by the unique
        # index (SQLite treats NULLs as distinct).
        notification_columns = {r[1] for r in c.execute("PRAGMA table_info(sh_notifications)")}
        if "event_key" not in notification_columns:
            c.execute("ALTER TABLE sh_notifications ADD COLUMN event_key TEXT")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_sh_notifications_event_key ON sh_notifications(event_key)")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _vault():
    from cryptography.fernet import Fernet, InvalidToken
    key = os.environ.get("SCHOOL_HUB_SECRET_KEY", "").strip()
    if not key:
        key_path = core.DATA / "school-hub-vault.key"
        if key_path.exists():
            key = key_path.read_text(encoding="utf-8").strip()
        else:
            key = Fernet.generate_key().decode()
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle: handle.write(key)
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError) as error:
        raise HTTPException(503, "SCHOOL_HUB_SECRET_KEY is not a valid Fernet key") from error


def _seal_secret(value: str) -> str:
    return _vault().encrypt(str(value or "").encode()).decode()


def _open_secret(value: str) -> str:
    if not value: return ""
    from cryptography.fernet import InvalidToken
    try: return _vault().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as error:
        raise HTTPException(503, "A stored school secret cannot be decrypted; check the vault key backup") from error


def _mpesa_row(c, school_id: int):
    return c.execute("SELECT * FROM sh_school_mpesa WHERE school_id=?", (school_id,)).fetchone()


def _mpesa_client(c, school_id: int) -> DarajaClient:
    row = _mpesa_row(c, school_id)
    if not row: raise HTTPException(503, "M-Pesa is not configured for this school")
    try:
        return DarajaClient(
            environment=row["environment"], consumer_key=_open_secret(row["consumer_key_encrypted"]),
            consumer_secret=_open_secret(row["consumer_secret_encrypted"]), shortcode=row["shortcode"],
            passkey=_open_secret(row["passkey_encrypted"]),
        )
    except (ValueError, DarajaError) as error:
        raise HTTPException(503, str(error)) from error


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
    if not row:
        return None
    user = _public_user(row)
    with core.db() as c:
        user["permissions"] = [r[0] for r in c.execute(
            "SELECT permission FROM sh_user_permissions WHERE school_id=? AND user_id=?", (user["school_id"], user["id"]),
        )]
    return user


def _request_token(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    # Never accept session credentials in ordinary HTTP query strings: protected
    # files and API responses must not leak them into proxy/access logs.
    return (request.headers.get("x-auth-token") or "").strip()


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


def _login_locked(c, identifier: str) -> bool:
    row = c.execute("SELECT * FROM sh_login_attempts WHERE identifier=?", (identifier,)).fetchone()
    now = time.time()
    if not row:
        return False
    if row["locked_until"] > now:
        return True
    if row["locked_until"] or now - row["window_start"] > 300:
        c.execute("DELETE FROM sh_login_attempts WHERE identifier=?", (identifier,))
    return False


def _record_login_failure(c, identifier: str):
    now = time.time()
    row = c.execute("SELECT * FROM sh_login_attempts WHERE identifier=?", (identifier,)).fetchone()
    if not row or now - row["window_start"] > 300 or row["locked_until"]:
        c.execute(
            "INSERT INTO sh_login_attempts(identifier,window_start,attempts,locked_until) VALUES(?,?,?,?) "
            "ON CONFLICT(identifier) DO UPDATE SET window_start=excluded.window_start,attempts=1,locked_until=0",
            (identifier, now, 1, 0),
        )
        return
    attempts = row["attempts"] + 1
    locked = now + 300 if attempts >= 10 else 0
    c.execute("UPDATE sh_login_attempts SET attempts=?,locked_until=? WHERE identifier=?", (attempts, locked, identifier))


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


def _notify(c, school_id: int, user_ids, title: str, body: str = "", link: str = "", event_key: str = ""):
    """Insert teacher/student notifications on the caller's connection.

    When event_key is provided the row is written with INSERT OR IGNORE under
    the unique ux_sh_notifications_event_key index (one row per event and
    recipient), so a repeated or concurrent delivery of the same event can
    never create a duplicate.  Because this uses the caller's connection, the
    caller's transaction commits the notification together with the state
    change that triggered it — a failure rolls both back.
    """
    for uid in dict.fromkeys(int(x) for x in user_ids if x):
        if event_key:
            c.execute(
                "INSERT OR IGNORE INTO sh_notifications(school_id,user_id,title,body,link,created_at,event_key) VALUES(?,?,?,?,?,?,?)",
                (school_id, uid, title[:160], (body or "")[:500], link[:300], core.now_iso(), f"{event_key}:{uid}"),
            )
        else:
            c.execute(
                "INSERT INTO sh_notifications(school_id,user_id,title,body,link,created_at) VALUES(?,?,?,?,?,?)",
                (school_id, uid, title[:160], (body or "")[:500], link[:300], core.now_iso()),
            )


def _is_leadership(user: dict) -> bool:
    return user["role"] in LEADERSHIP


def _can_manage_all(user: dict) -> bool:
    return user["role"] in MANAGE_ALL


def _has_permission(user: dict, permission: str) -> bool:
    if permission not in CUSTOM_PERMISSIONS:
        return False
    # Students and parents must not become staff managers by retaining an old
    # grant after a role change (or by inserting a grant directly in the DB).
    if user["role"] == "student" or user["role"] in PARENT_ROLES:
        return False
    if permission in user.get("permissions", []):
        return True
    return permission in ROLE_PERMISSIONS.get(user["role"], frozenset())


def _can_grant_permissions(user: dict) -> bool:
    return user["role"] in {"school_admin", "principal"}


def _is_privileged_position(role: str) -> bool:
    """Positions whose creation or delegation needs administrator approval."""
    return role in LEADERSHIP or role in {"custom_admin", "custom"}


def _can_manage_users(user: dict) -> bool:
    return _can_manage_all(user) or _has_permission(user, "manage_users")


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


def _linked_student_ids(c, school_id: int, parent_id: int, active_only: bool = True) -> set[int]:
    sql = """SELECT l.student_id FROM sh_parent_links l
             JOIN sh_users u ON u.id=l.student_id AND u.school_id=l.school_id
             WHERE l.school_id=? AND l.parent_id=? AND u.active=1 AND u.role='student'"""
    args = [school_id, parent_id]
    if active_only:
        sql += " AND l.active=1"
    return {int(r[0]) for r in c.execute(sql, args)}


def _assigned(c, school_id: int, class_id: int, teacher_id: int) -> bool:
    return bool(c.execute(
        "SELECT 1 FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND teacher_id=? AND active=1",
        (school_id, class_id, teacher_id),
    ).fetchone()) or bool(c.execute(
        "SELECT 1 FROM sh_classes WHERE id=? AND school_id=? AND class_teacher_id=? AND active=1",
        (class_id, school_id, teacher_id),
    ).fetchone())


def _can_view_class(c, user: dict, class_id: int) -> bool:
    if _can_manage_all(user) or any(_has_permission(user, p) for p in ("view_all", "manage_users", "manage_classes", "manage_timetable", "manage_reports", "manage_grading")):
        return True
    if user["role"] == "student":
        return _enrolled(c, user["school_id"], class_id, user["id"])
    if user["role"] in PARENT_ROLES:
        return any(_enrolled(c, user["school_id"], class_id, sid) for sid in _linked_student_ids(c, user["school_id"], user["id"]))
    return _assigned(c, user["school_id"], class_id, user["id"])


def _can_manage_class(c, user: dict, class_id: int) -> bool:
    if _can_manage_all(user) or _has_permission(user, "manage_classes"):
        return True
    return user["role"] in TEACHER_ROLES and _assigned(c, user["school_id"], class_id, user["id"])


def _can_manage_class_admin(user: dict) -> bool:
    return _can_manage_all(user) or _has_permission(user, "manage_classes")


def _can_enroll_in_class(c, user: dict, class_id: int) -> bool:
    return _can_manage_all(user) or _has_permission(user, "manage_users") or _can_manage_class(c, user, class_id)


def _is_teaching_staff(role: str) -> bool:
    # Parents and students are never valid lesson teachers, even if a custom
    # position was accidentally allocated to them in an older database.
    return role not in {"student", *PARENT_ROLES} and role in {
        *TEACHER_ROLES, *LEADERSHIP, "staff", "custom", "custom_admin",
    }


def _teacher_has_assigned_class(c, user: dict) -> bool:
    if user["role"] not in TEACHER_ROLES:
        return False
    return bool(c.execute(
        """SELECT 1 FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1
           UNION SELECT id FROM sh_classes WHERE school_id=? AND class_teacher_id=? AND active=1 LIMIT 1""",
        (user["school_id"], user["id"], user["school_id"], user["id"]),
    ).fetchone())


def _can_manage_grading(c, user: dict, class_id: int | None = None) -> bool:
    if user["role"] == "student" or user["role"] in PARENT_ROLES:
        return False
    if _can_manage_all(user) or _has_permission(user, "manage_grading"):
        return True
    if class_id is not None:
        return user["role"] in TEACHER_ROLES and _assigned(c, user["school_id"], class_id, user["id"])
    return _teacher_has_assigned_class(c, user)


def _can_manage_report_results(c, user: dict, results) -> bool:
    """Check grading authority for every exam represented by a report snapshot."""
    if _can_manage_all(user) or _has_permission(user, "manage_grading"):
        return True
    if not results:
        return False
    for result in results:
        exam = c.execute(
            "SELECT class_id FROM sh_exams WHERE id=? AND school_id=?",
            (result["exam_id"], user["school_id"]),
        ).fetchone()
        if not exam or not _can_manage_grading(c, user, exam["class_id"]):
            return False
    return True


def _visible_class_ids(c, user: dict) -> list[int]:
    if _is_leadership(user) or any(_has_permission(user, p) for p in ("view_all", "manage_users", "manage_classes", "manage_timetable", "manage_reports", "manage_grading")):
        return [r[0] for r in c.execute("SELECT id FROM sh_classes WHERE school_id=? AND active=1", (user["school_id"],))]
    if user["role"] in PARENT_ROLES:
        return [r[0] for r in c.execute(
            """SELECT DISTINCT e.class_id FROM sh_parent_links l
               JOIN sh_enrollments e ON e.student_id=l.student_id AND e.school_id=l.school_id
               WHERE l.school_id=? AND l.parent_id=? AND l.active=1 AND e.active=1""",
            (user["school_id"], user["id"]),
        )]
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
        return user["role"] != "student" and user["role"] not in PARENT_ROLES
    if audience == "students":
        return user["role"] == "student" or user["role"] in PARENT_ROLES
    if audience == "class":
        return class_id in (visible_class_ids or [])
    return False


def _target_user_ids(c, school_id: int, audience: str, class_id=None) -> list[int]:
    if audience == "all":
        return [r[0] for r in c.execute("SELECT id FROM sh_users WHERE school_id=? AND active=1", (school_id,))]
    if audience == "teachers":
        return [r[0] for r in c.execute(
            "SELECT id FROM sh_users WHERE school_id=? AND active=1 AND role<>'student' AND role NOT IN ('parent','guardian')",
            (school_id,),
        )]
    if audience not in {"students", "class"}:
        return []
    if audience == "students":
        ids = {int(r[0]) for r in c.execute(
            "SELECT id FROM sh_users WHERE school_id=? AND active=1 AND role='student'", (school_id,),
        )}
    else:
        if not class_id:
            return []
        ids = {int(r[0]) for r in c.execute(
            """SELECT student_id AS id FROM sh_enrollments WHERE school_id=? AND class_id=? AND active=1
               UNION SELECT teacher_id AS id FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND active=1
               UNION SELECT class_teacher_id AS id FROM sh_classes WHERE school_id=? AND id=? AND class_teacher_id IS NOT NULL""",
            (school_id, class_id, school_id, class_id, school_id, class_id),
        )}
    if ids:
        marks = ",".join("?" for _ in ids)
        ids.update(int(r[0]) for r in c.execute(
            f"SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id IN ({marks})",
            [school_id, *sorted(ids)],
        ))
    return sorted(ids)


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
        if not _is_teaching_staff(teacher["role"]):
            raise HTTPException(400, "Choose an active staff member as the teacher")
        start, end = str(item.get("start", "")), str(item.get("end", ""))
        time_pattern = r"(?:[01]\d|2[0-3]):[0-5]\d"
        if not re.fullmatch(time_pattern, start) or not re.fullmatch(time_pattern, end) or end <= start:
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


def _entries_overlap(a, b) -> bool:
    return int(a["weekday"]) == int(b["weekday"]) and a["start"] < b["end"] and a["end"] > b["start"]


def _timetable_conflicts(c, school_id: int, entries: list[dict], timetable_id=None,
                         include_published: bool = False, exclude_timetable_ids=None) -> list[dict]:
    """Return teacher, class and room clashes without modifying the timetable."""
    conflicts = []
    seen = set()
    excluded = {int(x) for x in (exclude_timetable_ids or [])}

    def add(kind: str, message: str, entry_ids):
        key = (kind, message, tuple(sorted(str(x) for x in entry_ids if x is not None)))
        if key not in seen:
            seen.add(key)
            conflicts.append({"kind": kind, "message": message, "entry_ids": [x for x in entry_ids if x is not None]})

    for i, entry in enumerate(entries):
        for j in range(i + 1, len(entries)):
            other = entries[j]
            if not _entries_overlap(entry, other):
                continue
            ids = [entry.get("id", f"new:{i}"), other.get("id", f"new:{j}")]
            if entry["teacher_id"] == other["teacher_id"]:
                add("teacher", f"Teacher is allocated to overlapping lessons (entries {ids[0]} and {ids[1]})", ids)
            if entry["class_id"] == other["class_id"]:
                add("class", f"Class has overlapping lessons (entries {ids[0]} and {ids[1]})", ids)
            if entry.get("room") and entry.get("room") == other.get("room"):
                add("room", f"Room {entry['room']} is double-booked (entries {ids[0]} and {ids[1]})", ids)
    if include_published:
        for i, entry in enumerate(entries):
            sql = """SELECT x.* FROM sh_timetable_entries x JOIN sh_timetables t ON t.id=x.timetable_id
                     WHERE x.school_id=? AND t.status='published' AND t.id<>?"""
            args = [school_id, timetable_id or -1]
            if excluded:
                sql += f" AND t.id NOT IN ({','.join('?' for _ in excluded)})"
                args.extend(sorted(excluded))
            rows = c.execute(sql, args).fetchall()
            for other_row in rows:
                other = dict(other_row)
                if not _entries_overlap(entry, other):
                    continue
                ids = [entry.get("id", f"new:{i}"), other["id"]]
                if entry["teacher_id"] == other["teacher_id"]:
                    add("teacher", f"Teacher conflicts with a published timetable (entries {ids[0]} and {ids[1]})", ids)
                if entry["class_id"] == other["class_id"]:
                    add("class", f"Class conflicts with a published timetable (entries {ids[0]} and {ids[1]})", ids)
                if entry.get("room") and entry.get("room") == other.get("room"):
                    add("room", f"Room conflicts with a published timetable (entries {ids[0]} and {ids[1]})", ids)
    return conflicts


def _safe_upload(raw: bytes, extension: str, declared_type: str = "") -> str:
    """Validate the actual bytes, not just a browser-supplied filename/MIME type."""
    if not raw or len(raw) > MAX_UPLOAD:
        raise HTTPException(400 if not raw else 413, "Files must be between 1 byte and 8 MB")
    signatures = {
        ".pdf": (b"%PDF-", 0), ".jpg": (b"\xff\xd8\xff", 0), ".jpeg": (b"\xff\xd8\xff", 0),
        ".png": (b"\x89PNG\r\n\x1a\n", 0), ".gif": (b"GIF8", 0), ".webp": (b"RIFF", 0),
        ".zip": (b"PK\x03\x04", 0), ".docx": (b"PK\x03\x04", 0), ".xlsx": (b"PK\x03\x04", 0),
        ".pptx": (b"PK\x03\x04", 0), ".mp4": (b"ftyp", 4), ".mov": (b"ftyp", 4),
        ".mp3": (b"ID3", 0), ".wav": (b"RIFF", 0),
    }
    if extension in signatures:
        marker, offset = signatures[extension]
        if len(raw) < offset + len(marker) or raw[offset:offset + len(marker)] != marker:
            raise HTTPException(400, "The file contents do not match its extension")
        if extension == ".webp" and raw[8:12] != b"WEBP":
            raise HTTPException(400, "The WebP file is invalid")
        if extension == ".wav" and raw[8:12] != b"WAVE":
            raise HTTPException(400, "The WAV file is invalid")
    if extension in {".txt", ".doc", ".xls", ".ppt"} and b"\x00" in raw[:8192] and extension == ".txt":
        raise HTTPException(400, "Text uploads cannot contain binary data")
    # Never reflect an arbitrary browser MIME type into a protected response.
    mime = {
        ".pdf": "application/pdf", ".txt": "text/plain", ".doc": "application/msword",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xls": "application/vnd.ms-excel", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".ppt": "application/vnd.ms-powerpoint", ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
        ".mp4": "video/mp4", ".mov": "video/quicktime", ".mp3": "audio/mpeg", ".wav": "audio/wav", ".zip": "application/zip",
    }
    return mime.get(extension, "application/octet-stream")


def _student_and_parent_ids(c, school_id: int, class_id: int) -> list[int]:
    ids = {int(r[0]) for r in c.execute(
        "SELECT student_id FROM sh_enrollments WHERE school_id=? AND class_id=? AND active=1", (school_id, class_id),
    )}
    if ids:
        marks = ",".join("?" for _ in ids)
        ids.update(int(r[0]) for r in c.execute(
            f"SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id IN ({marks})",
            [school_id, *sorted(ids)],
        ))
    return sorted(ids)


def _submission_is_late(assignment, submitted_at: str = "") -> bool:
    due = str(assignment["due_date"] or "").strip()
    if not due:
        return False
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
            deadline = datetime.combine(date.fromisoformat(due) + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc)
        else:
            deadline = datetime.fromisoformat(due.replace("Z", "+00:00"))
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
        current = datetime.fromisoformat(submitted_at) if submitted_at else datetime.now(timezone.utc)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        return current > deadline
    except (ValueError, TypeError):
        return False


DEFAULT_GRADING_BANDS = [
    {"min": 80, "max": 100, "grade": "A"}, {"min": 65, "max": 79.99, "grade": "B"},
    {"min": 50, "max": 64.99, "grade": "C"}, {"min": 0, "max": 49.99, "grade": "D"},
]


def _clean_grading_bands(raw) -> list[dict]:
    if isinstance(raw, str):
        try: raw = json.loads(raw)
        except (TypeError, ValueError): raise HTTPException(400, "Grading bands must be valid JSON")
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "At least one grading band is required")
    bands = []
    for item in raw:
        try:
            low, high = float(item["min"]), float(item["max"])
            grade = str(item["grade"]).strip()[:20]
            if not grade or not (0 <= low <= high <= 100) or low != low or high != high:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Each grading band needs numeric min/max values from 0 to 100 and a grade")
        bands.append({"min": low, "max": high, "grade": grade})
    bands.sort(key=lambda x: x["min"])
    for previous, current in zip(bands, bands[1:]):
        if current["min"] <= previous["max"]:
            raise HTTPException(400, "Grading bands cannot overlap")
    return bands


def _grading_scheme(c, school_id: int, scheme_id=None) -> dict:
    if scheme_id:
        row = c.execute("SELECT * FROM sh_grading_schemes WHERE id=? AND school_id=? AND active=1", (scheme_id, school_id)).fetchone()
        if not row: raise HTTPException(404, "Grading scheme not found")
        result = dict(row); result["bands"] = json.loads(result["bands"] or "[]")
        return result
    row = c.execute("SELECT * FROM sh_grading_schemes WHERE school_id=? AND active=1 ORDER BY id LIMIT 1", (school_id,)).fetchone()
    if row:
        result = dict(row); result["bands"] = json.loads(result["bands"] or "[]")
        return result
    return {"id": None, "school_id": school_id, "name": "Default", "pass_mark": 50, "bands": DEFAULT_GRADING_BANDS}


def _grade_for_marks(marks: float, max_marks: float, scheme: dict) -> str:
    percentage = (float(marks) / float(max_marks)) * 100 if max_marks else 0
    for band in scheme["bands"]:
        if band["min"] <= percentage <= band["max"]:
            return band["grade"]
    return "Fail" if percentage < float(scheme["pass_mark"]) else "Pass"


def _can_approve_marks(c, user: dict, class_id: int) -> bool:
    return _can_manage_grading(c, user, class_id)


def _can_access_student_records(c, user: dict, student_id: int) -> bool:
    if user["role"] == "student":
        return user["id"] == student_id
    if user["role"] in PARENT_ROLES:
        return student_id in _linked_student_ids(c, user["school_id"], user["id"])
    if _is_leadership(user) or any(_has_permission(user, p) for p in ("view_all", "manage_reports", "manage_users", "manage_classes", "manage_grading")):
        return True
    return bool(c.execute(
        """SELECT 1 FROM sh_enrollments e WHERE e.school_id=? AND e.student_id=? AND e.active=1
           AND (EXISTS(SELECT 1 FROM sh_teacher_assignments t WHERE t.school_id=e.school_id AND t.class_id=e.class_id
                       AND t.teacher_id=? AND t.active=1)
                OR EXISTS(SELECT 1 FROM sh_classes cl WHERE cl.school_id=e.school_id AND cl.id=e.class_id
                          AND cl.class_teacher_id=? AND cl.active=1))""",
        (user["school_id"], student_id, user["id"], user["id"]),
    ).fetchone())


def _exam_row(c, user: dict, exam_id: int):
    row = c.execute("SELECT * FROM sh_exams WHERE id=? AND school_id=?", (exam_id, user["school_id"])).fetchone()
    if not row: raise HTTPException(404, "Exam not found")
    if not _can_view_class(c, user, row["class_id"]):
        raise HTTPException(403, "You do not have access to this exam")
    return row


def _submission_access(c, user: dict, submission_id: int):
    row = c.execute(
        """SELECT s.*, a.class_id, a.teacher_id, a.title, a.subject, a.max_points, a.school_id AS assignment_school_id
           FROM sh_submissions s JOIN sh_assignments a ON a.id=s.assignment_id WHERE s.id=?""",
        (submission_id,),
    ).fetchone()
    if not row or row["school_id"] != user["school_id"]:
        raise HTTPException(404, "Submission not found")
    if user["role"] == "student":
        if row["student_id"] != user["id"]:
            raise HTTPException(403, "You can only open your own submission")
    elif user["role"] in PARENT_ROLES:
        if row["student_id"] not in _linked_student_ids(c, user["school_id"], user["id"]):
            raise HTTPException(403, "You can only open submissions for your linked children")
    elif not _can_manage_all(user) and not _can_view_class(c, user, row["class_id"]):
        raise HTTPException(403, "You do not have access to this class")
    return row


def _attachment_status_of(row) -> str:
    try:
        return str(row["attachment_status"] or "")
    except (KeyError, IndexError):
        return ""


def _gate_attachment_download(c, user: dict, base_row, attachment_status: str) -> None:
    """Strict quarantine rules for attachment BYTES (metadata stays visible).

    '' (legacy rows) and APPROVED keep the historical _submission_access
    behaviour.  PENDING_REVIEW files are owner-and-reviewer only: linked
    parents, other students and teachers without grading authority get 403.
    REJECTED and SUPERSEDED files are never downloadable — 404 for everyone.
    """
    if attachment_status in ("REJECTED", "SUPERSEDED"):
        raise HTTPException(404, "File not found")
    if attachment_status != "PENDING_REVIEW":
        return
    if user["role"] == "student":
        if base_row["student_id"] != user["id"]:
            raise HTTPException(403, "This file is awaiting review")
        return
    if user["role"] in PARENT_ROLES:
        raise HTTPException(403, "This file is awaiting review")
    if _can_manage_grading(c, user, base_row["class_id"]) or _can_manage_all(user):
        return
    raise HTTPException(403, "This file is awaiting review")


def _submission_file_response(submission):
    if not submission["file_path"]:
        raise HTTPException(404, "No file attached")
    path = (UPLOAD_DIR / Path(submission["file_path"]).name).resolve()
    if UPLOAD_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, "File not found")
    allowed_types = {"application/pdf", "text/plain", "image/jpeg", "image/png", "image/gif", "image/webp",
                     "video/mp4", "video/quicktime", "audio/mpeg", "audio/wav", "application/zip",
                     "application/msword", "application/vnd.ms-excel", "application/vnd.ms-powerpoint",
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
    media_type = submission["content_type"] if submission["content_type"] in allowed_types else "application/octet-stream"
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if _attachment_status_of(submission):
        # New-style attachments are stored sealed (LLv1).  Decrypt in memory
        # only — after the caller's authorization gate — and never write the
        # plaintext to disk or a temporary directory.
        from app import learn_live_core as ll
        try:
            data = ll.open_secret(path.read_bytes())
        except Exception:
            raise HTTPException(404, "File not found")
        filename = str(submission["file_name"] or path.name)
        safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
        if safe_name:
            headers["Content-Disposition"] = f'attachment; filename="{safe_name}"'
        return Response(content=data, media_type=media_type, headers=headers)
    return FileResponse(path, filename=submission["file_name"] or path.name, media_type=media_type,
                        headers=headers)


def _webrtc_ice_servers() -> list[dict]:
    raw = os.environ.get("SCHOOL_HUB_ICE_SERVERS") or os.environ.get("WEBRTC_ICE_SERVERS") or ""
    servers = []
    if raw:
        try:
            parsed = json.loads(raw)
            if not isinstance(parsed, list): raise ValueError
            for item in parsed:
                if not isinstance(item, dict) or not item.get("urls"): continue
                clean = {"urls": item["urls"]}
                for key in ("username", "credential"):
                    if item.get(key) is not None: clean[key] = str(item[key])
                servers.append(clean)
        except (TypeError, ValueError, json.JSONDecodeError):
            raise HTTPException(503, "SCHOOL_HUB_ICE_SERVERS must be a valid JSON list")
    else:
        stun = [x.strip() for x in os.environ.get("STUN_URLS", "").split(",") if x.strip()]
        turn = [x.strip() for x in os.environ.get("TURN_URLS", "").split(",") if x.strip()]
        if stun: servers.append({"urls": stun})
        if turn:
            server = {"urls": turn}
            if os.environ.get("TURN_USERNAME"): server["username"] = os.environ["TURN_USERNAME"]
            if os.environ.get("TURN_CREDENTIAL"): server["credential"] = os.environ["TURN_CREDENTIAL"]
            servers.append(server)
    return servers


def _request_dict(c, row) -> dict:
    d = dict(row)
    d["sender_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (row["sender_id"],)).fetchone()[0]
    d["recipient_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=?", (row["recipient_id"],)).fetchone()[0]
    d["sender_role"] = c.execute("SELECT role FROM sh_users WHERE id=?", (row["sender_id"],)).fetchone()[0]
    d["recipient_role"] = c.execute("SELECT role FROM sh_users WHERE id=?", (row["recipient_id"],)).fetchone()[0]
    d["meeting_url"] = f"/school-hub/online?room={row['meeting_token']}" if row["meeting_token"] else ""
    return d


# --------------------------------------------------------------------- public auth
def _issue_password_reset(c, school_id: int, user_id: int, actor_id=None) -> str:
    raw = secrets.token_urlsafe(36)
    # Only the newest recovery link remains usable; older links cannot be used
    # to reset the password again after a new request or administrator action.
    c.execute(
        "UPDATE sh_password_resets SET used_at=? WHERE school_id=? AND user_id=? AND used_at IS NULL",
        (core.now_iso(), school_id, user_id),
    )
    c.execute(
        """INSERT INTO sh_password_resets(school_id,user_id,token_hash,expires_at,used_at,created_at,created_by)
           VALUES(?,?,?,?,NULL,?,?)""",
        (school_id, user_id, _hash_token(raw), time.time() + 3600, core.now_iso(), actor_id),
    )
    return raw


def _recovery_url(request: Request, raw: str) -> str:
    public_url = os.environ.get("SCHOOL_HUB_PUBLIC_URL", "").strip().rstrip("/")
    if not public_url:
        public_url = str(request.base_url).rstrip("/")
    if not public_url.startswith("https://") and not public_url.startswith(("http://localhost", "http://127.0.0.1")):
        raise HTTPException(503, "Set SCHOOL_HUB_PUBLIC_URL to an HTTPS address before sending recovery email")
    return f"{public_url}/school-hub#recover={raw}"


def _send_recovery_email(request: Request, school, account, raw: str):
    host = os.environ.get("SCHOOL_HUB_SMTP_HOST", "").strip()
    sender = os.environ.get("SCHOOL_HUB_SMTP_FROM", "").strip()
    if not host or not sender:
        raise HTTPException(503, "Password recovery email is not configured")
    url = _recovery_url(request, raw)
    message = EmailMessage()
    message["Subject"] = f"{school['name']} password recovery"
    message["From"] = sender
    recipient = account["email"] or os.environ.get("SCHOOL_HUB_RECOVERY_EMAIL", "")
    if not recipient or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", recipient):
        raise HTTPException(503, "The account has no valid recovery email address")
    message["To"] = recipient
    message.set_content(
        f"Hello {account['full_name']},\n\nUse this single-use link within one hour to reset your School Hub password:\n{url}\n\n"
        "If you did not request this, contact your school administrator. Existing sessions will be revoked after a successful reset.\n"
    )
    port = int(os.environ.get("SCHOOL_HUB_SMTP_PORT", "587"))
    username = os.environ.get("SCHOOL_HUB_SMTP_USERNAME", "")
    password = os.environ.get("SCHOOL_HUB_SMTP_PASSWORD", "")
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        if os.environ.get("SCHOOL_HUB_SMTP_TLS", "1") == "1":
            smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)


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
            """INSERT INTO sh_users(school_id,username,password_hash,salt,full_name,email,role,position,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (school_id, username, core.hash_pw(password, salt), salt, admin_name[:120],
             str(payload.get("email") or "").strip()[:160], "school_admin", "School Administrator", core.now_iso()),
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
    identifier = f"{slug}\n{username.lower()}"
    token = None
    with core.db() as c:
        if _login_locked(c, identifier):
            raise HTTPException(429, "Too many sign-in attempts; try again in five minutes")
        school = c.execute("SELECT * FROM sh_schools WHERE slug=? AND active=1", (slug,)).fetchone()
        row = None
        if school:
            row = c.execute(
                "SELECT * FROM sh_users WHERE school_id=? AND username=? AND active=1", (school["id"], username),
            ).fetchone()
        valid = bool(row and hmac.compare_digest(row["password_hash"], core.hash_pw(password, row["salt"])))
        if valid:
            token = _new_session(c, row["id"])
            user = _public_user(_user_by_id(c, row["id"], school["id"]))
            c.execute("DELETE FROM sh_login_attempts WHERE identifier=?", (identifier,))
    if not valid:
        with core.db() as c:
            _record_login_failure(c, identifier)
        raise HTTPException(401, "School or username is incorrect")
    return {"token": token, "user": user, "school": {"id": school["id"], "name": school["name"], "slug": school["slug"]}}


@router.post("/password-recovery/request")
def request_password_recovery(request: Request, payload: dict = Body(...)):
    if not os.environ.get("SCHOOL_HUB_SMTP_HOST", "").strip():
        raise HTTPException(503, "Password recovery email is not configured")
    slug = str(payload.get("school_slug") or payload.get("slug") or "").strip().lower()
    username = str(payload.get("username") or "").strip()
    with core.db() as c:
        school = c.execute("SELECT * FROM sh_schools WHERE slug=? AND active=1", (slug,)).fetchone()
        account = None
        if school:
            account = c.execute(
                "SELECT * FROM sh_users WHERE school_id=? AND username=? AND active=1", (school["id"], username),
            ).fetchone()
        if school and account:
            raw = _issue_password_reset(c, school["id"], account["id"])
            try:
                _send_recovery_email(request, school, account, raw)
            except Exception:
                # Do not reveal whether an account exists or expose SMTP details.
                _audit(c, {"school_id": school["id"], "id": account["id"]}, "Recovery email delivery failed", account["username"])
    return {"ok": True, "message": "If the account exists, a recovery message has been sent."}


@router.post("/password-recovery/reset")
def reset_password(payload: dict = Body(...)):
    raw = str(payload.get("token") or "")
    password = payload.get("new_password") or payload.get("password")
    if not raw or not _password_ok(password):
        raise HTTPException(400, "A valid reset token and password of at least 8 characters are required")
    with core.db() as c:
        row = c.execute(
            """SELECT r.*, u.school_id AS account_school_id FROM sh_password_resets r
               JOIN sh_users u ON u.id=r.user_id AND u.school_id=r.school_id
               JOIN sh_schools s ON s.id=r.school_id
               WHERE r.token_hash=? AND s.active=1 AND u.active=1""", (_hash_token(raw),),
        ).fetchone()
        if not row or row["used_at"] or row["expires_at"] <= time.time():
            raise HTTPException(400, "This recovery link is invalid or has expired")
        claimed = c.execute(
            "UPDATE sh_password_resets SET used_at=? WHERE id=? AND used_at IS NULL AND expires_at>?",
            (core.now_iso(), row["id"], time.time()),
        )
        if claimed.rowcount != 1:
            raise HTTPException(400, "This recovery link has already been used")
        salt = secrets.token_hex(16)
        c.execute(
            "UPDATE sh_users SET password_hash=?,salt=? WHERE id=? AND school_id=?",
            (core.hash_pw(password, salt), salt, row["user_id"], row["school_id"]),
        )
        c.execute(
            "UPDATE sh_password_resets SET used_at=? WHERE school_id=? AND user_id=? AND used_at IS NULL",
            (core.now_iso(), row["school_id"], row["user_id"]),
        )
        c.execute("DELETE FROM sh_sessions WHERE user_id=?", (row["user_id"],))
        _audit(c, {"school_id": row["school_id"], "id": row["user_id"]}, "Password reset", "Single-use recovery link")
    return {"ok": True}


@router.post("/password")
def change_password(request: Request, payload: dict = Body(...), user=Depends(school_user)):
    current = payload.get("current_password")
    new_password = payload.get("new_password") or payload.get("password")
    if not _password_ok(new_password):
        raise HTTPException(400, "New password must be at least 8 characters")
    with core.db() as c:
        target = _user_row(c, user["school_id"], user["id"], active_only=False)
        if not hmac.compare_digest(target["password_hash"], core.hash_pw(str(current or ""), target["salt"])):
            raise HTTPException(400, "Current password is incorrect")
        salt = secrets.token_hex(16)
        c.execute("UPDATE sh_users SET password_hash=?,salt=? WHERE id=?", (core.hash_pw(new_password, salt), salt, user["id"]))
        c.execute(
            "UPDATE sh_password_resets SET used_at=? WHERE school_id=? AND user_id=? AND used_at IS NULL",
            (core.now_iso(), user["school_id"], user["id"]),
        )
        current_hash = _hash_token(_request_token(request))
        c.execute("DELETE FROM sh_sessions WHERE user_id=? AND token_hash<>?", (user["id"], current_hash))
        _audit(c, user, "Changed password", "Other sessions revoked")
    return {"ok": True}


@router.post("/logout")
def logout(request: Request, user=Depends(school_user)):
    with core.db() as c:
        c.execute("DELETE FROM sh_sessions WHERE token_hash=?", (_hash_token(_request_token(request)),))
    return {"ok": True}


@router.get("/me")
def me(user=Depends(school_user)):
    return {"user": user, "school": {"id": user["school_id"], "name": user["school_name"], "slug": user["school_slug"]}}


# ---------------------------------------------------------------------------
# Cross-system identity (ELIMUVEX Campus <-> ELIMUVEX Learning).
#
# LINKING is two-sided and explicit (never by unverified email alone):
#   1. Learning user (Supabase session, email CONFIRMED) asks the LearnLive
#      server for a single-use pairing code (POST /api/auth pair-start).
#   2. The same human signs in here and submits the code; this server calls
#      the LearnLive server (pair-accept) which proves this hub session by
#      calling back GET /me with the caller's token, then returns the
#      verified Learning identity, which we store in sh_identity_links.
#
# SIGN-IN (bridge): the browser carries a single-use, 2-minute signed grant
# to /learnlive/?bridge=…; the LearnLive server redeems it and, ONLY for an
# already-linked account, hands back a one-time magic-link token the SPA
# exchanges for a normal session.  Unlinked -> needs_link (no auto-link).
#
# NO passwords, NO Supabase keys and NO long-lived cross-system tokens are
# ever stored here.  All tables are additive and reversible.
# ---------------------------------------------------------------------------
_BRIDGE_TTL = 120  # seconds a grant / bind token stays valid
_BRIDGE_RATE: dict = {}


def _rate_ok(kind: str, key: str, limit: int, window: float = 60.0) -> bool:
    now = time.time()
    bucket = _BRIDGE_RATE.setdefault(f"{kind}:{key}", [])
    bucket[:] = [t for t in bucket if now - t < window]
    if len(bucket) >= limit:
        return False
    bucket.append(now)
    return True


def _bridge_secret() -> bytes:
    """Server-local secret used only to sign 2-minute cross-system grants."""
    path = core.DATA / "bridge_secret"
    try:
        existing = path.read_bytes().strip()
        if len(existing) >= 32:
            return existing
    except FileNotFoundError:
        pass
    secret = secrets.token_hex(32).encode()
    try:
        path.write_bytes(secret)
        path.chmod(0o600)
    except OSError:
        pass  # read-only data dir: in-memory secret until restart (grants are 2 min anyway)
    return secret


def _bridge_sign(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    mac = hmac.new(_bridge_secret(), raw, hashlib.sha256).digest()
    sig = base64.urlsafe_b64encode(mac).rstrip(b"=")
    return "v1." + raw.decode() + "." + sig.decode()


def _bridge_verify(token: str) -> Optional[dict]:
    try:
        ver, raw, sig = token.split(".")
        if ver != "v1":
            return None
        raw_b = raw.encode()
        expect = base64.urlsafe_b64encode(
            hmac.new(_bridge_secret(), raw_b, hashlib.sha256).digest()
        ).rstrip(b"=")
        if not hmac.compare_digest(expect, sig.encode()):
            return None
        payload = json.loads(base64.urlsafe_b64decode(raw_b + b"=" * (-len(raw_b) % 4)))
        if payload.get("typ") not in ("bridge", "bind"):
            return None
        if int(payload.get("exp") or 0) < time.time():
            return None
        return payload
    except Exception:
        return None


@router.post("/identity/bridge-grant")
def bridge_grant(user: dict = Depends(school_user)):
    """Issue a single-use sign-in grant for this school account (2 min, rate-limited)."""
    if not _rate_ok("grant", f"{user['school_id']}:{user['id']}", 10):
        raise HTTPException(429, "Too many sign-in links requested — wait a minute")
    jti = secrets.token_urlsafe(18)
    exp = time.time() + _BRIDGE_TTL
    with core.db() as c:
        c.execute("DELETE FROM sh_bridge_grants WHERE expires_at < ?", (time.time() - 3600,))
        c.execute(
            "INSERT INTO sh_bridge_grants(jti,user_id,school_id,purpose,expires_at,created_at) VALUES(?,?,?,?,?,?)",
            (jti, user["id"], user["school_id"], "bridge", exp, core.now_iso()),
        )
    grant = _bridge_sign({"v": 1, "typ": "bridge", "uid": user["id"], "sid": user["school_id"],
                         "exp": int(exp), "jti": jti})
    return {"grant": grant, "expires_in": _BRIDGE_TTL}


@router.post("/identity/consume-grant")
def consume_grant(request: Request, payload: dict = Body(...)):
    """Redeem a grant (called by the LearnLive server, single use, rate-limited)."""
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client = fwd or (request.client.host if request.client else "local")
    if not _rate_ok("consume", client[:64], 30):
        raise HTTPException(429, "Too many attempts — wait a minute")
    p = _bridge_verify(str(payload.get("grant") or ""))
    if not p or p.get("typ") != "bridge":
        raise HTTPException(400, "Invalid or expired sign-in link")
    jti = str(p.get("jti") or "")
    with core.db() as c:
        row = c.execute("SELECT * FROM sh_bridge_grants WHERE jti=?", (jti,)).fetchone()
        if not row or row["used_at"]:
            raise HTTPException(400, "This sign-in link was already used")
        if row["expires_at"] < time.time():
            raise HTTPException(400, "This sign-in link expired")
        if row["user_id"] != p.get("uid") or row["school_id"] != p.get("sid"):
            raise HTTPException(400, "Invalid or expired sign-in link")
        c.execute("UPDATE sh_bridge_grants SET used_at=? WHERE jti=?", (core.now_iso(), jti))
        user = c.execute(
            "SELECT * FROM sh_users WHERE id=? AND school_id=? AND active=1",
            (p["uid"], p["sid"]),
        ).fetchone()
        if not user:
            raise HTTPException(400, "This school account is no longer active")
        school = c.execute("SELECT name FROM sh_schools WHERE id=?", (user["school_id"],)).fetchone()
        link = c.execute(
            "SELECT * FROM sh_identity_links WHERE school_id=? AND sh_user_id=? AND unlinked_at IS NULL",
            (user["school_id"], user["id"]),
        ).fetchone()
        _audit(c, {"school_id": user["school_id"], "id": user["id"]}, "Bridge sign-in grant consumed", "")
    return {
        "identity": {
            "user_id": user["id"], "school_id": user["school_id"],
            "username": user["username"], "full_name": user["full_name"],
            "email": (user["email"] or "").strip(), "role": user["role"],
            "role_label": ROLE_LABELS.get(user["role"], user["position"] or "Staff"),
            "school_name": school["name"] if school else "",
        },
        "linked_ll_user_id": link["ll_user_id"] if link else None,
    }


@router.post("/identity/pair-with-learning")
def pair_with_learning(request: Request, payload: dict = Body(...), user: dict = Depends(school_user)):
    """Two-sided pairing: Learning issued a code to a CONFIRMED account; this
    signed-in hub user redeems it.  The LearnLive server validates the code
    AND proves this hub session by calling back GET /me with our token, so a
    link is only ever created from two independently authenticated sessions."""
    if not _rate_ok("pair", f"{user['school_id']}:{user['id']}", 5):
        raise HTTPException(429, "Too many pairing attempts — wait a minute")
    code = str(payload.get("code") or "").strip().upper()
    if not re.fullmatch(r"[A-Z2-9]{8}", code):
        raise HTTPException(400, "Enter the 8-character code shown in ELIMUVEX Learning")
    learn_url = (os.environ.get("LEARNLIVE_INTERNAL_URL") or "http://127.0.0.1:3000").rstrip("/")
    hub_token = _request_token(request)
    try:
        import urllib.error
        import urllib.request
        body = json.dumps({"action": "pair-accept", "code": code, "hub_token": hub_token}).encode()
        req = urllib.request.Request(
            f"{learn_url}/api/auth", data=body,
            headers={"content-type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            result = json.loads(resp.read().decode() or "{}")
            status = resp.status
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode() or "{}").get("error", "")
        except Exception:
            pass
        raise HTTPException(400, detail or "Pairing failed — check the code and try again")
    except Exception:
        raise HTTPException(502, "ELIMUVEX Learning server is not reachable for pairing")
    if status != 200 or not result.get("ok"):
        raise HTTPException(400, str(result.get("error") or "Pairing failed"))
    if result.get("hub_user_id") != user["id"] or result.get("hub_school_id") != user["school_id"]:
        raise HTTPException(400, "Pairing session mismatch — try again")
    ll_user_id = str(result.get("ll_user_id") or "").strip().lower()
    ll_email = str(result.get("ll_email") or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", ll_user_id):
        raise HTTPException(400, "Pairing returned an invalid learning account")
    with core.db() as c:
        now = core.now_iso()
        # One Learning account may be linked to only one active profile per school.
        c.execute(
            "UPDATE sh_identity_links SET unlinked_at=? WHERE school_id=? AND ll_user_id=? AND sh_user_id<>?",
            (now, user["school_id"], ll_user_id, user["id"]),
        )
        c.execute(
            """INSERT INTO sh_identity_links(school_id, sh_user_id, ll_user_id, ll_email, linked_at, unlinked_at)
               VALUES(?,?,?,?,?,NULL)
               ON CONFLICT(school_id, sh_user_id) DO UPDATE SET
                 ll_user_id=excluded.ll_user_id, ll_email=excluded.ll_email,
                 linked_at=excluded.linked_at, unlinked_at=NULL""",
            (user["school_id"], user["id"], ll_user_id, ll_email, now),
        )
        _audit(c, {"school_id": user["school_id"], "id": user["id"]},
               "ELIMUVEX Learning account paired", ll_email)
    return {"linked": True, "ll_email": ll_email}


@router.get("/identity/link-status")
def link_status(user: dict =Depends(school_user)):
    with core.db() as c:
        link = c.execute(
            "SELECT ll_user_id, ll_email, linked_at FROM sh_identity_links "
            "WHERE school_id=? AND sh_user_id=? AND unlinked_at IS NULL",
            (user["school_id"], user["id"]),
        ).fetchone()
    return {"linked": bool(link),
            "ll_user_id": link["ll_user_id"] if link else None,
            "ll_email": link["ll_email"] if link else None,
            "linked_at": link["linked_at"] if link else None}


@router.post("/identity/unlink")
def unlink_identity(user: dict = Depends(school_user)):
    with core.db() as c:
        c.execute(
            "UPDATE sh_identity_links SET unlinked_at=? WHERE school_id=? AND sh_user_id=? AND unlinked_at IS NULL",
            (core.now_iso(), user["school_id"], user["id"]),
        )
        _audit(c, {"school_id": user["school_id"], "id": user["id"]},
               "ELIMUVEX Learning account unlinked", "")
    return {"linked": False}


# ---------------------------------------------------------------------------
# Admissions — applicant pipeline (submitted -> shortlisted -> interview ->
# accepted -> enrolled, with waitlist/reject branches).  Leadership/people
# managers only; every transition is audited; terminal states cannot reopen.
# ---------------------------------------------------------------------------
ADMISSION_STATUSES = {"submitted", "shortlisted", "interview", "waitlisted", "accepted", "enrolled", "rejected"}
ADMISSION_TRANSITIONS = {
    "submitted": {"shortlisted", "interview", "waitlisted", "rejected"},
    "shortlisted": {"interview", "accepted", "waitlisted", "rejected"},
    "interview": {"accepted", "waitlisted", "rejected"},
    "waitlisted": {"shortlisted", "interview", "accepted", "rejected"},
    "accepted": {"enrolled", "rejected"},
    "enrolled": set(),
    "rejected": set(),
}


def _can_manage_admissions(user: dict) -> bool:
    return _is_leadership(user) or _can_manage_users(user)


@router.get("/admissions")
def list_admissions(user: dict = Depends(school_user)):
    if not _can_manage_admissions(user):
        raise HTTPException(403, "Only school leadership can view admissions")
    with core.db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM sh_admissions WHERE school_id=? ORDER BY updated_at DESC, id DESC",
            (user["school_id"],),
        )]
        for r in rows:
            r["class_name"] = ""
            if r.get("class_applying"):
                cls = c.execute("SELECT name FROM sh_classes WHERE id=? AND school_id=?",
                                (r["class_applying"], user["school_id"])).fetchone()
                r["class_name"] = cls["name"] if cls else ""
    return {"admissions": rows}


@router.post("/admissions", status_code=201)
def create_admission(payload: dict = Body(...), user: dict = Depends(school_user)):
    if not _can_manage_admissions(user):
        raise HTTPException(403, "Only school leadership can record applicants")
    name = str(payload.get("applicant_name") or "").strip()
    if len(name) < 2:
        raise HTTPException(400, "Enter the applicant's full name")
    try:
        class_id = int(payload.get("class_applying") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid class")
    with core.db() as c:
        if class_id:
            _class_row(c, user["school_id"], class_id)
        now = core.now_iso()
        aid = c.execute(
            """INSERT INTO sh_admissions(school_id, applicant_name, dob, guardian_name,
               guardian_phone, guardian_email, previous_school, class_applying, notes,
               status, submitted_at, updated_at, updated_by)
               VALUES(?,?,?,?,?,?,?,?,?,'submitted',?,?,?)""",
            (user["school_id"], name[:120], str(payload.get("dob") or "")[:40],
             str(payload.get("guardian_name") or "")[:120], str(payload.get("guardian_phone") or "")[:40],
             str(payload.get("guardian_email") or "")[:160], str(payload.get("previous_school") or "")[:160],
             class_id, str(payload.get("notes") or "")[:2000], now, now, user["id"]),
        ).lastrowid
        _audit(c, {"school_id": user["school_id"], "id": user["id"]}, "Admission recorded", f"{name} (#{aid})")
        row = c.execute("SELECT * FROM sh_admissions WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
    return {"admission": dict(row)}


@router.patch("/admissions/{aid}")
def update_admission(aid: int, payload: dict = Body(...), user: dict = Depends(school_user)):
    if not _can_manage_admissions(user):
        raise HTTPException(403, "Only school leadership can update applicants")
    with core.db() as c:
        row = c.execute("SELECT * FROM sh_admissions WHERE id=? AND school_id=?",
                        (aid, user["school_id"])).fetchone()
        if not row:
            raise HTTPException(404, "Applicant not found")
        now = core.now_iso()
        if "status" in payload:
            new_status = str(payload.get("status") or "").strip().lower()
            if new_status not in ADMISSION_STATUSES:
                raise HTTPException(400, "Unknown admissions status")
            allowed = ADMISSION_TRANSITIONS.get(row["status"], set())
            if new_status not in allowed:
                raise HTTPException(409, f"Cannot move an applicant from {row['status']} to {new_status}")
            c.execute("UPDATE sh_admissions SET status=?, updated_at=?, updated_by=? WHERE id=? AND school_id=?",
                      (new_status, now, user["id"], aid, user["school_id"]))
            _audit(c, {"school_id": user["school_id"], "id": user["id"]},
                   "Admission status changed", f"{row['applicant_name']}: {row['status']} -> {new_status}")
        # Editable fields before enrollment (name/guardian/notes corrections).
        if row["status"] not in {"enrolled", "rejected"} and any(
                k in payload for k in ("applicant_name", "guardian_name", "guardian_phone", "guardian_email", "notes", "previous_school", "dob", "class_applying")):
            name = str(payload.get("applicant_name", row["applicant_name"]) or "").strip()
            if len(name) < 2:
                raise HTTPException(400, "Enter the applicant's full name")
            try:
                class_id = int(payload.get("class_applying", row["class_applying"]) or 0)
            except (TypeError, ValueError):
                raise HTTPException(400, "Choose a valid class")
            if class_id:
                _class_row(c, user["school_id"], class_id)
            c.execute(
                """UPDATE sh_admissions SET applicant_name=?, dob=?, guardian_name=?, guardian_phone=?,
                   guardian_email=?, previous_school=?, class_applying=?, notes=?, updated_at=?, updated_by=?
                   WHERE id=? AND school_id=?""",
                (name[:120], str(payload.get("dob", row["dob"]) or "")[:40],
                 str(payload.get("guardian_name", row["guardian_name"]) or "")[:120],
                 str(payload.get("guardian_phone", row["guardian_phone"]) or "")[:40],
                 str(payload.get("guardian_email", row["guardian_email"]) or "")[:160],
                 str(payload.get("previous_school", row["previous_school"]) or "")[:160],
                 class_id, str(payload.get("notes", row["notes"]) or "")[:2000],
                 now, user["id"], aid, user["school_id"]),
            )
            _audit(c, {"school_id": user["school_id"], "id": user["id"]},
                   "Admission record edited", row["applicant_name"])
        updated = c.execute("SELECT * FROM sh_admissions WHERE id=? AND school_id=?",
                            (aid, user["school_id"])).fetchone()
    return {"admission": dict(updated)}


# ---------------------------------------------------------------------------
# Lesson plans — teachers draft & submit, leadership approves.  Students only
# ever see APPROVED plans for classes they are enrolled in.
# ---------------------------------------------------------------------------
LESSON_STATUSES = {"draft", "submitted", "approved"}


def _is_lesson_writer(user: dict) -> bool:
    return user["role"] in TEACHER_ROLES or _is_leadership(user) or _can_manage_users(user)


@router.get("/lesson-plans")
def list_lesson_plans(user: dict = Depends(school_user)):
    with core.db() as c:
        if user["role"] == "student":
            enrolled = [r[0] for r in c.execute(
                "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1",
                (user["school_id"], user["id"]),
            )]
            if not enrolled:
                return {"lesson_plans": []}
            marks = ",".join("?" for _ in enrolled)
            rows = c.execute(
                f"""SELECT * FROM sh_lesson_plans WHERE school_id=? AND status='approved'
                    AND class_id IN ({marks}) ORDER BY updated_at DESC LIMIT 200""",
                [user["school_id"], *enrolled],
            )
        elif user["role"] in PARENT_ROLES:
            return {"lesson_plans": []}
        elif _is_leadership(user) or _can_manage_users(user) or _has_permission(user, "view_all"):
            rows = c.execute(
                "SELECT * FROM sh_lesson_plans WHERE school_id=? ORDER BY updated_at DESC LIMIT 500",
                (user["school_id"],),
            )
        else:
            class_ids = _visible_class_ids(c, user)
            if not class_ids:
                return {"lesson_plans": []}
            marks = ",".join("?" for _ in class_ids)
            rows = c.execute(
                f"""SELECT * FROM sh_lesson_plans WHERE school_id=? AND class_id IN ({marks})
                    ORDER BY updated_at DESC LIMIT 500""",
                [user["school_id"], *class_ids],
            )
        plans = []
        for r in rows:
            d = dict(r)
            cls = c.execute("SELECT name FROM sh_classes WHERE id=? AND school_id=?",
                            (d["class_id"], user["school_id"])).fetchone()
            d["class_name"] = cls["name"] if cls else ""
            creator = c.execute("SELECT full_name FROM sh_users WHERE id=? AND school_id=?",
                                (d.get("created_by") or 0, user["school_id"])).fetchone()
            d["created_by_name"] = creator["full_name"] if creator else ""
            plans.append(d)
    return {"lesson_plans": plans}


@router.post("/lesson-plans", status_code=201)
def create_lesson_plan(payload: dict = Body(...), user: dict = Depends(school_user)):
    if not _is_lesson_writer(user):
        raise HTTPException(403, "Only teachers and leadership can create lesson plans")
    subject = str(payload.get("subject") or "").strip()
    if len(subject) < 2:
        raise HTTPException(400, "Enter a subject")
    try:
        class_id = int(payload.get("class_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid class")
    with core.db() as c:
        _class_row(c, user["school_id"], class_id)
        if not (_is_leadership(user) or _can_manage_users(user) or _can_manage_class(c, user, class_id)):
            raise HTTPException(403, "You can only create plans for classes you teach")
        now = core.now_iso()
        pid = c.execute(
            """INSERT INTO sh_lesson_plans(school_id, class_id, subject, term_id, academic_year,
               week_label, objective, activities, reflection, status, created_by, created_at, updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,'draft',?,?,?)""",
            (user["school_id"], class_id, subject[:120],
             int(payload.get("term_id") or 0), str(payload.get("academic_year") or "")[:40],
             str(payload.get("week_label") or "")[:80], str(payload.get("objective") or "")[:2000],
             str(payload.get("activities") or "")[:4000], str(payload.get("reflection") or "")[:4000],
             user["id"], now, now),
        ).lastrowid
        _audit(c, {"school_id": user["school_id"], "id": user["id"]},
               "Lesson plan created", f"{subject} (#{pid})")
        row = c.execute("SELECT * FROM sh_lesson_plans WHERE id=? AND school_id=?",
                        (pid, user["school_id"])).fetchone()
    return {"lesson_plan": dict(row)}


@router.patch("/lesson-plans/{pid}")
def update_lesson_plan(pid: int, payload: dict = Body(...), user: dict = Depends(school_user)):
    with core.db() as c:
        row = c.execute("SELECT * FROM sh_lesson_plans WHERE id=? AND school_id=?",
                        (pid, user["school_id"])).fetchone()
        if not row:
            raise HTTPException(404, "Lesson plan not found")
        is_owner = row["created_by"] == user["id"]
        is_approver = _is_leadership(user) or _can_manage_users(user)
        if not (is_owner or is_approver):
            raise HTTPException(403, "You can only change your own lesson plans")
        now = core.now_iso()
        if "status" in payload:
            new_status = str(payload.get("status") or "").strip().lower()
            if new_status not in LESSON_STATUSES:
                raise HTTPException(400, "Unknown lesson plan status")
            if new_status == "approved":
                if not is_approver:
                    raise HTTPException(403, "Only leadership can approve lesson plans")
                if row["status"] not in {"draft", "submitted"}:
                    raise HTTPException(409, f"Cannot approve a {row['status']} plan")
            elif new_status == "submitted":
                if not is_owner or row["status"] != "draft":
                    raise HTTPException(409, "Only the owner can submit a draft plan")
            elif new_status == "draft":
                if not (is_owner and row["status"] == "submitted") and not is_approver:
                    raise HTTPException(409, "Cannot return this plan to draft")
            c.execute("UPDATE sh_lesson_plans SET status=?, updated_at=? WHERE id=? AND school_id=?",
                      (new_status, now, pid, user["school_id"]))
            _audit(c, {"school_id": user["school_id"], "id": user["id"]},
                   "Lesson plan status changed", f"{row['subject']}: {row['status']} -> {new_status}")
        if is_owner and row["status"] != "approved" and any(
                k in payload for k in ("subject", "week_label", "objective", "activities", "reflection", "academic_year", "term_id", "class_id")):
            try:
                class_id = int(payload.get("class_id", row["class_id"]) or 0)
            except (TypeError, ValueError):
                raise HTTPException(400, "Choose a valid class")
            _class_row(c, user["school_id"], class_id)
            subject = str(payload.get("subject", row["subject"]) or "").strip()
            if len(subject) < 2:
                raise HTTPException(400, "Enter a subject")
            c.execute(
                """UPDATE sh_lesson_plans SET class_id=?, subject=?, term_id=?, academic_year=?,
                   week_label=?, objective=?, activities=?, reflection=?, updated_at=?
                   WHERE id=? AND school_id=?""",
                (class_id, subject[:120], int(payload.get("term_id", row["term_id"]) or 0),
                 str(payload.get("academic_year", row["academic_year"]) or "")[:40],
                 str(payload.get("week_label", row["week_label"]) or "")[:80],
                 str(payload.get("objective", row["objective"]) or "")[:2000],
                 str(payload.get("activities", row["activities"]) or "")[:4000],
                 str(payload.get("reflection", row["reflection"]) or "")[:4000],
                 now, pid, user["school_id"]),
            )
            _audit(c, {"school_id": user["school_id"], "id": user["id"]},
                   "Lesson plan edited", row["subject"])
        updated = c.execute("SELECT * FROM sh_lesson_plans WHERE id=? AND school_id=?",
                            (pid, user["school_id"])).fetchone()
    return {"lesson_plan": dict(updated)}


def _require_school_admin(user: dict):
    if not _has_permission(user, "manage_aurascan"):
        raise HTTPException(403, "You do not have permission to manage this school's AuraScan sync")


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
        aurascan = _aurascan_settings(c, school_id) if _has_permission(user, "manage_aurascan") else None
        classes = [_class_dict(c, r) for r in c.execute(
            "SELECT * FROM sh_classes WHERE school_id=? AND active=1 ORDER BY name", (school_id,),
        ) if r["id"] in class_ids]
        staff = [] if user["role"] in PARENT_ROLES else [_public_user(r) for r in c.execute(
            "SELECT * FROM sh_users WHERE school_id=? AND active=1 AND role<>'student' ORDER BY full_name", (school_id,),
        )]
        if _is_leadership(user):
            students = [_public_user(r) for r in c.execute(
                "SELECT * FROM sh_users WHERE school_id=? AND active=1 AND role='student' ORDER BY full_name", (school_id,),
            )]
        elif user["role"] in PARENT_ROLES:
            linked = _linked_student_ids(c, school_id, user["id"])
            if linked:
                marks = ",".join("?" for _ in linked)
                students = [_public_user(r) for r in c.execute(
                    f"SELECT * FROM sh_users WHERE school_id=? AND active=1 AND role='student' AND id IN ({marks}) ORDER BY full_name",
                    [school_id, *sorted(linked)],
                )]
            else:
                students = []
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
                "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1", (school_id, student["id"]),
            )]
            student["class_id"] = student["class_ids"][0] if student["class_ids"] else ""
        for person in staff:
            if person["role"] in PARENT_ROLES:
                person["class_ids"] = []
            elif person["role"] == "student":
                person["class_ids"] = [r[0] for r in c.execute(
                    "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1", (school_id, person["id"]),
                )]
            else:
                person["class_ids"] = [r[0] for r in c.execute(
                    "SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1 ORDER BY id",
                    (school_id, person["id"]),
                )]
            person["class_id"] = person["class_ids"][0] if person["class_ids"] else ""
        if _can_grant_permissions(user):
            for person in [*staff, *students]:
                person["permissions"] = [r[0] for r in c.execute(
                    "SELECT permission FROM sh_user_permissions WHERE school_id=? AND user_id=?", (school_id, person["id"]),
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
        if _can_manage_all(user) or _has_permission(user, "manage_timetable"):
            # Timetable managers need drafts and the complete publication history;
            # other users receive only the published timetable above.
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
            if user["role"] == "student":
                d["submission_count"] = c.execute(
                    "SELECT COUNT(*) FROM sh_submissions WHERE assignment_id=? AND student_id=?", (r["id"], user["id"]),
                ).fetchone()[0]
            elif user["role"] in PARENT_ROLES:
                linked = _linked_student_ids(c, school_id, user["id"])
                if linked:
                    marks = ",".join("?" for _ in linked)
                    d["submission_count"] = c.execute(
                        f"SELECT COUNT(*) FROM sh_submissions WHERE assignment_id=? AND student_id IN ({marks})", [r["id"], *sorted(linked)],
                    ).fetchone()[0]
                else:
                    d["submission_count"] = 0
            else:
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
            if user["role"] in PARENT_ROLES:
                if r["student_id"] not in _linked_student_ids(c, school_id, user["id"]):
                    continue
            elif user["role"] != "student" and not _is_leadership(user) and r["class_id"] not in class_ids:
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
            if user["role"] == "student":
                # A class roster is not a classmate's attendance record.  Students
                # only receive their own attendance; parents only receive active
                # links to their children.
                attendance = [a for a in attendance if a["student_id"] == user["id"]]
            elif user["role"] in PARENT_ROLES:
                linked = _linked_student_ids(c, school_id, user["id"])
                attendance = [a for a in attendance if a["student_id"] in linked]
        audit = []
        if _has_permission(user, "manage_reports"):
            audit = [dict(r) for r in c.execute(
                "SELECT * FROM sh_audit WHERE school_id=? ORDER BY id DESC LIMIT 200", (school_id,),
            )]
        settings_row = c.execute("SELECT * FROM sh_school_settings WHERE school_id=?", (school_id,)).fetchone()
        settings = dict(settings_row) if settings_row else {
            "school_id": school_id, "brand_name": user["school_name"], "logo_url": "", "primary_color": "#4f46e5",
            "academic_year": "", "current_term": "", "timezone": "Africa/Nairobi",
        }
        subjects = [dict(r) for r in c.execute("SELECT * FROM sh_subjects WHERE school_id=? AND active=1 ORDER BY name", (school_id,))]
        terms = [dict(r) for r in c.execute("SELECT * FROM sh_terms WHERE school_id=? AND active=1 ORDER BY academic_year DESC,id DESC", (school_id,))]
        parent_links = []
        if _can_manage_users(user):
            parent_links = [dict(r) for r in c.execute(
                """SELECT l.*, p.full_name AS parent_name, s.full_name AS student_name
                   FROM sh_parent_links l JOIN sh_users p ON p.id=l.parent_id AND p.school_id=l.school_id
                   JOIN sh_users s ON s.id=l.student_id AND s.school_id=l.school_id
                   WHERE l.school_id=? ORDER BY l.id DESC""", (school_id,),
            )]
        elif user["role"] in PARENT_ROLES:
            parent_links = [dict(r) for r in c.execute(
                """SELECT l.*, s.full_name AS student_name FROM sh_parent_links l
                   JOIN sh_users s ON s.id=l.student_id AND s.school_id=l.school_id
                   WHERE l.school_id=? AND l.parent_id=? AND l.active=1 ORDER BY l.id DESC""", (school_id, user["id"]),
            )]
        exams = []
        exam_results = []
        for r in c.execute("SELECT * FROM sh_exams WHERE school_id=? ORDER BY exam_date DESC,id DESC LIMIT 100", (school_id,)):
            if r["class_id"] not in class_ids and not _is_leadership(user) and not _has_permission(user, "view_all"):
                continue
            d = dict(r); d["class_name"] = _class_name(c, r["class_id"]); exams.append(d)
            for result in c.execute(
                """SELECT r.*,u.full_name AS student_name FROM sh_exam_results r JOIN sh_users u ON u.id=r.student_id AND u.school_id=r.school_id
                   WHERE r.exam_id=? AND r.school_id=?""", (r["id"], school_id),
            ):
                if user["role"] == "student" and result["student_id"] != user["id"]: continue
                if user["role"] in PARENT_ROLES and result["student_id"] not in _linked_student_ids(c, school_id, user["id"]): continue
                if user["role"] in {"student", *PARENT_ROLES} and not result["approved"]: continue
                exam_results.append(dict(result))
        report_cards = []
        for r in c.execute("SELECT * FROM sh_report_cards WHERE school_id=? ORDER BY generated_at DESC,id DESC LIMIT 100", (school_id,)):
            if not _can_access_student_records(c, user, r["student_id"]): continue
            if user["role"] in {"student", *PARENT_ROLES} and r["status"] != "published": continue
            d = dict(r); d["student_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=? AND school_id=?", (r["student_id"], school_id)).fetchone()[0]
            report_cards.append(d)
        grading_schemes = []
        for r in c.execute("SELECT * FROM sh_grading_schemes WHERE school_id=? AND active=1 ORDER BY id", (school_id,)):
            d = dict(r); d["bands"] = json.loads(d["bands"] or "[]"); grading_schemes.append(d)
        if not grading_schemes: grading_schemes = [_grading_scheme(c, school_id)]
        return {
            "me": user,
            "school": {"id": school_id, "name": user["school_name"], "slug": user["school_slug"]},
            "permissions": {
                "manage_school": _can_manage_all(user) or _has_permission(user, "manage_settings"),
                "manage_users": _can_manage_users(user),
                "manage_classes": _can_manage_class_admin(user) or _teacher_has_assigned_class(c, user),
                "can_manage_class_admin": _can_manage_class_admin(user),
                "can_enroll_students": _can_manage_users(user) or _can_manage_class_admin(user) or _teacher_has_assigned_class(c, user),
                "can_manage_all": _can_manage_all(user),
                "manage_timetable": _has_permission(user, "manage_timetable"),
                "manage_settings": _has_permission(user, "manage_settings"),
                "manage_finance": _has_permission(user, "manage_finance"),
                "manage_reports": _has_permission(user, "manage_reports"),
                "manage_grading": _can_manage_grading(c, user),
                "is_staff": user["role"] != "student" and user["role"] not in PARENT_ROLES,
                "is_leadership": _is_leadership(user),
                "manage_aurascan": _has_permission(user, "manage_aurascan"),
                "can_grant_permissions": _can_grant_permissions(user),
                "grants": user.get("permissions", []),
            },
            "classes": classes, "staff": staff, "students": students,
            "timetable": timetable, "timetables": timetables,
            "announcements": announcements, "assemblies": assemblies,
            "assignments": assignments, "submissions": submissions, "requests": requests,
            "groups": groups, "notifications": notifications, "attendance": attendance, "audit": audit,
            "settings": settings, "subjects": subjects, "terms": terms, "parent_links": parent_links,
            "exams": exams, "exam_results": exam_results, "report_cards": report_cards, "grading_schemes": grading_schemes,
            "aurascan": aurascan,
        }


# --------------------------------------------------------------------- people and classes
def _requested_permissions(payload: dict, user: dict) -> set[str]:
    raw = payload.get("permissions", [])
    if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
        raise HTTPException(400, "Permissions must be a list of permission names")
    requested = set(raw)
    unknown = requested - CUSTOM_PERMISSIONS
    if unknown:
        raise HTTPException(400, "Unknown permission: " + ", ".join(sorted(unknown)))
    if requested and not _can_grant_permissions(user):
        raise HTTPException(403, "Only the school administrator or principal can grant permissions")
    if "permissions" in payload and not _can_grant_permissions(user):
        raise HTTPException(403, "Only the school administrator or principal can change permission grants")
    return requested


def _set_permissions(c, school_id: int, user_id: int, permissions, actor: dict):
    c.execute("DELETE FROM sh_user_permissions WHERE school_id=? AND user_id=?", (school_id, user_id))
    for permission in sorted(permissions):
        c.execute(
            "INSERT INTO sh_user_permissions(school_id,user_id,permission,granted_by,created_at) VALUES(?,?,?,?,?)",
            (school_id, user_id, permission, actor["id"], core.now_iso()),
        )


@router.post("/users")
def create_user(payload: dict = Body(...), user=Depends(school_user)):
    role = str(payload.get("role") or "teacher")
    if role not in ROLE_LABELS:
        raise HTTPException(400, "Unknown school position")
    requested_permissions = _requested_permissions(payload, user)
    if role in {"student", *PARENT_ROLES} and requested_permissions:
        raise HTTPException(400, "Students and parents cannot be granted staff permissions")
    if _is_privileged_position(role) and not _can_grant_permissions(user):
        raise HTTPException(403, "Only the school administrator or principal can create this position")
    if role == "school_admin" and user["role"] != "school_admin":
        raise HTTPException(403, "Only the school administrator can create another school administrator")
    if role == "custom" and not str(payload.get("position") or "").strip():
        raise HTTPException(400, "Give the custom position a display title")
    # Teachers may register students in their own classes, but only an authorized
    # people manager may create staff, parents, or other account types.
    if not _can_manage_users(user) and not (user["role"] in TEACHER_ROLES and role == "student"):
        raise HTTPException(403, "You cannot create this type of account")
    full_name = str(payload.get("full_name") or "").strip()
    username = str(payload.get("username") or "").strip()
    password = payload.get("password")
    if len(full_name) < 2 or not _username_ok(username) or not _password_ok(password):
        raise HTTPException(400, "Enter a name, valid username and password of at least 8 characters")
    try:
        class_id = int(payload.get("class_id")) if payload.get("class_id") else None
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid class")
    with core.db() as c:
        if role == "student":
            if not class_id:
                raise HTTPException(400, "Choose the class for this student")
            _class_row(c, user["school_id"], class_id)
            if not _can_enroll_in_class(c, user, class_id):
                raise HTTPException(403, "You can only register students in classes you manage")
        elif not _can_manage_users(user):
            raise HTTPException(403, "You cannot create this position")
        if class_id and role not in {"student", *PARENT_ROLES}:
            _class_row(c, user["school_id"], class_id)
            if not _can_manage_class_admin(user):
                raise HTTPException(403, "You cannot allocate this staff member to a class")
            if not _is_teaching_staff(role):
                raise HTTPException(400, "Choose a staff member as the teacher")
        salt = secrets.token_hex(16)
        try:
            uid = c.execute(
                """INSERT INTO sh_users(school_id,username,password_hash,salt,full_name,email,role,position,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (user["school_id"], username, core.hash_pw(password, salt), salt, full_name[:120],
                 str(payload.get("email") or "").strip()[:160], role,
                 str(payload.get("position") or ROLE_LABELS[role])[:120], core.now_iso()),
            ).lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(400, "That username already exists in this school")
        new_user = _user_by_id(c, uid, user["school_id"])
        _set_permissions(c, user["school_id"], uid, requested_permissions, user)
        if role == "student":
            c.execute(
                "INSERT INTO sh_enrollments(school_id,class_id,student_id,created_at) VALUES(?,?,?,?)",
                (user["school_id"], class_id, uid, core.now_iso()),
            )
            _sync_aura_person(c, new_user, _class_name(c, class_id))
        elif class_id and role not in PARENT_ROLES:
            c.execute(
                """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,created_at)
                   VALUES(?,?,?,?,?,?)""",
                (user["school_id"], class_id, uid, str(payload.get("subject") or "General")[:100],
                 1 if role == "class_teacher" else 0, core.now_iso()),
            )
            if role == "class_teacher":
                _set_class_teacher(c, class_id, uid)
        _audit(c, user, "Created school user", f"{full_name} ({role})")
    created = _public_user(new_user)
    created["permissions"] = sorted(requested_permissions)
    return {"ok": True, "id": uid, "user": created}


@router.put("/users/{uid}")
def update_user(uid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "Only authorized school administrators can change positions")
    requested_permissions = _requested_permissions(payload, user)
    permissions_changed = "permissions" in payload
    with core.db() as c:
        target = _user_row(c, user["school_id"], uid, active_only=False)
        role = str(payload.get("role") or target["role"])
        if role not in ROLE_LABELS:
            raise HTTPException(400, "Unknown school position")
        if role != target["role"] and not _can_grant_permissions(user):
            raise HTTPException(403, "Only the school administrator or principal can change school positions")
        if role == "school_admin" and user["role"] != "school_admin":
            raise HTTPException(403, "Only the school administrator can change a school administrator position")
        if target["role"] == "school_admin" and user["role"] != "school_admin":
            raise HTTPException(403, "Only the school administrator can change a school administrator account")
        if role in {"student", *PARENT_ROLES} and requested_permissions:
            raise HTTPException(400, "Students and parents cannot be granted staff permissions")
        if (_is_privileged_position(role) or _is_privileged_position(target["role"])) and not _can_grant_permissions(user):
            raise HTTPException(403, "Only the school administrator or principal can change this privileged position")
        requested_email = str(payload.get("email", target["email"] or "")).strip()[:160]
        if requested_email != (target["email"] or "") and not _can_grant_permissions(user):
            raise HTTPException(403, "Only the school administrator or principal can change recovery email addresses")
        if "active" in payload and not isinstance(payload["active"], bool):
            raise HTTPException(400, "active must be a boolean")
        active = 1 if payload.get("active", bool(target["active"])) else 0
        role_changed = role != target["role"]
        requested_class_id = None
        if payload.get("class_id"):
            try:
                requested_class_id = int(payload["class_id"])
            except (TypeError, ValueError):
                raise HTTPException(400, "Choose a valid class")
        previous_class = c.execute(
            "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1 ORDER BY id LIMIT 1",
            (user["school_id"], uid),
        ).fetchone()
        previous_assignment = c.execute(
            "SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1 ORDER BY id LIMIT 1",
            (user["school_id"], uid),
        ).fetchone()
        if role == "student" and (role_changed or requested_class_id is not None):
            if requested_class_id is None and previous_class:
                requested_class_id = previous_class[0]
            if requested_class_id is None:
                raise HTTPException(400, "Choose a class for this student")
            _class_row(c, user["school_id"], requested_class_id)
            if not _can_enroll_in_class(c, user, requested_class_id):
                raise HTTPException(403, "You cannot allocate this student to that class")
        elif requested_class_id is not None:
            if role in PARENT_ROLES:
                raise HTTPException(400, "Parent accounts do not belong to a class")
            if not _is_teaching_staff(role):
                raise HTTPException(400, "Choose a staff member as the teacher")
            _class_row(c, user["school_id"], requested_class_id)
            if not _can_manage_class_admin(user):
                raise HTTPException(403, "You cannot allocate this staff member to a class")
        if role == "class_teacher" and role_changed and requested_class_id is None:
            if not previous_assignment:
                raise HTTPException(400, "Choose a class for this class teacher")
            requested_class_id = previous_assignment[0]
            _class_row(c, user["school_id"], requested_class_id)
        old_permissions = {r[0] for r in c.execute(
            "SELECT permission FROM sh_user_permissions WHERE school_id=? AND user_id=?", (user["school_id"], uid),
        )}
        if role == "custom" and not str(payload.get("position") or target["position"] or "").strip():
            raise HTTPException(400, "Give the custom position a display title")
        if target["role"] == "school_admin" and (role != "school_admin" or not active):
            admins = c.execute("SELECT COUNT(*) FROM sh_users WHERE school_id=? AND role='school_admin' AND active=1", (user["school_id"],)).fetchone()[0]
            if admins <= 1:
                raise HTTPException(400, "Keep at least one active school administrator")
        c.execute(
            "UPDATE sh_users SET full_name=?,email=?,role=?,position=?,active=? WHERE id=?",
            (str(payload.get("full_name") or target["full_name"])[:120], requested_email, role,
             str(payload.get("position") or ROLE_LABELS[role])[:120], active, uid),
        )
        if permissions_changed:
            _set_permissions(c, user["school_id"], uid, requested_permissions, user)
        elif role != target["role"]:
            # A role change is a new authorization context.  Do not carry a
            # custom manager's old grants into the new role.
            _set_permissions(c, user["school_id"], uid, set(), user)
        if role != target["role"] or not active or (permissions_changed and old_permissions != requested_permissions):
            c.execute("DELETE FROM sh_sessions WHERE user_id=?", (uid,))
        if role != target["role"]:
            # Historical rows remain for reports, but obsolete access allocations do not.
            c.execute("UPDATE sh_enrollments SET active=0 WHERE school_id=? AND student_id=?", (user["school_id"], uid))
            c.execute("UPDATE sh_teacher_assignments SET active=0 WHERE school_id=? AND teacher_id=?", (user["school_id"], uid))
            c.execute("UPDATE sh_classes SET class_teacher_id=NULL WHERE school_id=? AND class_teacher_id=?", (user["school_id"], uid))
        if target["role"] == "class_teacher" and (role != "class_teacher" or not active):
            for row in c.execute("SELECT id FROM sh_classes WHERE school_id=? AND class_teacher_id=?", (user["school_id"], uid)):
                _set_class_teacher(c, row[0], None)
        if active and role == "student" and (role_changed or requested_class_id is not None):
            # A role change into a student must leave exactly one active class
            # allocation; historical enrollment rows remain available for audit.
            c.execute("UPDATE sh_enrollments SET active=0 WHERE school_id=? AND student_id=?", (user["school_id"], uid))
            c.execute(
                """INSERT INTO sh_enrollments(school_id,class_id,student_id,active,created_at) VALUES(?,?,?,1,?)
                   ON CONFLICT(class_id,student_id) DO UPDATE SET active=1""",
                (user["school_id"], requested_class_id, uid, core.now_iso()),
            )
        if active and requested_class_id is not None and role not in {"student", *PARENT_ROLES}:
            assignment = c.execute(
                "SELECT id FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND teacher_id=? ORDER BY id DESC LIMIT 1",
                (user["school_id"], requested_class_id, uid),
            ).fetchone()
            if assignment:
                c.execute("UPDATE sh_teacher_assignments SET active=1 WHERE id=?", (assignment[0],))
            else:
                c.execute(
                    """INSERT INTO sh_teacher_assignments(school_id,class_id,teacher_id,subject,is_class_teacher,active,created_at)
                       VALUES(?,?,?,?,?,1,?)""",
                    (user["school_id"], requested_class_id, uid, str(payload.get("subject") or "General")[:100],
                     1 if role == "class_teacher" else 0, core.now_iso()),
                )
            if role == "class_teacher":
                _set_class_teacher(c, requested_class_id, uid)
        updated_user = _user_by_id(c, uid, user["school_id"])
        already_synced = c.execute(
            "SELECT 1 FROM sh_aurascan_people WHERE user_id=? AND school_id=?",
            (uid, user["school_id"]),
        ).fetchone()
        if updated_user["role"] == "student" or already_synced:
            _sync_aura_person(c, updated_user, _user_class_name(c, updated_user))
        _audit(c, user, "Changed school position", f"user #{uid}: {target['role']} → {role}; active={active}")
    return {"ok": True}


@router.post("/users/{uid}/recovery-link")
def administrator_recovery_link(uid: int, request: Request, user=Depends(school_user)):
    if not _can_grant_permissions(user):
        raise HTTPException(403, "Only the school administrator or principal can issue recovery links")
    with core.db() as c:
        target = _user_row(c, user["school_id"], uid, active_only=False)
        if target["role"] == "school_admin" and user["role"] != "school_admin":
            raise HTTPException(403, "Only the school administrator can issue a recovery link for a school administrator")
        if not target["active"]:
            raise HTTPException(400, "Reactivate the account before issuing a recovery link")
        raw = _issue_password_reset(c, user["school_id"], uid, user["id"])
        url = _recovery_url(request, raw)
        _audit(c, user, "Issued administrator recovery link", f"user #{uid}; token not stored or logged")
    return {"ok": True, "recovery_url": url, "expires_in": 3600}


@router.post("/classes")
def create_class(payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_class_admin(user):
        raise HTTPException(403, "You do not have permission to create classes")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Class name is required")
    teacher_id = payload.get("class_teacher_id") or payload.get("teacher_id")
    with core.db() as c:
        if teacher_id:
            teacher = _user_row(c, user["school_id"], int(teacher_id))
            if not _is_teaching_staff(teacher["role"]):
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
    if not _can_manage_class_admin(user):
        raise HTTPException(403, "You cannot change this class")
    with core.db() as c:
        old = _class_row(c, user["school_id"], cid)
        name = str(payload.get("name") or old["name"]).strip()
        teacher_id = payload.get("class_teacher_id", old["class_teacher_id"])
        if teacher_id:
            teacher = _user_row(c, user["school_id"], int(teacher_id))
            if not _is_teaching_staff(teacher["role"]):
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
    if not _can_manage_class_admin(user):
        raise HTTPException(403, "You cannot assign teachers")
    with core.db() as c:
        _class_row(c, user["school_id"], cid)
        teacher = _user_row(c, user["school_id"], int(payload.get("teacher_id")))
        if not _is_teaching_staff(teacher["role"]):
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
        if not _can_enroll_in_class(c, user, cid):
            raise HTTPException(403, "You can only enrol students in classes you manage")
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


# --------------------------------------------------------------------- school settings
@router.get("/settings")
def get_school_settings(user=Depends(school_user)):
    with core.db() as c:
        row = c.execute("SELECT * FROM sh_school_settings WHERE school_id=?", (user["school_id"],)).fetchone()
        settings = dict(row) if row else {
            "school_id": user["school_id"], "brand_name": user["school_name"], "logo_url": "",
            "primary_color": "#4f46e5", "academic_year": "", "current_term": "", "timezone": "Africa/Nairobi",
        }
        subjects = [dict(r) for r in c.execute(
            "SELECT * FROM sh_subjects WHERE school_id=? ORDER BY name", (user["school_id"],),
        )]
        terms = [dict(r) for r in c.execute(
            "SELECT * FROM sh_terms WHERE school_id=? ORDER BY academic_year DESC,id DESC", (user["school_id"],),
        )]
        return {"settings": settings, "subjects": subjects, "terms": terms}


@router.put("/settings")
def update_school_settings(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_settings"):
        raise HTTPException(403, "Only school leadership can change school settings")
    color = str(payload.get("primary_color") or "#4f46e5")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise HTTPException(400, "Primary color must be a six-digit hex color")
    logo_url = str(payload.get("logo_url") or "").strip()
    if logo_url and not (logo_url.startswith("/") or logo_url.startswith("https://")):
        raise HTTPException(400, "Logo must be a same-origin path or an HTTPS URL")
    values = {
        "brand_name": str(payload.get("brand_name") or user["school_name"]).strip()[:120],
        "logo_url": logo_url[:500], "primary_color": color,
        "academic_year": str(payload.get("academic_year") or "").strip()[:40],
        "current_term": str(payload.get("current_term") or "").strip()[:120],
        "timezone": str(payload.get("timezone") or "Africa/Nairobi").strip()[:80],
    }
    if not values["brand_name"]:
        raise HTTPException(400, "School name is required")
    with core.db() as c:
        c.execute(
            """INSERT INTO sh_school_settings(school_id,brand_name,logo_url,primary_color,academic_year,current_term,timezone,updated_at,updated_by)
               VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(school_id) DO UPDATE SET
               brand_name=excluded.brand_name,logo_url=excluded.logo_url,primary_color=excluded.primary_color,
               academic_year=excluded.academic_year,current_term=excluded.current_term,timezone=excluded.timezone,
               updated_at=excluded.updated_at,updated_by=excluded.updated_by""",
            (user["school_id"], values["brand_name"], values["logo_url"], color, values["academic_year"],
             values["current_term"], values["timezone"], core.now_iso(), user["id"]),
        )
        _audit(c, user, "Updated school settings", values["academic_year"] or values["brand_name"])
    return {"ok": True, **values}


@router.post("/subjects")
def create_subject(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_settings"):
        raise HTTPException(403, "Only school leadership can manage subjects")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "Subject name is required")
    class_id = int(payload["class_id"]) if payload.get("class_id") else None
    with core.db() as c:
        if class_id:
            _class_row(c, user["school_id"], class_id)
        duplicate = c.execute(
            "SELECT id FROM sh_subjects WHERE school_id=? AND name=? COLLATE NOCASE AND class_id IS ?",
            (user["school_id"], name[:100], class_id),
        ).fetchone()
        if duplicate:
            raise HTTPException(400, "That subject already exists for this class")
        sid = c.execute(
            "INSERT INTO sh_subjects(school_id,name,class_id,active,created_at) VALUES(?,?,?,1,?)",
            (user["school_id"], name[:100], class_id, core.now_iso()),
        ).lastrowid
        _audit(c, user, "Created subject", name)
    return {"ok": True, "id": sid}


@router.put("/subjects/{sid}")
def update_subject(sid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_settings"):
        raise HTTPException(403, "Only school leadership can manage subjects")
    with core.db() as c:
        subject = c.execute("SELECT * FROM sh_subjects WHERE id=? AND school_id=?", (sid, user["school_id"])).fetchone()
        if not subject:
            raise HTTPException(404, "Subject not found")
        name = str(payload.get("name") or subject["name"]).strip()
        class_id = int(payload["class_id"]) if payload.get("class_id") else (subject["class_id"] if "class_id" not in payload else None)
        active = 1 if payload.get("active", subject["active"]) else 0
        if not name or (class_id and not _class_row(c, user["school_id"], class_id)):
            raise HTTPException(400, "Invalid subject")
        c.execute("UPDATE sh_subjects SET name=?,class_id=?,active=? WHERE id=?", (name[:100], class_id, active, sid))
        _audit(c, user, "Updated subject", name)
    return {"ok": True}


@router.post("/terms")
def create_term(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_settings"):
        raise HTTPException(403, "Only school leadership can manage terms")
    name = str(payload.get("name") or "").strip()
    year = str(payload.get("academic_year") or "").strip()
    start, end = str(payload.get("start_date") or ""), str(payload.get("end_date") or "")
    if not name or not year or (start and end and end < start):
        raise HTTPException(400, "Enter a term name, academic year and valid dates")
    with core.db() as c:
        tid = c.execute(
            "INSERT INTO sh_terms(school_id,name,academic_year,start_date,end_date,active,created_at) VALUES(?,?,?,?,?,1,?)",
            (user["school_id"], name[:120], year[:40], start[:10], end[:10], core.now_iso()),
        ).lastrowid
        _audit(c, user, "Created academic term", f"{name} ({year})")
    return {"ok": True, "id": tid}


@router.put("/terms/{tid}")
def update_term(tid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_settings"):
        raise HTTPException(403, "Only school leadership can manage terms")
    with core.db() as c:
        term = c.execute("SELECT * FROM sh_terms WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not term:
            raise HTTPException(404, "Term not found")
        name = str(payload.get("name") or term["name"]).strip()
        year = str(payload.get("academic_year") or term["academic_year"]).strip()
        start = str(payload.get("start_date", term["start_date"]) or "")
        end = str(payload.get("end_date", term["end_date"]) or "")
        active = 1 if payload.get("active", term["active"]) else 0
        if not name or not year or (start and end and end < start):
            raise HTTPException(400, "Invalid term")
        c.execute("UPDATE sh_terms SET name=?,academic_year=?,start_date=?,end_date=?,active=? WHERE id=?",
                  (name[:120], year[:40], start[:10], end[:10], active, tid))
        _audit(c, user, "Updated academic term", name)
    return {"ok": True}


# --------------------------------------------------------------------- parents and guardians
@router.post("/parents/{parent_id}/links")
def link_parent_children(parent_id: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "Only authorized school administrators can link parents to students")
    raw_ids = payload.get("student_ids") or []
    if not isinstance(raw_ids, list) or not raw_ids:
        raise HTTPException(400, "Choose at least one student")
    relationship = str(payload.get("relationship") or "Parent/Guardian").strip()[:120] or "Parent/Guardian"
    with core.db() as c:
        parent = _user_row(c, user["school_id"], parent_id, active_only=False)
        if parent["role"] not in PARENT_ROLES:
            raise HTTPException(400, "Choose a parent or guardian account")
        linked = []
        for raw_id in raw_ids:
            try:
                student_id = int(raw_id)
            except (TypeError, ValueError):
                raise HTTPException(400, "Invalid student ID")
            student = _user_row(c, user["school_id"], student_id)
            if student["role"] != "student":
                raise HTTPException(400, "Choose a student account")
            c.execute(
                """INSERT INTO sh_parent_links(school_id,parent_id,student_id,relationship,active,created_at)
                   VALUES(?,?,?,?,1,?) ON CONFLICT(parent_id,student_id) DO UPDATE SET
                   active=1,relationship=excluded.relationship""",
                (user["school_id"], parent_id, student_id, relationship, core.now_iso()),
            )
            linked.append(student_id)
        _notify(c, user["school_id"], [parent_id], "School account linked", f"{len(linked)} student record(s) are now available to you.", "/student")
        _audit(c, user, "Linked parent to students", f"parent #{parent_id}: {linked}")
    return {"ok": True, "linked": linked}


@router.delete("/parents/{parent_id}/links/{student_id}")
def unlink_parent_child(parent_id: int, student_id: int, user=Depends(school_user)):
    if not _can_manage_users(user):
        raise HTTPException(403, "Only authorized school administrators can unlink parents")
    with core.db() as c:
        _user_row(c, user["school_id"], parent_id, active_only=False)
        _user_row(c, user["school_id"], student_id, active_only=False)
        cur = c.execute(
            "UPDATE sh_parent_links SET active=0 WHERE school_id=? AND parent_id=? AND student_id=?",
            (user["school_id"], parent_id, student_id),
        )
        if not cur.rowcount:
            raise HTTPException(404, "Parent link not found")
        _audit(c, user, "Unlinked parent from student", f"parent #{parent_id}, student #{student_id}")
    return {"ok": True}


# --------------------------------------------------------------------- timetables
@router.post("/timetables")
def create_timetable(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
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
        conflicts = _timetable_conflicts(c, user["school_id"], entries, tid)
        _audit(c, user, "Created timetable draft", f"{name}; conflicts={len(conflicts)}")
    return {"ok": True, "id": tid, "conflicts": conflicts}


@router.put("/timetables/{tid}")
def update_timetable(tid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
        raise HTTPException(403, "You cannot manage timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        if t["status"] != "draft":
            raise HTTPException(400, "Create a new draft to change a published timetable")
        entries = _validate_entries(c, user["school_id"], payload.get("entries") or [])
        conflicts = _timetable_conflicts(c, user["school_id"], entries, tid)
        c.execute("DELETE FROM sh_timetable_entries WHERE timetable_id=?", (tid,))
        for e in entries:
            c.execute(
                """INSERT INTO sh_timetable_entries(school_id,timetable_id,class_id,teacher_id,subject,weekday,start,end,room,class_teacher)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (user["school_id"], tid, e["class_id"], e["teacher_id"], e["subject"], e["weekday"], e["start"], e["end"], e["room"], e["class_teacher"]),
            )
        c.execute("UPDATE sh_timetables SET name=? WHERE id=?", (str(payload.get("name") or t["name"])[:120], tid))
    return {"ok": True, "conflicts": conflicts}


@router.post("/timetables/{tid}/publish")
def publish_timetable(tid: int, payload: dict = Body(default={}), user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
        raise HTTPException(403, "You cannot publish timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        if t["status"] not in {"draft", "published"}:
            raise HTTPException(400, "Historical timetables cannot be republished; create a new draft")
        entries = [dict(r) for r in c.execute("SELECT * FROM sh_timetable_entries WHERE timetable_id=?", (tid,))]
        internal = _timetable_conflicts(c, user["school_id"], entries, tid)
        if internal:
            raise HTTPException(409, "Resolve timetable conflicts before publishing", )
        current = c.execute(
            "SELECT id FROM sh_timetables WHERE school_id=? AND status='published'", (user["school_id"],),
        ).fetchall()
        current_ids = {int(r[0]) for r in current}
        # Only the timetable being published is excluded.  Excluding every
        # published timetable here would hide the very conflicts this check is
        # meant to find.  Replacement is explicit; an ordinary publish cannot
        # silently archive a conflicting published schedule.
        external = _timetable_conflicts(
            c, user["school_id"], entries, tid, include_published=True, exclude_timetable_ids={tid},
        )
        replace_requested = payload.get("replace_published", False)
        if not isinstance(replace_requested, bool):
            raise HTTPException(400, "replace_published must be a boolean")
        if external and not replace_requested:
            raise HTTPException(409, "Another published timetable has conflicting allocations; unpublish it or explicitly replace it")
        replaced_ids = sorted(current_ids - {tid}) if replace_requested else []
        c.execute("UPDATE sh_timetables SET status='archived' WHERE school_id=? AND status='published' AND id<>?", (user["school_id"], tid))
        c.execute("UPDATE sh_timetables SET status='published',published_at=? WHERE id=?", (core.now_iso(), tid))
        affected = set()
        for e in entries:
            affected.add(e["teacher_id"])
            affected.update(r[0] for r in c.execute(
                "SELECT student_id FROM sh_enrollments WHERE school_id=? AND class_id=? AND active=1", (user["school_id"], e["class_id"]),
            ))
            affected.update(r[0] for r in c.execute(
                "SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id IN (SELECT student_id FROM sh_enrollments WHERE school_id=? AND class_id=? AND active=1)",
                (user["school_id"], user["school_id"], e["class_id"]),
            ))
            if e["class_teacher"]:
                _set_class_teacher(c, e["class_id"], e["teacher_id"])
        for uid in affected:
            recipient = _user_row(c, user["school_id"], uid)
            _notify(c, user["school_id"], [uid], "Timetable updated", f"{t['name']} is now published.",
                    "/student" if recipient["role"] in {"student", *PARENT_ROLES} else "/teacher")
        _audit(c, user, "Published timetable", t["name"])
    return {"ok": True, "affected_users": len(affected), "conflicts": [], "replaced_timetable_ids": replaced_ids}


@router.post("/timetables/{tid}/unpublish")
def unpublish_timetable(tid: int, user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
        raise HTTPException(403, "You cannot unpublish timetables")
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        if not t:
            raise HTTPException(404, "Timetable not found")
        if t["status"] != "published":
            raise HTTPException(400, "Only a published timetable can be unpublished")
        # Keep published_at as the historical publication timestamp.  Clearing
        # it would erase the audit trail when a schedule is withdrawn.
        c.execute("UPDATE sh_timetables SET status='unpublished' WHERE id=?", (tid,))
        _audit(c, user, "Unpublished timetable", t["name"])
    return {"ok": True}


@router.post("/timetables/{tid}/entries/{entry_id}/substitute")
def substitute_timetable_teacher(tid: int, entry_id: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
        raise HTTPException(403, "You cannot change teacher allocations")
    try:
        new_teacher_id = int(payload.get("new_teacher_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid replacement teacher")
    reason = str(payload.get("reason") or "Teacher substitution").strip()[:500]
    with core.db() as c:
        t = c.execute("SELECT * FROM sh_timetables WHERE id=? AND school_id=?", (tid, user["school_id"])).fetchone()
        entry = c.execute("SELECT * FROM sh_timetable_entries WHERE id=? AND timetable_id=? AND school_id=?",
                          (entry_id, tid, user["school_id"])).fetchone()
        if not t or not entry:
            raise HTTPException(404, "Timetable entry not found")
        if t["status"] not in {"draft", "published"}:
            raise HTTPException(400, "Historical timetables cannot be edited; create a new draft")
        teacher = _user_row(c, user["school_id"], new_teacher_id)
        if not _is_teaching_staff(teacher["role"]):
            raise HTTPException(400, "Choose an active staff member")

        if t["status"] == "published":
            # Never rewrite a published snapshot.  Copy it to a draft, apply the
            # substitution there, and let the normal publish workflow review and
            # publish the revision.
            source_entries = [dict(r) for r in c.execute(
                "SELECT * FROM sh_timetable_entries WHERE timetable_id=? ORDER BY id", (tid,),
            )]
            draft_id = c.execute(
                "INSERT INTO sh_timetables(school_id,name,created_by,created_at) VALUES(?,?,?,?)",
                (user["school_id"], f"{t['name']} · revision"[:120], user["id"], core.now_iso()),
            ).lastrowid
            copied = []
            draft_entry_id = None
            for source in source_entries:
                replacement = new_teacher_id if source["id"] == entry_id else source["teacher_id"]
                new_id = c.execute(
                    """INSERT INTO sh_timetable_entries(school_id,timetable_id,class_id,teacher_id,subject,weekday,start,end,room,class_teacher)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (user["school_id"], draft_id, source["class_id"], replacement, source["subject"], source["weekday"],
                     source["start"], source["end"], source["room"], source["class_teacher"]),
                ).lastrowid
                copied.append({**source, "id": new_id, "teacher_id": replacement})
                if source["id"] == entry_id:
                    draft_entry_id = new_id
            conflicts = _timetable_conflicts(c, user["school_id"], copied, draft_id)
            if any(x["kind"] == "teacher" and draft_entry_id in x["entry_ids"] for x in conflicts):
                raise HTTPException(409, "The replacement teacher already has an overlapping lesson")
            published_clashes = _timetable_conflicts(
                c, user["school_id"], copied, draft_id, include_published=True,
                exclude_timetable_ids={tid, draft_id},
            )
            if any(x["kind"] == "teacher" and draft_entry_id in x["entry_ids"] for x in published_clashes):
                raise HTTPException(409, "The replacement teacher has a conflicting published lesson")
            c.execute(
                """INSERT INTO sh_timetable_substitutions(school_id,timetable_id,entry_id,old_teacher_id,new_teacher_id,reason,created_by,created_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (user["school_id"], draft_id, draft_entry_id, entry["teacher_id"], new_teacher_id, reason, user["id"], core.now_iso()),
            )
            _audit(c, user, "Created timetable revision", f"published #{tid} → draft #{draft_id}; entry #{entry_id}")
            return {"ok": True, "status": "draft", "draft_id": draft_id, "entry_id": draft_entry_id,
                    "conflicts": conflicts, "message": "Published timetable preserved; revision saved as a draft."}

        updated = dict(entry)
        updated["teacher_id"] = new_teacher_id
        others = [dict(r) for r in c.execute(
            "SELECT * FROM sh_timetable_entries WHERE timetable_id=? AND id<>?", (tid, entry_id),
        )]
        clashes = [x for x in _timetable_conflicts(c, user["school_id"], [updated, *others], tid)
                   if x["kind"] == "teacher" and entry_id in x["entry_ids"]]
        if clashes:
            raise HTTPException(409, "The replacement teacher already has an overlapping lesson")
        published_clashes = _timetable_conflicts(c, user["school_id"], [updated], tid,
                                                  include_published=True, exclude_timetable_ids={tid})
        if any(x["kind"] == "teacher" for x in published_clashes):
            raise HTTPException(409, "The replacement teacher has a conflicting published lesson")
        c.execute("UPDATE sh_timetable_entries SET teacher_id=? WHERE id=? AND school_id=?", (new_teacher_id, entry_id, user["school_id"]))
        c.execute(
            """INSERT INTO sh_timetable_substitutions(school_id,timetable_id,entry_id,old_teacher_id,new_teacher_id,reason,created_by,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (user["school_id"], tid, entry_id, entry["teacher_id"], new_teacher_id, reason, user["id"], core.now_iso()),
        )
        # Draft changes are not student-facing until the draft is published.
        _notify(c, user["school_id"], {entry["teacher_id"], new_teacher_id},
                "Draft teacher substitution", f"{entry['subject']}: {reason}", "/teacher")
        _audit(c, user, "Substituted timetable teacher", f"entry #{entry_id}: {entry['teacher_id']} → {new_teacher_id}")
    return {"ok": True, "status": "draft"}


@router.delete("/timetables/{tid}")
def delete_timetable(tid: int, user=Depends(school_user)):
    if not _has_permission(user, "manage_timetable"):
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
    try:
        class_id = int(payload.get("class_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid class")
    with core.db() as c:
        _class_row(c, user["school_id"], class_id)
        if not _can_manage_class(c, user, class_id):
            raise HTTPException(403, "You can only assign work in your assigned classes")
        title = str(payload.get("title") or "").strip()
        if not title:
            raise HTTPException(400, "Assignment title is required")
        try:
            max_points = float(payload.get("max_points") or 100)
            if not (0 < max_points <= 100000) or max_points != max_points or max_points in {float("inf"), float("-inf")}:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(400, "Maximum points must be a positive number")
        due_date = str(payload.get("due_date") or "").strip()
        if len(due_date) > 40:
            raise HTTPException(400, "Use a valid assignment deadline")
        if due_date:
            try:
                datetime.fromisoformat(due_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(400, "Use a valid assignment deadline")
        aid = c.execute(
            """INSERT INTO sh_assignments(school_id,class_id,teacher_id,subject,title,description,due_date,max_points,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (user["school_id"], class_id, user["id"], str(payload.get("subject") or "General")[:100], title[:160],
             str(payload.get("description") or "")[:5000], due_date,
             max_points, core.now_iso()),
        ).lastrowid
        students = _student_and_parent_ids(c, user["school_id"], class_id)
        _notify(c, user["school_id"], students, "New assignment: " + title, due_date, "/student")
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
        title = str(payload.get("title") or a["title"]).strip()
        if not title:
            raise HTTPException(400, "Assignment title is required")
        try:
            max_points = float(payload.get("max_points", a["max_points"]))
            if not (0 < max_points <= 100000) or max_points != max_points or max_points in {float("inf"), float("-inf")}:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(400, "Maximum points must be a positive number")
        due_date = str(payload.get("due_date", a["due_date"]) or "").strip()
        if len(due_date) > 40:
            raise HTTPException(400, "Use a valid assignment deadline")
        if due_date:
            try:
                datetime.fromisoformat(due_date.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(400, "Use a valid assignment deadline")
        c.execute(
            "UPDATE sh_assignments SET title=?,description=?,due_date=?,max_points=? WHERE id=? AND school_id=?",
            (title[:160], str(payload.get("description", a["description"]) or "")[:5000], due_date, max_points, aid, user["school_id"]),
        )
        _audit(c, user, "Updated assignment", f"assignment #{aid}")
    return {"ok": True}


@router.post("/submissions")
def create_submission(payload: dict = Body(...), user=Depends(school_user)):
    if user["role"] != "student":
        raise HTTPException(403, "Only students can submit work")
    try:
        aid = int(payload.get("assignment_id") or 0)
    except (TypeError, ValueError):
        raise HTTPException(400, "Choose a valid assignment")
    content = str(payload.get("content") or "")
    if len(content) > 10000:
        raise HTTPException(400, "Submission text is too long")
    file_name = Path(str(payload.get("file_name") or "")).name[:180]
    file_b64 = str(payload.get("file_base64") or "")
    if file_b64.startswith("data:"):
        if "," not in file_b64:
            raise HTTPException(400, "The uploaded file could not be read")
        file_b64 = file_b64.split(",", 1)[1]
    new_file = None
    try:
        with core.db() as c:
            a = c.execute("SELECT * FROM sh_assignments WHERE id=? AND school_id=?", (aid, user["school_id"])).fetchone()
            if not a:
                raise HTTPException(404, "Assignment not found")
            _class_row(c, user["school_id"], a["class_id"])
            if not _enrolled(c, user["school_id"], a["class_id"], user["id"]):
                raise HTTPException(403, "You are not enrolled in this assignment's class")
            old = c.execute(
                "SELECT * FROM sh_submissions WHERE school_id=? AND assignment_id=? AND student_id=?",
                (user["school_id"], aid, user["id"]),
            ).fetchone()
            if not content.strip() and not file_b64 and not (old and old["file_path"] and not payload.get("remove_file")):
                raise HTTPException(400, "Write something or attach a project file")
            stored, content_type, size = "", "", 0
            if file_b64:
                ext = Path(file_name).suffix.lower()
                if not file_name or ext not in ALLOWED_FILE_EXT:
                    raise HTTPException(400, "This file type is not allowed")
                try:
                    raw = base64.b64decode(file_b64, validate=True)
                except Exception:
                    raise HTTPException(400, "The uploaded file could not be read")
                if not raw or len(raw) > MAX_UPLOAD:
                    raise HTTPException(400 if not raw else 413, "Files must be between 1 byte and 8 MB")
                from app import learn_live_core as ll  # lazy: learn_live_core imports this module
                size = len(raw)
                # Encrypt-before-validation: the sealed bytes are the only thing
                # that ever touches disk (quarantine landing), then validation
                # runs on the in-memory copy.  A file that fails validation is
                # deleted by the outer cleanup below; plaintext is never written.
                stored = f"{user['school_id']}-{secrets.token_hex(16)}{ext}.enc"
                path = UPLOAD_DIR / stored
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                # Register the file for cleanup BEFORE any write can fail, so a
                # seal/validation error never leaves an orphan in quarantine.
                new_file = path
                with os.fdopen(fd, "wb") as handle:
                    handle.write(ll.seal(raw))
                content_type = _safe_upload(raw, ext, str(payload.get("content_type") or ""))
            if old:
                # The latest version already represents the previous submitted
                # state.  Refresh its grade snapshot (if needed), rather than
                # inserting a duplicate version on every resubmission.
                latest = c.execute(
                    "SELECT id FROM sh_submission_versions WHERE submission_id=? ORDER BY version DESC LIMIT 1",
                    (old["id"],),
                ).fetchone()
                if not latest:
                    c.execute(
                        """INSERT INTO sh_submission_versions(submission_id,school_id,version,content,file_name,file_path,content_type,file_size,status,grade,feedback,graded_at,late,submitted_at,created_at,attachment_status)
                           VALUES(?,?,1,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (old["id"], user["school_id"], old["content"], old["file_name"], old["file_path"], old["content_type"], old["file_size"], old["status"], old["grade"], old["feedback"], old["graded_at"], old["late"], old["submitted_at"], core.now_iso(), _attachment_status_of(old)),
                    )
                else:
                    c.execute(
                        """UPDATE sh_submission_versions SET content=?,file_name=?,file_path=?,content_type=?,file_size=?,status=?,grade=?,feedback=?,graded_at=?,late=?,submitted_at=?,attachment_status=?
                           WHERE id=?""",
                        (old["content"], old["file_name"], old["file_path"], old["content_type"], old["file_size"], old["status"], old["grade"], old["feedback"], old["graded_at"], old["late"], old["submitted_at"], _attachment_status_of(old), latest["id"]),
                    )
                if file_b64 or payload.get("remove_file"):
                    # A still-pending file that is replaced or removed is
                    # superseded: purge its sealed bytes and mark every version
                    # that references it SUPERSEDED (never downloadable again).
                    # Approved/legacy files are kept so version history stays
                    # downloadable exactly as before.
                    if _attachment_status_of(old) == "PENDING_REVIEW" and old["file_path"]:
                        stale = (UPLOAD_DIR / Path(old["file_path"]).name).resolve()
                        if UPLOAD_DIR.resolve() in stale.parents and stale.is_file():
                            try:
                                stale.unlink()
                            except OSError:
                                pass
                        c.execute(
                            """UPDATE sh_submission_versions SET attachment_status='SUPERSEDED'
                               WHERE submission_id=? AND school_id=? AND attachment_status='PENDING_REVIEW'""",
                            (old["id"], user["school_id"]),
                        )
                    stored, content_type = (stored, content_type) if file_b64 else ("", "")
                    size = size if file_b64 else 0
                    new_attachment_status = "PENDING_REVIEW" if file_b64 else ""
                else:
                    stored, content_type, size = old["file_path"], old["content_type"], old["file_size"]
                    new_attachment_status = _attachment_status_of(old)
                now = core.now_iso()
                late = 1 if _submission_is_late(a, now) else 0
                status = "late_submitted" if late else "submitted"
                c.execute(
                    """UPDATE sh_submissions SET content=?,file_name=?,file_path=?,content_type=?,file_size=?,status=?,late=?,attachment_status=?,
                       grade=NULL,feedback='',submitted_at=?,graded_at=NULL,graded_by=NULL WHERE id=? AND school_id=?""",
                    (content[:10000], file_name[:180] if file_b64 or payload.get("remove_file") else old["file_name"], stored, content_type, size, status, late, new_attachment_status, now, old["id"], user["school_id"]),
                )
                sid = old["id"]
            else:
                now = core.now_iso()
                late = 1 if _submission_is_late(a, now) else 0
                status = "late_submitted" if late else "submitted"
                new_attachment_status = "PENDING_REVIEW" if file_b64 else ""
                sid = c.execute(
                    """INSERT INTO sh_submissions(school_id,assignment_id,student_id,content,file_name,file_path,content_type,file_size,status,late,submitted_at,attachment_status)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (user["school_id"], aid, user["id"], content[:10000], file_name if file_b64 else "", stored, content_type, size, status, late, now, new_attachment_status),
                ).lastrowid
            current = c.execute("SELECT * FROM sh_submissions WHERE id=?", (sid,)).fetchone()
            version = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM sh_submission_versions WHERE submission_id=?", (sid,)).fetchone()[0]
            c.execute(
                """INSERT INTO sh_submission_versions(submission_id,school_id,version,content,file_name,file_path,content_type,file_size,status,grade,feedback,graded_at,late,submitted_at,created_at,attachment_status)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid, user["school_id"], version, current["content"], current["file_name"], current["file_path"], current["content_type"], current["file_size"], current["status"], current["grade"], current["feedback"], current["graded_at"], current["late"], current["submitted_at"], core.now_iso(), _attachment_status_of(current)),
            )
            teachers = {int(r[0]) for r in c.execute(
                """SELECT teacher_id FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND active=1
                   UNION SELECT class_teacher_id FROM sh_classes WHERE school_id=? AND id=? AND class_teacher_id IS NOT NULL""",
                (user["school_id"], a["class_id"], user["school_id"], a["class_id"]),
            )}
            if new_attachment_status != "PENDING_REVIEW":
                # Text-only (or file-unchanged) submit events notify immediately
                # exactly as before, now keyed for idempotency.  A submit event
                # that carries a NEW pending attachment defers its teacher
                # notification: the review endpoint sends it exactly once when
                # (and only when) the attachment is approved.
                _notify(c, user["school_id"], teachers, "New submission: " + a["title"], user["full_name"] + (" (late)" if late else ""), "/teacher", event_key=f"sh-submission:{sid}:v{version}:submitted")
            _audit(c, user, "Submitted assignment", f"assignment #{aid}, submission #{sid}, late={late}")
        return {"ok": True, "id": sid, "late": bool(late), "attachment_status": new_attachment_status}
    except Exception:
        if new_file:
            try: new_file.unlink()
            except OSError: pass
        raise


@router.put("/submissions/{sid}")
def grade_submission(sid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        s = _submission_access(c, user, sid)
        if not _can_manage_grading(c, user, s["class_id"]):
            raise HTTPException(403, "You cannot mark this submission")
        try:
            grade = float(payload.get("grade"))
            if not (0 <= grade <= float(s["max_points"] or 100)) or grade != grade or grade in {float("inf"), float("-inf")}:
                raise ValueError
        except (TypeError, ValueError):
            raise HTTPException(400, "Grade must be between zero and the assignment's maximum")
        feedback = str(payload.get("feedback") or "")[:5000]
        reason = str(payload.get("reason") or "Teacher review").strip()[:500]
        c.execute(
            """INSERT INTO sh_submission_grade_events(submission_id,school_id,old_grade,new_grade,old_feedback,new_feedback,edited_by,reason,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (sid, user["school_id"], s["grade"], grade, s["feedback"], feedback, user["id"], reason, core.now_iso()),
        )
        graded_at = core.now_iso()
        c.execute(
            "UPDATE sh_submissions SET grade=?,feedback=?,status='graded',graded_at=?,graded_by=? WHERE id=? AND school_id=?",
            (grade, feedback, graded_at, user["id"], sid, user["school_id"]),
        )
        # Keep the latest submitted-version snapshot in sync with the current
        # grade; the grade-events table retains every earlier value.
        c.execute(
            """UPDATE sh_submission_versions SET grade=?,feedback=?,status='graded',graded_at=?
               WHERE id=(SELECT id FROM sh_submission_versions WHERE submission_id=? ORDER BY version DESC LIMIT 1)""",
            (grade, feedback, graded_at, sid),
        )
        parent_ids = [r[0] for r in c.execute(
            "SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id=?", (user["school_id"], s["student_id"]),
        )]
        recipients = [s["student_id"], *parent_ids]
        _notify(c, user["school_id"], recipients, "Your work was graded: " + s["title"],
                f"Score: {grade:g} / {s['max_points'] or 100}", "/student")
        _audit(c, user, "Graded submission", f"submission #{sid}: {grade:g}")
    # Keep official feedback in LearnLive's separate encrypted academic-record
    # store.  This is not a shared knowledge document and never changes a grade.
    try:
        from app import learn_live_core as _learn_live_core
        recorded = _learn_live_core.record_school_hub_grade(
            user["school_id"], s["student_id"],
            {"id": s["assignment_id"], "title": s["title"], "class_id": s["class_id"], "subject": s["subject"]},
            grade, feedback, user["id"],
        )
        if not recorded:
            print("LearnLive academic feedback was not recorded: integration returned failure")
    except Exception as error:
        # Grading remains available if the optional learning store is offline;
        # the failure is visible to operators rather than silently claiming a
        # successful AI/academic-record integration.
        print(f"LearnLive academic feedback was not recorded: {error}")
    return {"ok": True, "grade": grade}


@router.post("/submissions/{sid}/attachment/review")
def review_submission_attachment(sid: int, payload: dict = Body(default={}), user=Depends(school_user)):
    """Approve or reject a pending submission attachment (strict quarantine).

    The guarded status UPDATE and the deferred notification share ONE
    transaction: the rowcount guard decides who wins a race, the UNIQUE
    event_key index is the second duplicate guard, and any failure (including a
    failed notification) rolls both back so the approval stays retryable.
    """
    decision = str(payload.get("decision") or "").lower()
    reason = str(payload.get("reason") or "").strip()
    if decision not in {"approve", "reject"}:
        raise HTTPException(400, "Choose approve or reject")
    if decision == "reject" and not reason:
        raise HTTPException(400, "A reason is required when rejecting a file")
    if user["role"] == "student" or user["role"] in PARENT_ROLES:
        raise HTTPException(403, "You cannot review attachments")
    with core.db() as c:
        s = _submission_access(c, user, sid)
        if not _can_manage_grading(c, user, s["class_id"]) and not _can_manage_all(user):
            raise HTTPException(403, "You cannot review attachments")
        if _attachment_status_of(s) != "PENDING_REVIEW":
            raise HTTPException(409, "This attachment is not awaiting review")
        version = c.execute(
            "SELECT COALESCE(MAX(version),0) AS v FROM sh_submission_versions WHERE submission_id=? AND school_id=?",
            (sid, user["school_id"]),
        ).fetchone()["v"]
        event_base = f"sh-submission:{sid}:v{version}"
        if decision == "approve":
            updated = c.execute(
                "UPDATE sh_submissions SET attachment_status='APPROVED' WHERE id=? AND school_id=? AND attachment_status='PENDING_REVIEW'",
                (sid, user["school_id"]),
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "This attachment is not awaiting review")
            c.execute(
                """UPDATE sh_submission_versions SET attachment_status='APPROVED'
                   WHERE submission_id=? AND school_id=? AND attachment_status='PENDING_REVIEW'""",
                (sid, user["school_id"]),
            )
            teachers = {int(r[0]) for r in c.execute(
                """SELECT teacher_id FROM sh_teacher_assignments WHERE school_id=? AND class_id=? AND active=1
                   UNION SELECT class_teacher_id FROM sh_classes WHERE school_id=? AND id=? AND class_teacher_id IS NOT NULL""",
                (user["school_id"], s["class_id"], user["school_id"], s["class_id"]),
            )}
            _notify(c, user["school_id"], teachers, "New submission: " + str(s["title"]),
                    user["full_name"] + " approved the attached file", "/teacher",
                    event_key=f"{event_base}:approved")
            _audit(c, user, "Approved submission attachment", f"submission #{sid} version {version}")
            status = "APPROVED"
        else:
            updated = c.execute(
                "UPDATE sh_submissions SET attachment_status='REJECTED' WHERE id=? AND school_id=? AND attachment_status='PENDING_REVIEW'",
                (sid, user["school_id"]),
            )
            if updated.rowcount != 1:
                raise HTTPException(409, "This attachment is not awaiting review")
            c.execute(
                """UPDATE sh_submission_versions SET attachment_status='REJECTED'
                   WHERE submission_id=? AND school_id=? AND attachment_status='PENDING_REVIEW'""",
                (sid, user["school_id"]),
            )
            # The deferred teacher notification is cancelled: it only ever
            # exists if the approve branch inserts it, and a rejection never
            # reaches that branch.
            _notify(c, user["school_id"], [s["student_id"]], "Submission file rejected",
                    str(s["title"]) + " — " + reason[:400], "/student",
                    event_key=f"{event_base}:rejected")
            _audit(c, user, "Rejected submission attachment", f"submission #{sid} version {version}: {reason[:200]}")
            status = "REJECTED"
    return {"ok": True, "attachment_status": status}


@router.get("/submissions/{sid}/file")
def submission_file(sid: int, user=Depends(school_user)):
    with core.db() as c:
        row = _submission_access(c, user, sid)
        _gate_attachment_download(c, user, row, _attachment_status_of(row))
        return _submission_file_response(row)


@router.get("/submissions/{sid}/versions")
def submission_versions(sid: int, user=Depends(school_user)):
    with core.db() as c:
        _submission_access(c, user, sid)
        rows = c.execute(
            """SELECT * FROM sh_submission_versions WHERE submission_id=? AND school_id=?
               ORDER BY version""", (sid, user["school_id"]),
        ).fetchall()
        versions = []
        for row in rows:
            item = dict(row)
            item.pop("file_path", None)
            item["has_file"] = bool(row["file_path"])
            versions.append(item)
        return versions


@router.get("/submissions/{sid}/versions/{version}/file")
def submission_version_file(sid: int, version: int, user=Depends(school_user)):
    with core.db() as c:
        base = _submission_access(c, user, sid)
        row = c.execute(
            """SELECT * FROM sh_submission_versions WHERE submission_id=? AND school_id=? AND version=?""",
            (sid, user["school_id"], version),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Submission version not found")
        _gate_attachment_download(c, user, base, _attachment_status_of(row))
        return _submission_file_response(row)


@router.get("/submissions/{sid}/grades")
def submission_grade_events(sid: int, user=Depends(school_user)):
    with core.db() as c:
        _submission_access(c, user, sid)
        return [dict(r) for r in c.execute(
            """SELECT id,submission_id,school_id,old_grade,new_grade,old_feedback,new_feedback,edited_by,reason,created_at
               FROM sh_submission_grade_events WHERE submission_id=? AND school_id=? ORDER BY id""",
            (sid, user["school_id"]),
        )]


# --------------------------------------------------------------------- school finance and M-Pesa
def _can_access_finance_student(c, user: dict, student_id: int) -> bool:
    if _has_permission(user, "manage_finance"): return True
    if user["role"] == "student": return user["id"] == student_id
    if user["role"] in PARENT_ROLES: return student_id in _linked_student_ids(c, user["school_id"], user["id"])
    return False


def _invoice_totals(c, invoice_id: int) -> dict:
    row = c.execute(
        """SELECT i.*,
           COALESCE((SELECT SUM(amount) FROM sh_payments p WHERE p.invoice_id=i.id AND p.status='paid'),0) AS paid,
           COALESCE((SELECT SUM(amount) FROM sh_payments p WHERE p.invoice_id=i.id AND p.status IN ('pending','reconciliation_required')),0) AS pending,
           COALESCE((SELECT SUM(amount) FROM sh_finance_adjustments a WHERE a.invoice_id=i.id AND a.kind='adjustment' AND a.status='approved'),0) AS adjustments,
           COALESCE((SELECT SUM(amount) FROM sh_finance_adjustments a WHERE a.invoice_id=i.id AND a.kind='refund' AND a.status='paid'),0) AS refunds
           FROM sh_invoices i WHERE i.id=?""", (invoice_id,),
    ).fetchone()
    if not row: raise HTTPException(404, "Invoice not found")
    d = dict(row)
    d["balance"] = max(0, float(d["amount"]) - float(d["paid"]) - float(d["adjustments"]) + float(d["refunds"]))
    d["available_for_payment"] = max(0, d["balance"] - float(d["pending"]))
    return d


def _refresh_invoice(c, invoice_id: int):
    d = _invoice_totals(c, invoice_id)
    paid_or_adjusted = float(d["paid"]) + float(d["adjustments"]) - float(d["refunds"])
    status = "paid" if d["balance"] <= 0 and paid_or_adjusted > 0 else ("partial" if paid_or_adjusted > 0 else "issued")
    c.execute("UPDATE sh_invoices SET status=? WHERE id=?", (status, invoice_id))
    return status


def _new_invoice(c, school_id: int, student_id: int, description: str, amount, due_date: str,
                 issued_by: int, fee_structure_id=None) -> int:
    try: value = float(amount)
    except (TypeError, ValueError): raise HTTPException(400, "Invoice amount must be numeric")
    if not (0 < value <= 100000000) or value != value or value in {float("inf"), float("-inf")}:
        raise HTTPException(400, "Invoice amount must be positive")
    student = c.execute("SELECT * FROM sh_users WHERE id=? AND school_id=? AND active=1 AND role='student'", (student_id, school_id)).fetchone()
    if not student: raise HTTPException(400, "Choose an active student in this school")
    if fee_structure_id and not c.execute("SELECT 1 FROM sh_fee_structures WHERE id=? AND school_id=?", (fee_structure_id, school_id)).fetchone():
        raise HTTPException(400, "Fee structure not found in this school")
    temporary = "TMP-" + secrets.token_hex(12)
    iid = c.execute(
        """INSERT INTO sh_invoices(school_id,student_id,fee_structure_id,invoice_number,description,amount,due_date,status,issued_by,issued_at)
           VALUES(?,?,?,?,?,?,?,'issued',?,?)""",
        (school_id, student_id, fee_structure_id, temporary, description[:240] or "School fees", value, due_date[:10], issued_by, core.now_iso()),
    ).lastrowid
    number = f"INV-{school_id:04d}-{iid:06d}"
    c.execute("UPDATE sh_invoices SET invoice_number=? WHERE id=?", (number, iid))
    c.execute("INSERT INTO sh_invoice_items(invoice_id,description,amount) VALUES(?,?,?)", (iid, description[:240] or "School fees", value))
    return iid


def _invoice_for_user(c, user: dict, invoice_id: int):
    row = c.execute("SELECT * FROM sh_invoices WHERE id=? AND school_id=?", (invoice_id, user["school_id"])).fetchone()
    if not row or not _can_access_finance_student(c, user, row["student_id"]): raise HTTPException(404, "Invoice not found")
    return row


def _payment_for_user(c, user: dict, payment_id: int):
    row = c.execute("SELECT * FROM sh_payments WHERE id=? AND school_id=?", (payment_id, user["school_id"])).fetchone()
    if not row or not _can_access_finance_student(c, user, row["student_id"]): raise HTTPException(404, "Payment not found")
    return row


def _public_payment(row) -> dict:
    d = dict(row); d.pop("idempotency_key", None)
    return d


def _mpesa_public_config(row) -> dict:
    if not row: return {"configured": False, "environment": "sandbox"}
    return {
        "configured": bool(row["consumer_key_encrypted"] and row["consumer_secret_encrypted"] and row["passkey_encrypted"] and row["shortcode"]),
        "environment": row["environment"], "shortcode": row["shortcode"], "till_number": row["till_number"],
        "account_reference": row["account_reference"], "public_url": row["public_url"],
        "callback_configured": bool(row["callback_token_hash"]), "updated_at": row["updated_at"],
    }


@router.get("/finance/mpesa")
def get_mpesa_settings(user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot view M-Pesa settings")
    with core.db() as c: return _mpesa_public_config(_mpesa_row(c, user["school_id"]))


@router.put("/finance/mpesa")
def update_mpesa_settings(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot configure M-Pesa")
    environment = str(payload.get("environment") or "sandbox")
    if environment not in {"sandbox", "live"}: raise HTTPException(400, "Choose sandbox or live")
    public_url = str(payload.get("public_url") or "").strip().rstrip("/")
    if not public_url.startswith("https://") and not public_url.startswith(("http://localhost", "http://127.0.0.1")):
        raise HTTPException(400, "Use an HTTPS public URL for M-Pesa callbacks")
    shortcode = str(payload.get("shortcode") or "").strip()
    if not shortcode: raise HTTPException(400, "Business shortcode is required")
    with core.db() as c:
        old = _mpesa_row(c, user["school_id"])
        def encrypted(field: str, key: str) -> str:
            if key in payload:
                value = str(payload.get(key) or "").strip()
                return _seal_secret(value) if value else ""
            return old[field] if old else ""
        consumer_key = encrypted("consumer_key_encrypted", "consumer_key")
        consumer_secret = encrypted("consumer_secret_encrypted", "consumer_secret")
        passkey = encrypted("passkey_encrypted", "passkey")
        if not (consumer_key and consumer_secret and passkey):
            raise HTTPException(400, "Consumer key, consumer secret and passkey are required")
        callback_secret = encrypted("callback_secret_encrypted", "callback_secret")
        raw_token = None
        if not old or not old["callback_token_hash"] or payload.get("rotate_callback"):
            raw_token = secrets.token_urlsafe(36)
            token_hash = _hash_token(raw_token)
            token_encrypted = _seal_secret(raw_token)
        else:
            token_hash, token_encrypted = old["callback_token_hash"], old["callback_token_encrypted"]
        c.execute(
            """INSERT INTO sh_school_mpesa(school_id,environment,shortcode,till_number,account_reference,public_url,
               consumer_key_encrypted,consumer_secret_encrypted,passkey_encrypted,callback_secret_encrypted,
               callback_token_hash,callback_token_encrypted,updated_at,updated_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(school_id) DO UPDATE SET environment=excluded.environment,shortcode=excluded.shortcode,
               till_number=excluded.till_number,account_reference=excluded.account_reference,public_url=excluded.public_url,
               consumer_key_encrypted=excluded.consumer_key_encrypted,consumer_secret_encrypted=excluded.consumer_secret_encrypted,
               passkey_encrypted=excluded.passkey_encrypted,callback_secret_encrypted=excluded.callback_secret_encrypted,
               callback_token_hash=excluded.callback_token_hash,callback_token_encrypted=excluded.callback_token_encrypted,
               updated_at=excluded.updated_at,updated_by=excluded.updated_by""",
            (user["school_id"], environment, shortcode[:30], str(payload.get("till_number") or "")[:30],
             str(payload.get("account_reference") or "School Fees")[:12], public_url[:500], consumer_key, consumer_secret, passkey,
             callback_secret, token_hash, token_encrypted, core.now_iso(), user["id"]),
        )
        _audit(c, user, "Configured school M-Pesa", f"environment={environment}; secrets not logged")
        result = _mpesa_public_config(_mpesa_row(c, user["school_id"]))
        if raw_token:
            result["callback_url"] = f"{public_url}/api/school-hub/mpesa/callback/{raw_token}"
            result["callback_token_issued_once"] = True
        return result


@router.get("/finance/fee-structures")
def list_fee_structures(user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot view fee structures")
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM sh_fee_structures WHERE school_id=? ORDER BY id DESC", (user["school_id"],))]


@router.post("/finance/fee-structures")
def create_fee_structure(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot create fee structures")
    name = str(payload.get("name") or "").strip()
    try: amount = float(payload.get("amount"))
    except (TypeError, ValueError): raise HTTPException(400, "Amount must be numeric")
    if not name or not (0 < amount <= 100000000) or amount != amount: raise HTTPException(400, "Enter a name and positive amount")
    class_id = int(payload.get("class_id") or 0) or None
    term_id = int(payload.get("term_id") or 0)
    with core.db() as c:
        if class_id: _class_row(c, user["school_id"], class_id)
        if term_id and not c.execute("SELECT 1 FROM sh_terms WHERE id=? AND school_id=?", (term_id, user["school_id"])).fetchone():
            raise HTTPException(400, "Term not found")
        fid = c.execute(
            """INSERT INTO sh_fee_structures(school_id,name,class_id,term_id,academic_year,amount,due_date,active,created_by,created_at)
               VALUES(?,?,?,?,?,?,?,1,?,?)""",
            (user["school_id"], name[:160], class_id, term_id, str(payload.get("academic_year") or "")[:40], amount,
             str(payload.get("due_date") or "")[:10], user["id"], core.now_iso()),
        ).lastrowid
        _audit(c, user, "Created fee structure", name)
    return {"ok": True, "id": fid}


@router.post("/finance/fee-structures/{fid}/assign")
def assign_fee_structure(fid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot assign fees")
    student_ids = payload.get("student_ids") or []
    if not isinstance(student_ids, list) or not student_ids: raise HTTPException(400, "Choose students")
    with core.db() as c:
        fee = c.execute("SELECT * FROM sh_fee_structures WHERE id=? AND school_id=? AND active=1", (fid, user["school_id"])).fetchone()
        if not fee: raise HTTPException(404, "Fee structure not found")
        created = []
        for raw_id in student_ids:
            sid = int(raw_id)
            student = c.execute("SELECT * FROM sh_users WHERE id=? AND school_id=? AND active=1 AND role='student'", (sid, user["school_id"])).fetchone()
            if not student: raise HTTPException(400, "Choose students from this school")
            if fee["class_id"] and not _enrolled(c, user["school_id"], fee["class_id"], sid): continue
            existing = c.execute("SELECT id FROM sh_invoices WHERE school_id=? AND fee_structure_id=? AND student_id=?", (user["school_id"], fid, sid)).fetchone()
            if existing: continue
            iid = _new_invoice(c, user["school_id"], sid, fee["name"], fee["amount"], fee["due_date"], user["id"], fid)
            created.append(iid)
        _audit(c, user, "Assigned fee structure", f"fee #{fid}: {len(created)} invoices")
    return {"ok": True, "invoices": created}


@router.post("/finance/invoices")
def create_invoice(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot create invoices")
    try: sid = int(payload.get("student_id") or 0)
    except (TypeError, ValueError): raise HTTPException(400, "Choose a student")
    with core.db() as c:
        iid = _new_invoice(c, user["school_id"], sid, str(payload.get("description") or "School fees"),
                           payload.get("amount"), str(payload.get("due_date") or "")[:10], user["id"],
                           int(payload["fee_structure_id"]) if payload.get("fee_structure_id") else None)
        _audit(c, user, "Created invoice", f"invoice #{iid}")
    return {"ok": True, "id": iid, "invoice_number": f"INV-{user['school_id']:04d}-{iid:06d}"}


@router.get("/finance/overview")
def finance_overview(user=Depends(school_user)):
    with core.db() as c:
        if _has_permission(user, "manage_finance"):
            invoices = [dict(r) for r in c.execute("SELECT * FROM sh_invoices WHERE school_id=? ORDER BY id DESC LIMIT 300", (user["school_id"],))]
        elif user["role"] == "student":
            invoices = [dict(r) for r in c.execute("SELECT * FROM sh_invoices WHERE school_id=? AND student_id=? ORDER BY id DESC", (user["school_id"], user["id"]))]
        elif user["role"] in PARENT_ROLES:
            linked = _linked_student_ids(c, user["school_id"], user["id"])
            if not linked: invoices = []
            else:
                marks = ",".join("?" for _ in linked)
                invoices = [dict(r) for r in c.execute(f"SELECT * FROM sh_invoices WHERE school_id=? AND student_id IN ({marks}) ORDER BY id DESC", [user["school_id"], *sorted(linked)])]
        else:
            raise HTTPException(403, "You cannot view school finance")
        invoice_ids = [r["id"] for r in invoices]
        enriched = []
        for invoice in invoices:
            d = _invoice_totals(c, invoice["id"])
            d["student_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=? AND school_id=?", (d["student_id"], user["school_id"])).fetchone()[0]
            enriched.append(d)
        payments = []
        receipts = []
        adjustments = []
        if invoice_ids:
            marks = ",".join("?" for _ in invoice_ids)
            payments = [_public_payment(r) for r in c.execute(f"SELECT * FROM sh_payments WHERE school_id=? AND invoice_id IN ({marks}) ORDER BY id DESC LIMIT 300", [user["school_id"], *invoice_ids])]
            receipts = [dict(r) for r in c.execute(f"SELECT r.* FROM sh_receipts r JOIN sh_payments p ON p.id=r.payment_id WHERE r.school_id=? AND p.invoice_id IN ({marks}) ORDER BY r.id DESC", [user["school_id"], *invoice_ids])]
            adjustments = [dict(r) for r in c.execute(f"SELECT * FROM sh_finance_adjustments WHERE school_id=? AND invoice_id IN ({marks}) ORDER BY id DESC", [user["school_id"], *invoice_ids])]
        return {"invoices": enriched, "payments": payments, "receipts": receipts, "adjustments": adjustments,
                "summary": {"invoiced": sum(float(x["amount"]) for x in enriched), "paid": sum(float(x["paid"]) for x in enriched),
                            "balance": sum(float(x["balance"]) for x in enriched)}}


@router.get("/finance/invoices/{iid}")
def invoice_details(iid: int, user=Depends(school_user)):
    with core.db() as c:
        invoice = _invoice_for_user(c, user, iid)
        d = _invoice_totals(c, iid)
        d["items"] = [dict(r) for r in c.execute("SELECT * FROM sh_invoice_items WHERE invoice_id=?", (iid,))]
        d["payments"] = [_public_payment(r) for r in c.execute("SELECT * FROM sh_payments WHERE invoice_id=? AND school_id=? ORDER BY id DESC", (iid, user["school_id"]))]
        d["receipts"] = [dict(r) for r in c.execute("SELECT r.* FROM sh_receipts r JOIN sh_payments p ON p.id=r.payment_id WHERE p.invoice_id=? AND r.school_id=?", (iid, user["school_id"]))]
        return d


def _mpesa_signature(secret: str, raw: bytes) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def _callback_response(description: str = "Accepted"):
    return {"ResultCode": 0, "ResultDesc": description}


@router.post("/finance/invoices/{iid}/pay")
def request_invoice_payment(iid: int, payload: dict = Body(...), user=Depends(school_user)):
    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if not (8 <= len(idempotency_key) <= 200): raise HTTPException(400, "An idempotency key of 8–200 characters is required")
    with core.db() as c:
        invoice = _invoice_for_user(c, user, iid)
        totals = _invoice_totals(c, iid)
        try: amount = float(payload.get("amount", totals["available_for_payment"]))
        except (TypeError, ValueError): raise HTTPException(400, "Payment amount must be numeric")
        if not (0 < amount <= 100000000) or amount != amount or amount in {float("inf"), float("-inf")}:
            raise HTTPException(400, "Payment amount must be positive")
        try: phone = normalize_phone(str(payload.get("phone") or ""))
        except ValueError as error: raise HTTPException(400, str(error)) from error
        existing = c.execute("SELECT * FROM sh_payments WHERE school_id=? AND idempotency_key=?", (user["school_id"], idempotency_key)).fetchone()
        if existing:
            if existing["invoice_id"] == iid and abs(float(existing["amount"]) - amount) < 0.001 and existing["phone"] == phone:
                return {"ok": True, "id": existing["id"], "status": existing["status"], "reference": existing["reference"], "idempotent_replay": True}
            raise HTTPException(409, "This idempotency key was already used for a different payment")
        if amount > totals["available_for_payment"] + 0.001:
            raise HTTPException(400, "Payment exceeds the invoice's available balance")
        mpesa = _mpesa_row(c, user["school_id"])
        if not mpesa or not mpesa["callback_token_encrypted"] or not mpesa["public_url"]:
            raise HTTPException(503, "M-Pesa and its callback URL must be configured first")
        while True:
            reference = (f"S{user['school_id']}I{iid}" + secrets.token_hex(2).upper())[-12:]
            if not c.execute("SELECT 1 FROM sh_payments WHERE school_id=? AND reference=?", (user["school_id"], reference)).fetchone():
                break
        payment_id = c.execute(
            """INSERT INTO sh_payments(school_id,invoice_id,student_id,amount,phone,reference,idempotency_key,status,requested_by,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,'pending',?,?,?)""",
            (user["school_id"], iid, invoice["student_id"], amount, phone, reference, idempotency_key, user["id"], core.now_iso(), core.now_iso()),
        ).lastrowid
        callback_token = _open_secret(mpesa["callback_token_encrypted"])
        callback_url = f"{mpesa['public_url']}/api/school-hub/mpesa/callback/{callback_token}"
    with core.db() as c:
        try:
            client = _mpesa_client(c, user["school_id"])
            provider = client.stk_push(phone=phone, amount=amount, reference=reference,
                                       description=f"Invoice {invoice['invoice_number']}", callback_url=callback_url,
                                       till=mpesa["till_number"])
        except (DarajaError, ValueError) as error:
            c.execute("UPDATE sh_payments SET last_error=?,result_desc=?,updated_at=? WHERE id=?",
                      (str(error)[:500], "STK request not confirmed; payment remains pending", core.now_iso(), payment_id))
            raise HTTPException(502, f"M-Pesa did not confirm the request. Payment attempt #{payment_id} remains pending; no payment was recorded.") from error
        c.execute(
            """UPDATE sh_payments SET checkout_request_id=?,merchant_request_id=?,result_desc=?,updated_at=? WHERE id=? AND status='pending'""",
            (provider.get("CheckoutRequestID", ""), provider.get("MerchantRequestID", ""), "STK push sent; awaiting verified callback", core.now_iso(), payment_id),
        )
    return {"ok": True, "id": payment_id, "status": "pending", "reference": reference,
            "message": "STK prompt sent. No payment is complete until a verified callback is reconciled."}


@router.get("/finance/payments/{pid}")
def payment_details(pid: int, user=Depends(school_user)):
    with core.db() as c:
        payment = _payment_for_user(c, user, pid)
        d = _public_payment(payment)
        d["invoice"] = _invoice_totals(c, payment["invoice_id"])
        d["receipt"] = c.execute("SELECT * FROM sh_receipts WHERE payment_id=? AND school_id=?", (pid, user["school_id"])).fetchone()
        d["receipt"] = dict(d["receipt"]) if d["receipt"] else None
        return d


@router.post("/finance/payments/{pid}/reconcile")
def reconcile_payment(pid: int, user=Depends(school_user)):
    with core.db() as c:
        payment = _payment_for_user(c, user, pid)
        if payment["status"] == "paid": return {"ok": True, "status": "paid", "receipt_number": payment["receipt_number"]}
        if not payment["checkout_request_id"]: raise HTTPException(400, "No provider checkout ID is available; the attempt is unconfirmed")
        try: client = _mpesa_client(c, user["school_id"])
        except HTTPException: raise
        try: result = client.stk_query(payment["checkout_request_id"])
        except DarajaError as error: raise HTTPException(502, f"Daraja reconciliation failed: {error}; status unchanged") from error
        code = str(result.get("ResultCode") or "")
        description = str(result.get("ResultDesc") or "")
        status = payment["status"]
        if code:
            if code == "0":
                # A successful query alone does not prove the receipt number/amount.
                status = "reconciliation_required"
            elif code == "1032": status = "cancelled"
            else: status = "failed"
        c.execute(
            "UPDATE sh_payments SET status=?,result_code=?,result_desc=?,updated_at=? WHERE id=? AND status<>'paid'",
            (status, code, description, core.now_iso(), pid),
        )
        _audit(c, user, "Reconciled M-Pesa attempt", f"payment #{pid}: {status or 'pending'}")
    return {"ok": True, "status": status or "pending", "result_code": code, "result_desc": description,
            "note": "A successful STK Query still requires the callback receipt and matching amount before payment is complete."}


@router.post("/mpesa/callback/{token}")
async def mpesa_callback(token: str, request: Request):
    raw = await request.body()
    if len(raw) > 1024 * 1024: raise HTTPException(413, "Callback is too large")
    try: body = json.loads(raw)
    except (TypeError, ValueError): raise HTTPException(400, "Invalid callback JSON")
    with core.db() as c:
        school = c.execute("SELECT * FROM sh_school_mpesa WHERE callback_token_hash=?", (_hash_token(token),)).fetchone()
        if not school: raise HTTPException(404, "Callback not found")
        signature = request.headers.get("x-school-hub-signature", "")
        signed = False
        if signature:
            if not school["callback_secret_encrypted"]: raise HTTPException(401, "Callback signature is not configured")
            secret = _open_secret(school["callback_secret_encrypted"])
            supplied = signature.removeprefix("sha256=")
            expected = _mpesa_signature(secret, raw)
            if not hmac.compare_digest(supplied, expected): raise HTTPException(401, "Invalid callback signature")
            signed = True
        try: callback = body["Body"]["stkCallback"]
        except (KeyError, TypeError): raise HTTPException(400, "Missing stkCallback")
        checkout_id = str(callback.get("CheckoutRequestID") or "")
        payment = c.execute("SELECT * FROM sh_payments WHERE school_id=? AND checkout_request_id=?", (school["school_id"], checkout_id)).fetchone()
        if not payment: raise HTTPException(404, "Payment attempt not found")
    # Native Daraja STK callbacks do not carry an HMAC header.  Confirm their
    # result with STK Query before changing state; signed relay callbacks can be
    # verified locally without another network request.
    if not signed:
        try:
            with core.db() as c: client = _mpesa_client(c, school["school_id"])
            query = client.stk_query(checkout_id)
        except (DarajaError, HTTPException):
            return _callback_response("Received; provider reconciliation is pending")
        query_code = str(query.get("ResultCode") or "")
        if not query_code or query_code != str(callback.get("ResultCode") or ""):
            return _callback_response("Received; provider reconciliation is pending")
    items = {str(i.get("Name")): i.get("Value") for i in (callback.get("CallbackMetadata") or {}).get("Item", [])}
    code = str(callback.get("ResultCode") or "")
    description = str(callback.get("ResultDesc") or "")
    event_hash = hashlib.sha256(raw).hexdigest()
    with core.db() as c:
        payment = c.execute("SELECT * FROM sh_payments WHERE id=? AND school_id=?", (payment["id"], school["school_id"])).fetchone()
        if not payment: raise HTTPException(404, "Payment attempt not found")
        if payment["status"] == "paid":
            if payment["receipt_number"] and payment["receipt_number"] == items.get("MpesaReceiptNumber"):
                return _callback_response("Already processed")
            raise HTTPException(409, "A different callback conflicts with the completed payment")
        if payment["status"] in {"failed", "cancelled"}:
            raise HTTPException(409, "A terminal payment attempt cannot be changed")
        inserted = c.execute(
            "INSERT OR IGNORE INTO sh_payment_events(payment_id,school_id,event_hash,event_type,received_at) VALUES(?,?,?,?,?)",
            (payment["id"], school["school_id"], event_hash, "stk_callback", core.now_iso()),
        )
        if inserted.rowcount == 0: return _callback_response("Already processed")
        result = "reconciliation_required"
        if code == "0":
            receipt = str(items.get("MpesaReceiptNumber") or "").strip()
            try: callback_amount = Decimal(str(items.get("Amount")))
            except (InvalidOperation, TypeError): callback_amount = Decimal("-1")
            phone_ok = True
            if items.get("PhoneNumber"):
                try: phone_ok = normalize_phone(str(items["PhoneNumber"])) == payment["phone"]
                except ValueError: phone_ok = False
            reference_ok = not items.get("AccountReference") or str(items["AccountReference"]) == payment["reference"]
            totals = _invoice_totals(c, payment["invoice_id"])
            within_balance = float(callback_amount) + float(totals["paid"]) <= float(totals["amount"]) - float(totals["adjustments"]) + float(totals["refunds"]) + 0.001
            if receipt and callback_amount == Decimal(str(payment["amount"])) and phone_ok and reference_ok and within_balance:
                try:
                    c.execute("INSERT INTO sh_receipts(school_id,payment_id,receipt_number,amount,issued_at) VALUES(?,?,?,?,?)",
                              (school["school_id"], payment["id"], receipt, payment["amount"], core.now_iso()))
                    c.execute(
                        """UPDATE sh_payments SET status='paid',result_code=?,result_desc=?,receipt_number=?,paid_at=?,updated_at=?
                           WHERE id=? AND status<>'paid'""",
                        (code, description, receipt, core.now_iso(), core.now_iso(), payment["id"]),
                    )
                    _refresh_invoice(c, payment["invoice_id"])
                    result = "paid"
                    parents = [r[0] for r in c.execute("SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id=?", (school["school_id"], payment["student_id"]))]
                    _notify(c, school["school_id"], [payment["student_id"], *parents], "School fee payment received",
                            f"{payment['amount']:g} KES · receipt {receipt}", "/student")
                except sqlite3.IntegrityError:
                    result = "reconciliation_required"
            c.execute("UPDATE sh_payments SET status=?,result_code=?,result_desc=?,updated_at=? WHERE id=? AND status<>'paid'",
                      (result, code, description if result == "reconciliation_required" else "Receipt verified", core.now_iso(), payment["id"]))
        else:
            result = "cancelled" if code == "1032" else "failed"
            c.execute("UPDATE sh_payments SET status=?,result_code=?,result_desc=?,updated_at=? WHERE id=? AND status<>'paid'",
                      (result, code, description, core.now_iso(), payment["id"]))
        c.execute("UPDATE sh_payment_events SET result=? WHERE payment_id=? AND event_hash=?", (result, payment["id"], event_hash))
        _audit(c, {"school_id": school["school_id"], "id": payment["requested_by"]}, "M-Pesa callback processed",
               f"payment #{payment['id']}: {result}; checkout={checkout_id}")
    return _callback_response("Accepted" if result in {"paid", "failed", "cancelled"} else "Received; reconciliation required")


@router.post("/finance/adjustments")
def create_finance_adjustment(payload: dict = Body(...), user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot adjust school finance")
    try: iid = int(payload.get("invoice_id") or 0)
    except (TypeError, ValueError): raise HTTPException(400, "Choose an invoice")
    kind = str(payload.get("kind") or "adjustment")
    if kind not in {"adjustment", "refund"}: raise HTTPException(400, "Choose adjustment or refund")
    reason = str(payload.get("reason") or "").strip()
    if not reason: raise HTTPException(400, "A reason is required")
    try: amount = float(payload.get("amount"))
    except (TypeError, ValueError): raise HTTPException(400, "Amount must be numeric")
    if amount == 0 or amount != amount or amount in {float("inf"), float("-inf")} or (kind == "refund" and amount <= 0):
        raise HTTPException(400, "Enter a valid adjustment amount")
    with core.db() as c:
        invoice = _invoice_for_user(c, user, iid)
        status = "approved" if kind == "adjustment" else "requested"
        aid = c.execute(
            """INSERT INTO sh_finance_adjustments(school_id,invoice_id,student_id,kind,amount,reason,status,approved_by,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (user["school_id"], iid, invoice["student_id"], kind, amount, reason[:1000], status,
             user["id"] if kind == "adjustment" else None, core.now_iso()),
        ).lastrowid
        if kind == "adjustment": _refresh_invoice(c, iid)
        _audit(c, user, "Requested finance adjustment" if kind == "refund" else "Approved finance adjustment", f"invoice #{iid}: {kind} {amount:g}")
    return {"ok": True, "id": aid, "status": status, "money_moved": False,
            "note": "A refund request is only a ledger request until a real provider refund is confirmed."}


@router.get("/finance/reports")
def finance_reports(start: str = "", end: str = "", user=Depends(school_user)):
    if not _has_permission(user, "manage_finance"): raise HTTPException(403, "You cannot view finance reports")
    if start: date.fromisoformat(start)
    if end: date.fromisoformat(end)
    with core.db() as c:
        sql = "SELECT * FROM sh_payments WHERE school_id=? AND status='paid'"
        args: list = [user["school_id"]]
        if start: sql += " AND paid_at>=?"; args.append(start)
        if end: sql += " AND paid_at<=?"; args.append(end + " 23:59:59")
        payments = [dict(r) for r in c.execute(sql + " ORDER BY paid_at", args)]
        adjustments = [dict(r) for r in c.execute("SELECT * FROM sh_finance_adjustments WHERE school_id=? ORDER BY id", (user["school_id"],))]
        return {"payments": payments, "adjustments": adjustments,
                "summary": {"received": sum(float(p["amount"]) for p in payments), "payment_count": len(payments),
                            "receipts": len({p["receipt_number"] for p in payments if p["receipt_number"]})}}


# --------------------------------------------------------------------- grading, exams and report cards
@router.get("/grading-schemes")
def list_grading_schemes(user=Depends(school_user)):
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM sh_grading_schemes WHERE school_id=? ORDER BY id", (user["school_id"],))]
        for row in rows: row["bands"] = json.loads(row["bands"] or "[]")
        if not rows: rows = [_grading_scheme(c, user["school_id"])]
        return rows


@router.post("/grading-schemes")
def create_grading_scheme(payload: dict = Body(...), user=Depends(school_user)):
    if not (_has_permission(user, "manage_settings") or _has_permission(user, "manage_grading")):
        raise HTTPException(403, "You cannot configure grading")
    name = str(payload.get("name") or "Grading scheme").strip()
    try: pass_mark = float(payload.get("pass_mark", 50))
    except (TypeError, ValueError): raise HTTPException(400, "Pass mark must be numeric")
    if not (0 <= pass_mark <= 100): raise HTTPException(400, "Pass mark must be between 0 and 100")
    bands = _clean_grading_bands(payload.get("bands") or DEFAULT_GRADING_BANDS)
    with core.db() as c:
        sid = c.execute(
            "INSERT INTO sh_grading_schemes(school_id,name,pass_mark,bands,active,created_by,created_at) VALUES(?,?,?,?,1,?,?)",
            (user["school_id"], name[:120] or "Grading scheme", pass_mark, json.dumps(bands), user["id"], core.now_iso()),
        ).lastrowid
        _audit(c, user, "Created grading scheme", name)
    return {"ok": True, "id": sid}


@router.put("/grading-schemes/{sid}")
def update_grading_scheme(sid: int, payload: dict = Body(...), user=Depends(school_user)):
    if not (_has_permission(user, "manage_settings") or _has_permission(user, "manage_grading")):
        raise HTTPException(403, "You cannot configure grading")
    with core.db() as c:
        scheme = c.execute("SELECT * FROM sh_grading_schemes WHERE id=? AND school_id=?", (sid, user["school_id"])).fetchone()
        if not scheme: raise HTTPException(404, "Grading scheme not found")
        name = str(payload.get("name") or scheme["name"]).strip()
        try: pass_mark = float(payload.get("pass_mark", scheme["pass_mark"]))
        except (TypeError, ValueError): raise HTTPException(400, "Pass mark must be numeric")
        if not (0 <= pass_mark <= 100): raise HTTPException(400, "Pass mark must be between 0 and 100")
        bands = _clean_grading_bands(payload.get("bands", json.loads(scheme["bands"] or "[]")))
        active = 1 if payload.get("active", scheme["active"]) else 0
        c.execute("UPDATE sh_grading_schemes SET name=?,pass_mark=?,bands=?,active=? WHERE id=?", (name[:120], pass_mark, json.dumps(bands), active, sid))
        _audit(c, user, "Updated grading scheme", name)
    return {"ok": True}


@router.get("/exams")
def list_exams(user=Depends(school_user)):
    with core.db() as c:
        class_ids = set(_visible_class_ids(c, user))
        rows = []
        for r in c.execute("SELECT * FROM sh_exams WHERE school_id=? ORDER BY exam_date DESC,id DESC", (user["school_id"],)):
            if r["class_id"] not in class_ids and not _is_leadership(user) and not _has_permission(user, "view_all"):
                continue
            d = dict(r); d["class_name"] = _class_name(c, r["class_id"])
            d["approved_results"] = c.execute("SELECT COUNT(*) FROM sh_exam_results WHERE exam_id=? AND approved=1", (r["id"],)).fetchone()[0]
            rows.append(d)
        return rows


@router.post("/exams")
def create_exam(payload: dict = Body(...), user=Depends(school_user)):
    try: class_id = int(payload.get("class_id") or 0)
    except (TypeError, ValueError): raise HTTPException(400, "Choose a class")
    with core.db() as c:
        _class_row(c, user["school_id"], class_id)
        if not _can_manage_class(c, user, class_id): raise HTTPException(403, "You cannot create exams for this class")
        title = str(payload.get("title") or payload.get("name") or "").strip()
        exam_date = str(payload.get("exam_date") or payload.get("day") or "").strip()
        if not title: raise HTTPException(400, "Exam title is required")
        try: date.fromisoformat(exam_date)
        except ValueError: raise HTTPException(400, "Use a valid exam date")
        try: max_marks = float(payload.get("max_marks") or 100)
        except (TypeError, ValueError): raise HTTPException(400, "Maximum marks must be numeric")
        if not (0 < max_marks <= 100000) or max_marks != max_marks or max_marks in {float("inf"), float("-inf")}:
            raise HTTPException(400, "Maximum marks must be positive")
        term_id = int(payload.get("term_id") or 0)
        if term_id:
            term = c.execute("SELECT * FROM sh_terms WHERE id=? AND school_id=?", (term_id, user["school_id"])).fetchone()
            if not term: raise HTTPException(400, "Term not found")
            academic_year = term["academic_year"]
        else:
            academic_year = str(payload.get("academic_year") or "").strip()
        scheme = _grading_scheme(c, user["school_id"], payload.get("grading_scheme_id"))
        eid = c.execute(
            """INSERT INTO sh_exams(school_id,class_id,term_id,academic_year,subject,title,exam_date,start_time,end_time,room,max_marks,grading_scheme_id,status,created_by,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?, 'draft',?,?)""",
            (user["school_id"], class_id, term_id, academic_year[:40], str(payload.get("subject") or "General")[:100], title[:160], exam_date,
             str(payload.get("start_time") or "")[:5], str(payload.get("end_time") or "")[:5], str(payload.get("room") or "")[:120], max_marks, scheme["id"], user["id"], core.now_iso()),
        ).lastrowid
        _audit(c, user, "Created exam", title)
    return {"ok": True, "id": eid}


@router.get("/exams/{eid}")
def exam_details(eid: int, user=Depends(school_user)):
    with core.db() as c:
        exam = _exam_row(c, user, eid)
        scheme = _grading_scheme(c, user["school_id"], exam["grading_scheme_id"])
        results = []
        linked = _linked_student_ids(c, user["school_id"], user["id"]) if user["role"] in PARENT_ROLES else set()
        for r in c.execute(
            """SELECT r.*, u.full_name AS student_name FROM sh_exam_results r JOIN sh_users u ON u.id=r.student_id AND u.school_id=r.school_id
               WHERE r.exam_id=? AND r.school_id=? ORDER BY u.full_name""", (eid, user["school_id"]),
        ):
            if user["role"] == "student" and r["student_id"] != user["id"]: continue
            if user["role"] in PARENT_ROLES and r["student_id"] not in linked: continue
            if user["role"] in {"student", *PARENT_ROLES} and not r["approved"]: continue
            d = dict(r); results.append(d)
        return {"exam": dict(exam), "class_name": _class_name(c, exam["class_id"]), "grading_scheme": scheme, "results": results}


@router.put("/exams/{eid}")
def update_exam(eid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        exam = _exam_row(c, user, eid)
        if not _can_manage_class(c, user, exam["class_id"]): raise HTTPException(403, "You cannot edit this exam")
        if exam["status"] != "draft": raise HTTPException(400, "Only draft exams can be edited")
        title = str(payload.get("title") or exam["title"])[:160]
        max_marks = float(payload.get("max_marks", exam["max_marks"]))
        if not (0 < max_marks <= 100000) or max_marks != max_marks: raise HTTPException(400, "Invalid maximum marks")
        c.execute("UPDATE sh_exams SET title=?,subject=?,exam_date=?,start_time=?,end_time=?,room=?,max_marks=? WHERE id=?",
                  (title, str(payload.get("subject") or exam["subject"])[:100], str(payload.get("exam_date") or exam["exam_date"]),
                   str(payload.get("start_time", exam["start_time"]))[:5], str(payload.get("end_time", exam["end_time"]))[:5],
                   str(payload.get("room", exam["room"]))[:120], max_marks, eid))
        _audit(c, user, "Updated exam", title)
    return {"ok": True}


@router.post("/exams/{eid}/publish")
def publish_exam(eid: int, user=Depends(school_user)):
    with core.db() as c:
        exam = _exam_row(c, user, eid)
        if not _can_manage_grading(c, user, exam["class_id"]): raise HTTPException(403, "You cannot publish this exam")
        if exam["status"] == "draft":
            c.execute("UPDATE sh_exams SET status='published',published_at=? WHERE id=?", (core.now_iso(), eid))
            _audit(c, user, "Published exam", exam["title"])
    return {"ok": True}


@router.put("/exams/{eid}/results/{uid}")
def save_exam_result(eid: int, uid: int, payload: dict = Body(...), user=Depends(school_user)):
    with core.db() as c:
        exam = _exam_row(c, user, eid)
        if not _can_manage_grading(c, user, exam["class_id"]): raise HTTPException(403, "You cannot enter marks for this exam")
        student = _user_row(c, user["school_id"], uid)
        if student["role"] != "student" or not _enrolled(c, user["school_id"], exam["class_id"], uid):
            raise HTTPException(400, "Choose a student enrolled in this exam's class")
        try: marks = float(payload.get("marks"))
        except (TypeError, ValueError): raise HTTPException(400, "Marks must be numeric")
        if not (0 <= marks <= float(exam["max_marks"])) or marks != marks or marks in {float("inf"), float("-inf")}:
            raise HTTPException(400, "Marks are outside the exam range")
        old = c.execute("SELECT * FROM sh_exam_results WHERE exam_id=? AND student_id=? AND school_id=?", (eid, uid, user["school_id"])).fetchone()
        reason = str(payload.get("reason") or "").strip()
        if old and old["approved"] and not reason:
            raise HTTPException(400, "A reason is required when editing an approved mark")
        scheme = _grading_scheme(c, user["school_id"], exam["grading_scheme_id"])
        grade = _grade_for_marks(marks, exam["max_marks"], scheme)
        c.execute(
            """INSERT INTO sh_mark_edit_history(school_id,result_type,result_id,old_marks,new_marks,old_grade,new_grade,reason,edited_by,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (user["school_id"], "exam", old["id"] if old else 0, old["marks"] if old else None, marks, old["grade"] if old else "", grade, reason or "Marks entered", user["id"], core.now_iso()),
        )
        c.execute(
            """INSERT INTO sh_exam_results(school_id,exam_id,student_id,marks,grade,feedback,approved,approved_by,approved_at,updated_at)
               VALUES(?,?,?,?,?,?,0,NULL,NULL,?) ON CONFLICT(exam_id,student_id) DO UPDATE SET
               marks=excluded.marks,grade=excluded.grade,feedback=excluded.feedback,approved=0,approved_by=NULL,approved_at=NULL,updated_at=excluded.updated_at""",
            (user["school_id"], eid, uid, marks, grade, str(payload.get("feedback") or "")[:5000], core.now_iso()),
        )
        _audit(c, user, "Saved exam marks", f"exam #{eid}, student #{uid}: {marks:g}")
    return {"ok": True, "grade": grade, "approved": False}


@router.post("/exams/{eid}/results/{uid}/approve")
def approve_exam_result(eid: int, uid: int, user=Depends(school_user)):
    with core.db() as c:
        exam = _exam_row(c, user, eid)
        if not _can_approve_marks(c, user, exam["class_id"]): raise HTTPException(403, "You cannot approve these marks")
        result = c.execute("SELECT * FROM sh_exam_results WHERE exam_id=? AND student_id=? AND school_id=?", (eid, uid, user["school_id"])).fetchone()
        if not result or result["marks"] is None: raise HTTPException(404, "Marks have not been entered")
        c.execute("UPDATE sh_exam_results SET approved=1,approved_by=?,approved_at=? WHERE id=?", (user["id"], core.now_iso(), result["id"]))
        parent_ids = [r[0] for r in c.execute("SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id=?", (user["school_id"], uid))]
        _notify(c, user["school_id"], [uid, *parent_ids], "Exam marks approved", f"{exam['title']}: {result['marks']:g} / {exam['max_marks']:g} ({result['grade']})", "/student")
        _audit(c, user, "Approved exam marks", f"exam #{eid}, student #{uid}")
    return {"ok": True}


@router.get("/students/{uid}/academic-history")
def academic_history(uid: int, user=Depends(school_user)):
    with core.db() as c:
        student = _user_row(c, user["school_id"], uid)
        if student["role"] != "student" or not _can_access_student_records(c, user, uid): raise HTTPException(403, "You cannot view this academic history")
        staff_view = user["role"] not in {"student", *PARENT_ROLES}
        results = []
        for r in c.execute(
            """SELECT r.*, e.title,e.subject,e.exam_date,e.max_marks,e.academic_year,e.term_id,c.name AS class_name
               FROM sh_exam_results r JOIN sh_exams e ON e.id=r.exam_id AND e.school_id=r.school_id
               LEFT JOIN sh_classes c ON c.id=e.class_id AND c.school_id=e.school_id
               WHERE r.student_id=? AND r.school_id=? ORDER BY e.exam_date DESC""", (uid, user["school_id"]),
        ):
            if not staff_view and not r["approved"]: continue
            results.append(dict(r))
        cards = []
        for r in c.execute("SELECT * FROM sh_report_cards WHERE student_id=? AND school_id=? ORDER BY academic_year DESC,version DESC", (uid, user["school_id"])):
            if not staff_view and r["status"] != "published": continue
            cards.append(dict(r))
        return {"student": _public_user(student), "results": results, "report_cards": cards}


@router.post("/students/{uid}/report-cards")
def generate_report_card(uid: int, payload: dict = Body(default={}), user=Depends(school_user)):
    if user["role"] in {"student", *PARENT_ROLES}: raise HTTPException(403, "You cannot generate a report card")
    with core.db() as c:
        student = _user_row(c, user["school_id"], uid)
        if student["role"] != "student" or not _can_access_student_records(c, user, uid): raise HTTPException(403, "You cannot generate this report card")
        if not _can_manage_grading(c, user):
            raise HTTPException(403, "You cannot generate report cards")
        term_id = int(payload.get("term_id") or 0)
        if term_id:
            term = c.execute("SELECT * FROM sh_terms WHERE id=? AND school_id=?", (term_id, user["school_id"])).fetchone()
            if not term: raise HTTPException(404, "Term not found")
            year = term["academic_year"]
        else:
            settings = c.execute("SELECT * FROM sh_school_settings WHERE school_id=?", (user["school_id"],)).fetchone()
            year = str(payload.get("academic_year") or (settings["academic_year"] if settings else "") or "").strip()
        if not year: raise HTTPException(400, "Choose an academic year or term")
        sql = """SELECT r.*,e.title,e.subject,e.max_marks FROM sh_exam_results r JOIN sh_exams e ON e.id=r.exam_id AND e.school_id=r.school_id
                 WHERE r.student_id=? AND r.school_id=? AND r.approved=1 AND e.academic_year=?"""
        args = [uid, user["school_id"], year]
        if term_id:
            sql += " AND e.term_id=?"; args.append(term_id)
        sql += " ORDER BY e.exam_date,e.id"
        results = c.execute(sql, args).fetchall()
        if not results: raise HTTPException(400, "No approved exam results are available for this report card")
        if not _can_manage_report_results(c, user, results):
            raise HTTPException(403, "You cannot generate a card containing exams outside your grading authority")
        version = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM sh_report_cards WHERE school_id=? AND student_id=? AND term_id=? AND academic_year=?",
                            (user["school_id"], uid, term_id, year)).fetchone()[0]
        cid = c.execute(
            """INSERT INTO sh_report_cards(school_id,student_id,term_id,academic_year,version,status,generated_by,generated_at)
               VALUES(?,?,?,?,?,'draft',?,?)""", (user["school_id"], uid, term_id, year, version, user["id"], core.now_iso()),
        ).lastrowid
        for r in results:
            c.execute(
                """INSERT INTO sh_report_card_entries(report_card_id,exam_id,subject,marks,max_marks,grade,feedback,approved)
                   VALUES(?,?,?,?,?,?,?,1)""", (cid, r["exam_id"], r["subject"], r["marks"], r["max_marks"], r["grade"], r["feedback"]),
            )
        _audit(c, user, "Generated report card", f"student #{uid}, {year}, version {version}")
    return {"ok": True, "id": cid, "version": version}


@router.get("/report-cards")
def list_report_cards(user=Depends(school_user)):
    with core.db() as c:
        cards = []
        for r in c.execute("SELECT * FROM sh_report_cards WHERE school_id=? ORDER BY generated_at DESC,id DESC", (user["school_id"],)):
            if not _can_access_student_records(c, user, r["student_id"]): continue
            if user["role"] in {"student", *PARENT_ROLES} and r["status"] != "published": continue
            d = dict(r); d["student_name"] = c.execute("SELECT full_name FROM sh_users WHERE id=? AND school_id=?", (r["student_id"], user["school_id"])).fetchone()[0]
            cards.append(d)
        return cards


@router.get("/report-cards/{cid}")
def report_card_details(cid: int, user=Depends(school_user)):
    with core.db() as c:
        card = c.execute("SELECT * FROM sh_report_cards WHERE id=? AND school_id=?", (cid, user["school_id"])).fetchone()
        if not card or not _can_access_student_records(c, user, card["student_id"]): raise HTTPException(404, "Report card not found")
        if user["role"] in {"student", *PARENT_ROLES} and card["status"] != "published": raise HTTPException(403, "This report card is not published")
        entries = [dict(r) for r in c.execute("SELECT * FROM sh_report_card_entries WHERE report_card_id=? ORDER BY id", (cid,))]
        student = _user_row(c, user["school_id"], card["student_id"], active_only=False)
        return {"card": dict(card), "student": _public_user(student), "entries": entries, "school": {"name": user["school_name"], "slug": user["school_slug"]}}


@router.post("/report-cards/{cid}/publish")
def publish_report_card(cid: int, user=Depends(school_user)):
    with core.db() as c:
        if not _can_manage_grading(c, user):
            raise HTTPException(403, "You cannot publish report cards")
        card = c.execute("SELECT * FROM sh_report_cards WHERE id=? AND school_id=?", (cid, user["school_id"])).fetchone()
        if not card or not _can_access_student_records(c, user, card["student_id"]):
            raise HTTPException(404, "Report card not found")
        entries = c.execute("SELECT * FROM sh_report_card_entries WHERE report_card_id=?", (cid,)).fetchall()
        if not entries or any(not r["approved"] for r in entries):
            raise HTTPException(400, "Generate a card from approved marks first")
        if not _can_manage_report_results(c, user, entries):
            raise HTTPException(403, "You cannot publish exams outside your grading authority")
        # A published card is a snapshot.  Repeating the publish request is an
        # idempotent read, never a way to alter its entries or publication time.
        if card["status"] == "published":
            return {"ok": True}
        c.execute("UPDATE sh_report_cards SET status='published',published_at=? WHERE id=?", (core.now_iso(), cid))
        parents = [r[0] for r in c.execute("SELECT parent_id FROM sh_parent_links WHERE school_id=? AND active=1 AND student_id=?", (user["school_id"], card["student_id"]))]
        _notify(c, user["school_id"], [card["student_id"], *parents], "Report card published", f"{card['academic_year']} · version {card['version']}", "/student")
        _audit(c, user, "Published report card", f"card #{cid}")
    return {"ok": True}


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
    if user["role"] == "student" or user["role"] in PARENT_ROLES:
        raise HTTPException(403, "Teacher groups are for staff only")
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
            if member["role"] == "student" or member["role"] in PARENT_ROLES:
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
            if member["role"] == "student" or member["role"] in PARENT_ROLES:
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
    if user["role"] in PARENT_ROLES:
        raise HTTPException(403, "Parent accounts cannot use teacher group chats")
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
    if user["role"] in PARENT_ROLES:
        raise HTTPException(403, "Parent accounts cannot use staff meeting-request tools")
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
        if not r["meeting_token"] or r["status"] != "accepted":
            raise HTTPException(404, "The meeting has not been accepted yet")
        d = _request_dict(c, r)
        d["ice_servers"] = _webrtc_ice_servers()
        return d


@router.get("/meeting/{token}")
def meeting_by_token(token: str, user=Depends(school_user)):
    with core.db() as c:
        r = c.execute("SELECT * FROM sh_requests WHERE school_id=? AND meeting_token=?", (user["school_id"], token)).fetchone()
        if not r or user["id"] not in {r["sender_id"], r["recipient_id"]} or r["status"] != "accepted":
            raise HTTPException(404, "Meeting not found")
        d = _request_dict(c, r)
        d["ice_servers"] = _webrtc_ice_servers()
        return d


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
        # Optimistic concurrency: offline queues send the updated_at they last
        # saw; if someone changed the mark since, refuse instead of silently
        # overwriting (conflict stays visible and recoverable on the client).
        expected = str(payload.get("expected_updated_at") or "").strip()
        if expected:
            current = c.execute(
                "SELECT updated_at FROM sh_attendance WHERE class_id=? AND student_id=? AND day=?",
                (class_id, student_id, day),
            ).fetchone()
            if current and current["updated_at"] and current["updated_at"] != expected:
                raise HTTPException(409, "This attendance mark was changed by someone else since you loaded it")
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
    if not _has_permission(user, "manage_reports"):
        raise HTTPException(403, "You do not have permission to view the audit log")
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
@page_router.get("/school-hub-manifest.webmanifest")
def school_hub_manifest():
    return JSONResponse(json.loads((core.STATIC / "school-hub-manifest.webmanifest").read_text(encoding="utf-8")),
                        media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@page_router.get("/school-hub-sw.js")
def school_hub_service_worker():
    return FileResponse(core.STATIC / "school-hub-sw.js", media_type="text/javascript",
                        headers={"Service-Worker-Allowed": "/school-hub/", "Cache-Control": "no-cache"})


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
