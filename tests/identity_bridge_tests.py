#!/usr/bin/env python3
"""ELIMUVEX identity tests v2 (Phases 4+5 hardening) — offline.

School Hub side (real FastAPI code, temp DB): signed single-use bridge
grants, link status/unlink, rate limits, and the TWO-SIDED pairing endpoint
against a mock LearnLive server on loopback (mocked server-to-server leg is
labelled below). Then runs the Node driver for api/auth.js against mock
Hub + mock Supabase (17 checks, mocked network, real handler code).

Security properties asserted (directive §9):
  * linking NEVER happens from email alone — only two authenticated sessions
    + a single-use pairing code;
  * bridge signs in ONLY already-linked accounts (no auto-link);
  * grants are signed, single-use, expiring, tamper-evident;
  * no service keys or passwords in any response.

Run: .venv/bin/python tests/identity_bridge_tests.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

root = tempfile.mkdtemp(prefix="ll-bridge2-")
os.environ["AURASCAN_DATA"] = root + "/aura"
os.environ["LEARNLIVE_DATA"] = root + "/ll"
os.environ["SCHOOL_HUB_RATE_LIMIT"] = "1000"
sys.path.insert(0, "aurascan")

UUID = "11111111-2222-3333-4444-555555555555"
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


# ---- mock LearnLive server (the node /api/auth pair-accept leg) ------------
IDENT = {"hub_user_id": None, "hub_school_id": None}


class MockLearn(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/auth":
            return self._send(404, {"error": "not found"})
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        if body.get("action") != "pair-accept":
            return self._send(400, {"error": "Unknown auth action"})
        code = str(body.get("code") or "")
        if code == "GOODPAIR":
            return self._send(200, {
                "ok": True, "ll_user_id": UUID, "ll_email": "learner@school.test",
                "hub_user_id": IDENT["hub_user_id"], "hub_school_id": IDENT["hub_school_id"],
                "hub_role": "school_admin",
            })
        if code == "MISMATC2":
            return self._send(200, {
                "ok": True, "ll_user_id": UUID, "ll_email": "learner@school.test",
                "hub_user_id": 999999, "hub_school_id": IDENT["hub_school_id"], "hub_role": "x",
            })
        if code == "NODEMSG2":
            return self._send(400, {"error": "This pairing code is invalid or expired"})
        if code == "NODEERR2":
            return self._send(500, {"error": "boom"})
        return self._send(400, {"error": "Unknown pairing code"})


mock = HTTPServer(("127.0.0.1", 0), MockLearn)
threading.Thread(target=mock.serve_forever, daemon=True).start()
os.environ["LEARNLIVE_INTERNAL_URL"] = f"http://127.0.0.1:{mock.server_address[1]}"

from fastapi.testclient import TestClient  # noqa: E402
from app import main as core  # noqa: E402
from app import school_hub as sh  # noqa: E402

core.init_db()
sh.init_db()

with TestClient(core.app) as c:
    # ---------------------------------------------------------------- setup
    r = c.post("/api/school-hub/register-school", json={
        "name": "Pair Academy", "admin_name": "Admin", "username": "admin",
        "password": "password123", "slug": "pairacad", "email": "admin@pair.test",
    })
    check("school registration works", r.status_code == 200, r.text[:200])
    tok = r.json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    IDENT["hub_user_id"] = r.json()["user"]["id"]
    IDENT["hub_school_id"] = r.json()["school"]["id"]

    # ------------------------------------------------- bridge grant flow ----
    r = c.post("/api/school-hub/identity/bridge-grant")
    check("bridge-grant requires sign-in", r.status_code == 401, str(r.status_code))
    r = c.post("/api/school-hub/identity/bridge-grant", headers=h)
    check("bridge-grant issues a signed grant", r.status_code == 200 and r.json().get("grant", "").startswith("v1."), r.text[:200])
    grant = r.json()["grant"]
    check("grant lifetime is 2 minutes", r.json().get("expires_in") == 120)
    check("grant response carries no bind material or secrets",
          "bind" not in r.text and "sb_secret" not in r.text and "password" not in r.text.lower())

    r = c.post("/api/school-hub/identity/consume-grant", json={"grant": grant})
    j = r.json()
    check("consume returns identity + role map, NO bind_token",
          r.status_code == 200 and "identity" in j and "bind_token" not in j
          and j["identity"]["role_label"] == "School Administrator", r.text[:300])
    check("consume reports no link for a fresh account", j.get("linked_ll_user_id") is None)
    r2 = c.post("/api/school-hub/identity/consume-grant", json={"grant": grant})
    check("grant is single use (replay rejected)", r2.status_code == 400, r2.text[:200])
    r3 = c.post("/api/school-hub/identity/consume-grant", json={"grant": "v1.eyJ2IjoxLCJ0eXAiOiJicmlkZ2UifQ.badsig"})
    check("tampered grant rejected", r3.status_code == 400, r3.text[:200])

    signed = sh._bridge_sign({"v": 1, "typ": "bridge", "uid": 1, "sid": 1,
                              "exp": int(time.time()) + 60, "jti": "unit"})
    check("sign/verify round-trips", sh._bridge_verify(signed) is not None)
    expired = sh._bridge_sign({"v": 1, "typ": "bridge", "uid": 1, "sid": 1,
                               "exp": int(time.time()) - 5, "jti": "unit2"})
    check("expired signature rejected", sh._bridge_verify(expired) is None)
    check("garbage token rejected", sh._bridge_verify("not-a-token") is None)
    check("wrong-typ token rejected", sh._bridge_verify(
        sh._bridge_sign({"v": 1, "typ": "other", "exp": int(time.time()) + 60})) is None)

    # ------------------------------------------------------- link status -----
    r = c.get("/api/school-hub/identity/link-status")
    check("link-status requires sign-in", r.status_code == 401, str(r.status_code))
    st = c.get("/api/school-hub/identity/link-status", headers=h).json()
    check("fresh account shows unlinked", st.get("linked") is False, str(st))

    # ------------------------------------------------ two-sided pairing ------
    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "GOODPAIR"})
    check("pair-with-learning requires sign-in", r.status_code == 401, str(r.status_code))

    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "SHORT"}, headers=h)
    check("pair rejects malformed code format", r.status_code == 400, r.text[:200])

    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "NODEMSG2"}, headers=h)
    check("pair surfaces learn-server rejection", r.status_code == 400 and "invalid or expired" in r.json().get("detail", ""), r.text[:200])

    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "NODEERR2"}, headers=h)
    check("pair handles learn-server failure cleanly", r.status_code == 400 and "boom" in r.json().get("detail", ""), r.text[:200])

    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "MISMATC2"}, headers=h)
    check("pair refuses on session identity mismatch", r.status_code == 400 and "mismatch" in r.json().get("detail", "").lower(), r.text[:200])

    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "GOODPAIR"}, headers=h)
    check("valid code + valid session links accounts", r.status_code == 200 and r.json().get("linked") is True, r.text[:300])
    check("pair response echoes linked learning email", r.json().get("ll_email") == "learner@school.test", r.text[:200])

    st = c.get("/api/school-hub/identity/link-status", headers=h).json()
    check("link-status now shows the paired link",
          st.get("linked") is True and st.get("ll_user_id") == UUID, str(st))

    g = c.post("/api/school-hub/identity/bridge-grant", headers=h).json()
    jj = c.post("/api/school-hub/identity/consume-grant", json={"grant": g["grant"]}).json()
    check("bridge consume reports the paired link", jj.get("linked_ll_user_id") == UUID, str(jj.get("linked_ll_user_id")))

    # rate limit: pair attempts already used: SHORT, NODEMSG1, NODEERR1,
    # MISMATC2, GOODPAIR = 5 (the per-user limit) -> next must be 429.
    r = c.post("/api/school-hub/identity/pair-with-learning", json={"code": "GOODPAIR"}, headers=h)
    check("pair rate limit enforced (5/min per user)", r.status_code == 429, str(r.status_code))

    # grant issue rate limit (10/min): count successes so far for this user
    got_429 = False
    successes = 0
    for _ in range(11):
        r = c.post("/api/school-hub/identity/bridge-grant", headers=h)
        if r.status_code == 429:
            got_429 = True
            break
        if r.status_code == 200:
            successes += 1
    check("grant issue rate limit enforced (<=10/min)", got_429 and successes <= 10,
          f"successes={successes} got_429={got_429}")

    # ------------------------------------------------------------- unlink ----
    r = c.post("/api/school-hub/identity/unlink", headers=h)
    check("unlink clears the link", r.status_code == 200 and r.json().get("linked") is False, r.text[:200])
    st = c.get("/api/school-hub/identity/link-status", headers=h).json()
    check("link-status reflects unlink", st.get("linked") is False, str(st))

mock.shutdown()

# ------------------------------------------------------------ node side -----
print("\nnode driver (api/auth.js against mock Hub + mock Supabase):")
try:
    p = subprocess.run(["node", "tests/helpers/bridge_node_driver.mjs"],
                       capture_output=True, text=True, timeout=60, cwd=".")
    out = ((p.stdout or "") + (p.stderr or "")).strip()
    print("\n".join("  " + ln for ln in out.splitlines() if ln.strip()))
    node_pass = p.returncode == 0 and "PASS:" in (p.stdout or "")
    check("node identity driver passed", node_pass, f"exit={p.returncode}")
    m = re.search(r"PASS: (\d+) node identity checks", p.stdout or "")
    node_checks = int(m.group(1)) if m else 0
except FileNotFoundError:
    node_checks = 0
    check("node runtime available for identity driver", False, "node not found on PATH")

print()
if fails:
    print(f"FAIL: {len(fails)}/{checks} identity checks failed: {fails}")
    sys.exit(1)
print(f"PASS: {checks} ELIMUVEX identity checks ({checks - node_checks} hub + {node_checks} node)")
sys.exit(0)
