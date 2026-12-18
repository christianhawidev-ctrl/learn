/* AuraScan service worker: installable app + instant start + offline page.
   API calls are NEVER cached (always live data); the app shell is network-first
   so updates show immediately, with the cache used only when offline. */
const VERSION = "aurascan-v3.8.0";
const SHELL = ["/", "/kiosk", "/static/style.css", "/static/app.js", "/static/plus.js", "/static/plus3.js", "/static/insta.js", "/static/brain.js", "/static/brain3d.js", "/static/powers.js", "/static/where.js", "/static/aide.js", "/static/erase.js", "/static/geo.js", "/static/music.js", "/static/i18n.js", "/static/logo.svg", "/static/icons/icon-192.png", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => c.addAll(SHELL).catch(() => {})).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  // Only remove AuraScan's own cache versions.  School Hub and LearnLive have
  // independent scoped workers and must keep their offline shells.
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith("aurascan-") && k !== VERSION).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

const OFFLINE = `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AuraScan · offline</title>
<body style="margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;font-family:system-ui,sans-serif;background:#070b16;color:#e6e9f5;text-align:center;padding:24px">
<div><div style="width:72px;height:72px;margin:0 auto 18px;border-radius:22px;background:linear-gradient(135deg,#8b5cf6,#6366f1,#06b6d4)"></div>
<h2 style="margin:0 0 8px">Can't reach the AuraScan server</h2><p style="color:#9aa3bf;max-width:340px;line-height:1.5">Check that this device is on the same network and that the AuraScan computer is switched on.</p>
<button onclick="location.reload()" style="margin-top:12px;padding:12px 22px;border-radius:12px;border:0;background:#6366f1;color:#fff;font-weight:700;font-size:15px">Try again</button></div></body>`;

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  // The combined server hosts three apps on one origin.  The root AuraScan
  // worker must never cache another app's HTML under AuraScan's "/" key.
  const otherAppPrefixes = [
    "/learnlive", "/school-hub", "/school", "/teacher", "/student", "/principal",
    "/deputy-welfare", "/deputy-academics-discipline", "/head-of-studies",
    "/head-of-subject", "/head-of-department", "/class-teacher", "/subject-teacher",
  ];
  if (otherAppPrefixes.some((prefix) => url.pathname === prefix || url.pathname.startsWith(prefix + "/"))) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/oauth/") || url.pathname.startsWith("/.well-known/")) return; // always live
  const isShell = req.mode === "navigate" || url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest";
  if (!isShell) return;
  const navKey = url.pathname === "/kiosk" ? "/kiosk" : "/";   // the gate tablet page works offline too
  e.respondWith(
    fetch(req)
      .then((res) => {
        if (res.ok && (url.pathname.startsWith("/static/") || url.pathname === "/" || url.pathname === "/kiosk")) {
          const copy = res.clone();
          caches.open(VERSION).then((c) => c.put(req.mode === "navigate" ? navKey : req, copy));
        }
        return res;
      })
      .catch(async () => (await caches.match(req.mode === "navigate" ? navKey : req, { ignoreSearch: true })) || (req.mode === "navigate" ? new Response(OFFLINE, { headers: { "Content-Type": "text/html; charset=utf-8" } }) : Response.error()))
  );
});
