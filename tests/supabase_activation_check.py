#!/usr/bin/env python3
"""ELIMUVEX — Supabase activation checker (Phase 3, opt-in LIVE probe).

Verifies that the manual activation steps were completed:
  1. docs/SUPABASE_SETUP_SQL.sql was run (all 16 tables exist),
  2. Row Level Security actually blocks browser/anon access (no rows leak),
  3. the server-side service key can read every table,
  4. Supabase auth endpoint is healthy.

This is a REAL network test against your Supabase project. It runs only
when configuration is present; otherwise it prints SKIP and exits 0 so the
offline test battery stays green for contributors without a project.

Configuration (never printed, never committed):
  - SUPABASE_SERVICE_ROLE_KEY  (env var, or the git-ignored .env file)
  - NEXT_PUBLIC_SUPABASE_URL / VITE_SUPABASE_URL  (already public)
  - VITE_SUPABASE_ANON_KEY / NEXT_PUBLIC_SUPABASE_ANON_KEY (public publishable key)

Run:  .venv/bin/python tests/supabase_activation_check.py
"""
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
TIMEOUT = 15
TABLES = [
    "profiles", "classes", "enrollments", "sessions", "assignments",
    "submissions", "attendance", "materials", "messages", "notifications",
    "announcements", "polls", "poll_votes", "face_verifications",
    "user_stats", "user_badges",
]

fails = []
checks = 0
skipped_live = False


def check(name, cond, detail=""):
    global checks
    checks += 1
    if cond:
        print(f"  PASS {name}")
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" :: {detail}" if detail else ""))


def load_env_file():
    """Parse .env-style KEY=VALUE lines (no export, no secrets printed)."""
    out = {}
    p = ROOT / ".env"
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def http_get(url, headers):
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read(2_000_000)
            return r.status, body
    except urllib.error.HTTPError as e:
        try:
            body = e.read(500_000)
        except Exception:
            body = b""
        return e.code, body
    except Exception as e:  # network/TLS/DNS
        return None, str(e).encode()


def main():
    global skipped_live
    env = {**load_env_file(), **os.environ}
    url = (env.get("NEXT_PUBLIC_SUPABASE_URL") or env.get("VITE_SUPABASE_URL") or "").rstrip("/")
    service_key = (env.get("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    anon_key = (env.get("NEXT_PUBLIC_SUPABASE_ANON_KEY") or env.get("VITE_SUPABASE_ANON_KEY") or "").strip()

    print("ELIMUVEX Supabase activation check (LIVE)")
    print(f"  project: {url or '(none)'}")

    # --- static configuration checks (always run) --------------------------
    check("Supabase URL configured", bool(url), "set NEXT_PUBLIC_SUPABASE_URL / VITE_SUPABASE_URL in .env")
    check("Supabase URL looks like a project URL", bool(re.match(r"^https://[a-z0-9-]+\.supabase\.co$", url)) if url else False, url)
    check("publishable/anon key configured for browser probe", bool(anon_key))

    # --- SQL migration safety (offline file audit, Phase 2) ----------------
    sql_path = ROOT / "docs" / "SUPABASE_SETUP_SQL.sql"
    if sql_path.exists():
        sql = sql_path.read_text(encoding="utf-8", errors="replace")
        sql_nc = re.sub(r"--[^\n]*", "", sql)  # strip comments before scanning
        check("SQL: every CREATE TABLE is IF NOT EXISTS (additive)",
              len(re.findall(r"create table", sql_nc, re.I)) ==
              len(re.findall(r"create table if not exists", sql_nc, re.I)))
        check("SQL: RLS enabled on all 16 tables",
              len(re.findall(r"enable row level security", sql_nc, re.I)) == 16,
              str(len(re.findall(r"enable row level security", sql_nc, re.I))))
        # FK clauses like "on delete cascade" follow auth-user deletion and are
        # safe; actual destructive statements are what we forbid.
        destructive = re.search(
            r"\bdrop\s+(table|schema|database|index|policy)\b|\btruncate\b|"
            r"\bdelete\s+from\b|\bupdate\s+\w+\s+set\b", sql_nc, re.I)
        check("SQL: no DROP/TRUNCATE/DELETE/UPDATE statements", not destructive,
              destructive.group(0) if destructive else "destructive statement found")
        check("SQL: no permissive anon policies (browser cannot touch tables)",
              not re.search(r"create policy", sql_nc, re.I))
    else:
        check("SQL migration file present", False, "docs/SUPABASE_SETUP_SQL.sql missing")

    # --- secret hygiene: no service keys in tracked public files -----------
    tracked = [".env.combined", "capacitor.config.ts", "vercel.json",
               "public/manifest.webmanifest", "android/app/src/main/res/values/strings.xml"]
    leaks = []
    for rel in tracked:
        p = ROOT / rel
        if p.exists() and re.search(r"sb_secret_[A-Za-z0-9]{16,}", p.read_text(encoding="utf-8", errors="replace")):
            leaks.append(rel)
    check("no service-role keys in tracked public files", not leaks, f"leaked: {leaks}")
    android_web = ROOT / "android" / "app" / "src" / "main" / "assets" / "public"
    if android_web.exists():
        bad = [str(f.relative_to(ROOT)) for f in android_web.rglob("*")
               if f.is_file() and f.suffix in {".js", ".html", ".json"}
               and re.search(r"sb_secret_[A-Za-z0-9]{16,}", f.read_text(encoding="utf-8", errors="replace"))]
        check("no service-role keys in Android web assets", not bad, f"leaked: {bad}")
    if service_key and service_key.startswith("sb_publishable_"):
        check("service key is not the public publishable key", False,
              "the VITE_/publishable key must never be used server-side as the service key")
    elif not service_key:
        print("  SKIP service role key not set yet (see docs/SUPABASE_ACTIVATION.md)")
    else:
        check("service role key configured (server-side only)", True)

    if not url or not service_key:
        skipped_live = True
        print("\nSKIP live probes: Supabase is not activated yet.")
        print("  Follow docs/SUPABASE_ACTIVATION.md, then re-run this script.")
        return 0

    hdr_svc = {"apikey": service_key, "Authorization": f"Bearer {service_key}",
               "Accept": "application/json"}
    hdr_anon = {"apikey": anon_key or "anon-missing", "Authorization": f"Bearer {anon_key or 'anon-missing'}",
                "Accept": "application/json"}

    # --- auth health --------------------------------------------------------
    status, body = http_get(f"{url}/auth/v1/health", hdr_svc)
    if status is None:
        check("auth service reachable", False,
              f"network blocked from this environment ({body[:80]!r}) — "
              "run this script on a host with internet access to supabase.co")
        print("  NOTE: sandbox network allowlist blocks supabase.co; static checks above still apply.")
        return 0 if not fails else 1
    check("auth service healthy", status == 200, f"HTTP {status}: {body[:120]!r}")

    # --- REST root reachable ------------------------------------------------
    status, body = http_get(f"{url}/rest/v1/", hdr_svc)
    check("PostgREST reachable with service key", status == 200, f"HTTP {status}: {body[:120]!r}")

    # --- per-table probes ---------------------------------------------------
    missing, rls_blocked, rls_leak, svc_ok = [], [], [], []
    for t in TABLES:
        st, body = http_get(f"{url}/rest/v1/{t}?select=id&limit=1", hdr_svc)
        if st == 200:
            svc_ok.append(t)
        else:
            missing.append(f"{t}(service={st})")

        if anon_key:
            st2, body2 = http_get(f"{url}/rest/v1/{t}?select=id&limit=1", hdr_anon)
            if st2 == 404:
                rls_leak.append(f"{t} missing(404)")
            elif st2 == 200:
                try:
                    rows = json.loads(body2 or b"[]")
                except Exception:
                    rows = ["<unparsed>"]
                if rows:
                    rls_leak.append(f"{t} LEAKED {len(rows)} row(s) to anon!")
                else:
                    rls_blocked.append(t)
            else:
                # 401/403 or other denial — also fine (blocked)
                rls_blocked.append(t)

    check(f"all {len(TABLES)} tables exist and are readable with service key",
          len(svc_ok) == len(TABLES),
          f"missing/failing: {missing}")
    if anon_key:
        check("RLS blocks anon reads on every table (no rows leaked)",
              not rls_leak and len(rls_blocked) == len(TABLES),
              f"problems: {rls_leak}")
    else:
        check("anon RLS probe (needs publishable key)", False, "publishable key missing")

    # --- PostgREST OpenAPI: table catalog -----------------------------------
    status, body = http_get(f"{url}/rest/v1/", hdr_svc)
    if status == 200:
        try:
            doc = json.loads(body)
            paths = set(doc.get("paths", {}).keys())
            # paths look like "/profiles", "/classes", ...
            found = {t for t in TABLES if f"/{t}" in paths}
            check(f"OpenAPI catalog lists all {len(TABLES)} tables",
                  found == set(TABLES), f"missing: {sorted(set(TABLES) - found)}")
        except Exception as e:
            check("OpenAPI catalog parseable", False, str(e))

    return 0 if not fails else 1


if __name__ == "__main__":
    rc = main()
    print()
    if fails:
        print(f"FAIL: {len(fails)} activation problem(s): {fails}")
        sys.exit(1)
    if skipped_live:
        print("SKIP: live probes not run (Supabase not activated yet) — static config checks above still applied.")
        sys.exit(0)
    print(f"PASS: {checks} Supabase activation checks (LIVE)")
    sys.exit(0)
