# ELIMUVEX — Complete installation guide (beginner-friendly)

Everything runs from **one repo**. Pick your platform. ⭐ = you need this
once; every other step is repeatable.

---

## 0. One-time setup (all platforms)

1. Install **Node.js 18+** from <https://nodejs.org> (LTS).
2. Open a terminal in the repo folder (`cd learn`).
3. ⭐ Install dependencies:
   ```bash
   npm ci
   ```
4. Python backend (server side — needed to host, not to use the apps):
   ⭐ one-time:
   ```bash
   python -m venv .venv
   .venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
   ```
   Start the server:
   ```bash
   .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000   # Linux/macOS
   .venv\Scripts\uvicorn main:app --host 0.0.0.0 --port 8000  # Windows
   ```
   Website (dev): `npm run dev` → http://localhost:5173
   Production website build: `npm run build` → files in `dist/`

---

## 1. Website

- **Use it hosted:** open the URL your school was given (or the dev URL
  above). Nothing to install.
- **Build it yourself:** `npm run build` → deploy the `dist/` folder to any
  static host (the API must be reachable at the `VITE_API_PREFIX` you set).

---

## 2. Android app (phone/tablet)

**You need:** Android Studio (from <https://developer.android.com/studio>),
JDK 17 (Android Studio bundles one).

```bash
npm ci
npm run build            # builds the web app
npx cap sync android     # copies it into the Android project
```

⭐ **First-time signing (release builds):**
1. Android Studio → *New Project* is NOT needed — open the **`android/`**
   folder from this repo in Android Studio.
2. Create a keystore:
   ```bash
   keytool -genkey -v -keystore elimuvex.keystore -alias elimuvex \
     -keyalg RSA -keysize 2048 -validity 10000
   ```
   Put it **outside** the repo or keep it secret (it is git-ignored anyway).
3. Create `android/keystore.properties` (git-ignored):
   ```properties
   storeFile=/full/path/to/elimuvex.keystore
   storePassword=YOUR_STORE_PASSWORD
   keyAlias=elimuvex
   keyPassword=YOUR_KEY_PASSWORD
   ```

**Debug APK (test on a device)** — Windows:
```bat
cd android
gradlew.bat assembleDebug
:: output: android\app\build\outputs\apk\debug\app-debug.apk
```
Linux/macOS: `cd android && ./gradlew assembleDebug`

**Release APK (sideload / direct install)** — Windows:
```bat
cd android
gradlew.bat assembleRelease
:: output: android\app\build\outputs\apk\release\app-release.apk
:: signed automatically when android\keystore.properties exists
```

**Android App Bundle (Play Store)** — Windows:
```bat
cd android
gradlew.bat bundleRelease
:: output: android\app\build\outputs\bundle\release\app-release.aab
```
If `keystore.properties` is missing, release outputs are **unsigned**
(fine for direct installs after `apksigner sign`, but Play Store requires
a signed AAB).

**Before every build**, refresh the web assets from the repo root:
```bat
npm ci
npm run android:sync
```

**Build-time configuration (Supabase + API)** — the Android app is the same
React build as the website, so it needs your public config baked in **before**
`npm run android:sync`. Create a git-ignored `.env` in the repo root:
```properties
VITE_SUPABASE_URL=https://YOUR-PROJECT.supabase.co
VITE_SUPABASE_ANON_KEY=sb_publishable_...        (public by design)
VITE_API_PREFIX=https://YOUR-SERVER              (omit if same origin)
```
Never put the `sb_secret_` service key here — it stays server-side only.
Without these values the app builds fine but signs in against the inert
placeholder (login will not work).

**Deep link:** `elimuvex://` opens the app (domain-based links need a
verified domain — left as a scheme-only intent on purpose).

---

## 3. Windows desktop app

**You need (one-time):** Rust → <https://rustup.rs> (choose **MSVC**),
**Visual Studio Build Tools 2022** (“Desktop development with C++”),
Node.js.

```bat
cd learn
npm ci
set VITE_API_PREFIX=https://YOUR-SERVER   (optional; same-origin needs nothing)
npm run build
npm run desktop:build:win
```

Find your installers in:
```
src-tauri\target\release\bundle\nsis\ELIMUVEX_1.0.0_x64-setup.exe   ← double-click, recommended
src-tauri\target\release\bundle\msi\ELIMUVEX_1.0.0_x64_en-US.msi    ← silent: msiexec /i … /qn
```

Development loop: `npm run desktop:dev` (live reload).

---

## 4. Linux desktop app (AppImage / DEB)

**You need (one-time):**
```bash
sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file \
  libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev
# then rustup: https://rustup.rs
```
```bash
cd learn
npm ci
npm run build
npm run desktop:build:linux
```
Outputs in `src-tauri/target/release/bundle/`:
- `appimage/ELIMUVEX_1.0.0_amd64.AppImage` → `chmod +x` and run
- `deb/elimuvex_1.0.0_amd64.deb` → `sudo apt install ./elimuvex_1.0.0_amd64.deb`

---

## 5. macOS desktop app (on a Mac)

```bash
# one-time: Xcode + Command Line Tools, rustup (https://rustup.rs)
cd learn && npm ci && npm run build
npm run desktop:build        # → src-tauri/target/release/bundle/macos/*.dmg
```
Unsigned builds for your own machines: right-click → Open (Gatekeeper).
Distribution signing needs an Apple Developer account.

---

## 6. iOS / iPadOS (on a Mac with Xcode)

```bash
npm ci && npm run build:android && npx cap copy ios && npx cap open ios
```
Xcode → select your team (*Signing & Capabilities*) → connect device → ⌘R.
Add URL scheme `elimuvex` under *Info* for deep links. Archive → distribute.

---

## 7. Running the full stack (school server)

```bash
# API (port 8000)
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
# Website dev server proxies /api → 8000 (vite.config.ts)
npm run dev
```
Environment (server only, never in the frontend):
`LEARNLIVE_INTERNAL_URL`, `LEARNLIVE_HUB_TOKEN`, `SERVICE_ROLE_KEY`
(Supabase), `LEARNLIVE_CALLBACK` (M-Pesa). Use Arena/your secret manager —
never commit them.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `peer deps` / install errors | use `npm ci`, not `npm install` |
| Android `SDK location not found` | open `android/` in Android Studio once, or set `sdk.dir` in `android/local.properties` |
| Desktop build: `cargo: not found` | install rustup (link above), reopen terminal |
| Desktop build: `webkit2gtk not found` | install the apt packages from section 4 |
| App opens but login fails | set `VITE_API_PREFIX` at build time to your API origin |
| Keystore error on release | create `android/keystore.properties` (section 2 step 3) |
