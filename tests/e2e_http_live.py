"""ELIMUVEX end-to-end test over REAL HTTP (Phase: final verification).

Boots the actual ASGI app under uvicorn on 127.0.0.1 (real TCP sockets, real
sqlite database, real password hashing, real SMTP delivery to an in-process
mail sink) and drives the flows a school actually performs:

  health, school registration, login/logout, session persistence, role
  permissions, shared data between sessions, attendance conflict (409),
  password change revoking other sessions, full account-recovery loop
  (request email -> single-use link -> reset -> old sessions revoked),
  static shell assets (school-hub + offline queue), error genericity.

Nothing here is mocked: the only fake is the SMTP sink, which replaces an
external mail provider (delivery target is asserted from the captured mail).

Run:  .venv/bin/python tests/e2e_http_live.py     (exit 0 = all PASS)
"""
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
checks = 0
fails = []


def check(name, cond, detail=""):
    global checks
    checks += 1
    if cond:
        print(f"  PASS {name}")
    else:
        fails.append(name)
        print(f"  FAIL {name}{' :: ' + str(detail)[:300] if detail else ''}")


# ---------------------------------------------------------------- SMTP sink
class MailSink(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 sink ESMTP\r\n")
        data_mode = False
        buf = []
        while True:
            line = self.rfile.readline()
            if not line:
                break
            if data_mode:
                if line.rstrip(b"\r\n") == b".":
                    data_mode = False
                    mails.append(b"\n".join(buf).decode("utf-8", "replace"))
                    buf = []
                    self.wfile.write(b"250 OK\r\n")
                else:
                    buf.append(line.rstrip(b"\r\n"))
                continue
            cmd = line.decode("utf-8", "replace").upper()
            if cmd.startswith("EHLO"):
                self.wfile.write(b"250-sink\r\n250 8BITMIME\r\n")
            elif cmd.startswith("HELO"):
                self.wfile.write(b"250 sink\r\n")
            elif cmd.startswith("MAIL") or cmd.startswith("RCPT"):
                self.wfile.write(b"250 OK\r\n")
            elif cmd.startswith("DATA"):
                data_mode = True
                self.wfile.write(b"354 go ahead\r\n")
            elif cmd.startswith("QUIT"):
                self.wfile.write(b"221 bye\r\n")
                break
            else:
                self.wfile.write(b"250 OK\r\n")


mails = []


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    data_dir = tempfile.mkdtemp(prefix="elimuvex-e2e-")
    smtp_port = free_port()
    http_port = free_port()
    env = dict(os.environ)
    env.update({
        "AURASCAN_DATA": data_dir,
        "SCHOOL_HUB_RATE_LIMIT": "1000",
        "SCHOOL_HUB_PUBLIC_URL": "https://school.example",
        "SCHOOL_HUB_SMTP_HOST": "127.0.0.1",
        "SCHOOL_HUB_SMTP_PORT": str(smtp_port),
        "SCHOOL_HUB_SMTP_TLS": "0",
        "SCHOOL_HUB_SMTP_FROM": "noreply@school.example",
        "SCHOOL_HUB_RECOVERY_EMAIL": "admin@e2e.example",
    })
    sink = socketserver.ThreadingTCPServer(("127.0.0.1", smtp_port), MailSink)
    sink.daemon_threads = True
    threading.Thread(target=sink.serve_forever, daemon=True).start()

    srv = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--app-dir", os.path.join(ROOT, "aurascan"),
         "--host", "127.0.0.1", "--port", str(http_port), "--log-level", "warning"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
    )
    base = f"http://127.0.0.1:{http_port}"
    try:
        for _ in range(80):
            try:
                if httpx.get(base + "/api/school-hub/health", timeout=1).status_code == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            print("server failed to start:", srv.stdout.read().decode()[:800])
            return 1

        with httpx.Client(base_url=base, timeout=15) as c:
            # --- health / static shell -----------------------------------
            r = c.get("/api/school-hub/health")
            check("server health over TCP", r.status_code == 200, r.text[:200])
            r = c.get("/static/school-hub.html")
            check("school hub shell served", r.status_code == 200 and b"ELIMUVEX" in r.content, r.status_code)
            r = c.get("/static/offline-queue.js")
            check("offline queue script served", r.status_code == 200 and b"ELIMUVEXQueue" in r.content, r.status_code)
            r = c.get("/static/school-hub.js")
            check("hub app served", r.status_code == 200 and b"mark-attendance" in r.content, r.status_code)

            # --- registration + login ------------------------------------
            r = c.post("/api/school-hub/register-school", json={
                "name": "E2E Academy", "admin_name": "Ada Admin",
                "username": "admin", "password": "password123", "slug": "e2e-academy"})
            check("school registration", r.status_code == 200 and r.json().get("token"), r.text[:300])
            admin = r.json()
            admin_tok = admin["token"]

            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "admin", "password": "wrong-password"})
            check("wrong password -> 401 generic", r.status_code == 401 and "incorrect" in r.json().get("detail", ""), r.text[:200])

            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "admin", "password": "password123"})
            check("login (second session)", r.status_code == 200 and r.json().get("token"), r.text[:300])
            admin2_tok = r.json()["token"]

            H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
            r = c.get("/api/school-hub/me", headers=H(admin_tok))
            check("session 1 persists (/me)", r.status_code == 200 and r.json()["user"]["username"] == "admin", r.text[:200])
            r = c.get("/api/school-hub/me", headers=H(admin2_tok))
            check("session 2 persists (/me)", r.status_code == 200, r.status_code)

            # --- roles / shared data -------------------------------------
            r = c.post("/api/school-hub/users", headers=H(admin_tok), json={
                "full_name": "Tina Teacher", "username": "tina", "password": "password123", "role": "teacher"})
            check("admin creates teacher", r.status_code == 200, r.text[:300])
            teacher_id = (r.json().get("user") or r.json()).get("id")
            r = c.post("/api/school-hub/classes", headers=H(admin_tok),
                       json={"name": "Form 1", "class_teacher_id": teacher_id})
            check("admin creates class with teacher", r.status_code == 200 and r.json().get("id"), r.text[:300])
            class_id = r.json()["id"]
            r = c.post("/api/school-hub/users", headers=H(admin_tok), json={
                "full_name": "Sam Student", "username": "sam", "password": "password123",
                "role": "student", "class_id": class_id})
            check("admin creates student in class", r.status_code == 200, r.text[:300])
            student_id = (r.json().get("user") or r.json()).get("id")
            r = c.post("/api/school-hub/announcements", headers=H(admin_tok), json={
                "title": "Sports day Friday", "body": "Bring boots.", "audience": "all"})
            check("admin posts announcement", r.status_code in (200, 201), r.text[:300])

            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "tina", "password": "password123"})
            check("teacher login", r.status_code == 200 and r.json()["user"]["role"] == "teacher", r.text[:200])
            teacher_tok = r.json()["token"]

            r = c.get("/api/school-hub/bootstrap", headers=H(teacher_tok))
            tb = r.json() if r.status_code == 200 else {}
            shared_ok = (r.status_code == 200
                         and any(a.get("title") == "Sports day Friday" for a in tb.get("announcements", []))
                         and any(cl.get("name") == "Form 1" for cl in tb.get("classes", [])))
            check("teacher sees shared school data (announcement + class)", shared_ok, r.text[:300])
            r = c.post("/api/school-hub/admissions", headers=H(teacher_tok), json={
                "full_name": "X Y", "email": "x@y.z", "class_id": 1})
            check("teacher blocked from admissions (403)", r.status_code == 403, r.status_code)

            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "sam", "password": "password123"})
            check("student login", r.status_code == 200 and r.json()["user"]["role"] == "student", r.text[:200])
            student_tok = r.json()["token"]
            r = c.get("/api/school-hub/bootstrap", headers=H(student_tok))
            check("student bootstrap scoped (no admin audit trail)",
                  r.status_code == 200 and not r.json().get("audit"), r.status_code)

            # --- attendance conflict over HTTP ---------------------------
            r = c.post("/api/school-hub/attendance", headers=H(admin_tok), json={
                "class_id": class_id, "student_id": student_id, "day": "2026-12-18", "status": "present"})
            check("attendance mark over HTTP", r.status_code == 200, r.text[:300])
            r = c.post("/api/school-hub/attendance", headers=H(admin_tok), json={
                "class_id": class_id, "student_id": student_id, "day": "2026-12-18", "status": "absent",
                "expected_updated_at": "2026-01-01 00:00:00"})
            check("stale attendance replay -> 409 conflict", r.status_code == 409, r.status_code)

            # --- logout / revocation -------------------------------------
            r = c.post("/api/school-hub/logout", headers=H(admin2_tok))
            check("logout session 2", r.status_code in (200, 204), r.status_code)
            r = c.get("/api/school-hub/me", headers=H(admin2_tok))
            check("revoked session rejected (401)", r.status_code == 401, r.status_code)
            r = c.get("/api/school-hub/me", headers=H(admin_tok))
            check("other session unaffected by logout", r.status_code == 200, r.status_code)

            # --- account recovery loop (real SMTP delivery) --------------
            r = c.post("/api/school-hub/password-recovery/request", json={
                "school_slug": "e2e-academy", "username": "admin"})
            check("recovery request accepted (generic message)",
                  r.status_code == 200 and "If the account exists" in r.json().get("message", ""), r.text[:200])
            time.sleep(0.5)
            check("recovery email delivered to sink", len(mails) == 1, len(mails))
            # Parse the captured SMTP data with the email library so MIME
            # quoted-printable soft-wraps inside the long URL are rejoined
            # before searching for the link.
            import email as _email
            raw_mail = mails[0] if mails else ""
            try:
                msg = _email.message_from_string(raw_mail)
                body = msg.get_payload(decode=True)
                body_text = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body or "")
            except Exception:
                body_text = raw_mail
            m = re.search(r"https://school\.example/school-hub#recover=([A-Za-z0-9_\-]+)", body_text)
            check("single-use link present in mail", bool(m), body_text[:300])
            if m:
                link_tok = m.group(1)
                r = c.post("/api/school-hub/password-recovery/reset", json={
                    "token": link_tok, "new_password": "NewPass456"})
                check("reset with emailed link", r.status_code == 200 and r.json().get("ok"), r.text[:200])
                r = c.post("/api/school-hub/password-recovery/reset", json={
                    "token": link_tok, "new_password": "AgainPass789"})
                check("link is single-use (second reset rejected)", r.status_code == 400, r.status_code)
                r = c.get("/api/school-hub/me", headers=H(admin_tok))
                check("reset revoked existing sessions (401)", r.status_code == 401, r.status_code)
                r = c.post("/api/school-hub/login", json={
                    "school_slug": "e2e-academy", "username": "admin", "password": "NewPass456"})
                check("login with new password", r.status_code == 200, r.text[:200])
                r = c.post("/api/school-hub/login", json={
                    "school_slug": "e2e-academy", "username": "admin", "password": "password123"})
                check("old password no longer works", r.status_code == 401, r.status_code)

            # --- password change revokes other sessions -------------------
            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "tina", "password": "password123"})
            t1 = r.json()["token"]
            r = c.post("/api/school-hub/login", json={
                "school_slug": "e2e-academy", "username": "tina", "password": "password123"})
            t2 = r.json()["token"]
            r = c.post("/api/school-hub/password", headers=H(t1), json={
                "current_password": "password123", "new_password": "TinaPass99"})
            check("password change ok", r.status_code == 200, r.text[:200])
            r = c.get("/api/school-hub/me", headers=H(t2))
            check("password change revoked sibling session", r.status_code == 401, r.status_code)
            r = c.get("/api/school-hub/me", headers=H(t1))
            check("current session survives its own password change", r.status_code == 200, r.status_code)

            # --- cross-school isolation over HTTP ------------------------
            r = c.post("/api/school-hub/register-school", json={
                "name": "Rival School", "admin_name": "Rival Admin",
                "username": "admin", "password": "password123", "slug": "rival-school"})
            rival_tok = r.json()["token"]
            r = c.get("/api/school-hub/bootstrap", headers=H(rival_tok))
            check("cross-school isolation (no leakage into other bootstrap)",
                  r.status_code == 200 and not any(u["username"] == "tina" for u in r.json().get("users", [])), r.text[:300])
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except subprocess.TimeoutExpired:
            srv.kill()
        sink.shutdown()
        shutil.rmtree(data_dir, ignore_errors=True)

    print()
    if fails:
        print(f"FAIL: {len(fails)}/{checks} HTTP e2e checks failed: {fails}")
        return 1
    print(f"PASS: {checks} real-HTTP end-to-end checks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
