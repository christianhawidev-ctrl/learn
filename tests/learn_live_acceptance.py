"""Focused acceptance checks for the final Brain Lab/AI privacy changes.

Run from the repository root with:
    PYTHONPATH=aurascan .venv/bin/python tests/learn_live_acceptance.py
All data is created in a temporary directory; no external service is contacted.
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="ll-acceptance-"))
os.environ["AURASCAN_DATA"] = str(ROOT / "aura")
os.environ["LEARNLIVE_DATA"] = str(ROOT / "learn-live")
os.environ["SCHOOL_HUB_RATE_LIMIT"] = "1000"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aurascan"))

from fastapi.testclient import TestClient
from app import main as core
from app import school_hub as school_hub
from app import learn_live_core as ll
from app import plus_aide as aide

core.init_db()
school_hub.init_db()
ll.init_db()
aide.init_db()
checks = 0


def check(condition, message):
    global checks
    if not condition:
        raise AssertionError(message)
    checks += 1


with TestClient(core.app) as client:
    def request(method, path, token=None, expected=200, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = "Bearer " + token
        response = client.request(method, path, headers=headers, **kwargs)
        if response.status_code != expected:
            raise AssertionError(f"{method} {path}: expected {expected}, got {response.status_code}: {response.text[:1500]}")
        global checks
        checks += 1
        return response

    def json_request(*args, **kwargs):
        return request(*args, **kwargs).json()

    def register(name, slug):
        data = json_request("POST", "/api/school-hub/register-school", json={
            "name": name, "admin_name": "Admin", "username": "admin",
            "password": "password123", "slug": slug,
        })
        return data["token"], data["user"], data["school"]

    def login(slug, username):
        return json_request("POST", "/api/school-hub/login", json={
            "school_slug": slug, "username": username, "password": "password123",
        })["token"]

    def make_user(token, username, role, class_id=None):
        payload = {"full_name": username, "username": username, "password": "password123", "role": role}
        if class_id is not None:
            payload["class_id"] = class_id
        return json_request("POST", "/api/school-hub/users", token, json=payload)["user"]

    alpha, _, alpha_school = register("Acceptance Alpha", "acceptance-alpha")
    beta, _, _ = register("Acceptance Beta", "acceptance-beta")
    class_a = json_request("POST", "/api/school-hub/classes", alpha, json={"name": "Alpha A"})["id"]
    class_a2 = json_request("POST", "/api/school-hub/classes", alpha, json={"name": "Alpha B"})["id"]
    class_b = json_request("POST", "/api/school-hub/classes", beta, json={"name": "Beta A"})["id"]
    teacher = make_user(alpha, "teacher", "teacher", class_a)
    student = make_user(alpha, "student", "student", class_a)
    other_student = make_user(alpha, "other-student", "student", class_a2)
    beta_student = make_user(beta, "beta-student", "student", class_b)
    teacher_token = login("acceptance-alpha", "teacher")
    student_token = login("acceptance-alpha", "student")
    other_token = login("acceptance-alpha", "other-student")
    beta_token = login("acceptance-beta", "beta-student")

    # Grant only the intended school/class LearnLive access.
    for token in (teacher_token, student_token, other_token, beta_token):
        json_request("GET", "/api/learn-live/documents", token)
    json_request("GET", "/api/learn-live/admin/config", alpha)
    json_request("GET", "/api/learn-live/admin/config", beta)
    # New schools receive their curriculum explicitly; no fixed subject list is
    # silently assumed by the test or by the application.
    for token, subjects in ((alpha, ["Biology", "Mathematics"]), (beta, ["Biology"])):
        for subject in subjects:
            json_request("POST", "/api/learn-live/admin/subjects", token, json={"name": subject})
    for token, user, role, classes in (
        (alpha, teacher, "teacher", [class_a]),
        (alpha, student, "student", [class_a]),
        (alpha, other_student, "student", [class_a2]),
        (beta, beta_student, "student", [class_b]),
    ):
        json_request("PATCH", f"/api/learn-live/admin/access/school-hub:{user['id']}", token, json={
            "approved": True, "role": role, "class_ids": classes,
        })
    admin_users = json_request("GET", "/api/learn-live/admin/users", alpha)["users"]
    check(all(isinstance(user["subjects"], list) and isinstance(user["class_ids"], list) for user in admin_users), "admin user IDs were not normalized to arrays")

    # Brain Lab answers, not client-supplied score fields, determine marks.
    structures = json_request("GET", "/api/learn-live/brain/structures")["structures"]
    hippocampus = next(item for item in structures if item["id"] == "hippocampus")
    correct_answer = hippocampus["quiz"][0]["answer"]
    wrong_answer = (correct_answer + 1) % len(hippocampus["quiz"][0]["options"])
    correct = json_request("POST", "/api/learn-live/brain/progress", student_token, json={
        "structure_id": "hippocampus", "activity_type": "quiz", "answer_index": correct_answer,
        "score": 0, "max_score": 999,
    })
    check(correct["correct"] is True and correct["progress"]["score"] == 1, "correct answer was not scored by server")
    check(correct["progress"]["max_score"] == 1, "client max_score was accepted")
    wrong = json_request("POST", "/api/learn-live/brain/progress", student_token, json={
        "structure_id": "hippocampus", "activity_type": "quiz", "answer_index": wrong_answer,
        "score": 1, "max_score": 999,
    })
    check(wrong["correct"] is False and wrong["progress"]["score"] == 0, "client score overrode incorrect answer")
    with ll.db() as connection:
        stored = connection.execute(
            "SELECT score,max_score FROM ll_brain_progress WHERE school_id=? AND external_user_id=? "
            "AND structure_id='hippocampus' AND activity_type='quiz'",
            (alpha_school["id"], f"school-hub:{student['id']}"),
        ).fetchone()
        check(stored is not None and stored["score"] == 0 and stored["max_score"] == 1, "stored quiz score is client-controlled")

    assignment = json_request("POST", "/api/learn-live/teacher/brain-assignments", teacher_token, expected=201, json={
        "title": "Server scoring acceptance", "structure_id": "hippocampus", "class_ids": [class_a],
    })
    assignment_id = assignment["id"]
    completed = json_request("POST", f"/api/learn-live/brain/assignments/{assignment_id}/complete", student_token, json={
        "answer_index": correct_answer, "score": 0,
    })
    check(completed["correct"] is True, "assignment correct answer was rejected")
    completed = json_request("POST", f"/api/learn-live/brain/assignments/{assignment_id}/complete", student_token, json={
        "answer_index": wrong_answer, "score": 1,
    })
    check(completed["correct"] is False, "assignment incorrect answer was accepted")
    with ll.db() as connection:
        row = connection.execute(
            "SELECT score,max_score FROM ll_brain_assignment_progress WHERE assignment_id=? AND external_user_id=?",
            (assignment_id, f"school-hub:{student['id']}"),
        ).fetchone()
        check(row is not None and row["score"] == 0 and row["max_score"] == 1, "assignment score was client-controlled")

    # Quarantine/pending material is hidden; approved class material is class-scoped.
    uploaded = json_request("POST", "/api/learn-live/documents", teacher_token, expected=201, data={
        "area": "library", "subject": "Biology", "class_ids": str(class_a),
    }, files={"file": ("cells.txt", b"Photosynthesis converts light energy into chemical energy in cells.", "text/plain")})
    document_id = uploaded["document"]["id"]
    check(uploaded["document"]["status"] == "PENDING_REVIEW", "new library material skipped review")
    with ll.db() as connection:
        quarantined = connection.execute("SELECT storage_area,status FROM ll_documents WHERE id=?", (document_id,)).fetchone()
        check(quarantined is not None and quarantined["storage_area"] == "teacher-review" and quarantined["status"] == "PENDING_REVIEW", "pending library material was not separated into teacher review")
    check(document_id not in [d["id"] for d in json_request("GET", "/api/learn-live/documents", student_token)["documents"]], "pending material became visible")
    request("GET", f"/api/learn-live/documents/{document_id}", student_token, expected=403)
    json_request("POST", f"/api/learn-live/documents/{document_id}/review", alpha, json={
        "decision": "APPROVED_CLASS", "class_ids": [class_a], "subject": "Biology",
    })
    check(request("GET", f"/api/learn-live/documents/{document_id}/download", student_token).content.startswith(b"Photosynthesis"), "approved class material was not readable")
    request("GET", f"/api/learn-live/documents/{document_id}/download", other_token, expected=403)
    request("GET", f"/api/learn-live/documents/{document_id}/download", beta_token, expected=404)
    knowledge = json_request("POST", "/api/learn-live/ai/chat", student_token, json={
        "question": "Explain photosynthesis", "subject": "Biology",
    })
    check(knowledge["status"] == "LOCAL_KNOWLEDGE_MODE" and knowledge["sources"][0]["document_id"] == document_id,
          "local knowledge fallback did not return authorized passages")

    # Private notes remain owner-only and are never retrieval sources.
    note = json_request("POST", "/api/learn-live/documents", student_token, expected=201, data={
        "area": "student-notes", "subject": "General",
    }, files={"file": ("private.txt", b"PRIVATE_ACCEPTANCE_NOTE_ONLY", "text/plain")})
    note_id = note["document"]["id"]
    check(note["document"]["status"] == "APPROVED_PRIVATE", "private note did not remain private")
    check(request("GET", f"/api/learn-live/documents/{note_id}/download", student_token).content == b"PRIVATE_ACCEPTANCE_NOTE_ONLY", "owner could not read private note")
    request("GET", f"/api/learn-live/documents/{note_id}", alpha, expected=403)
    request("GET", f"/api/learn-live/documents/{note_id}", other_token, expected=403)
    request("GET", f"/api/learn-live/documents/{note_id}", beta_token, expected=404)
    private_chat = json_request("POST", "/api/learn-live/ai/chat", student_token, expected=422, json={
        "question": "PRIVATE_ACCEPTANCE_NOTE_ONLY", "subject": "General",
    })
    check(private_chat["error"] == "INSUFFICIENT_SOURCES" and not private_chat.get("sources"), "private note entered AI retrieval")

    # Academic records can be approved for record keeping, but are never AI knowledge.
    academic = json_request("POST", "/api/learn-live/documents", alpha, expected=201, data={
        "area": "academic-records", "subject": "Mathematics", "class_ids": str(class_a),
    }, files={"file": ("marks.txt", b"ACADEMIC_ACCEPTANCE_RECORD_PRIVATE", "text/plain")})
    academic_id = academic["document"]["id"]
    json_request("POST", f"/api/learn-live/documents/{academic_id}/review", alpha, json={
        "decision": "APPROVED_PRIVATE", "class_ids": [class_a], "subject": "Mathematics",
    })
    request("GET", f"/api/learn-live/documents/{academic_id}", beta, expected=404)
    academic_chat = json_request("POST", "/api/learn-live/ai/chat", student_token, expected=422, json={
        "question": "Explain mathematics ACADEMIC_ACCEPTANCE_RECORD_PRIVATE", "subject": "Mathematics",
    })
    check(academic_chat["error"] == "INSUFFICIENT_SOURCES" and not academic_chat.get("sources"), "academic record entered AI retrieval")

    # With no approved production model, the local knowledge fallback is used;
    # no inference subprocess or external provider call is permitted.
    provider_calls = []
    def forbidden_provider(*args, **kwargs):
        provider_calls.append((args, kwargs))
        raise AssertionError("an external AI provider was invoked")
    aide._chat = forbidden_provider
    with core.db() as connection:
        for key, value in {
            "org_type": "school", "aide_ai": "openai", "aide_ai_key": "test-key",
            "aide_ai_model": "gpt-test", "aide_ai_url": "https://api.openai.com/v1",
            "aide_on": "1", "aide_roles": "admin,operator",
        }.items():
            connection.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (key, value))
    aura_login = json_request("POST", "/api/auth/login", json={"username": "admin", "password": "admin123"})
    aura_response = json_request("POST", "/api/aide/ask", aura_login["token"], json={"q": "attendance this week", "engine": "auto"})
    check(aura_response["engine"] == "offline", "legacy school assistant used model AI")
    check("disabled for school data" in aura_response.get("note", ""), "provider block was not disclosed")
    check(not provider_calls, "an external AI provider received a school question")

    subprocess_calls = []
    original_run = ll.subprocess.run
    def forbidden_subprocess(*args, **kwargs):
        subprocess_calls.append((args, kwargs))
        raise AssertionError("unconfigured inference subprocess was invoked")
    ll.subprocess.run = forbidden_subprocess
    try:
        unconfigured = json_request("POST", "/api/learn-live/ai/chat", student_token, json={
            "question": "Explain photosynthesis", "subject": "Biology",
        })
        check(unconfigured["status"] == "LOCAL_KNOWLEDGE_MODE", "knowledge fallback was not used without a production model")
        check(not subprocess_calls, "inference subprocess ran without an approved local model")
    finally:
        ll.subprocess.run = original_run

print(f"PASS: {checks} focused Brain Lab/AI acceptance checks; temp={ROOT}")
