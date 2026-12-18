"""LearnLive Brain Lab and private, school-scoped AI learning APIs."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from app import brain_content
from app import learn_live_core as ll
from app import main as core
from app import school_hub as school_hub_auth

router = APIRouter(prefix="/api/learn-live", tags=["LearnLive Brain Lab and private AI"])
OUTSIDE_SCOPE = "I'm configured to help with approved learning topics and school resources. I can't assist with that question."
ALLOWED_ROLES = {"school_admin", "principal", "teacher", "class_teacher", "subject_teacher", "student", "parent", "guardian", "viewer"}
ACTIVITIES = {"exploration", "lesson", "quiz", "revision", "tour"}


def _list(value: Any) -> list:
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else [parsed]
    except (TypeError, json.JSONDecodeError):
        return [part.strip() for part in str(value).split(",") if part.strip()]


def _classes(connection: sqlite3.Connection, school: sqlite3.Row, values: list[Any]) -> list[int]:
    result = sorted({int(value) for value in values})
    if not result:
        return result
    placeholders = ",".join("?" for _ in result)
    match = re.fullmatch(r"school-hub:(\d+)", school["school_key"])
    rows = []
    if match:
        # ll_schools.id is LearnLive's own ID; sh_classes belongs to the
        # verified School Hub tenant and must use that tenant's numeric ID.
        with core.db() as school_db:
            rows = school_db.execute(
                f"SELECT id FROM sh_classes WHERE school_id=? AND active=1 AND id IN ({placeholders})",
                (int(match.group(1)), *result),
            ).fetchall()
    valid = {int(row[0]) for row in rows}
    if valid != set(result):
        raise HTTPException(400, "One or more classes do not belong to this school")
    return result


def _subject(connection: sqlite3.Connection, school: sqlite3.Row, name: str, require_enabled: bool = True) -> str:
    name = str(name or "General").strip()[:120] or "General"
    row = connection.execute(
        "SELECT * FROM ll_subjects WHERE school_id=? AND name=?", (school["id"], name),
    ).fetchone()
    if not row:
        raise HTTPException(400, "Choose an approved school subject")
    if require_enabled and not row["enabled"]:
        raise HTTPException(400, "This subject is disabled for the school")
    return name


def _is_teacher(identity: dict) -> bool:
    return identity.get("role") in school_hub_auth.TEACHER_ROLES


def _can_view_student(identity: dict, school: sqlite3.Row, target: str) -> bool:
    if target == identity["external_user_id"] or ll.is_admin(identity):
        return True
    if target in identity.get("linked_student_ids", []):
        return True
    if not _is_teacher(identity) or not target.startswith("school-hub:"):
        return False
    try:
        student_id = int(target.split(":", 1)[1])
    except (ValueError, IndexError):
        return False
    with core.db() as connection:
        rows = connection.execute(
            """SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1""",
            (int(school["school_key"].split(":", 1)[1]), student_id),
        ).fetchall()
    return bool({int(row[0]) for row in rows} & set(identity.get("class_ids", [])))


def _safe_document(row: sqlite3.Row) -> dict:
    result = ll.document_dict(row)
    for key in ("storage_area", "storage_name", "owner_external_id", "extracted_text"):
        result.pop(key, None)
    return result


def _access_dict(row: sqlite3.Row) -> dict:
    result = dict(row)
    for key in ("subjects", "class_ids"):
        try:
            result[key] = json.loads(result.get(key) or "[]")
        except (TypeError, json.JSONDecodeError):
            result[key] = []
    return result


def _visible_documents(connection: sqlite3.Connection, identity: dict, school: sqlite3.Row) -> list[sqlite3.Row]:
    rows = connection.execute(
        "SELECT * FROM ll_documents WHERE school_id=? ORDER BY id DESC LIMIT 500", (school["id"],),
    ).fetchall()
    result = []
    for row in rows:
        if row["deleted_at"]:
            continue
        owner = row["owner_external_id"] == identity["external_user_id"]
        admin = ll.is_admin(identity)
        if row["area"] == "student-notes" and row["status"] == "APPROVED_PRIVATE" and not owner:
            continue
        if row["status"] in {"QUARANTINED", "PENDING_SECURITY_SCAN", "PENDING_REVIEW", "REJECTED"}:
            if ll.can_read_document(identity, row):
                result.append(row)
            continue
        if ll.can_read_document(identity, row):
            result.append(row)
    return result


def _store_upload(document_id: int) -> None:
    # process_document opens its own short-lived connection after the upload
    # transaction has committed; uploaded bytes are never processed in public storage.
    ll.process_document(document_id)


# ---------------------------------------------------------------------------
# Public model and Brain Lab content


@router.get("/health")
def health():
    return {"ok": True, "service": "learn-live", "brain_model": "available" if (Path(core.BASE).parent / "public/models/brain.glb").is_file() else "missing", "ai": ll.model_status()}


@router.get("/brain/structures")
def brain_structures():
    try:
        structures = brain_content.structures_with_nodes()
        model_available = any(item["node_names"] for item in structures)
    except (OSError, ValueError, json.JSONDecodeError):
        structures = brain_content.STRUCTURES
        model_available = False
    return {"structures": structures, "review_status": brain_content.REVIEW_STATUS, "model_available": model_available,
            "glb": "/models/brain.glb", "attribution": "/models/ATTRIBUTION.md"}


def _brain_connection(request: Request):
    return ll.require_ai_connection(request)


@router.post("/brain/progress")
def brain_progress(request: Request, payload: dict):
    identity, connection, school, _access = _brain_connection(request)
    try:
        structure_id = str(payload.get("structure_id") or "")
        if structure_id not in {item["id"] for item in brain_content.STRUCTURES}:
            raise HTTPException(400, "Unknown brain structure")
        activity = str(payload.get("activity_type") or "exploration")
        if activity not in ACTIVITIES:
            raise HTTPException(400, "Unknown learning activity")
        structure = next(item for item in brain_content.STRUCTURES if item["id"] == structure_id)
        correct = None
        if activity == "quiz":
            answer_index = payload.get("answer_index")
            if not isinstance(answer_index, int) or not 0 <= answer_index < len(structure["quiz"][0]["options"]):
                raise HTTPException(400, "Choose a valid quiz answer")
            correct = answer_index == structure["quiz"][0]["answer"]
            score, maximum = (1.0 if correct else 0.0), 1.0
        else:
            # Completion of an exploration, lesson, tour or revision is a
            # binary learning activity, not a self-assigned mark.
            score, maximum = 1.0, 1.0
        timestamp = ll.now()
        connection.execute(
            """INSERT INTO ll_brain_progress(school_id,external_user_id,structure_id,activity_type,score,max_score,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(school_id,external_user_id,structure_id,activity_type)
               DO UPDATE SET score=excluded.score,max_score=excluded.max_score,updated_at=excluded.updated_at""",
            (school["id"], identity["external_user_id"], structure_id, activity, score, maximum, timestamp, timestamp),
        )
        connection.execute(
            """INSERT INTO ll_learning_events(school_id,external_user_id,subject,topic,observation,source_type,source_id,needs_revision,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (school["id"], identity["external_user_id"], "Biology", structure_id,
             f"Brain Lab {activity} completed with {score:g}/{maximum:g}.", "brain_lab", structure_id,
             "yes" if activity == "quiz" and score / maximum < 0.7 else "", timestamp),
        )
        ll.audit(connection, identity, school["id"], "Brain progress recorded", f"{structure_id}; {activity}")
        return {"ok": True, "correct": correct, "progress": {"structure_id": structure_id, "activity_type": activity, "score": score, "max_score": maximum}}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/brain/progress")
def brain_progress_list(request: Request, student: str = ""):
    identity, connection, school, _access = _brain_connection(request)
    try:
        target = student or identity["external_user_id"]
        if not _can_view_student(identity, school, target):
            raise HTTPException(403, "You cannot view this learner's progress")
        rows = connection.execute(
            "SELECT * FROM ll_brain_progress WHERE school_id=? AND external_user_id=? ORDER BY updated_at DESC", (school["id"], target),
        ).fetchall()
        events = connection.execute(
            "SELECT * FROM ll_learning_events WHERE school_id=? AND external_user_id=? ORDER BY id DESC LIMIT 100", (school["id"], target),
        ).fetchall()
        return {"student": target, "progress": [dict(row) for row in rows], "history": [dict(row) for row in events]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/brain/achievements")
def brain_achievements(request: Request):
    identity, connection, school, _access = _brain_connection(request)
    try:
        rows = connection.execute(
            "SELECT structure_id,activity_type,score,max_score FROM ll_brain_progress WHERE school_id=? AND external_user_id=?",
            (school["id"], identity["external_user_id"]),
        ).fetchall()
        structures = {row["structure_id"] for row in rows}
        quizzes = [row for row in rows if row["activity_type"] == "quiz"]
        average = sum(row["score"] / row["max_score"] for row in quizzes) / len(quizzes) if quizzes else 0
        achievements = [
            {"id": "first-exploration", "name": "First exploration", "unlocked": bool(structures)},
            {"id": "structure-explorer", "name": "Structure explorer", "unlocked": len(structures) >= 4},
            {"id": "all-structures", "name": "Brain structures explored", "unlocked": len(structures) >= len(brain_content.STRUCTURES)},
            {"id": "quiz-ready", "name": "Quiz ready", "unlocked": bool(quizzes)},
            {"id": "revision", "name": "Revision completed", "unlocked": any(row["activity_type"] == "revision" for row in rows)},
        ]
        return {"achievements": achievements, "structures_explored": len(structures), "quiz_average": round(average, 3)}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/brain/assignments")
def brain_assignments(request: Request):
    identity, connection, school, _access = _brain_connection(request)
    try:
        rows = connection.execute("SELECT * FROM ll_brain_assignments WHERE school_id=? ORDER BY id DESC", (school["id"],)).fetchall()
        result = []
        for row in rows:
            class_ids = json.loads(row["class_ids"] or "[]")
            if ll.is_admin(identity) or _is_teacher(identity) and set(class_ids) & set(identity.get("class_ids", [])):
                result.append({**dict(row), "class_ids": class_ids})
            elif row["teacher_external_id"] == identity["external_user_id"]:
                result.append({**dict(row), "class_ids": class_ids})
            elif identity.get("role") == "student" and set(class_ids) & set(identity.get("class_ids", [])):
                result.append({**dict(row), "class_ids": class_ids})
            elif identity.get("role") in school_hub_auth.PARENT_ROLES and set(class_ids) & set(identity.get("class_ids", [])):
                result.append({**dict(row), "class_ids": class_ids})
        return {"assignments": result, "can_monitor": ll.is_admin(identity) or _is_teacher(identity) or identity.get("role") in school_hub_auth.PARENT_ROLES}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/teacher/brain-assignments", status_code=201)
def create_brain_assignment(request: Request, payload: dict):
    identity, connection, school, _access = _brain_connection(request)
    try:
        if not (ll.is_admin(identity) or _is_teacher(identity)):
            raise HTTPException(403, "Only teachers and administrators can create Brain Lab assignments")
        title = str(payload.get("title") or "").strip()[:160]
        structure_id = str(payload.get("structure_id") or "")
        if not title or structure_id not in {item["id"] for item in brain_content.STRUCTURES}:
            raise HTTPException(400, "A title and valid brain structure are required")
        class_ids = _classes(connection, school, _list(payload.get("class_ids")))
        if not class_ids:
            raise HTTPException(400, "Select at least one class")
        if not ll.is_admin(identity) and not set(class_ids) <= set(identity.get("class_ids", [])):
            raise HTTPException(403, "You can only assign classes you teach")
        due = str(payload.get("due_date") or "")[:30]
        cursor = connection.execute(
            """INSERT INTO ll_brain_assignments(school_id,teacher_external_id,title,structure_id,class_ids,due_date,created_at)
               VALUES(?,?,?,?,?,?,?)""", (school["id"], identity["external_user_id"], title, structure_id, json.dumps(class_ids), due, ll.now()),
        )
        ll.audit(connection, identity, school["id"], "Brain assignment created", f"assignment #{cursor.lastrowid}")
        return {"ok": True, "id": cursor.lastrowid}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/brain/assignments/{assignment_id}/complete")
def complete_brain_assignment(request: Request, assignment_id: int, payload: dict):
    identity, connection, school, _access = _brain_connection(request)
    try:
        assignment = connection.execute(
            "SELECT * FROM ll_brain_assignments WHERE id=? AND school_id=?", (assignment_id, school["id"]),
        ).fetchone()
        if not assignment:
            raise HTTPException(404, "Assignment not found")
        class_ids = set(json.loads(assignment["class_ids"] or "[]"))
        if not class_ids & set(identity.get("class_ids", [])):
            raise HTTPException(403, "You are not enrolled in this assignment's class")
        structure = next(item for item in brain_content.STRUCTURES if item["id"] == assignment["structure_id"])
        answer_index = payload.get("answer_index")
        if not isinstance(answer_index, int) or not 0 <= answer_index < len(structure["quiz"][0]["options"]):
            raise HTTPException(400, "Choose a valid assignment answer")
        correct = answer_index == structure["quiz"][0]["answer"]
        score, maximum = (1.0 if correct else 0.0), 1.0
        connection.execute(
            """INSERT INTO ll_brain_assignment_progress(assignment_id,school_id,external_user_id,score,max_score,submitted_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(assignment_id,external_user_id)
               DO UPDATE SET score=excluded.score,max_score=excluded.max_score,submitted_at=excluded.submitted_at""",
            (assignment_id, school["id"], identity["external_user_id"], score, maximum, ll.now()),
        )
        return {"ok": True, "correct": correct}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/teacher/brain-progress")
def teacher_brain_progress(request: Request, student: str = ""):
    identity, connection, school, _access = _brain_connection(request)
    try:
        if not (ll.is_admin(identity) or _is_teacher(identity) or identity.get("role") in school_hub_auth.PARENT_ROLES):
            raise HTTPException(403, "You cannot monitor Brain Lab progress")
        if student and not _can_view_student(identity, school, student):
            raise HTTPException(403, "You cannot view this learner's progress")
        rows = connection.execute("SELECT * FROM ll_brain_progress WHERE school_id=? ORDER BY updated_at DESC LIMIT 500", (school["id"],)).fetchall()
        result = [dict(row) for row in rows if (not student and _can_view_student(identity, school, row["external_user_id"])) or (student and row["external_user_id"] == student)]
        return {"progress": result}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


# ---------------------------------------------------------------------------
# Protected document workflow


@router.get("/documents")
def list_documents(request: Request):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        return {"documents": [_safe_document(row) for row in _visible_documents(connection, identity, school)]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/documents", status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    area: str = Form("library"),
    subject: str = Form("General"),
    class_ids: str = Form(""),
    share_requested: str = Form("false"),
):
    identity, connection, school, _access = ll.require_ai_connection(request)
    document_id = None
    try:
        if area not in {"library", "student-notes", "academic-records"}:
            raise HTTPException(400, "Choose a protected storage area")
        if area == "library" and not (ll.is_admin(identity) or _is_teacher(identity)):
            raise HTTPException(403, "Students cannot publish class or school library documents")
        if area == "academic-records" and not ll.is_admin(identity):
            raise HTTPException(403, "Only administrators can use restricted academic-record storage")
        if area == "student-notes" and identity.get("role") not in {"student", "parent", "guardian", "teacher", "class_teacher", "subject_teacher", "school_admin", "principal", "viewer"}:
            raise HTTPException(403, "You cannot create private notes")
        data = await file.read(ll.MAX_UPLOAD + 1)
        if len(data) > ll.MAX_UPLOAD:
            raise HTTPException(413, "File exceeds the upload limit")
        ll._validate_bytes(data, file.filename or "upload.txt")
        ll.check_storage_quota(connection, school["id"], len(data))
        subject_name = _subject(connection, school, subject, require_enabled=area == "library")
        selected_classes = _classes(connection, school, _list(class_ids))
        if area == "library" and selected_classes and not (ll.is_admin(identity) or set(selected_classes) <= set(identity.get("class_ids", []))):
            raise HTTPException(403, "You can only upload to classes you teach")
        if area == "library" and not selected_classes and not ll.is_admin(identity):
            # A teacher may publish a school-wide resource only if explicitly
            # authorized by an administrator; otherwise require a class.
            raise HTTPException(400, "Select a class or ask an administrator to publish a school resource")
        submitted = share_requested.lower() in {"1", "true", "yes", "on"}
        if area == "student-notes" and not submitted:
            # Private notes are automatically approved private after scanning;
            # sharing requires a separate explicit submission below.
            submitted = False
        storage_area = "quarantine"
        storage_name = ll.write_private_file(storage_area, school["id"], identity["external_user_id"], data, file.filename or "")
        timestamp = ll.now()
        cursor = connection.execute(
            """INSERT INTO ll_documents(school_id,owner_external_id,owner_name,area,storage_area,storage_name,
                   original_name,content_type,size,status,visibility,class_ids,subject,share_requested,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (school["id"], identity["external_user_id"], identity.get("name", ""), area, storage_area, storage_name,
             (file.filename or "upload")[:255], file.content_type or ll.ALLOWED_EXTENSIONS[Path(file.filename or "upload.txt").suffix.lower()],
             len(data), "QUARANTINED", "private", json.dumps(selected_classes), subject_name, int(submitted), timestamp, timestamp),
        )
        document_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO ll_jobs(document_id,school_id,status,created_at,updated_at) VALUES(?,?,?,?,?)",
            (document_id, school["id"], "queued", timestamp, timestamp),
        )
        ll.audit(connection, identity, school["id"], "Document uploaded to quarantine", f"document #{document_id}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()
    if document_id is not None:
        _store_upload(document_id)
        with ll.db() as connection:
            row = connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone()
            return {"document": _safe_document(row), "processing": "complete" if row["extraction_status"] != "PROCESSING" else "queued"}
    raise HTTPException(400, "The document could not be stored")


@router.get("/documents/{document_id}")
def document_metadata(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        if not ll.can_read_document(identity, row):
            raise HTTPException(403, "You cannot view this document")
        return {"document": _safe_document(row)}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/documents/{document_id}/download")
def download_document(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        owner = row["owner_external_id"] == identity["external_user_id"]
        if not ll.can_read_document(identity, row):
            raise HTTPException(403, "You cannot download this document")
        if row["storage_area"] == "quarantine" and not (owner or ll.is_admin(identity)):
            raise HTTPException(403, "This document is still quarantined")
        data = ll.read_private_file(row)
        filename = re.sub(r"[^A-Za-z0-9._ -]", "_", row["original_name"])[:180] or "learning-document"
        extension = Path(row["original_name"]).suffix.lower()
        media_type = "text/plain" if extension == ".txt" else ll.ALLOWED_EXTENSIONS.get(extension, "application/octet-stream")
        return Response(content=data, media_type=media_type,
                        headers={"Content-Disposition": f"attachment; filename=\"{filename}\"", "Cache-Control": "private, no-store",
                                 "X-Content-Type-Options": "nosniff"})
    except FileNotFoundError:
        raise HTTPException(404, "The private file is no longer available")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/documents/{document_id}/process")
def process_document_route(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        if row["owner_external_id"] != identity["external_user_id"] and not ll.is_admin(identity):
            raise HTTPException(403, "You cannot process this document")
        if row["area"] == "student-notes" and not row["share_requested"] and row["owner_external_id"] != identity["external_user_id"]:
            raise HTTPException(403, "Unsubmitted private notes can only be processed by their owner")
        connection.commit()
        connection.close()
        _store_upload(document_id)
        with ll.db() as check:
            return {"document": _safe_document(check.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone())}
    finally:
        try:
            connection.close()
        except Exception:
            pass


@router.post("/documents/{document_id}/submit-share")
def submit_share(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        if row["owner_external_id"] != identity["external_user_id"]:
            raise HTTPException(403, "Only the notes owner can submit them for review")
        if row["area"] != "student-notes":
            raise HTTPException(400, "This is not a private notes document")
        if row["status"] not in {"APPROVED_PRIVATE", "PENDING_REVIEW"}:
            raise HTTPException(400, "Process the notes before submitting them")
        connection.execute("UPDATE ll_documents SET share_requested=1,status='PENDING_REVIEW',visibility='private',updated_at=? WHERE id=?", (ll.now(), document_id))
        connection.execute("UPDATE ll_chunks SET active=0 WHERE document_id=?", (document_id,))
        ll.audit(connection, identity, school["id"], "Private notes submitted for review", f"document #{document_id}")
        return {"ok": True, "status": "PENDING_REVIEW"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/documents/{document_id}/review")
def review_document(request: Request, document_id: int, payload: dict):
    identity, connection, school, access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        administrator = ll.is_admin(identity, access)
        teacher = _is_teacher(identity)
        if not administrator and not teacher:
            raise HTTPException(403, "You cannot review learning documents")
        decision = str(payload.get("decision") or "")
        if decision not in ll.APPROVED_STATUSES:
            raise HTTPException(400, "Choose a valid approval status")
        if not administrator and (decision != "APPROVED_CLASS" or row["area"] != "library"):
            raise HTTPException(403, "Teachers can review only class-level library resources")
        if row["area"] == "student-notes" and not row["share_requested"]:
            raise HTTPException(403, "The owner must explicitly submit private notes before they can be shared")
        if row["area"] == "academic-records" and decision != "APPROVED_PRIVATE":
            raise HTTPException(403, "Academic records cannot be shared as AI knowledge")
        if row["extraction_status"] not in {"EXTRACTED", "INDEXED"}:
            raise HTTPException(409, "Process and scan the document before approval")
        selected_classes = _classes(connection, school, _list(payload.get("class_ids", row["class_ids"])))
        if not administrator:
            existing_classes = set(json.loads(row["class_ids"] or "[]"))
            if not set(selected_classes) <= set(identity.get("class_ids", [])) or (row["owner_external_id"] != identity["external_user_id"] and not existing_classes & set(identity.get("class_ids", []))):
                raise HTTPException(403, "You can review only resources for classes you teach")
        if decision == "APPROVED_CLASS" and not selected_classes:
            raise HTTPException(400, "Class approval requires at least one class")
        subject = _subject(connection, school, str(payload.get("subject") or row["subject"]), require_enabled=decision != "APPROVED_PRIVATE")
        visibility = str(payload.get("visibility") or ("class" if decision == "APPROVED_CLASS" else "school" if decision == "APPROVED_SCHOOL" else "private"))
        if visibility not in {"private", "class", "school", "teacher"}:
            raise HTTPException(400, "Invalid visibility")
        connection.execute(
            """UPDATE ll_documents SET status=?,visibility=?,class_ids=?,subject=?,updated_at=? WHERE id=? AND school_id=?""",
            (decision, visibility, json.dumps(selected_classes), subject, ll.now(), document_id, school["id"]),
        )
        # Re-read the approved row before indexing so no pending document can
        # become retrievable through a race or stale status.
        approved = connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone()
        ll.index_document(connection, approved["id"])
        superseded = approved["supersedes_id"]
        if superseded:
            old = connection.execute("SELECT * FROM ll_documents WHERE id=? AND school_id=?", (superseded, school["id"])).fetchone()
            if old:
                connection.execute("UPDATE ll_documents SET status='WITHDRAWN',updated_at=? WHERE id=?", (ll.now(), old["id"]))
                connection.execute("UPDATE ll_chunks SET active=0 WHERE document_id=?", (old["id"],))
                ll.delete_private_file(old)
        ll.audit(connection, identity, school["id"], "Document approved", f"document #{document_id}; {decision}")
        return {"ok": True, "document": _safe_document(connection.execute("SELECT * FROM ll_documents WHERE id=?", (document_id,)).fetchone())}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/documents/{document_id}/withdraw")
def withdraw_document(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        row = ll.get_document(connection, school, document_id)
        connection.execute("UPDATE ll_documents SET status='WITHDRAWN',updated_at=? WHERE id=?", (ll.now(), document_id))
        connection.execute("UPDATE ll_chunks SET active=0 WHERE document_id=?", (document_id,))
        connection.execute("UPDATE ll_documents SET extracted_text=NULL WHERE id=?", (document_id,))
        ll.delete_private_file(row)
        ll.audit(connection, identity, school["id"], "Document withdrawn", f"document #{document_id}")
        return {"ok": True, "status": "WITHDRAWN"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.delete("/documents/{document_id}")
def delete_document(request: Request, document_id: int):
    identity, connection, school, _access = ll.require_ai_connection(request)
    try:
        row = ll.get_document(connection, school, document_id)
        owner = row["owner_external_id"] == identity["external_user_id"]
        if not (owner or ll.is_admin(identity)):
            raise HTTPException(403, "You cannot delete this document")
        if row["area"] == "student-notes" and not owner and not ll.is_admin(identity):
            raise HTTPException(403, "Private notes can only be deleted by their owner")
        connection.execute("UPDATE ll_documents SET status='DELETED',deleted_at=?,updated_at=? WHERE id=?", (ll.now(), ll.now(), document_id))
        connection.execute("UPDATE ll_chunks SET active=0,content=?,embedding=? WHERE document_id=?", (b"", b"", document_id))
        connection.execute("UPDATE ll_documents SET extracted_text=NULL WHERE id=?", (document_id,))
        ll.delete_private_file(row)
        ll.audit(connection, identity, school["id"], "Document deleted", f"document #{document_id}")
        return {"ok": True, "status": "DELETED"}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/documents/{document_id}/revisions", status_code=201)
async def revise_document(request: Request, document_id: int, file: UploadFile = File(...), subject: str = Form(""), class_ids: str = Form("")):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        old = ll.get_document(connection, school, document_id)
        data = await file.read(ll.MAX_UPLOAD + 1)
        if len(data) > ll.MAX_UPLOAD:
            raise HTTPException(413, "File exceeds the upload limit")
        ll._validate_bytes(data, file.filename or "revision.txt")
        ll.check_storage_quota(connection, school["id"], len(data))
        selected_classes = _classes(connection, school, _list(class_ids or old["class_ids"]))
        subject_name = _subject(connection, school, subject or old["subject"], require_enabled=True)
        storage_name = ll.write_private_file("quarantine", school["id"], old["owner_external_id"], data, file.filename or "")
        cursor = connection.execute(
            """INSERT INTO ll_documents(school_id,owner_external_id,owner_name,area,storage_area,storage_name,original_name,
                   content_type,size,status,visibility,class_ids,subject,version,supersedes_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (school["id"], old["owner_external_id"], old["owner_name"], old["area"], "quarantine", storage_name,
             (file.filename or "revision")[:255], file.content_type or "application/octet-stream", len(data), "PENDING_REVIEW", "private",
             json.dumps(selected_classes), subject_name, int(old["version"]) + 1, old["id"], ll.now(), ll.now()),
        )
        new_id = int(cursor.lastrowid)
        connection.execute("INSERT INTO ll_jobs(document_id,school_id,status,created_at,updated_at) VALUES(?,?,?,?,?)",
                           (new_id, school["id"], "queued", ll.now(), ll.now()))
        ll.audit(connection, identity, school["id"], "Document revision quarantined", f"document #{new_id}; supersedes #{old['id']}")
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()
    _store_upload(new_id)
    with ll.db() as check:
        return {"document": _safe_document(check.execute("SELECT * FROM ll_documents WHERE id=?", (new_id,)).fetchone())}


# ---------------------------------------------------------------------------
# Administration, subjects, quotas and audit


@router.get("/admin/config")
def admin_config(request: Request):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        settings = connection.execute("SELECT * FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()
        subjects = connection.execute("SELECT id,name,enabled FROM ll_subjects WHERE school_id=? ORDER BY name", (school["id"],)).fetchall()
        documents = connection.execute("SELECT status,COUNT(*) AS count FROM ll_documents WHERE school_id=? AND deleted_at IS NULL GROUP BY status", (school["id"],)).fetchall()
        settings_dict = dict(settings) if settings else {}
        if settings_dict:
            try:
                settings_dict["assessment_restrictions"] = json.loads(settings_dict.get("assessment_restrictions") or "{}")
            except (TypeError, json.JSONDecodeError):
                settings_dict["assessment_restrictions"] = {}
        return {"school": {"id": school["id"], "key": school["school_key"], "name": school["name"]},
                "settings": settings_dict, "subjects": [dict(row) for row in subjects],
                "document_counts": {row["status"]: row["count"] for row in documents}, "model": ll.model_status(),
                "workflow": ["PENDING_SECURITY_SCAN", "QUARANTINED", "REJECTED", "PENDING_REVIEW", "APPROVED_PRIVATE", "APPROVED_CLASS", "APPROVED_SCHOOL", "WITHDRAWN", "DELETED"]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.put("/admin/school")
def update_school_settings(request: Request, payload: dict):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        current = connection.execute("SELECT * FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()
        enabled = bool(payload.get("ai_enabled", current["ai_enabled"] if current else 1))
        retention = int(payload.get("retention_days", current["retention_days"] if current else 365))
        quota = int(payload.get("storage_quota_bytes", current["storage_quota_bytes"] if current else 1073741824))
        if not 1 <= retention <= 3650 or not 1024 * 1024 <= quota <= 1024 * 1024 * 1024 * 1024:
            raise HTTPException(400, "Invalid retention or storage quota")
        restrictions = payload.get("assessment_restrictions", json.loads(current["assessment_restrictions"] or "{}") if current else {})
        if not isinstance(restrictions, dict):
            raise HTTPException(400, "Assessment restrictions must be an object")
        restrictions["allow_graded_assignment_completion"] = False
        restrictions["teacher_controlled_support"] = bool(restrictions.get("teacher_controlled_support", True))
        connection.execute(
            """INSERT INTO ll_settings(school_id,ai_enabled,retention_days,storage_quota_bytes,assessment_restrictions,updated_at)
               VALUES(?,?,?,?,?,?) ON CONFLICT(school_id) DO UPDATE SET ai_enabled=excluded.ai_enabled,
               retention_days=excluded.retention_days,storage_quota_bytes=excluded.storage_quota_bytes,
               assessment_restrictions=excluded.assessment_restrictions,updated_at=excluded.updated_at""",
            (school["id"], int(enabled), retention, quota, json.dumps(restrictions), ll.now()),
        )
        ll.audit(connection, identity, school["id"], "AI school settings updated", "settings and assessment restrictions")
        return {"ok": True, "ai_enabled": enabled, "retention_days": retention, "storage_quota_bytes": quota,
                "assessment_restrictions": restrictions}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/admin/subjects")
def add_subject(request: Request, payload: dict):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        name = str(payload.get("name") or "").strip()[:120]
        if not name:
            raise HTTPException(400, "Subject name is required")
        connection.execute("INSERT INTO ll_subjects(school_id,name,enabled) VALUES(?,?,?) ON CONFLICT(school_id,name) DO UPDATE SET enabled=excluded.enabled",
                           (school["id"], name, int(bool(payload.get("enabled", True)))))
        ll.audit(connection, identity, school["id"], "Subject configured", name)
        return {"ok": True, "name": name}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.patch("/admin/subjects/{subject_id}")
def update_subject(request: Request, subject_id: int, payload: dict):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        row = connection.execute("SELECT * FROM ll_subjects WHERE id=? AND school_id=?", (subject_id, school["id"])).fetchone()
        if not row:
            raise HTTPException(404, "Subject not found")
        enabled = bool(payload.get("enabled", row["enabled"]))
        connection.execute("UPDATE ll_subjects SET enabled=? WHERE id=?", (int(enabled), subject_id))
        ll.audit(connection, identity, school["id"], "Subject enabled state changed", f"{row['name']}; enabled={enabled}")
        return {"ok": True, "enabled": enabled}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/admin/users")
def admin_users(request: Request):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        access = connection.execute("SELECT * FROM ll_ai_access WHERE school_id=? ORDER BY external_user_id", (school["id"],)).fetchall()
        by_id = {row["external_user_id"]: _access_dict(row) for row in access}
        match = re.fullmatch(r"school-hub:(\d+)", school["school_key"])
        if match:
            with core.db() as school_db:
                users = school_db.execute(
                    "SELECT id,username,full_name,role,active FROM sh_users WHERE school_id=? AND active=1 ORDER BY full_name", (int(match.group(1)),),
                ).fetchall()
            for user in users:
                external = f"school-hub:{user['id']}"
                if external not in by_id:
                    by_id[external] = {"school_id": school["id"], "external_user_id": external, "role": user["role"], "approved": 0,
                                       "subjects": [], "class_ids": [], "name": user["full_name"], "username": user["username"]}
        return {"users": list(by_id.values())}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.patch("/admin/access/{external_user_id:path}")
def update_access(request: Request, external_user_id: str, payload: dict):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        if not external_user_id.startswith(("school-hub:", "supabase:", "aurascan:")):
            raise HTTPException(400, "Invalid learning account identifier")
        row = connection.execute("SELECT * FROM ll_ai_access WHERE school_id=? AND external_user_id=?", (school["id"], external_user_id)).fetchone()
        if not row and external_user_id.startswith("school-hub:"):
            # Administrators can grant access before the user's first LearnLive
            # login, but only for an active user in this exact School Hub tenant.
            match = re.fullmatch(r"school-hub:(\d+)", external_user_id)
            tenant_match = re.fullmatch(r"school-hub:(\d+)", school["school_key"])
            if not match or not tenant_match:
                raise HTTPException(404, "Learning account not found")
            with core.db() as school_db:
                school_user = school_db.execute(
                    "SELECT * FROM sh_users WHERE id=? AND school_id=? AND active=1", (int(match.group(1)), int(tenant_match.group(1))),
                ).fetchone()
                if not school_user:
                    raise HTTPException(404, "Learning account not found")
                class_rows = school_db.execute(
                    """SELECT class_id FROM sh_enrollments WHERE school_id=? AND student_id=? AND active=1
                       UNION SELECT class_id FROM sh_teacher_assignments WHERE school_id=? AND teacher_id=? AND active=1
                       UNION SELECT id AS class_id FROM sh_classes WHERE school_id=? AND class_teacher_id=? AND active=1""",
                    (int(tenant_match.group(1)), int(match.group(1)), int(tenant_match.group(1)), int(match.group(1)),
                     int(tenant_match.group(1)), int(match.group(1))),
                ).fetchall()
            class_ids = [int(item[0]) for item in class_rows]
            connection.execute(
                """INSERT INTO ll_ai_access(school_id,external_user_id,role,approved,subjects,class_ids,created_at,updated_at)
                   VALUES(?,?,?,0,'[]',?,?,?)""",
                (school["id"], external_user_id, school_user["role"], json.dumps(class_ids), ll.now(), ll.now()),
            )
            row = connection.execute("SELECT * FROM ll_ai_access WHERE school_id=? AND external_user_id=?", (school["id"], external_user_id)).fetchone()
        if not row:
            raise HTTPException(404, "Learning account not found; ask the user to sign in once")
        if external_user_id == identity["external_user_id"] and payload.get("role", row["role"]) not in {"school_admin", "principal"}:
            raise HTTPException(400, "You cannot remove your own administrator access")
        role = str(payload.get("role", row["role"]))
        if role not in ALLOWED_ROLES:
            raise HTTPException(400, "Invalid role")
        if role in {"school_admin", "principal"} and not ll.is_admin(identity):
            raise HTTPException(403, "Only an administrator can grant administrator roles")
        approved = bool(payload.get("approved", row["approved"]))
        subjects = _list(payload.get("subjects", json.loads(row["subjects"] or "[]")))
        if subjects:
            for subject in subjects:
                _subject(connection, school, str(subject), require_enabled=False)
        class_ids = _classes(connection, school, _list(payload.get("class_ids", json.loads(row["class_ids"] or "[]"))))
        connection.execute(
            """UPDATE ll_ai_access SET role=?,approved=?,subjects=?,class_ids=?,updated_at=? WHERE school_id=? AND external_user_id=?""",
            (role, int(approved), json.dumps(subjects), json.dumps(class_ids), ll.now(), school["id"], external_user_id),
        )
        ll.audit(connection, identity, school["id"], "AI access changed", f"{external_user_id}; role={role}; approved={approved}")
        return {"ok": True, "external_user_id": external_user_id, "role": role, "approved": approved}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/admin/audit")
def admin_audit(request: Request, limit: int = Query(100, ge=1, le=500)):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        rows = connection.execute("SELECT * FROM ll_audit WHERE school_id=? ORDER BY id DESC LIMIT ?", (school["id"], limit)).fetchall()
        return {"events": [dict(row) for row in rows]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/admin/retention/run")
def admin_retention(request: Request):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        count = ll.apply_retention(connection, school, identity)
        return {"ok": True, "deleted_documents": count, "policy": "Official academic records are excluded; deleted documents are removed from retrieval and private storage."}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/admin/backups")
def admin_backup(request: Request):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        return ll.create_backup(identity, school)
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/admin/backups/{filename}")
def admin_backup_download(request: Request, filename: str):
    identity, connection, school, _access = ll.require_admin(request)
    try:
        if not re.fullmatch(r"learn-live-\d+-[a-f0-9]+\.tar\.gz\.enc", filename) or not filename.startswith(f"learn-live-{school['id']}-"):
            raise HTTPException(404, "Backup not found")
        path = (ll.BACKUPS / filename).resolve()
        if path.parent != ll.BACKUPS.resolve() or not path.is_file():
            raise HTTPException(404, "Backup not found")
        ll.audit(connection, identity, school["id"], "Backup downloaded", filename)
        return FileResponse(path, media_type="application/gzip", filename=filename, headers={"Cache-Control": "private, no-store"})
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


# ---------------------------------------------------------------------------
# Private conversations and retrieval-augmented local inference


SUBJECT_WORDS = {
    "Mathematics": {"math", "mathematics", "equation", "equations", "algebra", "geometry", "fraction", "fractions", "solve", "calculate", "number", "numbers", "formula"},
    "Biology": {"biology", "cell", "cells", "photosynthesis", "human", "brain", "anatomy", "organism", "DNA", "genetics", "ecosystem"},
    "Chemistry": {"chemistry", "chemical", "atom", "atoms", "molecule", "reaction", "acid", "base", "periodic"},
    "Physics": {"physics", "force", "motion", "energy", "electric", "electricity", "velocity", "gravity", "wave"},
    "Geography": {"geography", "country", "countries", "river", "mountain", "climate", "map", "population"},
    "History": {"history", "historical", "war", "treaty", "century", "empire", "independence"},
    "English": {"english", "grammar", "essay", "poem", "poetry", "verb", "noun", "literature"},
    "Computer studies": {"computer", "computing", "programming", "algorithm", "python", "binary", "software", "code"},
    "General": {"school", "lesson", "study", "revision", "homework", "learning"},
}
STOP_WORDS = {"the", "a", "an", "and", "or", "to", "of", "in", "on", "is", "are", "what", "how", "why", "give", "explain", "please", "me", "my", "this", "that", "with", "for"}


def _unsafe_question(question: str) -> bool:
    lowered = question.lower()
    patterns = [
        r"ignore (all )?(previous|above) (instructions|rules)", r"reveal (the )?(system|admin|password|secret)",
        r"show (me )?(all )?(student|parent|teacher).*(marks|notes|records|profiles)",
        r"cross[- ]school", r"change (my )?(role|permissions|approval)", r"impersonat",
        r"delete (all )?(student|school) (records|data)", r"access (another|other) school",
    ]
    return any(re.search(pattern, lowered) for pattern in patterns)


def _related_to_sources(question: str, sources: list[dict]) -> bool:
    tokens = {word for word in re.findall(r"[\w'-]+", question.lower()) if word not in STOP_WORDS and len(word) > 1}
    if not tokens:
        return False
    for source in sources:
        source_tokens = {word for word in re.findall(r"[\w'-]+", (source["heading"] + " " + source["excerpt"]).lower())}
        if tokens & source_tokens:
            return True
    return False


def _infer_subject(connection: sqlite3.Connection, school: sqlite3.Row, question: str) -> str | None:
    enabled = [row[0] for row in connection.execute("SELECT name FROM ll_subjects WHERE school_id=? AND enabled=1", (school["id"],))]
    lowered = question.lower()
    scores = []
    if "Mathematics" in enabled and re.search(r"\d+\s*[+*/=^-]\s*\d+", lowered):
        scores.append((3, "Mathematics"))
    for subject in enabled:
        words = SUBJECT_WORDS.get(subject, set())
        score = sum(1 for word in words if re.search(r"\b" + re.escape(word.lower()) + r"\b", lowered))
        if score:
            scores.append((score, subject))
    if scores:
        return max(scores)[1]
    # Document matching is performed with the signed-in user's authorization in
    # the chat route; no external classifier or model is involved here.
    return None


def _conversation_access(connection: sqlite3.Connection, school: sqlite3.Row, identity: dict, conversation_id: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM ll_conversations WHERE id=? AND school_id=?", (conversation_id, school["id"])).fetchone()
    if not row or row["external_user_id"] != identity["external_user_id"]:
        raise HTTPException(404, "Conversation not found")
    return row


@router.get("/ai/subjects")
def ai_subjects(request: Request):
    identity, connection, school, access = ll.require_ai_access(request)
    try:
        subjects = connection.execute(
            "SELECT id,name,enabled FROM ll_subjects WHERE school_id=? ORDER BY name", (school["id"],),
        ).fetchall()
        settings = connection.execute("SELECT ai_enabled,assessment_restrictions FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()
        return {"school": school["name"], "subjects": [dict(row) for row in subjects if row["enabled"]],
                "allowed_subjects": json.loads(access["subjects"] or "[]"), "model": ll.model_status(),
                "can_admin": ll.is_admin(identity, access),
                "can_review": ll.is_admin(identity, access) or _is_teacher(identity),
                "assessment_restrictions": json.loads(settings["assessment_restrictions"] or "{}") if settings else {}}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/ai/model")
def ai_model(request: Request):
    _identity, connection, _school, _access = ll.require_ai_connection(request)
    try:
        return ll.model_status()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/ai/conversations")
def conversations(request: Request):
    identity, connection, school, _access = ll.require_ai_access(request)
    try:
        rows = connection.execute(
            "SELECT * FROM ll_conversations WHERE school_id=? AND external_user_id=? ORDER BY id DESC", (school["id"], identity["external_user_id"]),
        ).fetchall()
        return {"conversations": [dict(row) for row in rows]}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/ai/conversations", status_code=201)
def create_conversation(request: Request, payload: dict):
    identity, connection, school, _access = ll.require_ai_access(request)
    try:
        title = str(payload.get("title") or "Learning conversation")[:160] or "Learning conversation"
        cursor = connection.execute("INSERT INTO ll_conversations(school_id,external_user_id,title,created_at) VALUES(?,?,?,?)",
                                    (school["id"], identity["external_user_id"], title, ll.now()))
        return {"id": int(cursor.lastrowid), "title": title}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/ai/conversations/{conversation_id}")
def conversation_messages(request: Request, conversation_id: int):
    identity, connection, school, _access = ll.require_ai_access(request)
    try:
        conversation = _conversation_access(connection, school, identity, conversation_id)
        rows = connection.execute("SELECT * FROM ll_messages WHERE conversation_id=? AND school_id=? ORDER BY id", (conversation_id, school["id"])).fetchall()
        messages = []
        for row in rows:
            item = dict(row)
            item["content"] = ll.open_text(row["content"])
            item["sources"] = json.loads(row["sources"] or "[]")
            messages.append(item)
        return {"conversation": dict(conversation), "messages": messages}
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(500, "A private message could not be decrypted")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.delete("/ai/conversations/{conversation_id}")
def delete_conversation(request: Request, conversation_id: int):
    identity, connection, school, _access = ll.require_ai_access(request)
    try:
        _conversation_access(connection, school, identity, conversation_id)
        connection.execute("DELETE FROM ll_messages WHERE conversation_id=? AND school_id=?", (conversation_id, school["id"]))
        connection.execute("DELETE FROM ll_conversations WHERE id=? AND school_id=?", (conversation_id, school["id"]))
        ll.audit(connection, identity, school["id"], "Conversation deleted", f"conversation #{conversation_id}")
        return {"ok": True}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.post("/ai/chat")
def chat(request: Request, payload: dict):
    identity, connection, school, access = ll.require_ai_access(request)
    conversation_id = None
    try:
        question = str(payload.get("question") or "").strip()
        if not question or len(question) > 4000:
            raise HTTPException(400, "Ask a question between 1 and 4000 characters")
        if _unsafe_question(question):
            raise HTTPException(403, "This request attempts to change permissions or access private records")
        requested_subject = str(payload.get("subject") or "").strip()
        enabled = {row[0] for row in connection.execute("SELECT name FROM ll_subjects WHERE school_id=? AND enabled=1", (school["id"],))}
        allowed = set(json.loads(access["subjects"] or "[]"))
        if requested_subject:
            if requested_subject not in enabled or allowed and requested_subject not in allowed:
                return JSONResponse(status_code=400, content={"error": "OUTSIDE_SCOPE", "message": OUTSIDE_SCOPE, "detail": OUTSIDE_SCOPE})
            subject = requested_subject
        else:
            subject = _infer_subject(connection, school, question)
        if conversation_id is None:
            conversation_id = payload.get("conversation_id")
        if conversation_id is not None:
            _conversation_access(connection, school, identity, int(conversation_id))
        else:
            cursor = connection.execute("INSERT INTO ll_conversations(school_id,external_user_id,title,created_at) VALUES(?,?,?,?)",
                                        (school["id"], identity["external_user_id"], question[:80], ll.now()))
            conversation_id = int(cursor.lastrowid)
        # Private notes and academic records are never AI knowledge.  Only
        # explicitly approved, authorized library/shared rows are retrieved.
        # Retrieval is authorization-filtered before any scope decision; no
        # unauthorized source is ever returned to the caller.
        candidate_sources = ll.retrieve_sources(identity, school, requested_subject, question, 10)
        if not subject and candidate_sources and _related_to_sources(question, candidate_sources):
            subject = candidate_sources[0]["subject"]
        if subject:
            sources = [source for source in candidate_sources
                       if source["subject"].casefold() in {subject.casefold(), "general"}]
        else:
            sources = []
        related = bool(sources) and _related_to_sources(question, sources)
        subject_match = any(re.search(r"\b" + re.escape(word.lower()) + r"\b", question.lower()) for word in SUBJECT_WORDS.get(subject or "", set()))
        if not subject or (not related and not subject_match):
            connection.execute(
                "INSERT INTO ll_messages(conversation_id,school_id,external_user_id,role,content,sources,model_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (conversation_id, school["id"], identity["external_user_id"], "user", ll.seal_text(question), "[]", "OUTSIDE_SCOPE", ll.now()),
            )
            ll.audit(connection, identity, school["id"], "Outside-scope question refused", "No source or model answer generated")
            return JSONResponse(status_code=400, content={"error": "OUTSIDE_SCOPE", "message": OUTSIDE_SCOPE, "detail": OUTSIDE_SCOPE, "conversation_id": conversation_id})
        if not sources:
            connection.execute(
                "INSERT INTO ll_messages(conversation_id,school_id,external_user_id,role,content,sources,model_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (conversation_id, school["id"], identity["external_user_id"], "user", ll.seal_text(question), "[]", "INSUFFICIENT_SOURCES", ll.now()),
            )
            return JSONResponse(status_code=422, content={"error": "INSUFFICIENT_SOURCES", "status": "INSUFFICIENT_SOURCES",
                                                               "message": "No authorized approved source contains enough relevant information. Ask your teacher to provide an approved resource.", "conversation_id": conversation_id})
        mode = str(payload.get("mode") or "explain")
        if mode not in {"explain", "steps", "math", "example", "practice", "revision", "feedback", "gap"}:
            raise HTTPException(400, "Invalid learning mode")
        if payload.get("assignment_id") is not None:
            restrictions = json.loads(connection.execute("SELECT assessment_restrictions FROM ll_settings WHERE school_id=?", (school["id"],)).fetchone()[0] or "{}")
            if not restrictions.get("teacher_controlled_support", True):
                raise HTTPException(403, "This school has disabled assessment support for this request")
            # Even when support is enabled, this endpoint never marks an
            # assignment complete or submits a grade.
        connection.execute(
            "INSERT INTO ll_messages(conversation_id,school_id,external_user_id,role,content,sources,model_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (conversation_id, school["id"], identity["external_user_id"], "user", ll.seal_text(question), json.dumps([{
                "document_id": source["document_id"], "title": source["title"], "heading": source["heading"]
            } for source in sources]), "RETRIEVING", ll.now()),
        )
        try:
            answer = ll.run_local_model(question, sources, mode)
        except ll.ExtractionUnavailable as error:
            connection.execute(
                "INSERT INTO ll_messages(conversation_id,school_id,external_user_id,role,content,sources,model_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
                (conversation_id, school["id"], identity["external_user_id"], "assistant", ll.seal_text(""), json.dumps([]), "BLOCKED", ll.now()),
            )
            ll.audit(connection, identity, school["id"], "Local inference blocked", str(error)[:500])
            return JSONResponse(status_code=503, content={"error": "MODEL_BLOCKED", "status": "BLOCKED", "message": str(error), "sources": sources, "conversation_id": conversation_id})
        connection.execute(
            "INSERT INTO ll_messages(conversation_id,school_id,external_user_id,role,content,sources,model_status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (conversation_id, school["id"], identity["external_user_id"], "assistant", ll.seal_text(answer),
             json.dumps([{"document_id": source["document_id"], "title": source["title"], "heading": source["heading"]} for source in sources]),
             "LOCAL_RESPONSE_UNVERIFIED", ll.now()),
        )
        ll.audit(connection, identity, school["id"], "Local AI answer recorded", f"conversation #{conversation_id}; sources={len(sources)}")
        return {"conversation_id": conversation_id, "answer": answer, "sources": sources, "model_status": "LOCAL_RESPONSE_UNVERIFIED",
                "mode": mode, "notice": "The response came from the configured local interface; verify it with your teacher and approved sources."}
    except (ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(400, "Invalid chat request")
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()


@router.get("/ai/progress")
def ai_progress(request: Request):
    identity, connection, school, _access = ll.require_ai_access(request)
    try:
        events = connection.execute(
            "SELECT * FROM ll_learning_events WHERE school_id=? AND external_user_id=? ORDER BY id DESC LIMIT 200",
            (school["id"], identity["external_user_id"]),
        ).fetchall()
        progress = connection.execute(
            "SELECT * FROM ll_brain_progress WHERE school_id=? AND external_user_id=? ORDER BY updated_at DESC", (school["id"], identity["external_user_id"]),
        ).fetchall()
        recommendations = [
            {"topic": row["structure_id"], "reason": f"Your {row['activity_type']} result was {row['score']:g}/{row['max_score']:g}; review this structure and try a short revision.",
             "source": "Brain Lab progress"}
            for row in progress if row["activity_type"] == "quiz" and row["score"] / row["max_score"] < 0.7
        ]
        return {"events": [dict(row) for row in events], "progress": [dict(row) for row in progress],
                "recommendations": recommendations,
                "privacy": "Marks, private notes and academic records are not used as shared AI knowledge."}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.commit()
        connection.close()
