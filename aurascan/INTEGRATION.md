# Connecting AuraScan to an organisation's system

This guide shows how a school, firm or other organisation plugs AuraScan into the systems it **already has**, such as a student portal, HR or payroll system, staff intranet, member website or mobile app.

> **Fastest route for most systems: "Sign in with AuraScan" (single sign-on).** AuraScan is a standard **OpenID Connect** provider, the same standard as "Sign in with Google/Microsoft". Ready-made, tested packages exist for **Laravel, plain PHP, WordPress/WooCommerce, Node.js, Django/Flask, ASP.NET Core and Spring Boot**, plus React and Vue buttons. Any off-the-shelf system with an "OpenID Connect" login option works with settings only. See **[section 5A](#5a-sign-in-with-faceid-single-sign-on-works-with-any-framework)** and **[integrations/README.md](integrations/README.md)**.

---

## 1. The big picture

AuraScan runs as its **own small server** inside the organisation. The organisation's existing system talks to it over HTTPS.

```
   ┌───────────────────────────┐       ┌──────────────────────────────┐
   │  Browser / phone / kiosk  │       │  AuraScan server               │
   │  (organisation's website) │──────▶│  https://faceid.myorg.ac.ke  │
   │  faceauth.js + PUBLIC key │ scan  │  - live face scan            │
   └─────────────┬─────────────┘       │  - face database             │
                 │ token               │  - attendance and audit log  │
                 ▼                     └──────────────▲───────────────┘
   ┌───────────────────────────┐                      │
   │  Organisation's backend   │── verify token ──────┘
   │  (PHP / Node / Python /   │   look up members
   │   Java / .NET ...)        │   SECRET key
   │  - owns the user accounts │
   │  - creates its own session│
   └───────────────────────────┘
```

**Golden rules**
1. The **organisation's system stays the master of user accounts.** AuraScan only proves *"this is a live face, and it belongs to person X"*.
2. Each AuraScan record links to your own user ID through **`external_id`**, such as an employee number, admission number or database ID.
3. **Public key (`pk_…`)** goes in browser or app code. It can only scan, sign up and sign in.
   **Secret key (`sk_…`)** stays on your server. It can verify tokens, look up members, link faces and delete people. **Never put it in a web page or mobile app.**
4. A sign-in token lasts **5 minutes** and works **once**. Your backend must verify it straight away, then create its own normal session.

---

## 2. Step 1: Install AuraScan on the organisation's server

Use a computer that stays on, such as an office server, a dedicated PC or a cloud VM. **4 GB RAM and any modern CPU** are enough for a few thousand people. No GPU is needed.

### Windows server
```powershell
cd C:\faceid\facerec
python -m pip install -r requirements.txt
$env:FACEREC_ALLOWED_ORIGINS = "https://portal.myschool.ac.ke"
python -m app.serve --host 127.0.0.1 --port 8000 --no-browser
```
To keep it running after reboots, install it as a Windows service with **NSSM** (nssm.cc):
```powershell
nssm install AuraScan "C:\Path\To\python.exe" "-m app.serve --host 127.0.0.1 --port 8000 --no-browser"
nssm set AuraScan AppDirectory C:\faceid\facerec
nssm set AuraScan AppEnvironmentExtra FACEREC_ALLOWED_ORIGINS=https://portal.myschool.ac.ke
nssm start AuraScan
```

### Linux server (Ubuntu)
`/etc/systemd/system/faceid.service`:
```ini
[Unit]
Description=AuraScan
After=network.target

[Service]
WorkingDirectory=/opt/facerec
Environment=FACEREC_ALLOWED_ORIGINS=https://portal.myschool.ac.ke
ExecStart=/opt/facerec/.venv/bin/python -m app.serve --host 127.0.0.1 --port 8000 --no-browser
Restart=always

[Install]
WantedBy=multi-user.target
```
```bash
sudo systemctl enable --now faceid
```

### HTTPS (required: browsers only allow the camera on https)
The simplest option is **Caddy** (caddyserver.com), which gets a free certificate automatically. Use this `Caddyfile`:
```
faceid.myschool.ac.ke {
    reverse_proxy 127.0.0.1:8000
}
```
For a LAN-only server without a public domain, use your internal certificate authority, or a tool such as `mkcert`, and install the certificate on the client devices.

### Settings
| Environment variable | Meaning |
|---|---|
| `FACEREC_ALLOWED_ORIGINS` | Comma-separated websites allowed to call AuraScan from the browser, e.g. `https://portal.myschool.ac.ke,https://hr.myfirm.co.ke`. The default `*` (any site) is for testing only. |
| `FACEREC_PUBLIC_URL` | The public HTTPS address of AuraScan, e.g. `https://faceid.myschool.ac.ke`. **Set this in production.** It fixes the single sign-on "issuer" that other systems check, even behind a proxy. |

### First-day checklist
- [ ] Sign in at `https://faceid.your-org/` with **admin / admin123** and **change the password immediately** (Settings).
- [ ] Add operator accounts for staff who manage people.
- [ ] Set up **daily backups of the `data/` folder**. It holds the database and face images.

---

## 3. Step 2: Create API keys

In **Dashboard → Developers / API**:

| Key | Type | Where it lives | Sign-in mode |
|---|---|---|---|
| "Student Portal" | Public | Portal web pages | `face_or_password` |
| "Gate Kiosk" | Public | Gate tablet | `face_only` |
| "Finance System" | Public | Finance web pages | `face_and_password` (2-step) |
| "Portal Backend" | **Secret** | Your server's config / `.env` file | (n/a) |

Each connected system can have its **own sign-in mode**. Keys are shown **only once**, so copy them right away. You can revoke a key at any time.

---

## 4. Step 3: Link people to your existing accounts

### A) People who already have an account (most organisations)
Let a signed-in user turn on face sign-in from their profile page. The **browser does the live scan**, and **your backend does the linking**, because only your backend knows who is really signed in.

**Browser** (user is already signed in to your portal):
```html
<script src="https://faceid.myschool.ac.ke/static/faceauth.js"></script>
<button id="enable-face">Enable face sign-in</button>
<script>
  const fa = new FaceAuth({ apiUrl: "https://faceid.myschool.ac.ke", apiKey: "pk_..." });
  document.getElementById("enable-face").onclick = async () => {
    const { challenge_id } = await fa.scan();            // live head-turn scan, no photos
    await fetch("/account/enable-face", {                // YOUR backend
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ challenge_id })
    });
  };
</script>
```

**Your backend** (uses the logged-in user's real ID; no password needed with the secret key):
```http
POST https://faceid.myschool.ac.ke/api/v1/signup
X-API-Key: sk_...
Content-Type: application/json

{ "challenge_id": "...", "name": "Peter Otieno",
  "external_id": "EMP-0042", "person_code": "EMP-0042",
  "role": "staff", "group_name": "Finance", "email": "peter@myfirm.co.ke" }
```
Save the returned `person.id` in your user table (for example a `faceid_person_id` column).

> Never trust an `external_id` sent from browser code. Set it on **your server** from your own session, as shown above.

### B) Bulk enrolment (e.g. a whole school at term opening)
An operator uses **Dashboard → People → Add** on a laptop or tablet with a camera. Each student does the live scan, and the operator types their **admission number** into the code field, plus your system's user ID into **External ID**. You can also import names from a CSV first, then scan faces.

### C) New people signing up directly on your website
`fa.signup({...})` with the public key. The person scans their face and, unless the mode is `face_only`, sets a password. Then your backend creates its own account from the returned token, as in Step 5.

---

## 5-0. Existing system on ANY platform, change nothing: the drop-in kits
If the organisation already has a working system and wants **no changes** to it, use **`integrations/dropin/`**. It covers PHP, Node.js, Python (Flask / FastAPI), .NET, Java, Laravel, WordPress and Django, plus single sign-on for ready-made software you cannot edit.

**Quickest:** in the dashboard open **Developers / API → 🔌 Connect an existing system**, fill in the platform (or "Not sure"), the database and users table, then click **Create keys and download kit**. You get one zip with the keys already filled in and a `START-HERE.txt`. The manual steps are:
1. Put the kit for their platform on their server: one file or folder, plus **one line** to switch it on.
2. Fill in its settings: AuraScan address, secret key, their existing database and users table (the kit only **reads** it), and the session values their password login sets.
3. Add one line under the login form (the same on every platform):
   `<script src="https://FACEID/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>`

The organisation links people itself in the **AuraScan dashboard → People**: a live face scan, plus the person's admission or staff number in **External ID**. Alternatively, users enable it themselves from their profile page (`data-enable="/faceid/enable"`). Their users, passwords and password login stay exactly as they are. Full guide: `integrations/dropin/README.md` (PHP step by step: `integrations/dropin/php/README.md`).

---

## 5A. "Sign in with AuraScan" (single sign-on): works with any framework

Instead of writing your own button and token check (5 and 6 below), let your system send people to AuraScan's own sign-in page. They scan their face (or use their password, if the mode allows) and come back signed in. This is the same flow as "Sign in with Google".

**1. Register the system:** Dashboard → **Developers / API → Single sign-on → New application**. Enter its name, its **redirect URL** and the sign-in mode. Copy the **Client ID** (`fid_…`) and **Client secret** (`fsec_…`).

**2. Plug it in.** Pick your platform. Every package below was tested end to end against AuraScan:

| Your system | Use | Redirect URL to register |
|---|---|---|
| Laravel | `integrations/laravel` (Composer package) | `https://APP/auth/faceid/callback` |
| Plain PHP, CodeIgniter, Yii, Symfony | `integrations/php/FaceIdClient.php` | `https://APP/callback.php` |
| WordPress / WooCommerce | `integrations/wordpress/faceid-login` (plugin) | shown on Settings → AuraScan Login |
| Node.js / Express / Nest | `integrations/node` | `https://APP/auth/faceid/callback` |
| Django | `integrations/python/faceid_django` | `https://APP/auth/faceid/callback/` |
| Flask / FastAPI | `integrations/python/faceid.py` | your callback route |
| ASP.NET Core (.NET 6 – 8) | built-in OpenID Connect, see `integrations/dotnet` | `https://APP/signin-faceid` |
| Spring Boot 3 | `spring-boot-starter-oauth2-client`, see `integrations/java` | `https://APP/login/oauth2/code/faceid` |
| React / Vue front-end | `integrations/react`, `integrations/vue` (buttons; your backend does the sign-in) | your backend's callback |
| Moodle, Nextcloud, GitLab, Keycloak, Odoo, Grafana... | their **OpenID Connect / Custom OAuth2** settings | as the product shows |

**Settings for any OpenID Connect system:** Issuer / discovery `https://faceid.your-org` (`/.well-known/openid-configuration`). Scopes `openid profile email`. Authorization-code flow (PKCE supported). Claims: `sub`, `name`, `email`, `preferred_username`, **`external_id`** (your own user number), `role`, `group`, **`amr`** (`face` or `pwd`).

**3. Extra-secure pages (face step-up).** For payroll approval, results entry or bank details, send people back with `acr_values=face`. AuraScan then refuses passwords and only accepts a live face scan. Your app must also check that `amr` contains `face`; the packages do this for you (`faceid.verified` middleware in Laravel, `@face_verified` in Django, the `FaceVerified` policy in ASP.NET, `FACE_VERIFIED` in Spring).

**Rules still enforced:** new people are enrolled only by a live scan; each application keeps its own mode (`face_only`, `face_or_password`, `face_and_password`); photo search stays a separate, logged, secret-key-only action.

---

## 5. Step 4 (alternative): Add your own "Sign in with face" button

```html
<script src="https://faceid.myschool.ac.ke/static/faceauth.js"></script>
<button id="face-login">Sign in with face</button>
<script>
  const fa = new FaceAuth({ apiUrl: "https://faceid.myschool.ac.ke", apiKey: "pk_..." });
  document.getElementById("face-login").onclick = async () => {
    const r = await fa.login();          // dialog adapts to the key's mode
    // fa.login({ method: "face", faceOnly: true }) = go straight to the face scan and never show AuraScan's own password (your page has its own form)
    if (!r.verified) return;
    // Send the one-time token to YOUR backend, which creates the real session
    const res = await fetch("/auth/face", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: r.token })
    });
    if (res.ok) location.href = "/dashboard";
  };
</script>
```

## 6. Step 5: Your backend verifies the token

Call `POST /api/v1/token/verify` with your **secret key**. The answer looks like this:
```json
{ "valid": true,
  "payload": { "sub": "1", "name": "Peter Otieno", "external_id": "EMP-0042",
               "method": "face", "liveness": true, "face_score": 0.83,
               "app": "Student Portal", "exp": 1795880000 } }
```
Then find the user by `payload.external_id` (or `payload.sub`) in **your** database and sign them in as you normally would.

### PHP / Laravel
```php
$res = Http::withHeaders(['X-API-Key' => env('FACEID_SECRET')])
    ->post('https://faceid.myschool.ac.ke/api/v1/token/verify', ['token' => $request->token])
    ->json();
if (!($res['valid'] ?? false)) abort(401, $res['reason'] ?? 'Invalid');
$user = User::where('employee_no', $res['payload']['external_id'])->firstOrFail();
Auth::login($user);
return response()->json(['ok' => true]);
```

### Plain PHP
```php
$ch = curl_init('https://faceid.myschool.ac.ke/api/v1/token/verify');
curl_setopt_array($ch, [CURLOPT_POST => 1, CURLOPT_RETURNTRANSFER => 1,
  CURLOPT_HTTPHEADER => ['Content-Type: application/json', 'X-API-Key: ' . getenv('FACEID_SECRET')],
  CURLOPT_POSTFIELDS => json_encode(['token' => $_POST['token']])]);
$res = json_decode(curl_exec($ch), true);
if (!empty($res['valid'])) { $_SESSION['user'] = $res['payload']['external_id']; }
```

### Node.js / Express
```js
app.post("/auth/face", async (req, res) => {
  const r = await fetch("https://faceid.myschool.ac.ke/api/v1/token/verify", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-API-Key": process.env.FACEID_SECRET },
    body: JSON.stringify({ token: req.body.token })
  }).then(r => r.json());
  if (!r.valid) return res.status(401).json({ error: r.reason });
  const user = await db.users.findOne({ employeeNo: r.payload.external_id });
  req.session.userId = user.id;
  res.json({ ok: true });
});
```

### Python / Django or Flask
```python
import os, requests
r = requests.post("https://faceid.myschool.ac.ke/api/v1/token/verify",
                  headers={"X-API-Key": os.environ["FACEID_SECRET"]},
                  json={"token": token}, timeout=10).json()
if r.get("valid"):
    user = User.objects.get(employee_no=r["payload"]["external_id"])
    login(request, user)
```

---

## 7. Other common jobs (backend, secret key)

| Job | Call |
|---|---|
| Find a member by number / email / username | `GET /api/v1/persons/lookup?identifier=EMP-0042` |
| Get a member's details | `GET /api/v1/persons/{id}` |
| Identify someone from a picture (security desk, lost ID) | `POST /api/v1/search` `{ "image": "data:image/jpeg;base64,...", "reason": "Visitor check" }`. The reason is logged. |
| Refresh a member's face (new look, glasses) | Browser `fa.scan()` → backend `POST /api/v1/persons/{id}/faces {challenge_id}` |
| Reset a member's AuraScan password | `PUT /api/v1/persons/{id}/password` |
| **Staff leaves / student graduates** | `DELETE /api/v1/persons/{id}` removes all their face data |
| Attendance for payroll / reports | Dashboard → Attendance → **Export report (CSV / Excel)**, or `GET /api/attendance/export?start=YYYY-MM-DD&end=YYYY-MM-DD` with a dashboard (admin/operator) token |
| Service check for monitoring | `GET /api/v1/health` |

Full interactive reference: **`https://faceid.your-org/docs`**

---

## 8. Typical set-ups

**School**
- *Gate / classroom attendance:* a tablet or laptop with a webcam at the gate opens **Dashboard → Live Recognition**. Students are recorded automatically.
- *Student portal:* key in `face_or_password` mode. Students sign in with their face or their password.
- *Exams / ID checks:* staff use **Member Lookup** to confirm identity from the camera.

**Firm**
- *Clock-in kiosk:* key in `face_only` mode. Staff look at the tablet to clock in or out.
- *HR / payroll:* export attendance CSV, or pull it nightly from `/api/attendance/export`.
- *Finance or admin systems:* key in `face_and_password` mode (password, then face).
- *Doors:* untick **Access allowed** on a person (People page) to block them. Every allowed or denied entry appears in **Access Log**. Pair with a card or PIN at high-security doors.

**Mobile apps (Android / iOS / Flutter / React Native)**
Easiest: use single sign-on (section 5A) with the platform's standard library (**AppAuth** for Android/iOS, `flutter_appauth`, `react-native-app-auth`). Register the app as a client and use PKCE; never put a secret in the app. For a fully custom screen, call the REST endpoints: `POST /scan/start`, send camera frames to `POST /scan/frame` as JPEG data URLs until `passed: true`, then call `/login` or `/signup`.

---

## 9. Security and legal checklist (Kenya)
- [ ] HTTPS everywhere; `FACEREC_ALLOWED_ORIGINS` set to your real websites only; `FACEREC_PUBLIC_URL` set.
- [ ] Single sign-on: only exact redirect URLs registered; client secrets kept on servers only; delete an application in Developers / API when the system is retired.
- [ ] Admin password changed; one operator account per staff member (no sharing).
- [ ] Secret keys only in server config files, never in Git, web pages or apps.
- [ ] `data/` folder backed up daily and stored securely (it contains biometric data).
- [ ] **Data Protection Act, 2019:** face data is *sensitive personal data*. Get written consent (from **parents or guardians** for minors), tell people why it's collected and how long it's kept, and delete it when they leave. Check with the **Office of the Data Protection Commissioner (odpc.go.ke)** whether your organisation must register and carry out a Data Protection Impact Assessment.
- [ ] Offer a non-face alternative (password or card) for anyone who doesn't consent.
- [ ] Run a **pilot** with one department or class for 1–2 weeks before full rollout, and tune the match threshold in Settings if needed.
