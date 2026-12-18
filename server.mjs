import http from 'node:http';
import https from 'node:https';
import path from 'node:path';
import { readFile, readdir, stat } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { loadEnvFile } from './env.mjs';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
loadEnvFile(process.env.ENV_FILE || path.join(ROOT, '.env'));
const DIST = path.join(ROOT, 'dist');
const API_DIR = path.join(ROOT, 'api');
const PORT = Number(process.env.PORT || 3000);
const HOST = process.env.HOST || '0.0.0.0';
const AURA_TARGET = new URL(process.env.AURASCAN_INTERNAL_URL || 'http://127.0.0.1:8000');
const MAX_BODY_BYTES = 30 * 1024 * 1024;
const LEARNLIVE_PREFIX = '/learnlive';

const mime = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
};

const apiHandlers = new Map();
for (const file of await readdir(API_DIR)) {
  if (!file.endsWith('.js') || file.startsWith('_') || file === 'db-client.js' || file === 'db-wake.js') continue;
  apiHandlers.set(file.slice(0, -3), path.join(API_DIR, file));
}

function json(res, status, value) {
  if (res.writableEnded) return;
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.end(JSON.stringify(value));
}

function enhanceResponse(res) {
  // Vercel's function handlers use this small Node response API. Adding it to
  // the native response lets the original API files run without a framework.
  res.status = (code) => { res.statusCode = code; return res; };
  res.json = (value) => {
    if (res.writableEnded) return res;
    if (!res.headersSent) res.setHeader('Content-Type', 'application/json; charset=utf-8');
    res.end(JSON.stringify(value ?? null));
    return res;
  };
  res.send = (value) => {
    if (res.writableEnded) return res;
    if (typeof value === 'object' && value !== null) return res.json(value);
    res.end(value == null ? '' : String(value));
    return res;
  };
  return res;
}

async function readBody(req) {
  if (req.method === 'GET' || req.method === 'HEAD' || req.method === 'OPTIONS') return {};
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > MAX_BODY_BYTES) throw Object.assign(new Error('Request body is too large'), { status: 413 });
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString('utf8');
  if (!raw) return {};
  const type = String(req.headers['content-type'] || '');
  if (type.includes('application/x-www-form-urlencoded')) {
    return Object.fromEntries(new URLSearchParams(raw));
  }
  try { return JSON.parse(raw); } catch { return raw; }
}

function hasDatabaseConfiguration() {
  return Boolean(
    (process.env.NEXT_PUBLIC_SUPABASE_URL || process.env.VITE_SUPABASE_URL) &&
    process.env.SUPABASE_SERVICE_ROLE_KEY,
  );
}

async function handleLearnLiveApi(req, res, url) {
  const endpoint = decodeURIComponent(url.pathname.slice(`${LEARNLIVE_PREFIX}/api/`.length)).replace(/\/$/, '');
  const handlerPath = apiHandlers.get(endpoint);
  if (!handlerPath) return json(res, 404, { error: `Unknown LearnLive API route: ${endpoint}` });

  // The AuraScan configuration endpoint is useful even before Supabase is
  // configured. Other LearnLive routes need the server-side service key.
  if (endpoint !== 'aurascan' && !hasDatabaseConfiguration()) {
    return json(res, 503, { error: 'LearnLive database is not configured. Add NEXT_PUBLIC_SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY on the server.' });
  }

  try {
    req.query = Object.fromEntries(url.searchParams.entries());
    req.body = await readBody(req);
    req.url = `/api/${endpoint}${url.search}`;
    enhanceResponse(res);
    const { default: handler } = await import(handlerPath);
    await handler(req, res);
    if (!res.writableEnded) json(res, 500, { error: 'The API handler did not return a response.' });
  } catch (error) {
    if (!res.writableEnded) json(res, error.status || 500, { error: error.message || 'LearnLive API error' });
  }
}

async function serveLearnLive(req, res, url) {
  if (url.pathname === LEARNLIVE_PREFIX) {
    res.writeHead(302, { Location: `${LEARNLIVE_PREFIX}/` });
    res.end();
    return true;
  }
  if (!url.pathname.startsWith(`${LEARNLIVE_PREFIX}/`)) return false;

  let relative;
  try { relative = decodeURIComponent(url.pathname.slice(LEARNLIVE_PREFIX.length + 1)); }
  catch { return json(res, 400, { error: 'Invalid path' }), true; }
  const requested = path.resolve(DIST, relative || 'index.html');
  const insideDist = requested === DIST || requested.startsWith(`${DIST}${path.sep}`);
  if (!insideDist) return json(res, 403, { error: 'Forbidden' }), true;

  let file = requested;
  try {
    const info = await stat(file);
    if (!info.isFile()) throw new Error('not a file');
  } catch {
    // Client-side routes (dashboard, classes, room, etc.) use the SPA fallback.
    if (path.extname(relative)) return json(res, 404, { error: 'File not found' }), true;
    file = path.join(DIST, 'index.html');
  }

  try {
    const body = await readFile(file);
    res.statusCode = 200;
    res.setHeader('Content-Type', mime[path.extname(file).toLowerCase()] || 'application/octet-stream');
    res.setHeader('Content-Length', body.length);
    res.setHeader('Cache-Control', file.endsWith('index.html') ? 'no-cache' : 'public, max-age=3600');
    res.end(body);
  } catch {
    res.statusCode = 503;
    res.setHeader('Content-Type', 'text/html; charset=utf-8');
    res.end(`<!doctype html><html><body style="font-family:system-ui;padding:2rem"><h1>LearnLive build not found</h1><p>Run <code>npm run build:combined</code> and restart the combined server.</p><p><a href="/">Open AuraScan</a></p></body></html>`);
  }
  return true;
}

function proxyToAuraScan(req, res, upstreamPath) {
  const transport = AURA_TARGET.protocol === 'https:' ? https : http;
  const headers = { ...req.headers, host: AURA_TARGET.host };
  const upstream = transport.request({
    protocol: AURA_TARGET.protocol,
    hostname: AURA_TARGET.hostname,
    port: AURA_TARGET.port || (AURA_TARGET.protocol === 'https:' ? 443 : 80),
    method: req.method,
    path: upstreamPath || req.url || '/',
    headers,
  }, (upstreamRes) => {
    res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers);
    upstreamRes.pipe(res);
  });
  upstream.on('error', (error) => {
    if (res.writableEnded) return;
    json(res, 502, { error: `AuraScan is not reachable at ${AURA_TARGET.origin}. Start it with scripts/start-combined.sh.`, detail: error.message });
  });
  req.on('aborted', () => upstream.destroy());
  req.pipe(upstream);
}

function proxySchoolWebSocket(req, socket, head) {
  const target = new URL(AURA_TARGET);
  const transport = target.protocol === 'https:' ? https : http;
  const upstream = transport.request({
    protocol: target.protocol,
    hostname: target.hostname,
    port: target.port || (target.protocol === 'https:' ? 443 : 80),
    method: 'GET',
    path: req.url || '/',
    headers: { ...req.headers, host: target.host },
  });
  upstream.on('upgrade', (upstreamRes, upstreamSocket, upstreamHead) => {
    const lines = Object.entries(upstreamRes.headers).map(([key, value]) => `${key}: ${value}`).join('\r\n');
    socket.write(`HTTP/1.1 101 Switching Protocols\r\n${lines}\r\n\r\n`);
    if (upstreamHead.length) socket.write(upstreamHead);
    if (head.length) upstreamSocket.write(head);
    upstreamSocket.pipe(socket);
    socket.pipe(upstreamSocket);
  });
  upstream.on('response', (upstreamRes) => {
    // A failed WebSocket handshake is returned to the browser as a normal response.
    const lines = Object.entries(upstreamRes.headers).map(([key, value]) => `${key}: ${value}`).join('\r\n');
    socket.write(`HTTP/1.1 ${upstreamRes.statusCode || 502} ${upstreamRes.statusMessage || ''}\r\n${lines}\r\n\r\n`);
    upstreamRes.pipe(socket);
  });
  upstream.on('error', () => socket.destroy());
  upstream.end();
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url || '/', 'http://combined.local');
  try {
    if (url.pathname === '/healthz') {
      return json(res, 200, { ok: true, app: 'LearnLive + AuraScan', learnlive: `${LEARNLIVE_PREFIX}/`, aurascan: '/' });
    }
    if (url.pathname.startsWith(`${LEARNLIVE_PREFIX}/api/learn-live/`)) {
      // Brain Lab and private AI are implemented by the AuraScan FastAPI
      // service. Keep them same-origin; never send school documents to a
      // hosted AI or Supabase document-processing endpoint.
      const upstreamPath = `${url.pathname.slice(LEARNLIVE_PREFIX.length)}${url.search}`;
      return proxyToAuraScan(req, res, upstreamPath);
    }
    if (url.pathname.startsWith(`${LEARNLIVE_PREFIX}/api/`)) {
      return await handleLearnLiveApi(req, res, url);
    }
    if (await serveLearnLive(req, res, url)) return;
    return proxyToAuraScan(req, res);
  } catch (error) {
    if (!res.writableEnded) json(res, 500, { error: error.message || 'Combined server error' });
  }
});

server.on('upgrade', (req, socket, head) => {
  const url = new URL(req.url || '/', 'http://combined.local');
  if (url.pathname.startsWith('/api/school-hub/ws/')) return proxySchoolWebSocket(req, socket, head);
  socket.destroy();
});

server.listen(PORT, HOST, () => {
  console.log(`LearnLive + AuraScan combined server listening on ${HOST}:${PORT}`);
  console.log(`LearnLive: /learnlive/  |  AuraScan: /  |  AuraScan upstream: ${AURA_TARGET.origin}`);
});

function shutdown() { server.close(() => process.exit(0)); }
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
