# AuraScan — Face Recognition, Attendance & Access Control

A full-stack face recognition system for **schools and companies**.

- **Backend:** Python · FastAPI · SQLite · OpenCV (YuNet face detector + SFace face recognizer + MiniFASNet anti-spoofing, ONNX models)
- **Frontend:** a single-page web app with no build step, served by the backend. It can be **installed as an app** on phones, tablets and PCs
- **Runs on:** Windows · macOS · Linux · Raspberry Pi · Docker · any cloud server (see **[DEPLOY.md](DEPLOY.md)**)

## Start in 1 minute
| Your computer | Do this |
|---|---|
| **Windows** | Double-click **`START-AURASCAN.bat`**. For phone and tablet cameras, use **`START-AURASCAN-HTTPS.bat`** |
| **Mac** | Double-click **`start-mac.command`** (the first time: right-click → Open) |
| **Linux / Raspberry Pi** | `./start-linux.sh` (or `./run.sh` for plain http) |
| **Docker / server** | `docker compose up -d` |

Then open **http://localhost:8000** and sign in with **admin / admin123**. A setup wizard asks for your organisation's name, working days, colours and logo, and makes you set a private password.


## Look & feel
- **Light and dark themes**: switch with the ☀/☾ button (sidebar, sign-in page, or the top bar on phones). The choice is remembered; the first visit follows the device setting.
- Works on phones and tablets: bottom navigation bar, two-column cards.
- The face-scan pop-up used by connected systems matches automatically. Websites can set `data-color="#0a7"` (their own brand colour) and `data-theme="dark"` or `"auto"` on the `faceid-button.js` line.

## Features
| Module | What it does |
|---|---|
| **Dashboard** | Present / late / absent counts, security alerts, 7-day chart, attendance per class/department, recent activity |
| **Live Recognition** | Recognises faces from a webcam in real time, draws named boxes, shows a welcome screen, can greet people by voice, has a full-screen kiosk mode for gates, and can recognise faces in an uploaded photo |
| **People** | Register students, staff and employees (ID no., role, class/department, contacts). Add faces with webcam capture, 5-shot auto-capture, or photo upload. Warns about duplicate faces. CSV import |
| **Attendance** | Automatic check-in (first sighting) and check-out (sighting after N minutes). Marks late arrivals. Manual present/late/absent override. CSV export for any date range (opens in Excel) |
| **Access Control** | Allow or block each person. Blocked and unknown faces are logged with a snapshot |
| **Anti-spoofing (liveness)** | Entrance cameras check that a **real, live person** is there before anyone is checked in. Printed photos, phone/tablet screens and videos are blocked, logged with a snapshot and raise a 🔔 *Spoof attempt* alert. People still just walk up: no button, about 0.3 s extra. Only when the check is unsure does the screen ask for a quick head turn. Choose **Standard**, **Strict** (everyone turns their head, for server rooms) or **Off** in Settings → Recognition |
| **Access Log** | Filterable history of every event (granted / denied / unknown / spoof blocked) |
| **Reports** | Any date range (today, this week, last month and more), by role or class/department. KPI cards, daily attendance chart, arrival-time chart, a sortable per-person table and per-group rates. **One-click Excel** (4 sheets, including a colour-coded register), **PDF** (print-ready) and **CSV** |
| **Staff & roles** | **Administrator** (everything) · **Operator** (cameras, people, attendance) · **Viewer** (read-only, e.g. head teacher, board, HR). Disable an account instantly, reset passwords, see last sign-in |
| **Security alerts** | Unknown faces and denied access trigger a 🔔 bell, sound and pop-up notification on every signed-in screen, plus **Slack / Teams / Discord / Google Chat / any webhook** and **e-mail with the camera snapshot** |
| **Audit log** | Who did what, when and from where: sign-ins, failed sign-ins, edits, deletions, exports, restores |
| **Backups** | One-click backup to a single .zip file (faces, attendance, staff, settings, logo). Automatic daily backups (keep the last N). Restore from the list or by uploading a file, with an automatic safety copy first |
| **Branding** | Your logo and name on the sign-in page, sidebar, reports and installed app. 5 colour themes, each in light and dark mode |
| **Settings** | Organisation type (School: Class/Form, Admission No. · Firm: Department, Employee No.), working days, late time, match strictness, cooldowns, face-login options |
| **System & devices** | The network addresses for phones, tablets and other PCs, app-install steps for each device, system health and a security checklist |

## ✨ New in 2.2: AuraScan Plus (part 1)

Nothing was removed: every earlier feature works exactly as before. New pages in the menu:

**Safety & Sites**
- **Cameras & Check-points**
  - CCTV / IP cameras run all day on the server, with no browser needed. Supports Hikvision, Dahua, Uniview, TP-Link, any RTSP/ONVIF camera, a phone running the "IP Webcam" app, and USB webcams.
  - Same recognition and anti-spoofing as the Live page, plus a live annotated preview.
  - **Check-points** name each place a camera watches: gate IN / OUT, bus, dining hall, library, exam room, assembly point.
  - Each check-point decides whether it counts for attendance and its direction. Entry cameras never check people out; exit cameras always do.
  - Exam rooms show the registered photo for the invigilator.
  - Every passage is listed in the Movement log.
- **Doors & Gates**
  - Opens a relay for **live, recognised, allowed** people only. Fake faces, denied people and anyone still being liveness-checked never open it.
  - Connects to ESP32 / Shelly / Sonoff / any web relay, Hikvision access controllers (ISAPI), USB relay boards (`pip install pyserial`), or Test mode.
  - Optional role, group and opening-hours rules, plus a manual "Open now" button.
- **Emergency Roll Call**
  - Shows who is on site now. One button starts a roll call.
  - Tick people safe by face scan (phone or laptop), by hand, or automatically with any camera at an *assembly point* check-point.
  - Red banner on every page while it runs; PDF / CSV list of anyone missing.

**Messages & Money**
- **SMS & WhatsApp**
  - Providers: Africa's Talking, Twilio, Meta WhatsApp Cloud API, or your own webhook.
  - Parents are told about arrival, late arrival, departure and "not arrived by 10:00" (guardian phones are on the person form).
  - Security phones get fake-face, unknown-person and roll-call alerts.
  - Broadcast to the parents of a class / group. Messages are retried and logged.
- **M-PESA Payments**
  - Lipa na M-PESA STK push for Paybill or Till (fees, lunch, trips...).
  - Works **without a public address**: AuraScan asks Safaricom for the result itself.
  - Receipt SMS and CSV export.
- **Licence** (System)
  - Signed (Ed25519) licence keys and a 30-day trial.
  - Customers can renew by M-PESA from inside AuraScan, through the seller's AuraScan.
  - Seller mode issues keys.
  - An expired licence **never** stops recognition, doors, roll call or records; it only shows a reminder.

## 📟 New in 2.3: external face terminals + Android gate tablets

Use **AuraScan's own cameras**, **your own face terminals**, **gate tablets**, or all of them at once. Every scan goes into the same attendance, alerts, SMS, doors and reports. If a terminal and a camera see the same person a few seconds apart, they are counted **once**.

Open **Face Devices & Tablets** in the menu.

| Device | How it connects | People + faces sent to it |
|---|---|---|
| ZKTeco / Biotime face terminals | The terminal calls AuraScan (Menu → Comm. → Cloud Server / ADMS: this computer's IP + port 8000). New terminals wait for **Approve**. | Yes |
| Hikvision face terminals (DS-K1T…) | AuraScan reads scans over the network (IP + admin password). Optional instant "HTTP Listening" link. | Yes |
| Dahua face terminals (ASI…) | AuraScan reads scans over the network (IP + admin password) | Yes |
| Any other device / system | Calls a private link: `POST /api/public/devices/<token>/event` with `user_id`, optional `time`, `direction`, `result` | n/a |
| Android gate tablet | Chrome → `https://<this-computer-ip>:8443/kiosk`, pair with a 6-digit code, then "Add to Home screen" | n/a |

- **Matching:** the terminal's user number = the person's **ID number** in AuraScan (or AuraScan's own number). Unknown numbers are listed so you can **link** them, and their earlier scans are then recorded.
- **Late uploads:** a terminal that was offline or a tablet that lost Wi-Fi sends its scans later. They are recorded at the **time they really happened**. A wrong tablet clock is corrected, and future-dated scans are never recorded.
- **Faces sent to terminals** come only from AuraScan **live scans**. Faces are never copied from terminals into AuraScan.
- **Offline tablet:** keeps photos on the tablet (default 72 h) and uploads them when the network is back. Each photo is recognised and anti-spoof checked on the server.
- To leave the gate screen, hold the logo for 3 s and enter the exit PIN (or an admin password).

## 🚀 New in 3.0: runs a whole school or firm

Nothing was removed: every earlier feature works exactly as before. New menu pages:

**Records**
- **Register & Import**
  - **Fast registration:** pick a class or department and AuraScan lines up everyone without a face, opening the live scan for each in turn (about 10–15 s per person). Registration is still **live scan only**.
  - **Import a list** from Excel / CSV, a Google Sheets link, or a NEMIS / KEMIS export. Columns are matched automatically and you can correct them. People already in AuraScan are updated, never duplicated, and empty cells never erase anything.
  - **Face re-learning:** confident live recognitions slowly refresh a person's face data (children grow, beards come and go). On by default (switch it off on the same page). At most one new sample every 14 days and 4 learned samples per person. Only very confident live recognitions are used, and the original registration scans are never replaced.
- **Insights:** weekly trend, weekday pattern, group ranking and an **early warning** list (several absences in a row, falling attendance, frequent lateness). Leave and holidays never count against anyone. Optional Monday summary by SMS / WhatsApp / e-mail.

**Safety & Sites**
- **Visitors:** pre-register guests, check in by **live face scan** or badge, text the host on arrival, printable badge. Access ends automatically when the visit ends. A **watch-list** alerts security on screen and by SMS.
- **Shifts & Leave:** shifts by person, group or role, with grace minutes, **night shifts** across midnight, break and overtime. Leave (sick, annual…) and public holidays (one click for Kenya) are excused automatically. **Payroll / timesheets** export to Excel or CSV.
- **School:**
  - **Lessons:** a register for each lesson from the classroom camera or tablet, ticked by hand if needed. Also flags "skipping?" (in school but not in class).
  - **Exams:** check candidates by face at the exam-room door, with the anti-spoof check, plus a printable sheet.
  - **Safe pick-up:** release a child only to an allowed adult, checked by face or by a one-time code texted to the parent.
  - **Promotion:** end-of-year class promotion with a preview first.

**System**
- **Trust & Privacy** (Kenya Data Protection Act 2019)
  - **Encryption at rest** (AES-256-GCM) for face templates and photos. The key is kept **outside** the AuraScan folder, so a copied folder, stolen backup or GitHub copy is useless without it. Keep the recovery key safe.
  - Bilingual **consent forms**, plus an option to require consent before a face can be registered.
  - **Retention auto-delete:** off until you set the periods.
  - **DPIA / DPA checklist**, and each person's data export.
- **WhatsApp Assistant:** parents ask "Is Achieng in school?" and the head teacher or manager asks "absent Grade 7" or "hatari", in English or Kiswahili. Works with Africa's Talking, Meta WhatsApp, Twilio or any system. Unknown numbers get nothing.
- **Self-running & Cloud**
  - **Health:** a private health link you can open from any phone, and an SMS when a camera, terminal or tablet goes offline.
  - **Off-site backup:** a daily **encrypted** backup to OneDrive, Google Drive, Dropbox or AuraScan Cloud.
  - **One-click updates:** System → *Install update* with an update .zip. Files are checked first, an undo copy is kept, and AuraScan restarts by itself.
  - **AuraScan Cloud:** see every branch from your phone and pay by M-PESA. Branches keep working offline and sync when the internet returns. **Faces and photos never leave the site.**
- **Kiswahili screens:** the **SW / EN** button (top of the menu) switches menus, headings and common buttons to Kiswahili.

### AuraScan and CCTV
AuraScan is **not** a CCTV / NVR system and does not interfere with one:
- It only **reads** a camera's stream, like one more viewer.
- It never records 24/7, never changes NVR / DVR settings and never deletes footage.
- CCTV is optional. A USB webcam, phone, tablet or face terminal works on its own.

If your NVR limits connections, point AuraScan at the camera's **sub-stream**.

## 🗑️ New in 3.8: Delete data (admins only)

Menu: **System → Delete data**, or open `#erase`. The page has four parts.

1. **Whose data?** You can choose:
   * one or more people;
   * a whole group;
   * everyone marked as left;
   * all visitors;
   * everyone;
   * **leftovers**: records that still point at people who were deleted earlier.
2. **What to delete?** Either:
   * **Delete completely** (for people): the person and everything about them, including face scans and photos, attendance, sightings, gate passes, GPS, check-ins, live location, messages, leave, visits, pick-ups and payments. Their name is also replaced by "[deleted person]" in logs and chats. External face devices remove them at their next sync.
   * **Only some kinds of data**, picked from: sightings + photos, attendance, gate passes, locations, phone check-ins, messages, Ask AuraScan chats, visitors + leave, M-Pesa records, face scans, audit log.
3. **From when?** All time, older than N days, or between two dates.
4. **Preview → confirm.** You see exactly how many records and files will go. Then you type your admin password and the word `DELETE`.

**Undo, decided each time:** tick *Keep an undo copy for 7 days* to be able to bring everything back from the history. After 7 days the copy is destroyed for good. Untick it to delete permanently straight away.

**Wipe everything** is in a separate danger zone and needs `DELETE EVERYTHING`.
* It removes all people and records.
* It keeps the program, the licence, the logins and the settings.
* As options, it can also remove the setup (cameras, check-points, doors, devices, places) and the backup files.

**Really gone:**
* Deleted rows are cleared from the database file using secure-delete followed by VACUUM.
* Photo files are overwritten before they are removed.
* Every action goes into the audit log and the delete history.
* Deleting works even when the licence is in Limited mode, because it is a privacy right.

**Note:** backups made *before* a delete still contain the old data. The page shows how many there are and can delete them. Copies on USB sticks, in the cloud or in GitHub history are outside AuraScan.

## 🗺️ New in 3.7.1: coordinates that paste straight into Google Maps

Every position AuraScan shows can now be pasted into Google Maps (phone app or website) and lands on the exact spot.

* **📋 Copy for Maps** copies only `-4.140747, 39.318237`, the form Google Maps understands. Words like "latitude … longitude …" are never added.
* **🔗 Copy link** copies `https://www.google.com/maps/search/?api=1&query=-4.140747%2C39.318237`. Paste it in WhatsApp, SMS or email and it opens a pin on the exact point.
* **🗺️ Open in Google Maps** uses that same official link.
* **Tap the coordinates** to select just the numbers. Selecting a whole line (e.g. `🌍 -4.140747, 39.318237 · ±6 m`) and pressing Copy also gives only the numbers.
* **Copy works on plain http too.** Phones block the normal clipboard on http, so AuraScan uses a fallback there.
* **Coordinate boxes accept anything you paste.** That includes `latitude -4.14 longitude 39.31`, Google Maps links (`@…`, `?q=…`, `!3d…!4d…`), `4°08'26.7"S 39°19'05.7"E`, and two numbers separated by a tab from Excel.
* **More exact "📍 Use my location".** It combines several GPS readings, weighted by accuracy, instead of taking just one.
* **Rough readings are clearly marked.** A reading worse than ±100 m gets a ⚠️ label. Computers have no GPS and can be kilometres off, so use a phone for exact spots.
* **Phone check-in CSV.** A new column, "Google Maps (paste this)", has been added. All the old columns are still there.
* **Ask AuraScan.** It now always writes positions as `lat, lon`.

## ✨ New in 3.7: Ask AuraScan (staff assistant)

Click **✨ Ask AuraScan** (bottom-right, or press **Ctrl+K**) and ask in plain English or Kiswahili:
"Who is absent in Form 2 today?", "Attendance this week", "Where is Amina?", "Tafuta Kamau", "Who will be absent tomorrow?",
"Anything unusual today?", "Download this month's report as Excel", "Send the parents of absent students: Please call the office".

- **Works offline:** no internet or AI key is needed.
  - **Optional AI:** an admin can add an AI service in ⚙ (Google Gemini, OpenAI, Groq, OpenRouter, or **Ollama on this computer**, which is free and keeps everything on the PC). The AI understands freer questions.
- **It can only use AuraScan's own functions.** It cannot run programs, open files or browse the web. This is why it was built in, instead of adding a general computer agent such as OpenClaw.
- **Nothing happens without your Approve.**
  - **What needs Approve:** sending messages (admins only), making check-in links and stopping live location. The assistant only *prepares* these and shows an Approve card. AuraScan's own code writes the card: who gets it, how many, and the exact text.
  - **Expiry and double taps:** a prepared action expires after 15 minutes and can't run twice.
- **Privacy mode (on by default):**
  - **Names become codes:** before anything goes to a cloud AI, names become codes like `[P12]`.
  - **Removed:** phone numbers and e-mails are removed, and GPS coordinates are not sent.
  - **Never sent:** faces, photos and face prints.
  - **Ollama:** with Ollama, nothing leaves the computer.
- **Who can use it:** admins and operators by default. Viewers can be allowed (they see initials only).
- **Logged:** every question, answer and approval goes to the Audit log and ⚙ → Recent questions.
- **Cost limit:** a daily limit on AI questions controls cost. If the AI is down or the limit is reached, the built-in assistant answers.
- The WhatsApp/SMS assistant for parents is separate and unchanged.

## 📍 New in 3.6: precise location + exact GPS of people

Every record now keeps **where exactly** it happened, saved together with the record at that moment.

- **Places:** building, floor, room and a map pin for every check-point, camera, tablet, terminal and door.
- **Automatic capture:** Live Recognition phones, gate tablets and a "locate" link send GPS. Every sighting, arrival and gate pass is stamped with the place and the exact time.
- **Brain → 🔎 Find person:** search the whole database (name, code, phone, guardian, group, or a photo) and see each person's last precise location.
- **Brain → 📲 Phone check-in (exact GPS of the person):**
  - **Personal link:** every person gets their own link (Copy / WhatsApp / SMS, one person or a whole group).
  - **Check-in:** on their own phone they check in, check out or report "I am here". The phone sends its **exact GPS** (latitude/longitude to 7 decimals, accuracy in metres, Plus Code, degrees) and a **live face scan** with the head-turn anti-photo check. A wrong face or a photo is refused and logged with a picture.
  - **On site or off site:** each check-in is saved with the nearest work place and the distance. Off-site check-ins can be saved and warned, refused, or allowed (per person: "may check in anywhere").
  - **Live location during a shift (opt-in):** after checking in, the person may share their live location until check-out. A visible banner shows the whole time, and the person can stop at any moment. Sharing also stops at check-out or after the maximum hours. The organisation sees the live map, the route, the km and the battery.
  - **Fake GPS:** an impossible jump between two positions is flagged.
  - **Brain alerts and export:** Sixth sense alerts cover a wrong face, a photo, off-site, an impossible jump and a lost signal. Export to Excel/CSV includes the coordinates.
  - **Phones need https for GPS and the camera:** use **START-AURASCAN-HTTPS.bat** (same Wi-Fi) or the public link (anywhere).

### Location data and the Kenya Data Protection Act, 2019
Exact GPS location is **personal data**. A face is **sensitive (biometric) personal data**. If you use AuraScan you are the *data controller*:

1. **Tell people first.** The phone page shows a notice that must be accepted before any location is sent. Also tell staff and students (parents or guardians for minors) in writing why location is collected and for how long.
2. **Live location is opt-in and only during work.** It never starts without the person pressing Start. It shows a banner all the time and ends at check-out. Do not ask people to share outside working hours.
3. **Use it only for the stated purpose** (attendance, safety, field-work proof), and limit who can see it. Only admins and operators see exact positions; viewers see initials only.
4. **Keep it only as long as needed.** Raw GPS readings are deleted automatically after 120 days. Delete people who leave (Trust & Privacy → export / delete a person's data).
5. **Protect the `data/` folder and the GitHub copy.** Keep the repository private, use strong passwords and two-factor sign-in on GitHub, and change the default admin password.
6. If you process data at scale or of minors, **register with the ODPC** (Office of the Data Protection Commissioner) and complete a DPIA. The DPIA / DPA checklist is in Trust & Privacy.

This section is guidance, not legal advice.

## 🔌 Integration API: use it from any other system

> **Connecting to a real organisation's system?** Follow the step-by-step guide in **[INTEGRATION.md](INTEGRATION.md)**. It covers server setup, HTTPS, API keys, linking existing accounts and backend code.

### "Sign in with AuraScan": fits any company's stack
AuraScan is a standard **OpenID Connect provider** (like "Sign in with Google"), so any system that supports OpenID Connect can use it. Ready-made packages, all tested end to end, are in **[`integrations/`](integrations/README.md)**:

| Laravel | PHP | WordPress / WooCommerce | Node.js | Django / Flask | ASP.NET Core | Spring Boot | React / Vue |
|---|---|---|---|---|---|---|---|
| Composer package | 1-file client | Plugin | npm package | App + client | Built-in OIDC + client | oauth2Login + client | Buttons |

Each comes with face **step-up** for sensitive pages (`acr_values=face`: only a live face scan accepted, never a password).

### The 3 rules the server enforces
1. **Sign-up = live face scan only.** The person looks straight, turns their head left and right, then looks straight again. Uploaded or printed photos are refused, including when an admin registers someone in the dashboard.
2. **Sign-in type is chosen per connected system** (each API key has its own mode):
   | Mode | Sign-in | Password at sign-up |
   |---|---|---|
   | `face_only` | Face scan only (gates, kiosks, clock-in) | not asked |
   | `face_or_password` | Face scan **or** username/email + password | required |
   | `face_and_password` | Password **then** face scan (2-step, high security) | required |
3. **Pictures are used only to look up a member's information** (`/search`). This needs a secret key, and every lookup is logged with its reason. Attendance is only recorded from the live camera, never from photos.

### Endpoints
| | Endpoint | Key |
|---|---|---|
| Sign-in rules for this key | `GET /api/v1/config` | public |
| Live face scan | `POST /api/v1/scan/start` → `POST /api/v1/scan/frame` (repeat until `passed`) | public |
| Sign-up | `POST /api/v1/signup` with `challenge_id` (+ `password` if the mode needs it) | public |
| Sign-in | `POST /api/v1/login` with `challenge_id` and/or `identifier`+`password`. 2-step mode: the password step returns `pending_token`, then send it with `challenge_id` | public |
| Confirm sign-in | `POST /api/v1/token/verify` | any |
| Member lookup by picture | `POST /api/v1/search` · `/search/upload` | **secret** |
| Manage members | `GET /persons/lookup`, `GET /persons/{id}`, `POST /persons/{id}/faces` (live scan), `PUT /persons/{id}/password`, `DELETE /persons/{id}` | **secret** |

Create keys and choose each system's sign-in mode in **Dashboard → Developers / API**. The interactive reference is at **`/docs`**. The working example app at **`/demo`** lets you switch between the three modes.

### Website: one script tag
```html
<script src="https://YOUR-SERVER/static/faceauth.js"></script>
<script>
  const fa = new FaceAuth({ apiUrl: "https://YOUR-SERVER", apiKey: "pk_..." });

  // Sign-up: your form's details + LIVE face scan (add password unless the mode is face_only)
  await fa.signup({ name, email, username, password, phone });

  // Sign-in: the dialog adapts to the key's mode automatically
  const r = await fa.login();                       // or fa.login({ method: "face" })
  // const r = await fa.passwordLogin(user, pass);  // your own password form (face_or_password)
  if (r.verified) sendToBackend(r.token);           // backend → POST /api/v1/token/verify
</script>
```

### Security built in
- Liveness for sign-up and face sign-in: a head-turn scan checked for real 3D movement (a tilted or rotated photo fails), plus the automatic photo/screen detector. A scan expires after 2 minutes and can be used only once.
- Passwords are hashed (PBKDF2-SHA256, 200k rounds) and must contain both letters and numbers. They are never returned by any API.
- Lockout after 5 failed sign-ins in 10 minutes. Failed face attempts are saved with a snapshot.
- Duplicate-face protection at sign-up.
- Sign-in tokens are JWTs (HS256) that expire after 5 minutes, can be used once, and record the method (`face` / `password` / `password+face`).

## Run it (all options)
```bash
python -m app.serve                    # http://localhost:8000 (any OS)
python -m app.serve --https            # also https://<this-PC-ip>:8443 so phone/tablet cameras work
python -m app.serve --port 9000 --no-browser
./run.sh --https                       # Mac/Linux: creates .venv + installs packages on first run
docker compose up -d                   # server / NAS / cloud
```
Default login: **admin / admin123**. The first-run wizard makes you change it.

> Browsers only allow the camera on **https://** or **localhost**. Use `--https` (self-signed certificate, made automatically) for phones and tablets on your network, or a real certificate on a public server. Full guide: **[DEPLOY.md](DEPLOY.md)**.

### Security & speed
- Sign-in lockout: 5 wrong passwords lock that account from that device for 15 minutes; heavy guessing from one address is also blocked
- Disabled accounts are signed out immediately; viewers cannot change anything (enforced by the server, not just hidden buttons)
- Security headers, an audit trail for every change, SMTP password never sent back to the browser
- The database runs in WAL mode (cameras, reports and staff work at the same time). Face matching is vectorised: **20,000 enrolled faces are searched in under 10 ms**

## Tips for accuracy
- Enrol 3–5 photos per person (looking straight, slightly left, slightly right) in good, even light.
- The default match threshold of 0.42 works well. Raise it (0.45–0.50) if people get mixed up; lower it if known people show as "Unknown".
- Mount the camera at face height, 0.5–2 m from where people stand.

## Limitations
- **Anti-spoofing** stops printed photos, photos and videos on phone, tablet or laptop screens, and photos waved, tilted or rotated in front of the camera, at both the entrance cameras and the face sign-in scan. Like every camera-only system it is not certified against high-end attacks such as realistic 3D silicone masks. For banks, labs or server rooms, use **Strict** mode and add a second factor (card, PIN or OTP).
- The anti-spoofing check needs a face at least about 80 px tall (roughly within 2 m of a 720p camera). People further away are asked to step closer. Very dark or back-lit entrances make it ask for the head turn more often, so give the gate camera even light on people's faces.
- Face data is biometric personal data. In Kenya, get consent as required by the **Data Protection Act, 2019** (for minors, consent from parents or guardians). Keep the `data/` folder secure and back it up.

## Project layout
```
app/serve.py       cross-platform launcher (http + https, model download, certificates)
app/main.py        core API, database, recognition engine, attendance
app/pro.py         reports (Excel/PDF), roles, audit log, alerts, branding, backups, installable app
app/integration.py integration API (/api/v1): sign-up, liveness, login, search, keys
app/liveness.py    anti-spoofing: photo/screen detector, multi-frame check, 3D head-turn test
static/            admin UI (index.html, app.js, plus.js, plus3.js, i18n.js, style.css), kiosk.html gate tablet
app/plus_*.py      add-ons: ops (cameras, doors, roll call), msg (SMS/WhatsApp), pay (M-PESA, licence), dev (terminals, tablets),
                   reg (fast registration, imports), hr (shifts, leave, visitors, payroll), school, insights, trust (encryption, consent),
                   assist (WhatsApp assistant), auto (backups, updates, health), cloud (multi-site)
app/rotate_keys.py, ROTATE-KEYS.bat  replace secret keys after a leak
static/faceauth.js drop-in JavaScript SDK for other websites
static/demo.html   example third-party app using the SDK
app/oidc.py        "Sign in with AuraScan" OpenID Connect provider (/oauth/*, /.well-known/openid-configuration)
static/authorize.html  hosted AuraScan sign-in page used by single sign-on
integrations/      ready-made packages: Laravel, PHP, WordPress, Node, Python/Django, .NET, Java/Spring, React, Vue
models/            ONNX models (downloaded automatically)
data/              SQLite database, face crops, snapshots, backups, certificates (created at runtime)
deploy/            systemd service, nginx and Caddy configs
Dockerfile, docker-compose.yml
START-AURASCAN.bat, START-AURASCAN-HTTPS.bat, start-mac.command, start-linux.sh, run.sh
```

## Credits
- Face detection (YuNet) and recognition (SFace): OpenCV Zoo, Apache-2.0 / MIT.
- Anti-spoofing models (MiniFASNetV2, MiniFASNetV1SE): [Silent-Face-Anti-Spoofing](https://github.com/minivision-ai/Silent-Face-Anti-Spoofing) by Minivision AI, Apache-2.0 (ONNX export from deepface_models).
  Christian Hawi the  founder
  
