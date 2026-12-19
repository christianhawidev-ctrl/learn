// Offline test driver for api/auth.js (ELIMUVEX Campus<->Learning identity v2).
// Mock School Hub (incl. GET /me session proof) + mock Supabase (GoTrue user,
// admin getUserById/generateLink, PostgREST profiles) on loopback; exercises
// the real handler: pairing (two-sided, confirmed email only) + bridge
// (linked accounts only, no auto-link).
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
const hubState = { meTokens: {}, consumeBody: null, consumeStatus: 200 };
const hub = http.createServer((req, res) => {
  let raw = '';
  req.on('data', (c) => (raw += c));
  req.on('end', () => {
    if (req.url === '/api/school-hub/me') {
      const tok = String(req.headers.authorization || '').replace(/^Bearer\s+/i, '');
      const ident = hubState.meTokens[tok];
      if (!ident) return json(res, 401, { detail: 'Please sign in to the school portal' });
      return json(res, 200, { user: ident, school: { id: ident.school_id, name: 'Mock School', slug: 'mock' } });
    }
    if (req.url === '/api/school-hub/identity/consume-grant') {
      const body = raw ? JSON.parse(raw) : {};
      if (body.grant === 'bad-grant') return json(res, 400, { detail: 'Invalid or expired sign-in link' });
      if (body.grant === 'rate-grant') return json(res, 429, { detail: 'Too many attempts' });
      return json(res, hubState.consumeStatus, hubState.consumeBody);
    }
    json(res, 404, { detail: 'not found' });
  });
});

// ---- mock Supabase ---------------------------------------------------------
const sbState = {
  usersById: {},           // id -> {id,email,email_confirmed_at}
  tokens: {},              // bearer token -> user object for auth.getUser
  generateLinkCalls: 0,
  profileFetches: 0,
};
const sb = http.createServer((req, res) => {
  let raw = '';
  req.on('data', (c) => (raw += c));
  req.on('end', () => {
    const u = new URL(req.url, 'http://x');
    // GET /auth/v1/user  (auth.getUser(token))
    if (u.pathname === '/auth/v1/user') {
      const tok = String(req.headers.authorization || '').replace(/^Bearer\s+/i, '');
      const user = sbState.tokens[tok];
      if (!user) return json(res, 401, { code: 401, msg: 'invalid token', error_description: 'invalid token' });
      return json(res, 200, user);
    }
    const mAdmin = u.pathname.match(/^\/auth\/v1\/admin\/users\/(.+)$/);
    if (mAdmin) {
      const user = sbState.usersById[mAdmin[1]];
      if (!user) return json(res, 404, { code: 404, msg: 'user not found' });
      return json(res, 200, { user });
    }
    if (u.pathname === '/auth/v1/admin/generate_link') {
      sbState.generateLinkCalls += 1;
      const body = raw ? JSON.parse(raw) : {};
      if (!body.email) return json(res, 400, { code: 400, msg: 'email required' });
      // Real GoTrue: hashed_token at TOP level; auth-js re-nests under properties.
      return json(res, 200, {
        action_link: `https://example.test/verify?token=for-${body.email}`,
        hashed_token: `hash-${body.email}`,
        redirect_to: body.redirect_to || null,
        verification_type: 'magiclink',
        email: body.email,
        created_at: new Date().toISOString(),
      });
    }
    if (u.pathname === '/rest/v1/profiles') {
      sbState.profileFetches += 1;
      return json(res, 200, []);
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

const LL_ID = '11111111-2222-3333-4444-555555555555';
const HUB_USER = { id: 7, school_id: 3, role: 'teacher', full_name: 'Tina Teacher', email: 'tina@mock.school' };
hubState.meTokens['hub-valid-token'] = HUB_USER;

sbState.tokens['tok-confirmed'] = { id: LL_ID, email: 'confirmed@mock.school', email_confirmed_at: '2026-01-01T00:00:00Z', aud: 'authenticated' };
sbState.tokens['tok-unconfirmed'] = { id: '22222222-3333-4444-5555-666666666666', email: 'pending@mock.school', email_confirmed_at: null, aud: 'authenticated' };
sbState.usersById[LL_ID] = { id: LL_ID, email: 'confirmed@mock.school', email_confirmed_at: '2026-01-01T00:00:00Z' };

function fakeReq(body, { ip = '8.8.8.8', auth } = {}) {
  const headers = { 'content-type': 'application/json', 'x-forwarded-for': ip };
  if (auth) headers.authorization = `Bearer ${auth}`;
  return { method: 'POST', headers, body, socket: { remoteAddress: ip } };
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

// ------------------------------------------------------------ pair-start ----
let r = await run(fakeReq({ action: 'pair-start' }));
check('pair-start without session -> 401', r.status === 401, JSON.stringify(r.body));

r = await run(fakeReq({ action: 'pair-start' }, { auth: 'tok-unconfirmed' }));
check('pair-start with UNCONFIRMED email -> 403 (directive: verified email ownership)',
  r.status === 403 && r.body?.needs_email_confirmation === true, JSON.stringify(r.body));

r = await run(fakeReq({ action: 'pair-start' }, { auth: 'tok-confirmed' }));
const code = r.body?.code || '';
check('pair-start with confirmed email -> 8-char code',
  r.status === 200 && /^[A-HJ-NP-Z2-9]{8}$/.test(code), JSON.stringify(r.body));
check('pair-start reports 5 minute expiry', r.body?.expires_in === 300);

// ----------------------------------------------------------- pair-accept ----
r = await run(fakeReq({ action: 'pair-accept', code: 'ZZZZZZZZ', hub_token: 'hub-valid-token' }));
check('pair-accept unknown code -> 400', r.status === 400, JSON.stringify(r.body));

r = await run(fakeReq({ action: 'pair-accept', code, hub_token: 'wrong-token' }));
check('pair-accept proves hub session via /me (bad token -> 401)', r.status === 401, JSON.stringify(r.body));

r = await run(fakeReq({ action: 'pair-accept', code, hub_token: 'hub-valid-token' }));
check('pair-accept valid code + valid hub session -> learning identity',
  r.status === 200 && r.body?.ok === true && r.body?.ll_user_id === LL_ID
  && r.body?.hub_user_id === 7 && r.body?.hub_school_id === 3, JSON.stringify(r.body));

r = await run(fakeReq({ action: 'pair-accept', code, hub_token: 'hub-valid-token' }));
check('pair code is single use', r.status === 400, JSON.stringify(r.body));

// ----------------------------------------------------------------- bridge ----
hubState.consumeBody = {
  identity: { user_id: 7, school_id: 3, username: 'tina', full_name: 'Tina Teacher', email: 'tina@mock.school', role: 'teacher', role_label: 'Teacher', school_name: 'Mock School' },
  linked_ll_user_id: LL_ID,
};
r = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }));
check('bridge (linked) returns token_hash', r.status === 200 && r.body?.token_hash === `hash-confirmed@mock.school`, JSON.stringify(r.body));

const genCallsBefore = sbState.generateLinkCalls;
const profileFetchesBefore = sbState.profileFetches;
hubState.consumeBody = {
  identity: { user_id: 8, school_id: 3, username: 'sam', full_name: 'Sam Student', email: 'sam@mock.school', role: 'student', role_label: 'Student', school_name: 'Mock School' },
  linked_ll_user_id: null,
};
r = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }));
check('bridge (unlinked) -> needs_link, NO auto-link',
  r.status === 200 && r.body?.needs_link === true && !r.body?.token_hash, JSON.stringify(r.body));
check('unlinked bridge never calls generateLink or profile lookup',
  sbState.generateLinkCalls === genCallsBefore && sbState.profileFetches === profileFetchesBefore,
  `gen=${sbState.generateLinkCalls} prof=${sbState.profileFetches}`);

r = await run(fakeReq({ action: 'bridge', grant: 'bad-grant' }));
check('hub rejection surfaces as 400', r.status === 400 && /expired|Invalid/i.test(r.body?.error || ''), JSON.stringify(r.body));

// ------------------------------------------------------------- edge cases ----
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

let last = null;
for (let i = 0; i < 11; i += 1) last = await run(fakeReq({ action: 'bridge', grant: 'good-grant' }, { ip: '5.5.5.5' }));
check('bridge rate limit on 11th attempt', last.status === 429, JSON.stringify(last.body));

const dumped = JSON.stringify(await run(fakeReq({ action: 'bridge', grant: 'bad-grant' })));
check('no service key in responses', !dumped.includes('sb_secret') && !dumped.includes('service_role'));

console.log('');
if (fails.length) { console.log(`FAIL: ${fails.length}/${checks} node identity checks failed`); process.exit(1); }
console.log(`PASS: ${checks} node identity checks`);
process.exit(0);
