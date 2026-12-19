# ELIMUVEX — Desktop (Windows / Linux / macOS) & iOS build guide

> **Status summary**
> | Target | Config in repo | Built here? | Blocker |
> |---|---|---|---|
> | Windows (Tauri 2: NSIS + MSI) | ✅ `src-tauri/` complete | ❌ | no Rust toolchain (rustup/crates.io unreachable from the build sandbox) |
> | Linux (Tauri 2: AppImage + DEB) | ✅ same `src-tauri/` | ❌ | same + `webkit2gtk-4.1`/`rsvg2` system libs |
> | macOS (Tauri 2: .dmg/.app) | ✅ same `src-tauri/` | ❌ | requires a Mac host (Apple toolchain) |
> | iOS / iPadOS (Capacitor) | ✅ `ios/` Xcode project generated | ❌ | requires macOS + Xcode |
>
> No installer is claimed that was not generated. Commands below produce the
> real artifacts on a normal developer machine.

## Architecture decision: Tauri 2 (evaluated first) vs Electron

**Chosen: Tauri 2.** Reasons against the current frontend/backend:

- The ELIMUVEX UI is a static React/Vite build — exactly what Tauri serves
  from `frontendDist` with a native WebView; no Node runtime needed in the app.
- One `src-tauri/` project produces **Windows, Linux and macOS** installers
  from the same code (Electron would need three bundler configs and ships a
  full Chromium + Node per install, ~100 MB heavier per platform).
- Security: no `nodeIntegration`, tiny attack surface, capability-scoped
  permissions (`src-tauri/capabilities/default.json` = `core:default` only),
  CSP set in `tauri.conf.json`, no server secrets in the bundle — the app
  talks to the same backend API as the website via `VITE_API_PREFIX`.
- Tauri's NSIS installer supports per-user installs and the framework's
  updater plugin can be added later without restructuring.

**Electron fallback** (only if Tauri is rejected on a target machine): the
repo remains Electron-compatible because the UI is static — `electron .`
with `mainWindow.loadFile('dist/index.html')` + `electron-builder --win nsis
--linux AppImage` would work, but it is deliberately NOT added: it doubles
install size, adds an entire second runtime to patch, and the directive is to
use Electron only when technically necessary — Tauri's only obstacle here is
the sandbox network policy, not the architecture.

## Prerequisites (one-time)

| OS | Install |
|---|---|
| Windows | Rust+MSVC: <https://rustup.rs> (choose MSVC toolchain) · Visual Studio Build Tools 2022 (“Desktop development with C++”) · Node.js 18+ · WebView2 (preinstalled on Win 10/11) |
| Linux (Debian/Ubuntu) | `sudo apt install libwebkit2gtk-4.1-dev build-essential curl wget file libxdo-dev libssl-dev libayatana-appindicator3-dev librsvg2-dev` · rustup via <https://rustup.rs> |
| macOS | Xcode + Command Line Tools · rustup via <https://rustup.rs> |

Then inside the repo: `npm ci`.

## Windows — exact commands (run on your Windows PC)

```bat
cd path\to\learn
npm ci
npm run build            &:: type-check + production web build
npm run desktop:build:win
```

Outputs (open the folder `src-tauri\target\release\bundle\`):

- `nsis\ELIMUVEX_1.0.0_x64-setup.exe` — per-user installer (recommended)
- `msi\ELIMUVEX_1.0.0_x64_en-US.msi` — MSI for silent/enterprise install

Debug loop during development: `npm run desktop:dev` (hot-reloads the Vite dev
server inside the Tauri window).

### Pointing the desktop app at your server

The desktop build calls the API configured at **build time**:

```bat
set VITE_API_PREFIX=https://YOUR-SERVER/learnlive
npm run desktop:build:win
```

Leave `VITE_API_PREFIX` empty only when the API is same-origin (combined
deployment). No secrets are ever baked in — only the public URL prefix.

## Linux — exact commands

```bash
cd path/to/learn
npm ci
npm run build
npm run desktop:build:linux
```

Outputs in `src-tauri/target/release/bundle/`:

- `appimage/ELIMUVEX_1.0.0_amd64.AppImage` — run: `chmod +x … && ./ELIMUVEX…AppImage`
- `deb/elimuvex_1.0.0_amd64.deb` — `sudo apt install ./elimuvex_1.0.0_amd64.deb`

Verify launch + sign-in: start the app, the window title is **ELIMUVEX**, the
login page accepts your existing ELIMUVEX account (same backend as the site).

## macOS — exact commands (on a Mac)

```bash
cd path/to/learn
npm ci
npm run build
npm run desktop:build          # bundles "all" -> .app + .dmg under src-tauri/target/release/bundle/macos/
```

Signing/notarization (required only for distribution outside your own Macs):
Apple Developer account → `codesign`/`notarytool` via the Tauri signing
config, or distribute unsigned builds to your own users (Gatekeeper
right-click → Open). **No signed Mac release is claimed — no Mac build
environment was available here.**

## iOS / iPadOS (on a Mac with Xcode)

The `ios/` Capacitor project is generated and committed (bundle id
`com.learnlive.app`, same web assets as Android).

```bash
# on macOS
xcode-select --install          # if needed
cd path/to/learn
npm ci
npm run build:android           # produces dist-android (the configured webDir)
npx cap copy ios
npx cap open ios                # opens Xcode
```

In Xcode: select your team under *Signing & Capabilities* (personal team is
fine for devices), connect an iPhone/iPad, ⌘R to run. Archive → *Distribution*
for App Store / Ad Hoc. Deep links: add a URL scheme `elimuvex` under the
target's *Info* tab. **No iOS build is claimed — Xcode/Mac unavailable here.**

## Offline behaviour (all desktop + mobile targets)

- UI shell loads from bundled assets → the app opens without a network.
- Data (classes, attendance, results, admissions, lesson plans) requires the
  server; failures show the existing “You are offline” messaging and retry.
- Feature-level offline queues are covered in `docs/OFFLINE_SYNC.md`.
