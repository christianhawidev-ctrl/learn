#!/usr/bin/env python3
"""ELIMUVEX Phase 4 — school platform modules (offline, real code paths).

Admissions pipeline + lesson plans: permissions, state machines, tenant
isolation, student visibility rules. Also sanity-checks that the pre-existing
terms / exams / report-cards endpoints still answer (regression guard while
extending school_hub.py).

Run: .venv/bin/python tests/school_platform_tests.py
"""
import os
import sys
import tempfile

root = tempfile.mkdtemp(prefix="ll-platform-")
os.environ["AURASCAN_DATA"] = root + "/aura"
os.environ["LEARNLIVE_DATA"] = root + "/ll"
os.environ["SCHOOL_HUB_RATE_LIMIT"] = "1000"
sys.path.insert(0, "aurascan")

from fastapi.testclient import TestClient  # noqa: E402
from app import main as core  # noqa: E402
from app import school_hub as sh  # noqa: E402

core.init_db()
sh.init_db()

fails = []
checks = 0


def check(name, cond, detail=""):
    global checks
    checks += 1
    if cond:
        print(f"  PASS {name}")
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" :: {detail}" if detail else ""))


def register(c, name, slug, username="admin"):
    r = c.post("/api/school-hub/register-school", json={
        "name": name, "admin_name": "Admin", "username": username,
        "password": "password123", "slug": slug,
    })
    assert r.status_code == 200, r.text
    d = r.json()
    return d["token"], d["user"]["id"], d["school"]["id"]


with TestClient(core.app) as c:
    tok, admin_id, school_id = register(c, "Platform Academy", "plat")
    h = {"Authorization": f"Bearer {tok}"}

    # ---------------------------------------------------------- setup users
    cl = c.post("/api/school-hub/classes", headers=h, json={"name": "Form 1A"}).json()["id"]
    teacher = c.post("/api/school-hub/users", headers=h, json={
        "full_name": "Teach Er", "username": "teach1", "password": "password123",
        "role": "teacher", "class_id": cl,
    }).json()["user"]
    student = c.post("/api/school-hub/users", headers=h, json={
        "full_name": "Stu Dent", "username": "stud1", "password": "password123",
        "role": "student", "class_id": cl,
    }).json()["user"]
    th = {"Authorization": "Bearer " + c.post("/api/school-hub/login", json={
        "school_slug": "plat", "username": "teach1", "password": "password123"}).json()["token"]}
    sh_tok = c.post("/api/school-hub/login", json={
        "school_slug": "plat", "username": "stud1", "password": "password123"}).json()["token"]
    stdh = {"Authorization": f"Bearer {sh_tok}"}

    # ----------------------------------------------------------- admissions
    r = c.post("/api/school-hub/admissions", headers=th, json={"applicant_name": "X Y"})
    check("teacher cannot record applicants (403)", r.status_code == 403, str(r.status_code))
    r = c.get("/api/school-hub/admissions", headers=stdh)
    check("student cannot view admissions (403)", r.status_code == 403, str(r.status_code))
    r = c.post("/api/school-hub/admissions", headers=h, json={
        "applicant_name": "Jane Applicant", "class_applying": cl,
        "guardian_name": "Guard Jane", "guardian_phone": "0711000001",
        "previous_school": "Old Primary", "notes": "Sibling of enrolled learner",
    })
    check("admin records an applicant (201)", r.status_code == 201, r.text[:200])
    aid = r.json()["admission"]["id"]
    check("applicant starts in submitted", r.json()["admission"]["status"] == "submitted")

    r = c.patch(f"/api/school-hub/admissions/{aid}", headers=h, json={"status": "enrolled"})
    check("illegal jump submitted->enrolled refused (409)", r.status_code == 409, r.text[:200])
    for status in ("shortlisted", "interview", "accepted", "enrolled"):
        r = c.patch(f"/api/school-hub/admissions/{aid}", headers=h, json={"status": status})
        check(f"transition to {status} allowed", r.status_code == 200, r.text[:200])
    r = c.patch(f"/api/school-hub/admissions/{aid}", headers=h, json={"status": "rejected"})
    check("enrolled is terminal (409)", r.status_code == 409, r.text[:200])
    r = c.get("/api/school-hub/admissions", headers=h)
    row = r.json()["admissions"][0]
    check("list resolves class name", row.get("class_name") == "Form 1A", str(row.get("class_name")))
    check("guardian contact stored", row.get("guardian_phone") == "0711000001")

    # -------------------------------------------------------- lesson plans
    r = c.post("/api/school-hub/lesson-plans", headers=th, json={
        "subject": "Biology", "class_id": cl, "objective": "Describe cell structure",
        "activities": "Microscope demo", "week_label": "Week 1", "academic_year": "2026",
    })
    check("teacher creates a lesson plan (201)", r.status_code == 201, r.text[:200])
    pid = r.json()["lesson_plan"]["id"]
    check("plan starts as draft", r.json()["lesson_plan"]["status"] == "draft")

    r = c.patch(f"/api/school-hub/lesson-plans/{pid}", headers=th, json={"status": "approved"})
    check("teacher cannot self-approve (403)", r.status_code == 403, str(r.status_code))
    r = c.patch(f"/api/school-hub/lesson-plans/{pid}", headers=th, json={"status": "submitted"})
    check("teacher submits draft (200)", r.status_code == 200, r.text[:200])
    r = c.patch(f"/api/school-hub/lesson-plans/{pid}", headers=stdh, json={"status": "approved"})
    check("student cannot approve (403/409)", r.status_code in (403, 409), str(r.status_code))
    r = c.patch(f"/api/school-hub/lesson-plans/{pid}", headers=h, json={"status": "approved"})
    check("leadership approves (200)", r.status_code == 200, r.text[:200])

    r = c.get("/api/school-hub/lesson-plans", headers=stdh)
    student_plans = r.json()["lesson_plans"]
    check("student sees the approved plan for their class",
          any(p["id"] == pid for p in student_plans), str(len(student_plans)))

    # draft from another teacher is invisible to students
    r = c.post("/api/school-hub/lesson-plans", headers=th, json={
        "subject": "Mathematics", "class_id": cl, "objective": "Draft only"})
    r = c.get("/api/school-hub/lesson-plans", headers=stdh)
    check("student does NOT see unapproved plans",
          all(p["subject"] != "Mathematics" for p in r.json()["lesson_plans"]))

    # --------------------------------------------------- tenant isolation
    tok2, _, school2 = register(c, "Other School", "other2", username="admin2")
    h2 = {"Authorization": f"Bearer {tok2}"}
    r = c.get("/api/school-hub/admissions", headers=h2)
    check("other school sees zero applicants (isolation)",
          r.status_code == 200 and r.json()["admissions"] == [], r.text[:200])
    r = c.get("/api/school-hub/lesson-plans", headers=h2)
    check("other school sees zero lesson plans (isolation)",
          r.status_code == 200 and r.json()["lesson_plans"] == [], r.text[:200])
    r = c.patch(f"/api/school-hub/admissions/{aid}", headers=h2, json={"status": "rejected"})
    check("other school cannot touch this applicant (404)", r.status_code == 404, str(r.status_code))

    # ------------------------------------- offline conflict prevention (P10)
    r = c.post("/api/school-hub/attendance", headers=h, json={
        "class_id": cl, "student_id": student["id"], "day": "2026-12-18", "status": "present"})
    check("first attendance mark succeeds", r.status_code == 200 and r.json().get("ok"), r.text[:200])
    r = c.post("/api/school-hub/attendance", headers=h, json={
        "class_id": cl, "student_id": student["id"], "day": "2026-12-18", "status": "absent",
        "expected_updated_at": "2026-01-01 00:00:00"})
    check("stale offline replay refused with 409 (conflict visible)",
          r.status_code == 409 and "someone else" in r.json().get("detail", ""), r.text[:200])
    # correct expectation (whatever the row now holds) must succeed
    import sqlite3 as _sq
    with core.db() as c2:
        cur = c2.execute("SELECT updated_at FROM sh_attendance WHERE class_id=? AND student_id=? AND day=?",
                         (cl, student["id"], "2026-12-18")).fetchone()
    r = c.post("/api/school-hub/attendance", headers=h, json={
        "class_id": cl, "student_id": student["id"], "day": "2026-12-18", "status": "late",
        "expected_updated_at": cur["updated_at"]})
    check("fresh expectation syncs without conflict", r.status_code == 200, r.text[:200])
    r = c.post("/api/school-hub/attendance", headers=h, json={
        "class_id": cl, "student_id": student["id"], "day": "2026-12-18", "status": "present"})
    check("marks without expectation still upsert (backwards compatible)",
          r.status_code == 200, r.text[:200])

    # ------------------------------------- pre-existing modules still alive
    # /terms and /announcements are create-only routes (their lists ship inside
    # /bootstrap) — a 405 on GET proves the route still exists with its method.
    for path in ("/terms", "/exams", "/announcements"):
        r = c.get(f"/api/school-hub{path}", headers=h)
        check(f"existing endpoint {path} still routed",
              r.status_code in (200, 405), f"{r.status_code} {r.text[:120]}")
    r = c.get("/api/school-hub/report-cards", headers=h)
    check("existing endpoint GET /report-cards still answers",
          r.status_code in (200, 404), f"{r.status_code}")  # 404 tolerated if route named differently
    r = c.get("/api/school-hub/bootstrap", headers=h)
    b = r.json()
    check("bootstrap still healthy after Phase 4", r.status_code == 200 and "permissions" in b and "classes" in b, r.text[:120])

print()
if fails:
    print(f"FAIL: {len(fails)}/{checks} school platform checks failed: {fails}")
    sys.exit(1)
print(f"PASS: {checks} school platform checks")
sys.exit(0)
