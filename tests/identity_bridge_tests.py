#!/usr/bin/env python3
"""ELIMUVEX identity bridge tests (Phases 4+5) — offline.

Covers the School Hub side (signed single-use grants, bind with email
equality, link status/unlink, rate limits) with an in-process FastAPI test
client on a temporary database, then runs the Node driver for api/auth.js
against mock Hub + mock Supabase servers on loopback.

Run: .venv/bin/python tests/identity_bridge_tests.py
Nothing here touches the network beyond 127.0.0.1, writes no repo files,
and creates no real accounts.
"""
import os
import re
import subprocess
import sys
import tempfile
import time

root = tempfile.mkdtemp(prefix="ll-bridge-")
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


UUID = "11111111-2222-3333-4444-555555555555"

with TestClient(core.app) as c:
    # ---------------------------------------------------------------- setup
    r = c.post("/api/school-hub/register-school", json={
        "name": "Bridge Academy", "admin_name": "Admin", "username": "admin",
        "password": "password123", "slug": "bridge", "email": "admin@bridge.test",
    })
    check("school registration works", r.status_code == 200, r.text[:200])
    tok = r.json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    # ------------------------------------------------- grant issue & verify
    r = c.post("/api/school-hub/identity/bridge-grant")
    check("bridge-grant requires sign-in", r.status_code == 401, str(r.status_code))

    r = c.post("/api/school-hub/identity/bridge-grant", headers=h)
    check("bridge-grant issues a grant", r.status_code == 200 and "grant" in r.json(), r.text[:200])
    grant = r.json()["grant"]
    check("grant is a signed v1 token", grant.startswith("v1.") and grant.count(".") == 2)
    check("grant lifetime is 2 minutes", r.json().get("expires_in") == 120)

    r = c.post("/api/school-hub/identity/consume-grant", json={"grant": grant})
    j = r.json()
    check("consume returns identity + bind token",
          r.status_code == 200 and "identity" in j and "bind_token" in j, r.text[:300])
    check("identity carries role map from sh_users",
          j.get("identity", {}).get("role") == "school_admin"
          and j.get("identity", {}).get("role_label") == "School Administrator",
          str(j.get("identity")))
    check("identity carries school name", j.get("identity", {}).get("school_name") == "Bridge Academy")
    check("new account has no link yet", j.get("linked_ll_user_id") is None)

    r2 = c.post("/api/school-hub/identity/consume-grant", json={"grant": grant})
    check("grant is single use (replay rejected)", r2.status_code == 400, r2.text[:200])

    r3 = c.post("/api/school-hub/identity/consume-grant", json={"grant": "v1.eyJ2IjoxLCJ0eXAiOiJicmlkZ2UifQ.badsig"})
    check("tampered grant rejected", r3.status_code == 400, r3.text[:200])

    # ------------------------------------------------- signature unit checks
    signed = sh._bridge_sign({"v": 1, "typ": "bridge", "uid": 1, "sid": 1,
                              "exp": int(time.time()) + 60, "jti": "unit"})
    check("sign/verify round-trips", sh._bridge_verify(signed) is not None)
    expired = sh._bridge_sign({"v": 1, "typ": "bridge", "uid": 1, "sid": 1,
                               "exp": int(time.time()) - 5, "jti": "unit2"})
    check("expired signature rejected", sh._bridge_verify(expired) is None)
    check("garbage token rejected", sh._bridge_verify("not-a-token") is None)
    check("wrong-typ token rejected by bridge verify",
          sh._bridge_verify(sh._bridge_sign({"v": 1, "typ": "other", "exp": int(time.time()) + 60})) is None)

    # ------------------------------------------------------------- bind flow
    r = c.get("/api/school-hub/identity/link-status")
    check("link-status requires sign-in", r.status_code == 401, str(r.status_code))

    g = c.post("/api/school-hub/identity/bridge-grant", headers=h).json()
    jj = c.post("/api/school-hub/identity/consume-grant", json={"grant": g["grant"]}).json()
    bt = jj["bind_token"]

    r = c.post("/api/school-hub/identity/bind", json={
        "bind_token": bt, "ll_user_id": "not-a-uuid", "ll_email": "admin@bridge.test"})
    check("bind rejects malformed learning user id", r.status_code == 400, r.text[:200])

    g = c.post("/api/school-hub/identity/bridge-grant", headers=h).json()
    jj = c.post("/api/school-hub/identity/consume-grant", json={"grant": g["grant"]}).json()
    r = c.post("/api/school-hub/identity/bind", json={
        "bind_token": jj["bind_token"], "ll_user_id": UUID, "ll_email": "someone-else@example.com"})
    check("bind refuses when emails differ (no account takeover)", r.status_code == 403, r.text[:200])

    g = c.post("/api/school-hub/identity/bridge-grant", headers=h).json()
    jj = c.post("/api/school-hub/identity/consume-grant", json={"grant": g["grant"]}).json()
    r = c.post("/api/school-hub/identity/bind", json={
        "bind_token": jj["bind_token"], "ll_user_id": UUID, "ll_email": "admin@bridge.test"})
    check("bind succeeds when emails match", r.status_code == 200 and r.json().get("linked") is True, r.text[:200])

    r = c.post("/api/school-hub/identity/bind", json={
        "bind_token": jj["bind_token"], "ll_user_id": UUID, "ll_email": "admin@bridge.test"})
    check("bind token is single use", r.status_code == 400, r.text[:200])

    st = c.get("/api/school-hub/identity/link-status", headers=h).json()
    check("link-status shows the link", st.get("linked") is True and st.get("ll_user_id") == UUID, str(st))
    check("link-status exposes link email", st.get("ll_email") == "admin@bridge.test", str(st))

    # grant now reports the existing link (SSO resolves straight to it)
    g = c.post("/api/school-hub/identity/bridge-grant", headers=h).json()
    jj = c.post("/api/school-hub/identity/consume-grant", json={"grant": g["grant"]}).json()
    check("consume reports linked_ll_user_id", jj.get("linked_ll_user_id") == UUID, str(jj.get("linked_ll_user_id")))

    r = c.post("/api/school-hub/identity/unlink", headers=h)
    check("unlink clears the link", r.status_code == 200 and r.json().get("linked") is False, r.text[:200])
    st = c.get("/api/school-hub/identity/link-status", headers=h).json()
    check("link-status reflects unlink", st.get("linked") is False, str(st))

    # ----------------------------------------------------------- rate limits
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

    # ------------------------------------------------------- no secret leak
    g = c.post("/api/school-hub/identity/bridge-grant", headers=h)
    if g.status_code == 200:
        body = g.text
        check("grant response contains no server secrets",
              "password" not in body.lower() and "sb_secret" not in body)

# ------------------------------------------------------------ node side ----
print("\nnode driver (api/auth.js against mock Hub + mock Supabase):")
try:
    p = subprocess.run(["node", "tests/helpers/bridge_node_driver.mjs"],
                       capture_output=True, text=True, timeout=60, cwd=".")
    out = (p.stdout or "") + (p.stderr or "")
    print("\n".join("  " + ln for ln in out.strip().splitlines() if ln.strip()))
    node_pass = p.returncode == 0 and "PASS:" in p.stdout
    check("node bridge driver passed", node_pass, f"exit={p.returncode}")
    m = re.search(r"PASS: (\d+) node bridge checks", p.stdout or "")
    node_checks = int(m.group(1)) if m else 0
except FileNotFoundError:
    node_checks = 0
    check("node runtime available for bridge driver", False, "node not found on PATH")

print()
total = checks
if fails:
    print(f"FAIL: {len(fails)}/{total} identity bridge checks failed: {fails}")
    sys.exit(1)
print(f"PASS: {total} ELIMUVEX identity bridge checks ({total - node_checks} hub + {node_checks} node)")
sys.exit(0)
