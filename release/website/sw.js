/* ELIMUVEX (LearnLive module) app-shell worker. API and identity traffic is always network-only. */
const VERSION = 'learnlive-shell-v6';
const BASE = self.registration.scope;
const BASE_PATH = new URL(BASE).pathname;
const SHELL = [BASE, BASE + 'index.html', BASE + 'manifest.webmanifest', BASE + 'icons/icon-192.png', BASE + 'icons/icon-512.png', BASE + 'favicon.svg', BASE + 'favicon.ico', BASE + 'apple-touch-icon.png', BASE + 'branding/elimuvex-logo.png', BASE + 'branding/elimuvex-app-icon.png'];
const OFFLINE = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ELIMUVEX · offline</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;background:#f6f7fb;color:#172033;text-align:center;padding:24px"><main><h1>You are offline</h1><p style="color:#667085;max-width:460px;line-height:1.6">Reconnect to synchronize. Private classes and records are not cached. Nothing has been marked as submitted or saved.</p></main></body></html>`;

function isLocalAsset(url) {
  return url.origin === location.origin && url.pathname.startsWith(BASE_PATH) &&
    (url.pathname.includes('/assets/') || url.pathname.includes('/icons/') || url.pathname.includes('/models/') || url.pathname.includes('/branding/') ||
     url.pathname.endsWith('.svg') || url.pathname.endsWith('.ico') || url.pathname.endsWith('.webmanifest'));
}

async function precache() {
  const cache = await caches.open(VERSION);
  // A missing optional shell file must not prevent the other files from caching.
  await Promise.all(SHELL.map(async url => {
    try {
      const response = await fetch(url, { cache: 'reload' });
      if (response.ok) await cache.put(url, response);
    } catch { /* The offline fallback still explains an incomplete shell. */ }
  }));
  const index = (await cache.match(BASE + 'index.html')) || (await cache.match(BASE));
  if (!index) return;
  const html = await index.clone().text();
  const assets = new Set();
  for (const match of html.matchAll(/(?:src|href)=["']([^"']+)["']/g)) {
    const url = new URL(match[1], BASE);
    if (isLocalAsset(url)) assets.add(url.href);
  }
  // Vite hashes these files, so discover them from the built HTML rather than
  // maintaining a second, easily stale asset list in the worker.
  await Promise.all([...assets].map(async url => {
    try {
      const response = await fetch(url, { cache: 'reload' });
      if (response.ok) await cache.put(url, response);
    } catch { /* Runtime caching can fill in an asset later. */ }
  }));
}

self.addEventListener('install', event => event.waitUntil(precache().then(() => self.skipWaiting())));
self.addEventListener('activate', event => event.waitUntil(
  caches.keys()
    .then(keys => Promise.all(keys.filter(key => key !== VERSION && key.startsWith('learnlive-')).map(key => caches.delete(key))))
    .then(() => self.clients.claim()),
));

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== location.origin || !url.pathname.startsWith(BASE_PATH)) return;
  // Private API, identity and upload traffic must never be served from cache.
  if (url.pathname.includes('/api/') || url.pathname.includes('/oauth/')) return;

  if (request.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.ok) {
          const cache = await caches.open(VERSION);
          await cache.put(BASE + 'index.html', response.clone());
        }
        return response;
      } catch {
        // A cached HTML file can reference lazy chunks that are not cached.
        // Never render that partial app as if it were a working offline shell.
        return new Response(OFFLINE, { headers: { 'Content-Type': 'text/html; charset=utf-8' } });
      }
    })());
    return;
  }

  if (isLocalAsset(url)) {
    event.respondWith((async () => {
      const cached = await caches.match(request);
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok) {
        const cache = await caches.open(VERSION);
        // Await the write: respondWith must not finish before the asset is
        // available to a subsequent offline navigation.
        await cache.put(request, response.clone());
      }
      return response;
    })());
  }
});
