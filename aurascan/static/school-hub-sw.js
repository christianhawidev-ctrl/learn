/* School Hub scoped app shell. Private API responses and submissions are never cached. */
const VERSION = 'school-hub-v3';
const SHELL = ['/school-hub/', '/static/school-hub.css', '/static/school-hub.js', '/static/logo.svg', '/static/elimuvex-logo.png', '/static/icons/icon-192.png', '/school-hub-manifest.webmanifest'];
const OFFLINE = `<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>ELIMUVEX Campus · offline</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;background:#f5f7fb;color:#172033;text-align:center;padding:24px"><main><h1>ELIMUVEX Campus is offline</h1><p style="color:#667085;max-width:440px;line-height:1.6">The app shell is available, but private school records are not cached. Reconnect to sign in and synchronize. No pending action has been marked as saved.</p></main></body></html>`;
self.addEventListener('install', event => {
  event.waitUntil(caches.open(VERSION).then(cache => cache.addAll(SHELL).catch(() => {})).then(() => self.skipWaiting()));
});
self.addEventListener('activate', event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key !== VERSION && key.startsWith('school-hub-')).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/')) return; // always live; never serve stale private data
  const portal = url.pathname === '/school-hub' || url.pathname.startsWith('/school-hub/');
  const asset = url.pathname === '/static/school-hub.css' || url.pathname === '/static/school-hub.js' || url.pathname === '/school-hub-manifest.webmanifest';
  if (!portal && !asset) return;
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).then(response => {
      if (response.ok) caches.open(VERSION).then(cache => cache.put('/school-hub/', response.clone()));
      return response;
    }).catch(async () => (await caches.match('/school-hub/')) || new Response(OFFLINE, {headers:{'Content-Type':'text/html; charset=utf-8'}})));
    return;
  }
  if (asset) {
    event.respondWith(caches.match(request).then(cached => cached || fetch(request).then(response => {
      if (response.ok) caches.open(VERSION).then(cache => cache.put(request, response.clone()));
      return response;
    })));
  }
});
