# AuraScan integrations: plug face sign-in into any system

AuraScan works with any company's software in one of three ways. Pick the first one that fits.

| # | Way | Best for | Effort |
|---|---|---|---|
| **1** | **"Sign in with AuraScan" (single sign-on, OpenID Connect)** | Any web app or framework, and off-the-shelf systems that support "OpenID Connect" or "OAuth2 login" | Settings only, or a few lines with a package below |
| 2 | **Face button on your own page** (`faceauth.js` + one-time token) | Keeping the user on your page, kiosks, custom flows | A button plus a small backend route |
| 3 | **REST API with the secret key** (`/api/v1`) | Member lookup, photo search, linking faces, off-boarding, mobile apps | Server code |

Your system **stays the owner of user accounts**. AuraScan only proves *"this is a live face, and it belongs to person X"*.

---

## Ready-made packages

| Platform | Folder | Tested here | What you get |
|---|---|---|---|
| **Existing system, change nothing**: any platform (PHP, Node, Python, .NET, Java, or anything else) | [`dropin/`](dropin/) | ✅ the same 19 checks pass on PHP, Express, Flask, FastAPI, ASP.NET Core and Java/Tomcat, plus a real-browser test. The organisation's database stays byte-for-byte unchanged | One file or folder plus one line on their server, and **one `<script>` line** on the login page. The admin links people in the AuraScan dashboard via **External ID** |
| **Laravel** 10 – 13 | [`laravel/`](laravel/) | ✅ full browser flow (8 scenarios) | Composer package: SSO login, `<x-faceid::button/>`, `<x-faceid::enable/>`, `faceid.verified` middleware, `FaceId::` facade |
| **Plain PHP** 7.4+ (CodeIgniter, Yii, Symfony, custom) | [`php/`](php/) | ✅ | One file, `FaceIdClient.php`, plus examples |
| **WordPress / WooCommerce** | [`wordpress/faceid-login/`](wordpress/faceid-login/) | ✅ real WordPress 6 site | Plugin: button on wp-login and WooCommerce, profile "Enable face sign-in", `[faceid_button]` shortcode |
| **Node.js / Express** (Nest, Next.js API routes) | [`node/`](node/) | ✅ | npm package with no dependencies: `FaceId` client plus `faceIdExpress()` routes, TypeScript types |
| **Python: Django** | [`python/faceid_django/`](python/faceid_django/) | ✅ | Django app: urls, `{% faceid_button %}`, `@face_verified` decorator |
| **Python: Flask / FastAPI / scripts** | [`python/faceid.py`](python/faceid.py) | ✅ | One-file client, standard library only |
| **.NET / ASP.NET Core** 6 – 8 | [`dotnet/`](dotnet/) | ✅ real ASP.NET Core 8 app | Uses Microsoft's built-in OpenID Connect handler, `FaceVerified` policy, `FaceIdClient.cs` |
| **Java / Spring Boot** | [`java/`](java/) | ✅ real Spring Boot 3.3 app | `FaceIdClient.java` (Java 11+, no dependencies), Spring Security `oauth2Login` config |
| **React** (Next.js, Vite) | [`react/FaceIdButton.jsx`](react/FaceIdButton.jsx) | ✅ compiles | `<FaceIdSsoButton/>`, `<FaceIdButton/>`, `<FaceIdEnableButton/>`, `useFaceAuth()` |
| **Vue 3** (Nuxt) | [`vue/FaceIdButton.vue`](vue/FaceIdButton.vue) | ✅ compiles | `<FaceIdButton @token=…/>` |

---

## Way 1: "Sign in with AuraScan" (OpenID Connect)

### Step A: Register the application in AuraScan
Go to **AuraScan dashboard → Developers / API → Single sign-on → New application**:
- **Name:** shown to people on the sign-in page, e.g. "Staff Portal".
- **Redirect URL(s):** the callback address of your app (see the table below).
- **Sign-in mode:** `face_only`, `face_or_password` or `face_and_password`.
- You get a **Client ID** (`fid_…`) and a **Client secret** (`fsec_…`). The secret is shown once.

### Step B: Settings to type into any system

| Setting | Value |
|---|---|
| Issuer / Discovery URL | `https://faceid.your-org` (discovery: `/.well-known/openid-configuration`) |
| Authorization endpoint | `https://faceid.your-org/oauth/authorize` |
| Token endpoint | `https://faceid.your-org/oauth/token` |
| Userinfo endpoint | `https://faceid.your-org/oauth/userinfo` |
| JWKS (public keys) | `https://faceid.your-org/oauth/jwks` |
| Logout | `https://faceid.your-org/oauth/logout` |
| Scopes | `openid profile email` (also `phone`) |
| Flow | Authorization code (PKCE supported), `client_secret_basic` or `client_secret_post` |
| Signing | RS256 |
| Response modes | `query`, `form_post` |
| "Username" claim | `preferred_username`, `email` or `external_id` |

**Claims you receive:** `sub` (AuraScan person ID), `name`, `given_name`, `family_name`, `preferred_username`, `email`, `phone_number`, **`external_id`** (your own user/employee/admission number), `person_code`, `role`, `group`, **`amr`** (`["face"]` or `["pwd"]`), `acr`, `auth_time`.

> Set **`FACEREC_PUBLIC_URL=https://faceid.your-org`** on the AuraScan server in production, so the issuer never changes behind proxies.

### Step C: Callback (redirect) URL per platform

| Platform | Redirect URL to register |
|---|---|
| Laravel package | `https://YOUR-APP/auth/faceid/callback` |
| Plain PHP example | `https://YOUR-APP/callback.php` |
| WordPress plugin | shown on **Settings → AuraScan Login**, e.g. `https://YOUR-SITE/wp-json/faceid/v1/callback` |
| Node / Express | `https://YOUR-APP/auth/faceid/callback` |
| Django | `https://YOUR-APP/auth/faceid/callback/` |
| ASP.NET Core | `https://YOUR-APP/signin-faceid` |
| Spring Boot | `https://YOUR-APP/login/oauth2/code/faceid` |

### Off-the-shelf systems (no code)
Anything with a generic **"OpenID Connect"** or **"Custom OAuth2"** login option can use AuraScan with the settings in Step B. Examples:
**Moodle** (Site admin → Server → OAuth 2 services → Custom), **Nextcloud** (app "OpenID Connect user backend"), **GitLab** (`openid_connect` provider), **Keycloak** (Identity providers → OpenID Connect v1.0; then every app behind Keycloak gets face sign-in), **Odoo** (OAuth providers), **Grafana**, **Zammad**, **Matomo**, **Rocket.Chat**, **Discourse**, and identity hubs that accept a custom OIDC provider.
These follow the same standard as the packages tested above, but they were **not individually tested** here. Run a pilot first.

### Face step-up: "scan your face again before this action"
For payroll approval, exam results or bank details, send the person back to AuraScan with **`acr_values=face`**. AuraScan then accepts **only a live face scan**, never a password. On return, **always check that the `amr` claim contains `face`.** All the packages do this for you:

| Platform | How |
|---|---|
| Laravel | `Route::middleware(['auth', 'faceid.verified'])` |
| Django | `@face_verified(minutes=5)` |
| ASP.NET Core | `.RequireAuthorization("FaceVerified")` (policy: claim `amr` = `face`) |
| Node | redirect to `/auth/faceid/redirect?step_up=1` |
| Spring | `.hasAuthority("FACE_VERIFIED")` (see `SecurityConfig.java`) |

---

## Way 2: Face button on your own page
```html
<script src="https://faceid.your-org/static/faceauth.js"></script>
<script>
  const fa = new FaceAuth({ apiUrl: "https://faceid.your-org", apiKey: "pk_..." });   // PUBLIC key
  const r = await fa.login();                    // live scan (or password, depending on the key's mode)
  await fetch("/auth/faceid/token", { method: "POST", headers: { "Content-Type": "application/json" },
                                      body: JSON.stringify({ token: r.token }) });
</script>
```
Your backend verifies the token with the **secret key** (`POST /api/v1/token/verify`). The token lasts 5 minutes and works once. Every package above includes this route.

## Way 3: REST API (secret key, server only)
| Job | Call |
|---|---|
| Verify a sign-in token | `POST /api/v1/token/verify {token}` |
| Link a live scan to an existing user | browser `fa.scan()` → `POST /api/v1/signup {challenge_id, name, external_id}` |
| Find a member | `GET /api/v1/persons/lookup?identifier=EMP-0042` |
| Identify someone from a picture | `POST /api/v1/search {image, reason}` (reason is logged) |
| Off-boarding / erase face data | `DELETE /api/v1/persons/{id}` |
| Health check | `GET /api/v1/health` |

Full reference: `https://faceid.your-org/docs`

**Mobile apps (Android, iOS, Flutter, React Native):** use Way 1 with the platform's standard OIDC library (AppAuth for Android/iOS, `flutter_appauth`, `react-native-app-auth`). Register a **public client** and use PKCE with no secret in the app.

---

## The rules every integration keeps
1. **Sign-up uses a live face scan.** Uploaded photos can't create accounts.
2. **Sign-in is by face, or username + password**, per application. Choose `face_only` where only a face should work.
3. **Pictures only search the database** when a member's details are needed, and every search is logged with a reason.
4. **Secrets stay on the server:** the secret key (`sk_…`) and client secret (`fsec_…`) never go in web pages or mobile apps.
