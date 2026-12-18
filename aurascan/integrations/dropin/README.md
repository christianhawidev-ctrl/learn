# AuraScan drop-in: add face sign-in to ANY existing system, change nothing

For organisations that already have a working system (school portal, HR, payroll, ERP, intranet, member site) and **do not want to change it or start a new one**.

| Stays exactly the same | Added |
|---|---|
| Their database: the kit only **reads** the users table, never writes to it, and needs no new columns or tables | One small file or folder on their server |
| Their users, passwords and password login | **One line** on the login page |
| Their pages, sessions, roles and permissions | (optional) one line on the profile page |

The only work on the AuraScan side: the admin types each person's **External ID**, which is a number the organisation already has (admission number, staff number, user ID or email).

---

## Easiest way: let AuraScan build the kit for you (any platform)

In the AuraScan dashboard go to **Developers / API → 🔌 Connect an existing system** (admin only). Fill in:
- the system's name and platform (or **Not sure: all platforms**),
- its database type and connection (MySQL, PostgreSQL, SQL Server or SQLite; not needed for WordPress),
- the users table, the column that holds the number typed into AuraScan's **External ID**, and the session values the password login sets.

Click **Create keys and download kit**. AuraScan creates the keys and downloads one zip: `START-HERE.txt` plus a ready-filled kit per platform. You copy the kit folder to their server and paste **one line** into their login page. Nothing else changes. Everything below is the manual way, if you prefer it.

- **Django:** add `urlpatterns += faceid_dropin.django_urls({...})` (see `django/SETUP.txt` in the kit). It works with CSRF protection on.
- **WordPress:** install the `faceid-login` plugin, fill in server URL, Public key and Secret key, and **leave Client ID empty** (drop-in mode). The face button appears on wp-login.php and signs in the WordPress user whose user meta matches the External ID. Password login keeps working.
- **Laravel:** use the PHP kit (`mode="face"`). Do not run any migration.

---

## How it works (the same on every platform)

```
 Login page (theirs)                  AuraScan server                     Their server (+ drop-in kit)
 ─────────────────────                ─────────────                     ────────────────────────────
 [username] [password] [Sign in]  ← unchanged, still works
 ── or ──
 [🙂 Sign in with face] ──live scan──► recognises face, gives a
                                       one-time token ───────────────► POST /faceid/login {token}
                                                                        1. verify token (secret key)
                                                                        2. SELECT user WHERE staff_no = External ID   (read-only)
                                                                        3. set the SAME session as password login
 ◄────────────────────────────────────────────────────────────────────  {ok, redirect:"/dashboard"}
```

**The one line for the login page (every platform):**
```html
<script src="https://FACEID-SERVER/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>
```
**Optional, on the profile page.** Users already signed in with their password can turn face sign-in on or off themselves:
```html
<script src="https://FACEID-SERVER/static/faceid-button.js" data-key="pk_..." data-enable="/faceid/enable"></script>
```
| `data-*` option | Meaning |
|---|---|
| `data-key` | AuraScan → Developers / API → new **public** key (mode `face_only` recommended) |
| `data-login` | the drop-in endpoint on their server (default path `/faceid/login`) |
| `data-enable` | the self-service endpoint (default path `/faceid/enable`) |
| `data-text` | button text, default "Sign in with face" |
| `data-target` | CSS selector to put the button in. Default: right under the password form |

The button finds the password form on its own. It sends the usual CSRF tokens automatically (Laravel, Django, Rails, Spring Security, ASP.NET). It never shows AuraScan's own password screen, because their form already handles passwords.

---

## Pick the kit for their platform

| Their system is built with | Kit | The one line on their server | Tested here |
|---|---|---|---|
| **PHP** (plain PHP, school systems, CodeIgniter-style) | [`php/`](php/) folder `faceid/` | `<?php include __DIR__.'/faceid/button.php'; ?>` on the login page | ✅ all checks |
| **Node.js** (Express, Connect, Nest on Express) | [`node/faceid-dropin.js`](node/faceid-dropin.js) | `app.use(require("./faceid-dropin")(config))` | ✅ 19/19 (Express 5, mounted before or after `express.json`) |
| **Python: Flask** | [`python/faceid_dropin.py`](python/faceid_dropin.py) | `app.register_blueprint(faceid_dropin.flask_blueprint(FACEID))` | ✅ 19/19 + real Chrome browser 13/13 |
| **Python: FastAPI / Starlette** | same file | `app.include_router(faceid_dropin.fastapi_router(FACEID))` | ✅ 19/19 |
| **.NET** (ASP.NET Core 6-8+: MVC, Razor Pages, Blazor Server) | [`dotnet/FaceIdDropIn.cs`](dotnet/FaceIdDropIn.cs) | `app.MapFaceIdDropIn(o => { ... });` | ✅ 19/19 (ASP.NET Core 8) |
| **Java** (Spring Boot 3, Jakarta EE, Tomcat 10+) | [`java/FaceIdDropIn.java`](java/FaceIdDropIn.java) | one `ServletRegistrationBean` or `addServlet(...)` | ✅ 19/19 (Tomcat 10.1) |
| **Laravel** | [`../laravel/`](../laravel/) package | `<x-faceid::button/>` + set `faceid.match` to their column | ✅ |
| **WordPress / WooCommerce** | [`../wordpress/faceid-login/`](../wordpress/faceid-login/) plugin | activate plugin. "Link people by" = their member-number field (optional) | ✅ plugin tested on WordPress 6. New "Link people by" option syntax-checked |
| **Django** | [`../python/faceid_django/`](../python/faceid_django/) | `{% faceid_button %}` + `MATCH = [("external_id", "profile__staff_no")]` | ✅ |
| **Ready-made software you cannot edit** (Moodle, Odoo, Nextcloud, GitLab, Keycloak, Microsoft Entra / Google Workspace, many SaaS) | **No code: single sign-on (OIDC)** | their admin settings → "OpenID Connect / OAuth2 login" → paste AuraScan's address, Client ID and secret | ✅ (see [`../README.md`](../README.md) Way 1) |
| **Anything else** (Ruby, Go, Perl, ColdFusion, old ASP...) | the 2 endpoints below, about 30 lines | | |

The same 19 checks were run on every server kit, against a pretend "existing" school system with its own users table and password login:
password login still works · face login sets **the same session** as password login · replayed token → 401 · forged token → 401 · recognised face with no account → 403 · enable without being signed in → 401 · self-service enable / status / turn off · the External ID comes from **their** database, never the browser · **their database file is byte-for-byte unchanged** (sha1).

---

## Settings (the same idea in every kit)

| Setting | What to put | Example |
|---|---|---|
| AuraScan URL | address of the AuraScan server | `https://faceid.myschool.ac.ke` |
| Secret key | AuraScan → Developers / API → new **secret** key. Keep it on the server only | `sk_...` |
| Database | the same database login their system already uses | their `config.php`, `.env`, `appsettings.json`, `application.properties` |
| Users table | their users table | `users`, `students`, `staff`, `tbl_members` |
| Match column | the column the admin types into AuraScan's **External ID** | `admission_no`, `staff_no`, `id`, `email` |
| Session | what **their password login** puts in the session, as `session key → column` | `user_id → id`, `role → role` |
| After login | the page their password login goes to | `/dashboard` |
| Current user (optional) | for the profile button: the session key holding the signed-in user, and its column | `user_id` / `id` |

**How to find "Session":** open their login code and look at the lines after a successful password check:

| Platform | Their password login does | Drop-in setting |
|---|---|---|
| PHP | `$_SESSION['user_id'] = $row['id'];` | `'session' => ['user_id' => 'id']` |
| Node | `req.session.userId = user.id;` | `session: { userId: "id" }` |
| Flask / FastAPI | `session["user_id"] = row["id"]` | `"session": {"user_id": "id"}` |
| ASP.NET cookies | `new Claim(ClaimTypes.NameIdentifier, user.Id)` | `o.Claims = new() { [ClaimTypes.NameIdentifier] = "Id" }` |
| ASP.NET Identity | `signInManager.PasswordSignInAsync(...)` | `o.UseIdentity<ApplicationUser>(u => u.StaffNo);` |
| Java servlet | `session.setAttribute("user_id", rs.getLong("id"))` | `c.session.put("user_id", "id")` |
| Login library (flask_login, Passport, Spring Security...) | `login_user(user)` | use the kit's custom hook (`on_login`, `onLogin`, `o.SignIn`, `c.signIn`) |

---

## Kit quick starts

### Node.js / Express
```js
const db = require("./db");                                  // their existing database module
app.use(require("./faceid-dropin")({                          // after their session middleware
  faceidUrl: "https://faceid.myschool.ac.ke",
  secretKey: process.env.FACEID_SECRET_KEY,
  findUser: async (ext) => (await db.query("SELECT * FROM users WHERE admission_no = ?", [ext]))[0],
  session: { userId: "id", role: "role" },                    // same keys as their password login
  afterLogin: "/dashboard",
  // optional profile button:
  currentUser: async (req) => req.session.userId && (await db.query("SELECT * FROM users WHERE id = ?", [req.session.userId]))[0],
  matchField: "admission_no",
}));
```
It works before or after `express.json()`. Passport users: `onLogin: (req, user) => new Promise(r => req.login(user, r))`.

### Python: Flask or FastAPI
```python
import faceid_dropin, pymysql
FACEID = {
    "url": "https://faceid.myschool.ac.ke", "secret_key": os.environ["FACEID_SECRET_KEY"],
    "db_connect": lambda: pymysql.connect(host="localhost", user="portal", password="...", database="school"),
    "users_table": "users", "match_column": "admission_no",
    "session": {"user_id": "id", "role": "role"}, "after_login": "/dashboard",
    "current_user": {"session_key": "user_id", "column": "id"},     # optional profile button
}
app.register_blueprint(faceid_dropin.flask_blueprint(FACEID))       # Flask
app.include_router(faceid_dropin.fastapi_router(FACEID))           # FastAPI (with SessionMiddleware)
```
Any DB-API driver works: sqlite3, pymysql, mysql-connector, psycopg, pyodbc, oracledb. Only the standard library is used. flask_login users: `"on_login": lambda row, session: login_user(User.query.get(row["id"]))`.

### .NET (ASP.NET Core)
```csharp
app.UseAuthentication();
app.MapFaceIdDropIn(o => {
    o.FaceIdUrl  = "https://faceid.myschool.ac.ke";
    o.SecretKey  = builder.Configuration["FaceId:SecretKey"]!;
    o.Connection = () => new SqlConnection(builder.Configuration.GetConnectionString("Default"));   // or MySqlConnection, NpgsqlConnection...
    o.UsersTable = "Users"; o.MatchColumn = "StaffNo";
    o.Claims = new() { [ClaimTypes.NameIdentifier] = "Id", [ClaimTypes.Name] = "UserName", [ClaimTypes.Role] = "Role" };
    o.AfterLogin = "/Home/Index";
});
// ASP.NET Core Identity instead:  app.MapFaceIdDropIn(o => { o.FaceIdUrl = "..."; o.SecretKey = "..."; o.UseIdentity<ApplicationUser>(u => u.StaffNo); });
```
It signs in with their own cookie scheme, so `[Authorize]`, roles and policies keep working. Face sign-ins also carry the claim `amr = face`.

### Java (Spring Boot 3 / Jakarta EE)
```java
@Bean ServletRegistrationBean<FaceIdDropIn> faceid(DataSource ds) {
    FaceIdDropIn.Config c = new FaceIdDropIn.Config();
    c.faceidUrl = "https://faceid.myschool.ac.ke";
    c.secretKey = System.getenv("FACEID_SECRET_KEY");
    c.connectionFactory = ds::getConnection;                 // their existing DataSource
    c.usersTable = "users"; c.matchColumn = "staff_no";
    c.session.put("user_id", "id"); c.session.put("role", "role");
    c.currentUserSessionKey = "user_id";                     // optional profile button
    c.afterLogin = "/dashboard";
    return new ServletRegistrationBean<>(new FaceIdDropIn(c), "/faceid/*");
}
```
Plain servlet container: `servletContext.addServlet("faceid", new FaceIdDropIn(c)).addMapping("/faceid/*");`.
For Spring Boot 2 or Tomcat 9 (`javax.servlet`), change `jakarta.servlet` to `javax.servlet` in the 4 imports.
For Spring Security, set `c.signIn` to put an `Authentication` into the `SecurityContext`, exactly as their login does, and let `/faceid/**` through without a CSRF token or allow the `X-CSRF-TOKEN` header. The button sends Spring's `_csrf` meta tag automatically.

---

## Any other language: the 2 endpoints to write

**`POST /faceid/login`**, body `{"token": "..."}`
1. `POST https://FACEID/api/v1/token/verify` with header `X-API-Key: sk_...` and body `{"token": "..."}`.
   You get `{"valid": true, "payload": {"external_id": "ADM-1001", "name": ..., "method": "face"}}`. Each token works **once** and expires after a few minutes.
2. If `valid` is false → reply **401** `{"error": "..."}`.
3. `SELECT * FROM users WHERE <match_column> = ?` with `external_id`. If there is no row → reply **403** `{"error": "...not linked..."}`.
4. Start a fresh session and set the same session values as the password login. Reply **200** `{"ok": true, "redirect": "/dashboard"}`.

**`GET | POST | DELETE /faceid/enable`** (optional, signed-in users only, otherwise **401**)
- Take the user's `match_column` value **from the database**, never from the browser. Call it `ext`.
- `GET` → `GET /api/v1/persons/lookup?identifier=ext` → reply `{"enabled": true/false}`.
- `POST {"challenge_id"}` → if they are not in AuraScan: `POST /api/v1/signup {challenge_id, external_id: ext, person_code: ext, name, email}`. Otherwise: `POST /api/v1/persons/{id}/faces {challenge_id}`.
- `DELETE` → `DELETE /api/v1/persons/{id}`.

---

## Linking people (no change to their system)

**Option A, admin (best for schools and firms):** AuraScan dashboard → **People** → add or edit a person → **External ID** = their admission or staff number → **Enrol face** (live scan, with the person present).

**Option B, self-service:** add the profile-page line. A user signs in with their password once, presses **Enable face sign-in**, and does a live scan. The kit links them using the number from the organisation's own database.

## Security notes
- The secret key stays on their server. The browser only ever has the public key.
- Tokens are single-use and short-lived. A copied or replayed token is refused (401).
- Sign-up and linking always need a **live** scan (head turn). Photos cannot be used to sign in.
- A face that AuraScan recognises but that is not linked to an account is refused (403). Nobody gets an account by accident.
- The session id is renewed on every face sign-in (no session fixation).
- If the AuraScan server is down, the button says so and their password login carries on as normal.
