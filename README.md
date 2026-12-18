# LearnLive + AuraScan

This repository combines **[LearnLive](https://github.com/xchristheofficial/LearnLive)** and **[AuraScan](https://github.com/aurascan-global/aurascan)** into one runnable project.

- **AuraScan console:** `/` — face recognition, people, attendance, access logs, reports, cameras, gates, roll call, and the other AuraScan tools.
- **LearnLive:** `/learnlive/` — live classes, schedules, assignments, grades, profiles, face registration, and face-verified attendance.
- **School Hub:** `/school-hub` — multi-school accounts, role-based school/teacher/student portals, timetables, assignments, results, announcements, assemblies, staff chats, meeting requests, and attendance.
- **Teacher portal:** `/teacher`; **student portal:** `/student` (the same School Hub with role-based navigation).
- **Combined health check:** `/healthz`.

The two applications keep their own responsibilities and data stores. LearnLive remains the master of its Supabase user accounts; AuraScan can link a LearnLive person with `external_id = learnlive:<user id>`. This avoids merging or overwriting the two account databases.

## Quick start (one command)

Requirements: Node.js 20+, npm, and Python 3.9+ with `venv` support.

```bash
npm run start:combined
```

The script installs missing npm/Python dependencies, builds LearnLive, starts AuraScan internally, and starts the combined HTTP server. Open:

- AuraScan: `http://localhost:3000/`
- LearnLive: `http://localhost:3000/learnlive/`

For a remote server or preview, use the provided public URL instead of localhost. The browser uses relative URLs, so no localhost address is embedded in the frontend.

The first AuraScan sign-in is `admin` / `admin123`. **Change this password immediately** in AuraScan Settings. Runtime data is created in the ignored `aurascan/data/` directory; no database, face image, certificate, private key, log, or executable from the source repository is included here.

To restart without rebuilding the frontend:

```bash
SKIP_BUILD=1 npm run start:combined
```

Set `PORT` to change the public port and `AURASCAN_PORT` to change AuraScan's internal port.

## School Hub

Open `/school-hub` to register a school and its first administrator, or sign in with the school slug and account supplied by that school. The portal provides separate navigation for school leadership, staff, and students while enforcing permissions on the server.

The school hub includes:

- school-scoped teacher, student, class, and position records; role changes revoke old sessions and portal access;
- draft and published timetables, teacher/subject allocations, class-teacher changes, and update notifications;
- assignment creation, student project/file submission, teacher marking, feedback, and returned results;
- audience-targeted announcements and assemblies (whole school, staff, students, or one class), with assembly attendance;
- purpose-based staff group chats and approved meeting/summons requests with caller identity and physical/online choices;
- class attendance records and an audit log for administrators and the Head of Studies.

Each school has its own `school_id` on school-hub records and its own login namespace. Do not disable the server-side school checks when adding a new portal. The original LearnLive Supabase account features still need their own Supabase configuration; School Hub does not replace that account database.

**AuraScan sync (optional and per school):** School Hub attendance works without AuraScan sync. A school administrator can open **School Hub → AuraScan sync** and enable synchronization only for that school. Each school then has a separate data directory, by default `aurascan/data/school-instances/<school-id>-<slug>/`, containing its own `facerec.db`, faces, and snapshots. Synchronization creates non-biometric AuraScan person records and mirrors attendance; it does not copy or enroll face images. Disabling sync stops future writes but preserves the school's AuraScan history, and re-enabling reuses the same directory.

Run a separate AuraScan process for each school that wants recognition and access control, with a different port and that school's directory as `AURASCAN_DATA`. For example, from the `aurascan` directory:

```bash
AURASCAN_DATA="$PWD/data/school-instances/<school-id>-<slug>" \
  python -m app.serve --port 8001 --no-browser
```

Use a different port for every school and change the dedicated instance's AuraScan administrator password. Set `SCHOOL_HUB_AURASCAN_ROOT` before starting the combined server if you want to relocate the parent directory; the launcher passes that one value from `.env` to Python. Each school still receives a separate ID-and-slug subdirectory. Do not use the old global `SCHOOL_HUB_SYNC_AURASCAN=1` setting to write schools into one shared AuraScan organisation. School Hub's own control-plane records remain school-scoped; AuraScan person, attendance, face, and access-control data belongs to the selected school's instance. A running dedicated instance refreshes its people cache when School Hub changes that instance's database.

**Online meetings:** accepted online requests create a participant-only WebRTC room at `/school-hub/online?room=...`. The browser uses camera/microphone only after permission and the server relays signaling, not media. Use HTTPS in production and configure a TURN server for reliable calls across public networks. Phone calls are not placed by this feature; they require a separate telephony provider.

## LearnLive account storage

The LearnLive landing page and AuraScan console work before account storage is configured. Email/password accounts need an existing LearnLive Supabase project and these environment variables:

```bash
# Browser (public)
VITE_SUPABASE_URL=https://your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your-anon-key

# Server only (never expose the service role key to the browser)
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
```

Copy `.env.example` to `.env` for local development and fill in the values. The combined Node server and Vite load `.env`; existing shell environment variables take precedence. AuraScan's Python process can also be configured by exporting its variables before running the launcher. Do not commit `.env` or any real keys. If Supabase is not configured, LearnLive shows a setup notice instead of crashing; its database-backed API routes return a clear configuration error.

## Connect AuraScan face verification to LearnLive

AuraScan's integration API is included and the LearnLive face-registration, face-sign-in, and lesson-check-in screens already contain the integration. To enable it, create API keys in **AuraScan → Developers / API**, then set server-side environment variables:

```bash
AURASCAN_URL=http://127.0.0.1:8000       # server-to-server address
AURASCAN_BROWSER_URL=                   # empty = same origin in the combined app
AURASCAN_PUBLIC_KEY=pk_...
AURASCAN_SECRET_KEY=sk_...
```

Use a **secret** key with face-scan-only sign-in for the server and a **public** key for the browser scan. Never put `AURASCAN_SECRET_KEY` in `src/`, a `VITE_` variable, or any browser file. The combined launcher supplies the internal URL by default; for a separately hosted AuraScan server, set `AURASCAN_INTERNAL_URL` to that server and choose the appropriate public browser URL.

LearnLive also supports AuraScan's signed **linked website** mode when `SUPABASE_SERVICE_ROLE_KEY` is available and the site is linked from AuraScan. See `AURASCAN.md` and `aurascan/INTEGRATION.md` for the full flow.

If AuraScan is offline or not configured, LearnLive retains its original photo-based face flow. Face data is sensitive personal data: obtain appropriate consent (including guardian consent where required), explain where it is stored, and use HTTPS for camera access.

## Development and builds

```bash
# LearnLive alone, with Vite HMR (AuraScan APIs are not proxied by this mode)
npm run dev

# Type-check and build LearnLive alone
npm run build

# Build the version served below /learnlive by the combined server
npm run build:combined

# Build local Capacitor assets with relative URLs, then sync the Android project
npm run android:sync

# Serve an existing combined build; AuraScan must already be running
npm start
```

The combined server is `server.mjs`; it uses only Node built-in modules (plus the small `.env` loader in `env.mjs`). It exposes the original LearnLive API handlers below `/learnlive/api/` and proxies AuraScan's original routes to its internal Python process.

The included `vercel.json` is retained for a **standalone LearnLive** deployment. Running both applications together requires the Node + Python combined server above; Vercel serverless functions alone cannot host AuraScan's FastAPI backend.

## Project layout

```text
src/, api/, public/       LearnLive React app and serverless API handlers
aurascan/app/             AuraScan FastAPI backend
aurascan/static/          AuraScan browser console
aurascan/models/          Required face-recognition ONNX models
aurascan/integrations/    AuraScan integration examples and SDKs
server.mjs                Single-origin combined HTTP server
scripts/start-combined.sh One-command local/production launcher
```

## Source projects

- LearnLive: https://github.com/xchristheofficial/LearnLive
- AuraScan: https://github.com/aurascan-global/aurascan

AuraScan's own deployment and integration guides are included in `aurascan/DEPLOY.md` and `aurascan/INTEGRATION.md`.
