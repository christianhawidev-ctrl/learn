// Offline test driver for api/auth.js (ELIMUVEX Campus->Learning bridge).
// Spins up a mock School Hub and a mock Supabase (GoTrue + PostgREST) on
// loopback, then exercises the real handler with fake req/res objects.
// Run: node tests/helpers/bridge_node_driver.mjs   (exit 0 = all PASS)
import http from 'node:http';

let checks = 0;
const fails = [];
function check(name, cond, detail = '') {
  checks += 1;
  if (cond) console.log(`  PASS ${name}`);
  else { fails.push(name); console.log(`  FAIL ${name}${detail ? ' :: ' + detail : ''}`); }
}
function listen(server) {
  return new Promise((resolve) => server.listen(0, '127.0.0.1', () => resolve(server.address().port)));
}
function json(res, code, obj) {
  res.writeHead(code, { 'content-type': 'application/json' });
  res.end(JSON.stringify(obj));
}

// ---- mock School Hub -------------------------------------------------------
const hubState = { binds: [], consume: { status: 200, body: null } };
const hub = http.createServer((req, res) => {
  let raw = '';
  req.on('data', (c) => (raw += c));
  req.on('end', () => {
    const body = raw ? JSON.parse(raw) : {};
    if (req.url === '/api/school-hub/identity/consume-grant') {
      if (body.grant === 'bad-grant') return json(res, 400, { detail: 'Invalid or expired sign-in link' });
      if (body.grant === 'rate-grant') return json(res, 429, { detail: 'Too many attempts' });
      return json(res, hubState.consume.status, hubState.consume.body);
    }
    if (req.url === '/api/school-hub/identity/bind') {
      hubState.binds.push(body);
      if (body.bind_token === 'mismatch') return json(res, 403, { detail: 'email mismatch' });
      return json(res, 200, { linked: true });
    }
    json(res, 404, { detail: 'not found' });
  });
});

// ---- mock Supabase (GoTrue admin + PostgREST profiles) ---------------------
const sbState = { users: {}, profiles: [], generateLinkCalls: 0 };
const sb = http.createServer((req, res) => {
  let raw = '';
  req.on('data', (c) => (raw += c));
  req.on('end', () => {
    const u = new URL(req.url, 'http://x');
    // GET /auth/v1/admin/users/<id>
    const mAdmin = u.pathname.match(/^\/auth\/v1\/admin\/users\/(.+)$/);
    if (mAdmin) {
      const user = sbState.users[mAdmin[1]];
      if (!user) return json(res, 404, { code: 404, msg: 'user not found' });
      return json(res, 200, { user });
    }
    // POST /auth/v1/admin/generate_link
    if (u.pathname === '/auth/v1/admin/generate_link') {
      sbState.generateLinkCalls += 1;
      const body = raw ? JSON.parse(raw) : {};
      if (!body.email) return json(res, 400, { code: 400, msg: 'email required' });
      // Real GoTrue returns hashed_token at the TOP level; auth-js' _generateLinkResponse
      // then re-nests it under data.properties (what api/auth.js and api/aurascan.js read).
      return json(res, 200, {
        action_link: `https://example.test/verify?token=for-${body.email}`,
        hashed_token: `hash-${body.email}`,
        redirect_to: body.redirect_to || null,
        verification_type: 'magiclink',
        email: body.email,
        created_at: new Date().toISOString(),
      });
    }
    // GET /rest/v1/profiles?select=...&email=eq.<v>   (maybeSingle, object accept)
    if (u.pathname === '/rest/v1/profiles') {
      const eq = (u.searchParams.get('email') || '').replace(/^eq\./, '');
      const row = sbState.profiles.find((p) => p.email.toLowerCase() === String(eq).toLowerCase());
      const wantsObject = String(req.headers.accept || '').includes('vnd.pgrst.object');
      if (wantsObject) {
        if (row) { res.writeHead(200, { 'content-type': 'application/vnd.pgrst.object+json' }); return res.end(JSON.stringify(row)); }
        return json(res, 406, { code: 'PGRST116', details: 'no rows', hint: null, message: 'JSON object requested, but no rows' });
      }
      return json(res, 200, row ? [row] : []);
    }
    json(res, 404, { code: 404, msg: `unmocked ${req.method} ${req.url}` });
  });
});

const hubPort = await listen(hub);
const sbPort = await listen(sb);
process.env.AURASCAN_INTERNAL_URL = `http://127.0.0.1:${hubPort}`;
process.env.NEXT_PUBLIC_SUPABASE_URL = `http://127.0.0.1:${sbPort}`;
process.env.SUPABASE_SERVICE_ROLE_KEY = 'sb_secret_test_driver_key_000';

const { default: handler } = await import('../../api/auth.js');

function fakeReq(body, ip = '9.9.9.9') {
  return { method: 'POST', headers: { 'content-type': 'application/json', 'x-forwarded-for': ip }, body, socket: { remoteAddress: ip } };
}
function run(req) {
  return new Promise((resolve) => {
    const out = { status: 0, body: null };
    const res = {
      setHeader() {},
      status(c) { out.status = c; return res; },
      json(o) { out.body = o; resolve(out); return res; },
      end() { resolve(out); return res; },
    };
    handler(req, res).catch((e) => resolve({ status: 500, body: { error: String(e) } }));
  });
}

const ID = '11111111-2222-3333-4444-555555555555';

// 1) linked account path: hub says linked, GoTrue resolves email -> OTP hash
hubState.consume.body = {
  identity: { user_id: 1, school_id: 1, username: 'admin', full_name: 'Admin One', email: 'linked@example.com', role: 'school_admin', role_label: 'School Administrator', school_name: 'Alpha' },
  linked_ll_user_id: ID,
  bind_token: 'bt-1',
};
sbState.users[ID] = { id: ID, email: 'linked@example.com' };
let r = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }));
check('linked path returns token_hash', r.status === 200 && r.body?.token_hash === 'hash-linked@example.com', JSON.stringify(r.body));
check('linked path does not need bind', hubState.binds.length === 0);

// 2) email-match path: no link yet -> resolve by email + record bind
hubState.consume.body = {
  identity: { user_id: 2, school_id: 1, username: 'jane', full_name: 'Jane Doe', email: 'jane@example.com', role: 'teacher', role_label: 'Teacher', school_name: 'Alpha' },
  linked_ll_user_id: null,
  bind_token: 'bt-2',
};
sbState.users = {};
sbState.profiles = [{ id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee', email: 'jane@example.com', full_name: 'Jane Doe' }];
r = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }));
check('email path returns token_hash', r.status === 200 && r.body?.token_hash === 'hash-jane@example.com', JSON.stringify(r.body));
check('email path recorded the bind with matching ids',
  hubState.binds.length === 1 && hubState.binds[0].ll_user_id === 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
  && hubState.binds[0].ll_email === 'jane@example.com' && hubState.binds[0].bind_token === 'bt-2',
  JSON.stringify(hubState.binds));

// 3) no matching Learning account -> needs_account
hubState.consume.body = {
  identity: { user_id: 3, school_id: 1, username: 'bob', full_name: 'Bob B', email: 'bob@example.com', role: 'student', role_label: 'Student', school_name: 'Alpha' },
  linked_ll_user_id: null,
  bind_token: 'bt-3',
};
sbState.profiles = [];
r = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }));
check('missing account reported as needs_account', r.status === 200 && r.body?.needs_account === true && r.body?.email === 'bob@example.com', JSON.stringify(r.body));

// 4) hub rejects the grant -> clean 400 (no stack leak)
r = await run(fakeReq({ action: 'bridge', grant: 'bad-grant' }));
check('hub rejection surfaces as 400', r.status === 400 && /expired|Invalid/i.test(r.body?.error || ''), JSON.stringify(r.body));

// 5) missing grant / unknown action / wrong method
r = await run(fakeReq({ action: 'bridge' }));
check('missing grant -> 400', r.status === 400);
r = await run(fakeReq({ action: 'nope' }));
check('unknown action -> 400', r.status === 400);
const wrongMethod = await new Promise((resolve) => {
  const out = { status: 0, body: null };
  const res = { setHeader() {}, status(c) { out.status = c; return res; }, json(o) { out.body = o; resolve(out); return res; }, end() { resolve(out); return res; } };
  handler({ method: 'GET', headers: {}, socket: { remoteAddress: 'x' } }, res).catch(() => resolve({ status: 500, body: {} }));
});
check('GET -> 405', wrongMethod.status === 405);

// 6) per-IP rate limit: 10 allowed, 11th -> 429 (fresh IP, good grants)
let last = null;
for (let i = 0; i < 11; i += 1) last = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }, '5.5.5.5'));
check('rate limit kicks in on 11th attempt', last.status === 429, JSON.stringify(last.body));

// 7) service key never leaves the server: responses contain no secret material
const dumped = JSON.stringify(await run(fakeReq({ action: 'bridge', grant: 'bad-grant' })));
check('no service key in responses', !dumped.includes('sb_secret') && !dumped.includes('service_role'));

console.log('');
if (fails.length) { console.log(`FAIL: ${fails.length}/${checks} node bridge checks failed`); process.exit(1); }
console.log(`PASS: ${checks} node bridge checks`);
process.exit(0);
