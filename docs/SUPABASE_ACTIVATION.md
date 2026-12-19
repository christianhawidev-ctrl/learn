# ELIMUVEX — Supabase activation (beginner guide)

The ELIMUVEX backend stores classes, attendance, submissions and results in
**your own free-tier Supabase project**. The project already exists and the
public address is configured — two manual steps remain, and only you can do
them (they involve your private service key).

> **Security rules for these steps**
> - Never paste your service key into chat, GitHub, screenshots, or any file
>   that gets committed. `.env` is git-ignored — that is the only file it may
>   live in locally, and Arena **Secrets** is the preferred place.
> - Never use an old/exposed service key from anywhere else.

---

## Step 1 — Create the tables (once)

1. Open <https://supabase.com/dashboard> and sign in.
2. Select your project (`aspsqqnqnsafeuaanrrg`).
3. In the left sidebar click **SQL Editor**.
4. Click **New query**.
5. Open the file [`docs/SUPABASE_SETUP_SQL.sql`](SUPABASE_SETUP_SQL.sql) in
   this repository, copy **all** of its contents, paste it into the editor.
6. Press **Run** (or Ctrl+Enter). You should see `Success. No rows returned`.

**Why this is safe:** every statement is `create table if not exists` /
`create index if not exists`. Running it twice changes nothing. There are no
`DROP`, `DELETE`, `TRUNCATE` or `UPDATE` statements, and your existing rows
and auth users are never touched. Row Level Security is *enabled* with no
browser-facing policies, so public visitors can never read school data.

## Step 2 — Provide the server secret (once)

The server needs the **service role key** (starts with `sb_secret_…`) to talk
to the database on the user's behalf.

**Preferred (Arena):** add a Secret named `SUPABASE_SERVICE_ROLE_KEY` in your
Arena workspace Secrets. The sandbox picks it up as an environment variable.

**Alternative (local machine):** open the git-ignored `.env` file in the repo
root, find the commented line

```
# SUPABASE_SERVICE_ROLE_KEY=PASTE_NEW_SECRET_KEY_HERE
```

remove the `#`, paste your key after `=`, and save. Find the key in Supabase
Dashboard → **Project Settings** → **API** → **service_role** *secret*.

Then **restart the server** (`scripts/start-combined.sh`, or `node server.mjs`).
The server loads `.env` automatically on start.

## Step 3 — Verify (automated)

```bash
.venv/bin/python tests/supabase_activation_check.py
```

- Before activation it prints `SKIP` (exit 0) and tells you what is missing.
- After activation it performs **live** probes: all 16 tables exist, the
  service key can read them, the public/anon key **cannot** read any row
  (proving RLS), and the auth service is healthy.
- Expected final line: `PASS: … Supabase activation checks (LIVE)`.

> This is a real network test against your project — unlike the rest of the
> offline suite, it only runs when the configuration is present.
>
> **Where you can run it:** the Arena coding sandbox only allows outbound
> traffic to GitHub/npm/PyPI, so from inside it the live probes report a
> TLS/network error even when everything is configured correctly. Run this
> script on your own machine (or any host with internet access) for the real
> verdict; inside the sandbox it still performs the static configuration
> checks and prints `SKIP`/`NETWORK` rather than lying about connectivity.

## Step 4 — Smoke test in the browser

1. Restart the combined server and open the site.
2. Sign up for a new account — it should succeed (previously: *“database is
   not configured”* 503 errors mean Steps 1–2 are incomplete).
3. Create a class, schedule a lesson, submit homework as a student account.
4. Optional: School Hub (`/school-hub`) → register a school → run the
   same flows there.

---

### What runs where

| Piece | Config it needs | Source |
|---|---|---|
| Browser React app | `VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` (publishable, public by design) | `.env` ✅ already set |
| `server.mjs` / `api/*.js` | `NEXT_PUBLIC_SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY` (secret) | `.env` or Arena Secrets ❌ pending |
| Tables + RLS | SQL script | Supabase SQL Editor ❌ pending |

### Reversal

Nothing in Step 1 deletes data. To undo on a brand-new project only, drop the
tables you know the script created (see the manual-reversal note at the very
bottom of the SQL file). The service key can be **rotated** anytime in
Project Settings → API; update `.env`/Secret and restart — old rows are
unaffected.
