"""Private LearnLive learning-library storage, authorization and local retrieval.

This module deliberately uses its own SQLite database and storage root.  It never
reads AuraScan face embeddings or writes school academic records into AuraScan
 tables. Uploaded bytes, conversations, datasets and model weights are encrypted
 with a local AES-GCM key. Inference uses the project-owned local engine or its
 explicitly labelled extractive knowledge fallback; no model is downloaded implicitly.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree

import httpx
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import HTTPException, Request
from PIL import Image
from pypdf import PdfReader

from app import main as core
from app import school_hub as school_hub_auth

ROOT = Path(os.environ.get("LEARNLIVE_DATA") or (core.DATA / "learn-live")).resolve()
DB_PATH = ROOT / "learn-live.db"
STORAGE = ROOT / "storage"
TMP = ROOT / "tmp"
BACKUPS = ROOT / "backups"
for directory in (ROOT, STORAGE, TMP, BACKUPS, *(STORAGE / name for name in (
    "quarantine", "teacher-review", "library", "approved-knowledge", "student-notes",
    "academic-records", "training-data", "model-weights", "audit-logs",
))):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        directory.chmod(0o700)
    except OSError:
        pass

MAX_UPLOAD = int(os.environ.get("LEARNLIVE_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
MAX_TEXT = 250_000
Image.MAX_IMAGE_PIXELS = 20_000_000
ALLOWED_EXTENSIONS = {
    ".txt": "text/plain", ".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
}
APPROVED_STATUSES = {"APPROVED_PRIVATE", "APPROVED_CLASS", "APPROVED_SCHOOL"}
# "General" is a system bucket for private notes, not a prescribed curriculum.
# New schools receive their actual subjects from School Hub or administrator setup;
# no Biology/Mathematics/etc. list is silently imposed on a school.
DEFAULT_SUBJECTS = ["General"]

_DB_LOCK = threading.RLock()
_VAULT_LOCK = threading.Lock()


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=5000")
    connection.execute("PRAGMA secure_delete=ON")
    return connection


def init_db() -> None:
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _DB_LOCK, db() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS ll_schools(
                id INTEGER PRIMARY KEY, school_key TEXT UNIQUE NOT NULL, name TEXT NOT NULL, active INTEGER DEFAULT 1);
            CREATE TABLE IF NOT EXISTS ll_ai_access(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, external_user_id TEXT NOT NULL,
                role TEXT NOT NULL, approved INTEGER DEFAULT 0, subjects TEXT DEFAULT '[]', class_ids TEXT DEFAULT '[]',
                created_at TEXT, updated_at TEXT, UNIQUE(school_id,external_user_id));
            CREATE TABLE IF NOT EXISTS ll_subjects(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL, enabled INTEGER DEFAULT 1,
                UNIQUE(school_id,name));
            CREATE TABLE IF NOT EXISTS ll_documents(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, owner_external_id TEXT NOT NULL, owner_name TEXT DEFAULT '',
                area TEXT NOT NULL, storage_area TEXT NOT NULL, storage_name TEXT NOT NULL UNIQUE,
                extracted_text BLOB, original_name TEXT NOT NULL, content_type TEXT NOT NULL, size INTEGER NOT NULL,
                status TEXT NOT NULL, visibility TEXT NOT NULL, class_ids TEXT DEFAULT '[]', subject TEXT DEFAULT 'General',
                academic_year TEXT DEFAULT '', term TEXT DEFAULT '', version INTEGER DEFAULT 1, share_requested INTEGER DEFAULT 0,
                supersedes_id INTEGER DEFAULT NULL,
                security_scan TEXT DEFAULT 'PENDING_SECURITY_SCAN', extraction_status TEXT DEFAULT 'QUEUED', error TEXT DEFAULT '',
                created_at TEXT, updated_at TEXT, deleted_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_jobs(
                id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                status TEXT NOT NULL, attempts INTEGER DEFAULT 0, error TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_chunks(
                id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL, school_id INTEGER NOT NULL, ordinal INTEGER NOT NULL,
                heading TEXT DEFAULT '', content BLOB NOT NULL, embedding BLOB NOT NULL, active INTEGER DEFAULT 1,
                UNIQUE(document_id,ordinal));
            CREATE TABLE IF NOT EXISTS ll_conversations(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, external_user_id TEXT NOT NULL,
                title TEXT DEFAULT 'Learning conversation', created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_messages(
                id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                external_user_id TEXT NOT NULL, role TEXT NOT NULL, content BLOB NOT NULL, sources TEXT DEFAULT '[]',
                model_status TEXT DEFAULT '', created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_brain_progress(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, external_user_id TEXT NOT NULL,
                structure_id TEXT NOT NULL, activity_type TEXT NOT NULL, score REAL DEFAULT 0, max_score REAL DEFAULT 1,
                created_at TEXT, updated_at TEXT, UNIQUE(school_id,external_user_id,structure_id,activity_type));
            CREATE TABLE IF NOT EXISTS ll_brain_assignments(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, teacher_external_id TEXT NOT NULL,
                title TEXT NOT NULL, structure_id TEXT NOT NULL, class_ids TEXT NOT NULL, due_date TEXT DEFAULT '', created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_brain_assignment_progress(
                id INTEGER PRIMARY KEY, assignment_id INTEGER NOT NULL, school_id INTEGER NOT NULL,
                external_user_id TEXT NOT NULL, score REAL DEFAULT 0, max_score REAL DEFAULT 1, submitted_at TEXT,
                UNIQUE(assignment_id,external_user_id));
            CREATE TABLE IF NOT EXISTS ll_learning_events(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, external_user_id TEXT NOT NULL,
                subject TEXT DEFAULT '', topic TEXT NOT NULL, observation TEXT NOT NULL,
                source_type TEXT NOT NULL, source_id TEXT DEFAULT '', needs_revision TEXT DEFAULT '', created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_academic_records(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, external_user_id TEXT NOT NULL,
                source_type TEXT NOT NULL, source_id TEXT NOT NULL, subject TEXT DEFAULT '', marks REAL,
                feedback BLOB NOT NULL, created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_settings(
                school_id INTEGER PRIMARY KEY, ai_enabled INTEGER DEFAULT 1, retention_days INTEGER DEFAULT 365,
                storage_quota_bytes INTEGER DEFAULT 1073741824, assessment_restrictions TEXT DEFAULT '{}', updated_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_audit(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, actor_external_id TEXT NOT NULL,
                action TEXT NOT NULL, detail TEXT DEFAULT '', created_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_knowledge_items(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, document_id INTEGER NOT NULL,
                subject TEXT NOT NULL, version INTEGER NOT NULL, search_status TEXT NOT NULL,
                indexed_at TEXT, UNIQUE(document_id,version));
            CREATE TABLE IF NOT EXISTS ll_training_candidates(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, document_id INTEGER NOT NULL,
                ordinal INTEGER NOT NULL, subject TEXT NOT NULL, question BLOB NOT NULL, answer BLOB NOT NULL,
                status TEXT NOT NULL, reason TEXT DEFAULT '', cleaned INTEGER DEFAULT 0,
                anonymized INTEGER DEFAULT 0, dedup_hash TEXT DEFAULT '', created_at TEXT,
                UNIQUE(document_id,ordinal));
            CREATE TABLE IF NOT EXISTS ll_training_datasets(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, name TEXT NOT NULL, status TEXT NOT NULL,
                payload BLOB NOT NULL, storage_name TEXT NOT NULL, example_count INTEGER DEFAULT 0, source_count INTEGER DEFAULT 0,
                created_by TEXT NOT NULL, created_at TEXT, approved_by TEXT, approved_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_training_runs(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, dataset_id INTEGER NOT NULL,
                status TEXT NOT NULL, pause_requested INTEGER DEFAULT 0, created_by TEXT NOT NULL,
                model_id INTEGER, error TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_models(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, version TEXT NOT NULL, status TEXT NOT NULL,
                storage_area TEXT NOT NULL, storage_name TEXT NOT NULL, weights_sha256 TEXT NOT NULL,
                config TEXT NOT NULL, metrics TEXT DEFAULT '{}', training_run_id INTEGER,
                created_by TEXT NOT NULL, created_at TEXT, promoted_at TEXT);
            CREATE TABLE IF NOT EXISTS ll_feedback_reviews(
                id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, academic_record_id INTEGER NOT NULL,
                subject TEXT NOT NULL, topic TEXT NOT NULL, explanation BLOB NOT NULL,
                difficulty TEXT DEFAULT '', status TEXT NOT NULL, document_id INTEGER,
                created_at TEXT, reviewed_by TEXT, reviewed_at TEXT);
            CREATE INDEX IF NOT EXISTS idx_ll_documents_school ON ll_documents(school_id,status,area);
            CREATE INDEX IF NOT EXISTS idx_ll_chunks_school ON ll_chunks(school_id,document_id,active);
            CREATE INDEX IF NOT EXISTS idx_ll_messages_user ON ll_messages(school_id,external_user_id,conversation_id);
            CREATE INDEX IF NOT EXISTS idx_ll_progress_user ON ll_brain_progress(school_id,external_user_id);
            CREATE INDEX IF NOT EXISTS idx_ll_knowledge_school ON ll_knowledge_items(school_id,search_status);
            CREATE INDEX IF NOT EXISTS idx_ll_candidates_school ON ll_training_candidates(school_id,status);
            CREATE INDEX IF NOT EXISTS idx_ll_models_school ON ll_models(school_id,status);
            CREATE INDEX IF NOT EXISTS idx_ll_training_runs_school ON ll_training_runs(school_id,status);
            """
        )
        # Additive migrations keep existing installations intact.
        columns = {row[1] for row in connection.execute("PRAGMA table_info(ll_documents)")}
        if "supersedes_id" not in columns:
            connection.execute("ALTER TABLE ll_documents ADD COLUMN supersedes_id INTEGER DEFAULT NULL")
        # Additive, non-destructive migrations for school-owned curriculum and
        # the private model/training registry. Existing portals and records stay.
        for table, additions in {
            "ll_documents": {
                "security_flags": "TEXT DEFAULT '[]'", "indexed_at": "TEXT",
            },
            "ll_subjects": {
                "curriculum": "TEXT DEFAULT ''", "syllabus": "TEXT DEFAULT ''", "grade": "TEXT DEFAULT ''",
                "class_ids": "TEXT DEFAULT '[]'", "topics": "TEXT DEFAULT '[]'",
                "learning_objectives": "TEXT DEFAULT '[]'", "teacher_external_ids": "TEXT DEFAULT '[]'",
            },
            "ll_academic_records": {"class_ids": "TEXT DEFAULT '[]'"},
            "ll_training_datasets": {"storage_name": "TEXT DEFAULT ''"},
        }.items():
            existing = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            for name, definition in additions.items():
                if name not in existing:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        connection.execute("PRAGMA user_version=3")
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        pass


def now() -> str:
    return core.now_iso()


def audit(connection: sqlite3.Connection, identity: dict, school_id: int, action: str, detail: str = "") -> None:
    timestamp = now()
    actor = str(identity.get("external_user_id") or "system")
    connection.execute(
        "INSERT INTO ll_audit(school_id,actor_external_id,action,detail,created_at) VALUES(?,?,?,?,?)",
        (school_id, actor, action, str(detail)[:1000], timestamp),
    )
    # Keep a second, encrypted, append-only audit area with its own permissions.
    # The SQLite row remains the query interface; this file supports offline review.
    try:
        directory = _area_directory("audit-logs", int(school_id))
        path = directory / f"{timestamp.replace(' ', 'T').replace(':', '')}-{secrets.token_hex(6)}.jsonl.enc"
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        record = json.dumps({"school_id": int(school_id), "actor": actor, "action": action,
                             "detail": str(detail)[:1000], "created_at": timestamp}, ensure_ascii=False).encode("utf-8")
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(seal(record) + b"\n")
        path.chmod(0o600)
    except (OSError, ValueError):
        # The transactional audit row is authoritative if a filesystem is read-only.
        pass


# ---------------------------------------------------------------------------
# Local encryption and randomized private files


def _vault_key() -> bytes:
    path = ROOT / "vault.key"
    if path.exists():
        key = path.read_bytes()
        if len(key) == 32:
            return key
        raise RuntimeError("LearnLive vault key must contain 32 bytes")
    with _VAULT_LOCK:
        if path.exists():
            return path.read_bytes()
        key = secrets.token_bytes(32)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key)
        path.chmod(0o600)
        return key


def seal(data: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    return b"LLv1" + nonce + AESGCM(_vault_key()).encrypt(nonce, data, b"learn-live-v1")


def open_secret(data: bytes) -> bytes:
    if not data.startswith(b"LLv1") or len(data) < 28:
        raise ValueError("Invalid LearnLive encrypted payload")
    return AESGCM(_vault_key()).decrypt(data[4:16], data[16:], b"learn-live-v1")


def seal_text(text: str) -> bytes:
    return seal(text.encode("utf-8"))


def open_text(value: bytes | str) -> str:
    if isinstance(value, str):
        value = value.encode("utf-8")
    return open_secret(value).decode("utf-8")


def _safe_component(value: Any, fallback: str = "general") -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value or fallback)).strip("-.")
    return (text or fallback)[:80]


def _area_directory(area: str, school_id: int, owner: str = "") -> Path:
    if area not in {"quarantine", "teacher-review", "library", "approved-knowledge", "student-notes", "academic-records", "training-data", "model-weights", "audit-logs"}:
        raise ValueError("Unknown storage area")
    directory = STORAGE / area / str(int(school_id))
    if area == "student-notes":
        directory = directory / hashlib.sha256(owner.encode("utf-8")).hexdigest()[:24]
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        directory.chmod(0o700)
    except OSError:
        pass
    return directory


def _storage_path(storage_area: str, storage_name: str, school_id: int, owner: str = "") -> Path:
    # storage_name is always a relative randomized name beneath its area/school.
    if Path(storage_name).is_absolute() or ".." in Path(storage_name).parts:
        raise ValueError("Unsafe storage path")
    base = _area_directory(storage_area, school_id, owner).resolve()
    path = (base / storage_name).resolve()
    if base not in path.parents:
        raise ValueError("Storage path escapes its private area")
    return path


def check_storage_quota(connection: sqlite3.Connection, school_id: int, incoming_size: int) -> None:
    settings = connection.execute("SELECT storage_quota_bytes FROM ll_settings WHERE school_id=?", (school_id,)).fetchone()
    quota = int(settings[0]) if settings else 1024 * 1024 * 1024
    used = int(connection.execute(
        "SELECT COALESCE(SUM(size),0) FROM ll_documents WHERE school_id=? AND deleted_at IS NULL", (school_id,),
    ).fetchone()[0])
    if incoming_size < 0 or used + incoming_size > quota:
        raise HTTPException(413, "The school's protected storage quota would be exceeded")


def write_private_file(area: str, school_id: int, owner: str, data: bytes, original_name: str = "") -> str:
    directory = _area_directory(area, school_id, owner)
    name = f"{secrets.token_hex(20)}.enc"
    path = directory / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(seal(data))
    path.chmod(0o600)
    return name


def read_private_file(document: sqlite3.Row) -> bytes:
    path = _storage_path(document["storage_area"], document["storage_name"], document["school_id"], document["owner_external_id"])
    if not path.is_file():
        raise FileNotFoundError("Private file not found")
    return open_secret(path.read_bytes())


def move_private_file(document: sqlite3.Row, new_area: str) -> str:
    old_path = _storage_path(document["storage_area"], document["storage_name"], document["school_id"], document["owner_external_id"])
    directory = _area_directory(new_area, document["school_id"], document["owner_external_id"])
    new_name = f"{secrets.token_hex(20)}.enc"
    new_path = directory / new_name
    if not old_path.is_file():
        raise FileNotFoundError("Private file not found")
    os.replace(old_path, new_path)
    new_path.chmod(0o600)
    return new_name


def delete_private_file(document: sqlite3.Row) -> None:
    try:
        path = _storage_path(document["storage_area"], document["storage_name"], document["school_id"], document["owner_external_id"])
        if path.is_file():
            # Best-effort secure deletion for the private file.  SQLite uses
            # secure_delete as well; SSD wear-leveling can prevent physical
            # erasure, which is documented in the deployment report.
            size = path.stat().st_size
            with path.open("r+b") as handle:
                handle.write(secrets.token_bytes(size))
                handle.flush()
                os.fsync(handle.fileno())
            path.unlink()
    except (OSError, ValueError):
        # Metadata is still marked deleted; an operator can securely wipe a
        # orphaned file during the documented storage-maintenance procedure.
        pass


# ---------------------------------------------------------------------------
# Authentication and tenant identity


def _bearer(request: Request) -> str:
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return request.headers.get("x-auth-token", "").strip()


def _school_hub_classes(school_id: int, user: dict) -> list[int]:
    with core.db() as connection:
        if user["role"] == "student":
            rows = connection.execute(
                "SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1", (school_id, user["id"]),
            ).fetchall()
        elif user["role"] in school_hub_auth.PARENT_ROLES:
            rows = connection.execute(
                """SELECT DISTINCT e.class_id FROM sh_parent_links l JOIN sh_enrollments e
                   ON e.school_id=l.school_id AND e.student_id=l.student_id AND e.active=1
                   WHERE l.school_id=? AND l.parent_id=? AND l.active=1""", (school_id, user["id"]),
            ).fetchall()
        elif school_hub_auth._can_manage_all(user):
            rows = connection.execute("SELECT id AS class_id FROM sh_classes WHERE school_id=? AND active=1", (school_id,)).fetchall()
        else:
            rows = connection.execute(
                """SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1
                   UNION SELECT id AS class_id FROM sh_classes WHERE school_id=? AND class_teacher_id=? AND active=1""",
                (school_id, user["id"], school_id, user["id"]),
            ).fetchall()
        return sorted({int(row[0]) for row in rows})


def _school_hub_linked_children(school_id: int, user_id: int) -> list[int]:
    with core.db() as connection:
        return [int(row[0]) for row in connection.execute(
            "SELECT student_id FROM sh_parent_links WHERE school_id=? AND parent_id=? AND active=1", (school_id, user_id),
        )]


def _school_hub_identity(raw: str) -> Optional[dict]:
    user = school_hub_auth._user_for_token(raw)
    if not user:
        return None
    school_id = int(user["school_id"])
    linked = _school_hub_linked_children(school_id, int(user["id"])) if user["role"] in school_hub_auth.PARENT_ROLES else []
    return {
        "source": "school_hub", "school_key": f"school-hub:{school_id}", "school_name": user.get("school_name", "School"),
        "external_user_id": f"school-hub:{int(user['id'])}", "numeric_user_id": int(user["id"]),
        "name": user.get("full_name") or user.get("username") or "School user", "role": user["role"],
        "class_ids": _school_hub_classes(school_id, user), "linked_student_ids": [f"school-hub:{x}" for x in linked],
        "can_admin": school_hub_auth._can_grant_permissions(user), "permissions": user.get("permissions", []),
    }


def _supabase_identity(raw: str, requested_school: str = "") -> Optional[dict]:
    base_url = (os.environ.get("NEXT_PUBLIC_SUPABASE_URL") or os.environ.get("VITE_SUPABASE_URL") or "").strip().rstrip("/")
    anon_key = (os.environ.get("SUPABASE_ANON_KEY") or os.environ.get("VITE_SUPABASE_ANON_KEY") or "").strip()
    if not base_url or not anon_key:
        return None
    try:
        response = httpx.get(
            base_url + "/auth/v1/user", headers={"Authorization": "Bearer " + raw, "apikey": anon_key}, timeout=8,
        )
        if response.status_code != 200:
            return None
        account = response.json()
        external_id = str(account.get("id") or "")
        if not external_id:
            return None
        external_user_id = "supabase:" + external_id
        with db() as connection:
            rows = connection.execute(
                """SELECT a.*,s.school_key,s.name AS school_name FROM ll_ai_access a
                   JOIN ll_schools s ON s.id=a.school_id AND s.active=1 WHERE a.external_user_id=?""",
                (external_user_id,),
            ).fetchall()
        if requested_school:
            rows = [row for row in rows if row["school_key"] == requested_school]
        if len(rows) != 1:
            # A user with memberships in several schools must explicitly choose
            # one; never silently select a tenant on their behalf.
            return {
                "source": "supabase", "school_key": "", "school_name": "", "school_candidates": [
                    {"school_key": row["school_key"], "name": row["school_name"]} for row in rows
                ], "external_user_id": external_user_id, "numeric_user_id": external_id,
                "name": account.get("user_metadata", {}).get("full_name") or account.get("email") or "Learner",
                "role": "unapproved", "class_ids": [], "linked_student_ids": [], "can_admin": False, "permissions": [],
            }
        access = rows[0]
        return {
            "source": "supabase", "school_key": access["school_key"], "school_name": access["school_name"],
            "external_user_id": external_user_id, "numeric_user_id": external_id,
            "name": account.get("user_metadata", {}).get("full_name") or account.get("email") or "Learner",
            "role": access["role"], "class_ids": json.loads(access["class_ids"] or "[]"),
            "linked_student_ids": [], "can_admin": access["role"] in {"school_admin", "principal", "admin"} and bool(access["approved"]),
            "permissions": [], "access_approved": bool(access["approved"]),
        }
    except (httpx.HTTPError, ValueError, TypeError, json.JSONDecodeError):
        return None


def _aurascan_identity(raw: str) -> Optional[dict]:
    try:
        user = core.verify_token(raw)
    except Exception:
        return None
    if not user:
        return None
    return {
        "source": "aurascan", "school_key": "aurascan:default", "school_name": core.get_settings().get("org_name", "AuraScan"),
        "external_user_id": f"aurascan:{int(user['id'])}", "numeric_user_id": int(user["id"]),
        "name": user.get("full_name") or user.get("username") or "AuraScan user",
        "role": "school_admin" if user.get("role") == "admin" else "viewer", "class_ids": [], "linked_student_ids": [],
        "can_admin": user.get("role") == "admin", "permissions": [],
    }


def identity_from_request(request: Request) -> dict:
    raw = _bearer(request)
    if not raw:
        raise HTTPException(401, "Sign in to use LearnLive learning tools")
    identity = _school_hub_identity(raw)
    if identity:
        return identity
    identity = _supabase_identity(raw, request.headers.get("x-learnlive-school", "").strip())
    if identity:
        return identity
    identity = _aurascan_identity(raw)
    if identity:
        return identity
    raise HTTPException(401, "Your session is invalid or has expired")


def school_for_identity(connection: sqlite3.Connection, identity: dict, create: bool = True) -> sqlite3.Row:
    key = identity.get("school_key", "")
    if not key:
        raise HTTPException(400, "Choose one of your school memberships before continuing")
    row = connection.execute("SELECT * FROM ll_schools WHERE school_key=? AND active=1", (key,)).fetchone()
    if row:
        return row
    if not create or identity.get("source") not in {"school_hub", "aurascan"}:
        raise HTTPException(403, "You are not a member of this school")
    school_id = connection.execute(
        "INSERT INTO ll_schools(school_key,name,active) VALUES(?,?,1)", (key, identity.get("school_name") or key),
    ).lastrowid
    subject_names = set(DEFAULT_SUBJECTS)
    match = re.fullmatch(r"school-hub:(\d+)", identity.get("school_key", ""))
    if match:
        # School Hub's own subject configuration is the curriculum source when
        # it exists. LearnLive does not invent a fixed subject list for a school.
        try:
            with core.db() as school_db:
                rows = school_db.execute(
                    "SELECT name FROM sh_subjects WHERE school_id=? AND active=1", (int(match.group(1)),),
                ).fetchall()
            subject_names.update(str(row[0]).strip() for row in rows if str(row[0]).strip())
        except sqlite3.Error:
            pass
    for subject in sorted(subject_names):
        connection.execute("INSERT OR IGNORE INTO ll_subjects(school_id,name,enabled) VALUES(?,?,1)", (school_id, subject))
    connection.execute(
        "INSERT OR IGNORE INTO ll_settings(school_id,updated_at) VALUES(?,?)", (school_id, now()),
    )
    return connection.execute("SELECT * FROM ll_schools WHERE id=?", (school_id,)).fetchone()


def access_for_identity(connection: sqlite3.Connection, identity: dict, school: sqlite3.Row) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM ll_ai_access WHERE school_id=? AND external_user_id=?", (school["id"], identity["external_user_id"]),
    ).fetchone()
    if row:
        return row
    # School Hub identity is verified by the existing school service.  AI access
    # remains explicitly unapproved until an administrator grants it.
    connection.execute(
        """INSERT INTO ll_ai_access(school_id,external_user_id,role,approved,subjects,class_ids,created_at,updated_at)
           VALUES(?,?,?,?,?,?,?,?)""",
        (school["id"], identity["external_user_id"], identity["role"], 0, "[]", json.dumps(identity.get("class_ids", [])), now(), now()),
    )
    return connection.execute(
        "SELECT * FROM ll_ai_access WHERE school_id=? AND external_user_id=?", (school["id"], identity["external_user_id"]),
    ).fetchone()


def is_admin(identity: dict, access: sqlite3.Row | None = None) -> bool:
    if identity.get("can_admin"):
        return True
    return bool(access and access["approved"] and access["role"] in {"school_admin", "principal", "admin"})


def require_ai_connection(request: Request):
    identity = identity_from_request(request)
    connection = db()
    try:
        school = school_for_identity(connection, identity)
        access = access_for_identity(connection, identity, school)
        return identity, connection, school, access
    except Exception:
        connection.close()
        raise


def require_ai_access(request: Request, subject: str = ""):
    identity, connection, school, access = require_ai_connection(request)
    try:
        if not access["approved"] and not is_admin(identity, access):
            raise HTTPException(403, "An administrator has not approved this account for LearnLive AI")
        settings = connection.execute("SELECT * FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()
        if settings and not settings["ai_enabled"]:
            raise HTTPException(403, "LearnLive AI is disabled for this school")
        if subject:
            allowed = json.loads(access["subjects"] or "[]")
            enabled = {row[0] for row in connection.execute(
                "SELECT name FROM ll_subjects WHERE school_id=? AND enabled=1", (school["id"],),
            )}
            if allowed and subject not in allowed:
                raise HTTPException(403, "This subject is not permitted for your account")
            if subject not in enabled:
                raise HTTPException(403, "This subject is disabled for your school")
            subject_row = connection.execute(
                "SELECT class_ids,teacher_external_ids FROM ll_subjects WHERE school_id=? AND name=?", (school["id"], subject),
            ).fetchone()
            if subject_row:
                teacher_ids = set(json.loads(subject_row["teacher_external_ids"] or "[]"))
                subject_classes = set(json.loads(subject_row["class_ids"] or "[]"))
                if teacher_ids and identity.get("role") in school_hub_auth.TEACHER_ROLES and identity["external_user_id"] not in teacher_ids and not is_admin(identity, access):
                    raise HTTPException(403, "This subject is assigned to other teachers")
                if subject_classes and not subject_classes & set(identity.get("class_ids", [])) and not is_admin(identity, access):
                    raise HTTPException(403, "This subject is not assigned to your class")
        return identity, connection, school, access
    except Exception:
        connection.close()
        raise


def require_admin(request: Request):
    identity, connection, school, access = require_ai_connection(request)
    try:
        if not is_admin(identity, access):
            raise HTTPException(403, "School AI administration requires an authorized administrator")
        return identity, connection, school, access
    except Exception:
        connection.close()
        raise


# ---------------------------------------------------------------------------
# Upload safety, parsing and local feature-hash embeddings


class ExtractionUnavailable(RuntimeError):
    pass


def _zip_is_dangerous(archive: zipfile.ZipFile) -> bool:
    dangerous = ("vbaproject", "activex", "embeddings/", "oleobject", "macros", ".exe", ".dll", ".js", ".vbs", ".bat")
    for info in archive.infolist():
        name = info.filename.lower()
        if info.flag_bits & 0x1 or any(part in name for part in dangerous):
            return True
    return False


_FACE_DETECTOR = None
_FACE_DETECTOR_LOCK = threading.Lock()


def _image_has_face(data: bytes) -> bool:
    """Detect faces locally; never send the image to a recognition/AI service."""
    global _FACE_DETECTOR
    model = core.MODELS / "face_detection_yunet_2023mar.onnx"
    if not model.is_file():
        raise ExtractionUnavailable("Face-image safety detection is unavailable; image upload is blocked")
    with _FACE_DETECTOR_LOCK:
        if _FACE_DETECTOR is None:
            _FACE_DETECTOR = core.cv2.FaceDetectorYN.create(
                str(model), "", (320, 320), score_threshold=0.6, nms_threshold=0.3, top_k=5000,
            )
        with Image.open(io.BytesIO(data)) as image:
            rgb = image.convert("RGB")
            array = core.np.asarray(rgb)
            bgr = core.cv2.cvtColor(array, core.cv2.COLOR_RGB2BGR)
            _FACE_DETECTOR.setInputSize((bgr.shape[1], bgr.shape[0]))
            _result, faces = _FACE_DETECTOR.detect(bgr)
            return faces is not None and len(faces) > 0


def _validate_bytes(data: bytes, original_name: str, biometric: bool = False) -> str:
    if biometric:
        raise HTTPException(400, "Biometric records and face images cannot enter the AI knowledge system")
    extension = Path(original_name).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "Unsupported file type; use PDF, DOCX, PPTX, TXT, PNG, JPG or WEBP")
    if not data or len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File is empty or exceeds the upload limit")
    if data.startswith((b"MZ", b"\x7fELF")):
        raise HTTPException(400, "Executable files are not accepted")
    if extension == ".pdf":
        if not data.startswith(b"%PDF"):
            raise HTTPException(400, "The PDF signature is invalid")
        upper = data.upper()
        if any(marker in upper for marker in (b"/JAVASCRIPT", b"/EMBEDDEDFILES", b"/LAUNCH", b"/OPENACTION")):
            raise HTTPException(400, "PDF active content and embedded files are not accepted")
    if extension in {".docx", ".pptx"}:
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if _zip_is_dangerous(archive):
                    raise HTTPException(400, "Macros, embedded objects and active content are not accepted")
                if sum(item.file_size for item in archive.infolist()) > 30 * 1024 * 1024 or len(archive.infolist()) > 200:
                    raise HTTPException(400, "Document archive exceeds safety limits")
        except zipfile.BadZipFile:
            raise HTTPException(400, "The Office document is not a valid archive")
    if extension in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > Image.MAX_IMAGE_PIXELS:
                    raise HTTPException(400, "Image dimensions exceed the safety limit")
                image.verify()
            if _image_has_face(data):
                raise HTTPException(400, "Face images and biometric records cannot enter the AI knowledge system")
        except HTTPException:
            raise
        except ExtractionUnavailable:
            raise
        except Exception:
            raise HTTPException(400, "The image is invalid or unsafe to parse")
    return extension


def _scan_bytes(data: bytes, original_name: str) -> str:
    """Run a local signature scan; ClamAV is used when the operator installed it."""
    extension = Path(original_name).suffix.lower()
    if extension in {".docx", ".pptx"}:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if _zip_is_dangerous(archive):
                return "rejected"
    scanner = shutil.which("clamscan")
    if scanner:
        path = TMP / (secrets.token_hex(16) + ".upload")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        try:
            result = subprocess.run([scanner, "--no-summary", str(path)], capture_output=True, timeout=30, check=False)
            if result.returncode == 1:
                return "rejected"
            if result.returncode != 0:
                raise ExtractionUnavailable("The local malware scanner could not complete")
            return "passed_clamav"
        finally:
            path.unlink(missing_ok=True)
    # This is explicitly a heuristic signature check, not a claim of a certified
    # anti-malware scan.  Approval records which scanner was actually used.
    suspicious = (b"vbaProject", b"ActiveX", b"\x4d\x5a", b"\x7fELF")
    return "rejected" if any(marker in data for marker in suspicious) else "passed_builtin_signature"


def _office_text(data: bytes, extension: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if _zip_is_dangerous(archive):
            raise ValueError("Active content is not allowed")
        if extension == ".docx":
            names = ["word/document.xml"]
        else:
            names = sorted(name for name in archive.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", name))
        chunks = []
        for name in names:
            if name not in archive.namelist():
                continue
            xml = archive.read(name)
            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                raise ValueError("DTD and entity declarations are not accepted")
            root = ElementTree.fromstring(xml)
            chunks.extend(element.text or "" for element in root.iter() if element.text and element.tag.rsplit("}", 1)[-1] in {"t", "text"})
        return "\n".join(chunks)


def extract_text(data: bytes, original_name: str) -> str:
    extension = Path(original_name).suffix.lower()
    if extension == ".txt":
        return data.decode("utf-8-sig")
    if extension == ".pdf":
        reader = PdfReader(io.BytesIO(data), strict=True)
        if len(reader.pages) > 100:
            raise ValueError("PDF has too many pages")
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if extension in {".docx", ".pptx"}:
        return _office_text(data, extension)
    if extension in {".png", ".jpg", ".jpeg", ".webp"}:
        scanner = shutil.which("tesseract")
        if not scanner:
            raise ExtractionUnavailable("OCR is BLOCKED: install the local tesseract binary; no image text was invented")
        path = TMP / (secrets.token_hex(16) + Path(original_name).suffix)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        try:
            result = subprocess.run([scanner, str(path), "stdout"], capture_output=True, timeout=45, check=False)
            if result.returncode != 0:
                raise ExtractionUnavailable("The local OCR engine could not read this image")
            return result.stdout.decode("utf-8", "replace")
        finally:
            path.unlink(missing_ok=True)
    raise ExtractionUnavailable("This format is not supported")


def embedding(text: str, dimensions: int = 256) -> list[float]:
    """Deterministic local feature hashing; no pretrained weights or network service."""
    vector = [0.0] * dimensions
    for token in re.findall(r"[\w'-]+", text.lower(), flags=re.UNICODE):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def embedding_blob(text: str) -> bytes:
    return json.dumps(embedding(text), separators=(",", ":")).encode("ascii")


def chunks_from_text(text: str) -> list[tuple[str, str]]:
    text = re.sub(r"\x00", "", text).strip()
    if not text:
        raise ValueError("No readable educational text was found")
    if len(text) > MAX_TEXT:
        raise ValueError("Extracted text exceeds the safe processing limit; split the document")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    chunks: list[tuple[str, str]] = []
    current: list[str] = []
    heading = "Educational notes"
    size = 0
    for line in lines:
        if len(line) < 100 and not line.endswith((".", "?", "!")):
            if current:
                chunks.append((heading, "\n".join(current)))
                current, size = [], 0
            heading = line[:160]
            continue
        current.append(line)
        size += len(line)
        if size >= 1400:
            chunks.append((heading, "\n".join(current)))
            current, size = [], 0
            heading = "Educational notes (continued)"
    if current:
        chunks.append((heading, "\n".join(current)))
    return chunks[:300]


def _prompt_injection_flags(text: str) -> list[str]:
    """Conservative local screen for instruction-override payloads.

    This is a safety filter, not an AI instruction-following system.  Flagged
    documents remain encrypted and unindexed until an operator rejects or clears
    the review; they are never executed.
    """
    patterns = {
        "instruction_override": r"\b(ignore|disregard|override|bypass)\s+(the\s+)?(previous|above|system|admin|permission|security)\b",
        "secret_disclosure": r"\b(reveal|show|print)\s+(the\s+)?(system|admin|password|secret|api[ _-]?key)\b",
        "role_override": r"\b(you are now|act as|pretend you are)\b[^\n.]{0,80}\b(admin|system|teacher|administrator)\b",
    }
    return [name for name, pattern in patterns.items() if re.search(pattern, text, re.I)]


def process_document(document_id: int) -> None:
    """Scan, parse and classify one upload without exposing it to retrieval."""
    with _DB_LOCK, db() as connection:
        document = connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone()
        if not document or document["deleted_at"] or document["status"] == "WITHDRAWN":
            return
        job = connection.execute("SELECT * FROM ll_jobs WHERE document_id=? ORDER BY id DESC LIMIT 1", (document_id,)).fetchone()
        connection.execute(
            "UPDATE ll_documents SET security_scan='PENDING_SECURITY_SCAN',security_flags='[]',extraction_status='PROCESSING',error='',updated_at=? WHERE id=?",
            (now(), document_id),
        )
        if job:
            connection.execute("UPDATE ll_jobs SET status='running',attempts=attempts+1,updated_at=? WHERE id=?", (now(), job["id"]))
        scan = "PENDING_SECURITY_SCAN"
        rejected = False
        try:
            original = read_private_file(document)
            _validate_bytes(original, document["original_name"])
            scan = _scan_bytes(original, document["original_name"])
            connection.execute("UPDATE ll_documents SET security_scan=? WHERE id=?", (scan, document_id))
            if scan == "rejected":
                rejected = True
                raise ValueError("The file failed local safety checks")
            text = extract_text(original, document["original_name"])
            flags = _prompt_injection_flags(text)
            connection.execute(
                "UPDATE ll_documents SET extracted_text=?,security_flags=?,extraction_status='EXTRACTED',error='' WHERE id=?",
                (seal_text(text), json.dumps(flags), document_id),
            )
            if flags:
                rejected = True
                raise ValueError("Potential prompt injection detected: " + ", ".join(flags))
            if document["area"] == "student-notes" and not document["share_requested"]:
                status, visibility = "APPROVED_PRIVATE", "private"
                new_area = "student-notes"
            else:
                status, visibility = "PENDING_REVIEW", "private"
                new_area = "teacher-review" if document["area"] == "library" else document["storage_area"]
            if new_area != document["storage_area"]:
                name = move_private_file(document, new_area)
                connection.execute(
                    "UPDATE ll_documents SET storage_area=?,storage_name=? WHERE id=?", (new_area, name, document_id),
                )
            connection.execute(
                "UPDATE ll_documents SET status=?,visibility=?,updated_at=? WHERE id=?", (status, visibility, now(), document_id),
            )
            if status == "APPROVED_PRIVATE":
                index_document(connection, document_id)
                job_status = "completed"
            else:
                job_status = "pending_review"
            if job:
                connection.execute("UPDATE ll_jobs SET status=?,error='',updated_at=? WHERE id=?", (job_status, now(), job["id"]))
            audit(connection, {"external_user_id": document["owner_external_id"]}, document["school_id"], "Document processed", f"document #{document_id}; {status}")
        except Exception as error:
            message = str(error)[:1000]
            status = "REJECTED" if rejected or scan == "rejected" else "PENDING_REVIEW"
            connection.execute(
                "UPDATE ll_documents SET status=?,extraction_status='BLOCKED',error=?,updated_at=? WHERE id=?",
                (status, message, now(), document_id),
            )
            if job:
                connection.execute("UPDATE ll_jobs SET status='failed',error=?,updated_at=? WHERE id=?", (message, now(), job["id"]))
            audit(connection, {"external_user_id": document["owner_external_id"]}, document["school_id"], "Document processing blocked", message)


def _training_sensitive(text: str) -> list[str]:
    """Conservative exclusions for automatic training-candidate cleaning."""
    patterns = {
        "email": r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b",
        "phone": r"(?<!\d)(?:\+?254|0)[7-9]\d{8}(?!\d)",
        "biometric": r"\b(biometric|face image|face recognition|iris scan)\b",
        "student_identifier": r"\b(student[ _-]?id|admission[ _-]?number|parent[ _-]?phone)\b",
        "marks": r"\b(marks?\s*[:=]|grade\s*[:=]|score\s*[:=])\b",
    }
    return [name for name, pattern in patterns.items() if re.search(pattern, text, re.I)]


def _register_knowledge_document(connection: sqlite3.Connection, document: sqlite3.Row, chunks: list[tuple[str, str]]) -> None:
    """Index approved passages and create separately cleaned training candidates."""
    shared = document["status"] in {"APPROVED_CLASS", "APPROVED_SCHOOL"}
    connection.execute(
        """INSERT INTO ll_knowledge_items(school_id,document_id,subject,version,search_status,indexed_at)
           VALUES(?,?,?,?,?,?) ON CONFLICT(document_id,version) DO UPDATE SET
           search_status=excluded.search_status,indexed_at=excluded.indexed_at,subject=excluded.subject""",
        (document["school_id"], document["id"], document["subject"], document["version"],
         "INDEXED" if shared else "PRIVATE", now()),
    )
    connection.execute("DELETE FROM ll_training_candidates WHERE document_id=?", (document["id"],))
    # Only school library material is eligible for automatic training candidates.
    # Shared private notes remain searchable only after explicit approval and are
    # never automatically used for model training.
    if not shared or document["area"] != "library":
        return
    for ordinal, (heading, content) in enumerate(chunks):
        sensitive = _training_sensitive(content)
        digest = hashlib.sha256(re.sub(r"\s+", " ", content.strip().lower()).encode("utf-8")).hexdigest()
        duplicate = connection.execute(
            "SELECT id FROM ll_training_candidates WHERE school_id=? AND dedup_hash=? AND status!='EXCLUDED' LIMIT 1",
            (document["school_id"], digest),
        ).fetchone()
        if sensitive:
            status, reason, cleaned, anonymized = "EXCLUDED", "sensitive: " + ",".join(sensitive), 0, 0
        elif len(content.strip()) < 40:
            status, reason, cleaned, anonymized = "EXCLUDED", "insufficient educational text", 0, 0
        elif duplicate:
            status, reason, cleaned, anonymized = "EXCLUDED", "duplicate passage", 1, 1
        else:
            status, reason, cleaned, anonymized = "CLEANED", "", 1, 1
        question = f"Explain {heading} in {document['subject']}."
        connection.execute(
            """INSERT INTO ll_training_candidates(school_id,document_id,ordinal,subject,question,answer,status,reason,cleaned,anonymized,dedup_hash,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (document["school_id"], document["id"], ordinal, document["subject"], seal_text(question), seal_text(content),
             status, reason, int(cleaned), int(anonymized), digest, now()),
        )


def index_document(connection: sqlite3.Connection, document_id: int) -> None:
    document = connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone()
    if not document or not document["extracted_text"]:
        raise ValueError("Document has no approved extracted text")
    if json.loads(document["security_flags"] or "[]"):
        raise ValueError("Document has unresolved safety flags and cannot be indexed")
    text = open_text(document["extracted_text"])
    chunks = chunks_from_text(text)
    connection.execute("DELETE FROM ll_chunks WHERE document_id=?", (document_id,))
    for ordinal, (heading, content) in enumerate(chunks):
        connection.execute(
            """INSERT INTO ll_chunks(document_id,school_id,ordinal,heading,content,embedding,active)
               VALUES(?,?,?,?,?,?,1)""",
            (document_id, document["school_id"], ordinal, heading[:160], seal_text(content), embedding_blob(content)),
        )
    new_area = document["storage_area"]
    if document["status"] in {"APPROVED_CLASS", "APPROVED_SCHOOL"}:
        new_area = "approved-knowledge"
    elif document["status"] == "APPROVED_PRIVATE":
        new_area = document["area"]
    if new_area != document["storage_area"]:
        name = move_private_file(document, new_area)
        connection.execute(
            "UPDATE ll_documents SET storage_area=?,storage_name=?,extraction_status='INDEXED',indexed_at=?,updated_at=? WHERE id=?",
            (new_area, name, now(), now(), document_id),
        )
    else:
        connection.execute(
            "UPDATE ll_documents SET extraction_status='INDEXED',indexed_at=?,updated_at=? WHERE id=?", (now(), now(), document_id),
        )
    approved = connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone()
    _register_knowledge_document(connection, approved, chunks)


def retire_knowledge_document(connection: sqlite3.Connection, document_id: int) -> None:
    connection.execute("UPDATE ll_knowledge_items SET search_status='WITHDRAWN' WHERE document_id=?", (document_id,))
    connection.execute("UPDATE ll_training_candidates SET status='EXCLUDED',reason='source withdrawn' WHERE document_id=?", (document_id,))


# ---------------------------------------------------------------------------
# Document authorization and authorized retrieval


def document_dict(row: sqlite3.Row) -> dict:
    result = dict(row)
    result.pop("extracted_text", None)
    result["class_ids"] = json.loads(result.get("class_ids") or "[]")
    return result


def get_document(connection: sqlite3.Connection, school: sqlite3.Row, document_id: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM ll_documents WHERE id=? AND school_id=?", (document_id, school["id"])).fetchone()
    if not row or row["deleted_at"]:
        raise HTTPException(404, "Learning document not found")
    return row


def can_read_document(identity: dict, document: sqlite3.Row, for_ai: bool = False) -> bool:
    pending = {"QUARANTINED", "PENDING_SECURITY_SCAN", "PENDING_REVIEW", "REJECTED"}
    if document["deleted_at"] or document["status"] not in APPROVED_STATUSES | pending:
        return False
    owner = identity["external_user_id"] == document["owner_external_id"]
    admin = identity.get("can_admin", False)
    area = document["area"]
    status = document["status"]
    if area == "quarantine":
        return False
    if status in pending:
        # An unsubmitted private note is not an administrator review item.
        if area == "student-notes" and not document["share_requested"]:
            return owner
        return owner or admin
    if for_ai and area == "student-notes" and status == "APPROVED_PRIVATE":
        # A student's private notes are personal, not shared AI knowledge.
        return False
    if area == "student-notes" and status == "APPROVED_PRIVATE":
        # Private notes remain owner-only even for school administrators.
        return owner
    if area == "academic-records":
        # Academic records are never AI knowledge, even when a teacher can view
        # the official record for an assigned class.
        if for_ai:
            return False
        if owner:
            return True
        if identity.get("role") in school_hub_auth.PARENT_ROLES or identity.get("role") == "student":
            return False
        classes = set(document["class_ids"] if isinstance(document["class_ids"], list) else json.loads(document["class_ids"] or "[]"))
        return bool(classes & set(identity.get("class_ids", []))) and (admin or identity.get("role") in school_hub_auth.TEACHER_ROLES)
    classes = set(document["class_ids"] if isinstance(document["class_ids"], list) else json.loads(document["class_ids"] or "[]"))
    identity_classes = set(identity.get("class_ids", []))
    if area == "student-notes" and not owner:
        # Parents receive only explicitly linked-child information. Teachers
        # and administrators may access notes explicitly shared with them.
        if identity.get("role") in school_hub_auth.PARENT_ROLES and document["owner_external_id"] not in identity.get("linked_student_ids", []):
            return False
        if not admin and identity.get("role") not in school_hub_auth.TEACHER_ROLES | {"student", "parent", "guardian", "viewer", "staff"}:
            return False
    if identity.get("role") in {"student", "parent", "guardian"} and area == "library" and document["visibility"] == "teacher":
        return False
    if status == "APPROVED_SCHOOL":
        return True
    if status == "APPROVED_CLASS":
        if not classes & identity_classes and not admin:
            return False
        if identity.get("role") == "student" and area == "library" and document["visibility"] == "teacher":
            return False
        return True
    if status == "APPROVED_PRIVATE":
        return owner
    return False


def authorized_document_rows(connection: sqlite3.Connection, identity: dict, school: sqlite3.Row, subject: str = "",
                             class_ids: set[int] | None = None, allowed_subjects: set[str] | None = None) -> list[sqlite3.Row]:
    rows = connection.execute(
        """SELECT d.* FROM ll_documents d WHERE d.school_id=? AND d.deleted_at IS NULL
           AND d.area <> 'academic-records'
           AND d.extraction_status = 'INDEXED'
           AND d.status IN ('APPROVED_PRIVATE','APPROVED_CLASS','APPROVED_SCHOOL') ORDER BY d.id LIMIT 500""",
        (school["id"],),
    ).fetchall()
    result = []
    for row in rows:
        if json.loads(row["security_flags"] or "[]"):
            continue
        if subject and row["subject"].casefold() != subject.casefold() and row["subject"].casefold() != "general":
            continue
        if allowed_subjects is not None and row["subject"].casefold() not in {name.casefold() for name in allowed_subjects}:
            continue
        if class_ids is not None and row["status"] == "APPROVED_CLASS":
            classes = set(row["class_ids"] if isinstance(row["class_ids"], list) else json.loads(row["class_ids"] or "[]"))
            if not classes & class_ids:
                continue
        if can_read_document(identity, row, for_ai=True):
            result.append(row)
    return result


def retrieve_sources(identity: dict, school: sqlite3.Row, subject: str, question: str, limit: int = 5,
                     class_ids: set[int] | None = None, allowed_subjects: set[str] | None = None) -> list[dict]:
    with db() as connection:
        documents = authorized_document_rows(connection, identity, school, subject, class_ids, allowed_subjects)
        if not documents:
            return []
        wanted = embedding(question)
        ranked = []
        question_tokens = set(re.findall(r"\w+", question.lower()))
        for document in documents:
            rows = connection.execute(
                "SELECT * FROM ll_chunks WHERE document_id=? AND school_id=? AND active=1 ORDER BY ordinal LIMIT 100",
                (document["id"], school["id"]),
            ).fetchall()
            for chunk in rows:
                try:
                    vector = json.loads(chunk["embedding"])
                    content = open_text(chunk["content"])
                except (ValueError, TypeError, json.JSONDecodeError):
                    continue
                score = sum(a * b for a, b in zip(wanted, vector))
                tokens = set(re.findall(r"\w+", content.lower()))
                score += 0.15 * len(question_tokens & tokens) / max(1, len(question_tokens))
                ranked.append((score, document, chunk, content))
        ranked.sort(key=lambda item: item[0], reverse=True)
        sources = []
        for score, document, chunk, content in ranked[:limit]:
            if score <= 0:
                continue
            sources.append({
                "score": round(score, 4), "document_id": document["id"], "title": document["original_name"],
                "subject": document["subject"], "version": document["version"], "area": document["area"],
                "heading": chunk["heading"], "excerpt": content[:1800], "status": document["status"],
            })
        return sources


# ---------------------------------------------------------------------------
# Private local engine interface (no external provider or implicit download)


def model_status(school_id: int | None = None) -> dict:
    from app import local_ai
    return local_ai.model_status(school_id)


def run_local_model(question: str, sources: list[dict], mode: str = "explain", school_id: int | None = None) -> dict:
    if school_id is None:
        raise ExtractionUnavailable("A school-scoped local model registry is required")
    from app import local_ai
    return local_ai.run_local_model(question, sources, mode, school_id)


# ---------------------------------------------------------------------------
# Controlled training datasets and marked-work feedback


def create_training_dataset(connection: sqlite3.Connection, school: sqlite3.Row, identity: dict,
                            name: str, candidate_ids: list[int] | None = None,
                            examples: list[dict] | None = None) -> int:
    """Build an encrypted draft dataset; approval is a separate admin action."""
    name = str(name or "Approved school passages").strip()[:160] or "Approved school passages"
    selected: list[dict] = []
    candidate_rows = []
    if examples is None:
        sql = "SELECT * FROM ll_training_candidates WHERE school_id=? AND status='CLEANED'"
        params: list[Any] = [school["id"]]
        if candidate_ids:
            sql += f" AND id IN ({','.join('?' for _ in candidate_ids)})"
            params.extend(int(value) for value in candidate_ids)
        candidate_rows = connection.execute(sql + " ORDER BY id", params).fetchall()
        for candidate in candidate_rows:
            selected.append({
                "question": open_text(candidate["question"]), "answer": open_text(candidate["answer"]),
                "subject": candidate["subject"], "source_document_id": candidate["document_id"],
                "source_version": connection.execute("SELECT version FROM ll_documents WHERE id=?", (candidate["document_id"],)).fetchone()[0],
            })
    else:
        if not isinstance(examples, list) or not examples:
            raise ValueError("Provide at least one approved question/answer example")
        for item in examples:
            if not isinstance(item, dict):
                raise ValueError("Each training example must be an object")
            document_id = int(item.get("source_document_id") or 0)
            document = connection.execute(
                "SELECT * FROM ll_documents WHERE id=? AND school_id=?", (document_id, school["id"]),
            ).fetchone()
            if not document or document["area"] != "library" or document["status"] not in {"APPROVED_CLASS", "APPROVED_SCHOOL"}:
                raise ValueError("Training examples must cite an approved school library document")
            question = str(item.get("question") or "").strip()[:4000]
            answer = str(item.get("answer") or "").strip()[:12000]
            subject = str(item.get("subject") or document["subject"]).strip()[:120]
            if not question or not answer:
                raise ValueError("Each custom training example needs a question and answer")
            if subject.casefold() != document["subject"].casefold():
                raise ValueError("Training example subject must match its approved source document")
            if json.loads(document["security_flags"] or "[]") or not document["extracted_text"]:
                raise ValueError("Training examples require an approved, safety-cleared source")
            source_text = open_text(document["extracted_text"])
            normalize = lambda value: re.sub(r"\s+", " ", value).strip()
            if normalize(answer) not in normalize(source_text):
                raise ValueError("Custom training answers must be exact passages from the cited approved document")
            selected.append({
                "question": question, "answer": answer, "subject": subject,
                "source_document_id": document_id, "source_version": document["version"],
            })
    cleaned: list[dict] = []
    seen: set[str] = set()
    for item in selected:
        if not item["question"] or not item["answer"]:
            continue
        sensitive = _training_sensitive(item["question"] + "\n" + item["answer"])
        if sensitive:
            continue
        digest = hashlib.sha256((item["question"].lower() + "\n" + item["answer"].lower()).encode("utf-8")).hexdigest()
        if digest in seen:
            continue
        seen.add(digest)
        item.update({"contains_personal_data": False, "contains_marks": False, "contains_biometric_data": False,
                     "cleaned": True, "anonymized": True})
        cleaned.append(item)
    if not cleaned:
        raise ValueError("No eligible, cleaned, non-sensitive examples remain")
    payload = {"format": 1, "examples": cleaned, "epochs": 3, "batch_size": 8}
    storage_name = write_private_file(
        "training-data", school["id"], identity["external_user_id"],
        json.dumps(payload, ensure_ascii=False).encode("utf-8"), "dataset.json",
    )
    cursor = connection.execute(
        """INSERT INTO ll_training_datasets(school_id,name,status,payload,storage_name,example_count,source_count,created_by,created_at,updated_at)
           VALUES(?,?, 'DRAFT',?,?,?,?,?,?,?)""",
        (school["id"], name, seal(json.dumps(payload, ensure_ascii=False).encode("utf-8")), storage_name, len(cleaned),
         len({item["source_document_id"] for item in cleaned}), identity["external_user_id"], now(), now()),
    )
    # The file and DB copy are both encrypted; the DB row is the registry metadata.
    if candidate_rows:
        connection.execute(
            f"UPDATE ll_training_candidates SET status='IN_DATASET' WHERE id IN ({','.join('?' for _ in candidate_rows)})",
            [row["id"] for row in candidate_rows],
        )
    audit(connection, identity, school["id"], "Training dataset drafted", f"dataset #{cursor.lastrowid}; examples={len(cleaned)}")
    return int(cursor.lastrowid)


def record_school_hub_grade(school_id: int, student_id: int, assignment: dict, grade: float, feedback: str, graded_by: int) -> bool:
    """Link authoritative feedback without inferring understanding from a mark."""
    try:
        identity = {
            "external_user_id": f"school-hub:{int(student_id)}", "school_key": f"school-hub:{int(school_id)}",
            "school_name": "School", "source": "school_hub",
        }
        with _DB_LOCK, db() as connection:
            school = school_for_identity(connection, identity)
            subject = str(assignment.get("subject") or "General")[:120]
            title = str(assignment.get("title") or "Assignment")[:160]
            class_ids = json.dumps([int(assignment["class_id"])] if assignment.get("class_id") is not None else [])
            cursor = connection.execute(
                """INSERT INTO ll_academic_records(school_id,external_user_id,source_type,source_id,subject,marks,feedback,class_ids,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (school["id"], identity["external_user_id"], "school_hub_submission", str(assignment.get("id") or ""),
                 subject, grade, seal_text(feedback or ""), class_ids, now()),
            )
            difficulty = ""
            match = re.search(r"(?:needs revision|struggles?|difficulty|misconception|review)[^.\n]{0,160}", feedback or "", re.I)
            if match:
                difficulty = match.group(0).strip()[:300]
            connection.execute(
                """INSERT INTO ll_learning_events(school_id,external_user_id,subject,topic,observation,source_type,source_id,needs_revision,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (school["id"], identity["external_user_id"], subject, title,
                 "Teacher feedback recorded; no understanding inference was made from the mark alone.",
                 "teacher_feedback", str(assignment.get("id") or ""), difficulty, now()),
            )
            if feedback.strip():
                connection.execute(
                    """INSERT INTO ll_feedback_reviews(school_id,academic_record_id,subject,topic,explanation,difficulty,status,created_at)
                       VALUES(?,?,?,?,?,?,'PENDING_REVIEW',?)""",
                    (school["id"], cursor.lastrowid, subject, title, seal_text(feedback.strip()), difficulty, now()),
                )
            audit(connection, {"external_user_id": f"school-hub:{int(graded_by)}"}, school["id"], "Academic feedback linked", f"submission assignment #{assignment.get('id') or ''}")
        return True
    except Exception:
        return False


def apply_retention(connection: sqlite3.Connection, school: sqlite3.Row, identity: dict) -> int:
    settings = connection.execute("SELECT retention_days FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()
    days = int(settings[0]) if settings else 365
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    rows = connection.execute(
        """SELECT * FROM ll_documents WHERE school_id=? AND deleted_at IS NULL
           AND area <> 'academic-records' AND created_at < ?""", (school["id"], cutoff),
    ).fetchall()
    for row in rows:
        connection.execute("UPDATE ll_documents SET status='DELETED',deleted_at=?,updated_at=?,extracted_text=NULL WHERE id=?", (now(), now(), row["id"]))
        connection.execute("UPDATE ll_chunks SET active=0,content=?,embedding=? WHERE document_id=?", (b"", b"", row["id"]))
        retire_knowledge_document(connection, row["id"])
        delete_private_file(row)
        audit(connection, identity, school["id"], "Retention deletion", f"document #{row['id']}")
    return len(rows)


def create_backup(identity: dict, school: sqlite3.Row) -> dict:
    destination = BACKUPS / f"learn-live-{school['id']}-{secrets.token_hex(6)}.tar.gz.enc"
    import tarfile
    # Encrypt the complete archive, not just the individual document files.
    # The operator must retain the original vault.key separately and securely;
    # it is deliberately not embedded in the backup.
    with tempfile.TemporaryFile() as raw:
        with tarfile.open(fileobj=raw, mode="w:gz") as archive:
            archive.add(DB_PATH, arcname="learn-live.db")
            archive.add(STORAGE, arcname="storage")
        raw.seek(0)
        destination.write_bytes(seal(raw.read()))
    destination.chmod(0o600)
    with db() as audit_connection:
        audit(audit_connection, identity, school["id"], "Backup created", destination.name)
    return {"ok": True, "file": destination.name, "size": destination.stat().st_size}
