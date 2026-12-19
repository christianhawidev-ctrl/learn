#!/usr/bin/env python3
"""ELIMUVEX branding regression checks (Phase 1).

Asserts that user-visible brand surfaces carry the ELIMUVEX name and that
service-worker cache versions were bumped so installed PWAs refresh.
Safe: reads files only, writes nothing, touches no data.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
fails = []
checks = 0


def check(name, cond):
    global checks
    checks += 1
    if cond:
        print(f"  PASS {name}")
    else:
        fails.append(name)
        print(f"  FAIL {name}")


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8", errors="replace")


# --- Web titles & PWA -------------------------------------------------------
index = read("index.html")
check("index.html title starts with ELIMUVEX", "<title>ELIMUVEX" in index)
check("index.html no legacy title", "LearnLive + AuraScan" not in index)
check("favicon.svg is the ELIMUVEX mark", 'aria-label="ELIMUVEX"' in read("public/favicon.svg"))

manifest = read("public/manifest.webmanifest")
check("PWA manifest name is ELIMUVEX", '"name": "ELIMUVEX' in manifest)
check("PWA manifest short_name is ELIMUVEX", '"short_name": "ELIMUVEX"' in manifest)

sw = read("public/sw.js")
check("service worker cache version bumped (v6)", "learnlive-shell-v6" in sw)
check("offline page branded ELIMUVEX", "ELIMUVEX · offline" in sw)

# --- React app --------------------------------------------------------------
layout = read("src/components/Layout.tsx")
check("sidebar brand is ELIMUVEX", ">ELIMUVEX<" in layout)
check("sidebar tagline updated", "online &amp; on-site" in layout or "online & on-site" in layout)
check("no legacy brand in Layout", "LearnLive" not in layout)

check("App loader branded", "Loading ELIMUVEX…" in read("src/App.tsx"))
check("ProtectedRoute loader branded", "Loading ELIMUVEX…" in read("src/components/ProtectedRoute.tsx"))

landing = read("src/pages/Landing.tsx")
check("landing logo ELIMUVEX", "tracking-tight\">ELIMUVEX<" in landing)
check("landing footer copyright ELIMUVEX", "© 2026 ELIMUVEX" in landing)
check("landing cross-links branded", "ELIMUVEX Vision" in landing and "ELIMUVEX Campus" in landing)

auth = read("src/pages/Auth.tsx")
check("auth logos branded (x2)", auth.count(">ELIMUVEX<") >= 2)
check("auth google sign-in branded", "signInWithGoogle('ELIMUVEX')" in auth)
check("auth preview banner branded", "enable ELIMUVEX accounts" in auth)

check("reset page branded", "ELIMUVEX accounts are not configured" in read("src/pages/ResetPassword.tsx"))
check("AI page branded", "ELIMUVEX Private AI" in read("src/pages/AIAssistant.tsx"))

# --- School Hub -------------------------------------------------------------
hub_html = read("aurascan/static/school-hub.html")
check("school-hub title branded", "<title>ELIMUVEX Campus" in hub_html)
check("school-hub loader branded", "Opening ELIMUVEX Campus…" in hub_html)

hub_js = read("aurascan/static/school-hub.js")
check("school-hub auth heading branded", "<h1>ELIMUVEX Campus</h1>" in hub_js)
check("school-hub cross-links branded", "ELIMUVEX Vision" in hub_js and "ELIMUVEX Learning" in hub_js)
check("school-hub topbar branded", "ELIMUVEX Campus · ${esc(d.school.slug)}" in hub_js)
check("school-hub platform marks use official icon (x2)",
      hub_js.count('brand-mark') >= 2 and hub_js.count('/static/icons/icon-192.png') >= 2)
check("school-hub sign-in shows official logo",
      "/static/elimuvex-logo.png" in hub_js)

hub_manifest = read("aurascan/static/school-hub-manifest.webmanifest")
check("school-hub manifest branded", '"name": "ELIMUVEX Campus' in hub_manifest)

hub_sw = read("aurascan/static/school-hub-sw.js")
check("school-hub SW version bumped (v3)", "school-hub-v3" in hub_sw)
check("school-hub offline page branded", "ELIMUVEX Campus · offline" in hub_sw)

# --- AuraScan (Vision) ------------------------------------------------------
aura_html = read("aurascan/static/index.html")
check("vision console title branded", "<title>ELIMUVEX Vision" in aura_html)
check("vision console brand blocks branded (x4)", aura_html.count("<b>ELIMUVEX Vision</b>") >= 4)
check("no legacy brand block", "<b>AuraScan</b>" not in aura_html)

aura_manifest = read("aurascan/static/manifest.webmanifest")
check("vision manifest branded", '"name": "ELIMUVEX Vision"' in aura_manifest)

check("vision logo.svg is ELIMUVEX mark", 'aria-label="ELIMUVEX"' in read("aurascan/static/logo.svg"))

# --- Android ----------------------------------------------------------------
strings = read("android/app/src/main/res/values/strings.xml")
check("Android app_name is ELIMUVEX", "<string name=\"app_name\">ELIMUVEX</string>" in strings)
check("Android activity title is ELIMUVEX", "<string name=\"title_activity_main\">ELIMUVEX</string>" in strings)
check("Android applicationId preserved", 'applicationId "com.learnlive.app"' in read("android/app/build.gradle"))
manifest = read("android/app/src/main/AndroidManifest.xml")
check("Android deep-link scheme configured", 'android:scheme="elimuvex"' in manifest)
check("Android release signing reads keystore.properties", "keystore.properties" in read("android/app/build.gradle"))
check("launcher background matches official icon surround (white)",
      "#FFFFFF" in read("android/app/src/main/res/values/ic_launcher_background.xml"))
cap = read("capacitor.config.ts")
check("Capacitor appName is ELIMUVEX", "appName: 'ELIMUVEX'" in cap)
check("Capacitor appId preserved", "appId: 'com.learnlive.app'" in cap)
for p in ("android/app/src/main/res/mipmap-xhdpi/ic_launcher.png",
          "android/app/src/main/res/mipmap-xxxhdpi/ic_launcher_round.png",
          "android/app/src/main/res/drawable-port-xhdpi/splash.png"):
    check(f"Android asset present: {p}", (ROOT / p).read_bytes()[:8].startswith(b"\x89PNG"))

# --- Brand assets -----------------------------------------------------------
for p in ("public/icons/icon-192.png", "public/icons/icon-512.png",
          "public/icons/maskable-512.png", "aurascan/static/icons/icon-192.png",
          "aurascan/static/icons/icon-512.png", "aurascan/static/icons/maskable-512.png",
          "aurascan/static/icons/apple-touch-icon.png", "aurascan/static/icons/favicon-32.png"):
    data = (ROOT / p).read_bytes()[:8]
    check(f"PNG asset present: {p}", data.startswith(b"\x89PNG"))

# --- Unified navigation (Phase 3: Vision console cross-links) --------------
check("vision console links to Learning", 'href="/learnlive/"' in aura_html and "ELIMUVEX Learning" in aura_html)
check("vision console links to Campus", 'href="/school-hub"' in aura_html and "ELIMUVEX Campus" in aura_html)
check("vision sidebar Modules section", aura_html.count('href="/learnlive/"') >= 1 and aura_html.count('href="/school-hub"') >= 1 and 'Modules' in aura_html)
check("vision CTA buttons branded", 'Open ELIMUVEX Campus' in aura_html and 'Open ELIMUVEX Learning' in aura_html)

# --- Unified navigation (Phase 2) ------------------------------------------
check("sidebar Modules: Campus link", "'/school-hub'" in layout and "ELIMUVEX Campus" in layout)
check("sidebar Modules: Vision link", "ELIMUVEX Vision" in layout and "CONSOLE" in layout)
dash = read("src/pages/Dashboard.tsx")
check("dashboard workspace launcher present", "Your ELIMUVEX workspace" in dash)
check("dashboard launcher has 3 modules", dash.count("ELIMUVEX Learning") >= 1 and dash.count("ELIMUVEX Campus") >= 1 and dash.count("ELIMUVEX Vision") >= 1)
check("hub sidebar links back to Learning+Vision", 'href="/learnlive/">ELIMUVEX Learning' in hub_js and 'href="/">ELIMUVEX Vision' in hub_js)

# --- Notification/SMS templates --------------------------------------------
check("SMS alert templates branded", "ELIMUVEX ALERT" in read("aurascan/app/plus_msg.py"))
check("assistant templates branded (EN+SW)", "TAHADHARI ELIMUVEX" in read("aurascan/app/plus_assist.py"))
check("weekly summary branded", "ELIMUVEX weekly summary" in read("aurascan/app/plus_insights.py"))

# --- Official brand assets (user-supplied logo + app icon) ------------------
ALT_TEXT = "ELIMUVEX — Schools, Colleges and University Campuses"
for p in ("branding/official/elimuvex-logo-source.png",
          "branding/official/elimuvex-app-icon-source.png",
          "branding/official/elimuvex-logo-transparent.png",
          "branding/official/elimuvex-app-icon-square.png",
          "branding/official/elimuvex-app-icon-1024.png",
          "public/branding/elimuvex-logo.png",
          "public/branding/elimuvex-app-icon.png",
          "aurascan/static/elimuvex-logo.png",
          "public/apple-touch-icon.png"):
    check(f"official asset present: {p}", (ROOT / p).read_bytes()[:8].startswith(b"\x89PNG"))
check("favicon.ico is a real ICO", (ROOT / "public/favicon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00")
check("tauri Windows icon present", (ROOT / "src-tauri/icons/icon.ico").read_bytes()[:4] == b"\x00\x00\x01\x00")
check("tauri macOS icon present", (ROOT / "src-tauri/icons/icon.icns").read_bytes()[:4] == b"icns")
check("favicon.svg embeds official icon art", "data:image/png" in read("public/favicon.svg"))
check("vision favicon/logo.svg embeds official icon art", "data:image/png" in read("aurascan/static/logo.svg"))
check("browser theme colour is official brand blue", 'content="#002573"' in index)
check("apple touch icon link points at PNG", "apple-touch-icon.png" in index)
landing = read("src/pages/Landing.tsx")
check("landing nav shows official logo with exact alt", "branding/elimuvex-logo.png" in landing and ALT_TEXT in landing)
check("landing hero shows official logo", landing.count("branding/elimuvex-logo.png") >= 3)
check("landing footer shows official logo", "© 2026 ELIMUVEX" in landing)
auth = read("src/pages/Auth.tsx")
check("auth pages show official logo (x2) with exact alt",
      auth.count("branding/elimuvex-logo.png") >= 2 and auth.count(ALT_TEXT) >= 2)
layout = read("src/components/Layout.tsx")
check("app shell uses official app icon with exact alt",
      "branding/elimuvex-app-icon.png" in layout and ALT_TEXT in layout)
vision = read("aurascan/static/index.html")
check("vision login shows official logo", "/static/elimuvex-logo.png" in vision and ALT_TEXT in vision)
check("vision display name is ELIMUVEX (no legacy title)",
      'content="ELIMUVEX Vision"' in vision and 'content="AuraScan"' not in vision)
# Multi-school protection: institution branding must remain untouched.
hub_check = read("aurascan/static/school-hub.js")
check("institution logo system intact (school settings logo_url)",
      'alt="School logo"' in hub_check and "logo_url" in hub_check)
check("institution name still shown in hub topbar", "esc(d.school.name)" in hub_check)

print()
if fails:
    print(f"FAIL: {len(fails)}/{checks} branding checks failed: {fails}")
    sys.exit(1)
print(f"PASS: {checks} ELIMUVEX branding checks")
