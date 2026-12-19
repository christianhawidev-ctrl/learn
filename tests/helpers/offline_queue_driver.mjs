// Offline queue unit tests (Phase 10) — pure logic, mocked storage/fetch.
// Run: node tests/helpers/offline_queue_driver.mjs   (exit 0 = all PASS)
// The queue file is a classic browser script (no ESM export); importing it
// attaches itself to globalThis.ELIMUVEXQueue in Node's ESM loader.
await import('../../aurascan/static/offline-queue.js');
const { makeQueue } = globalThis.ELIMUVEXQueue;

let checks = 0;
const fails = [];
function check(name, cond, detail = '') {
  checks += 1;
  if (cond) console.log(`  PASS ${name}`);
  else { fails.push(name); console.log(`  FAIL ${name}${detail ? ' :: ' + detail : ''}`); }
}

function memStorage() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
}

let t = 1000;
const q = makeQueue({ storage: memStorage(), now: () => (t += 1) });

// enqueue + dedupe
q.enqueue({ key: 'att:1:2:2026-12-18', method: 'POST', url: '/attendance', body: { status: 'present' }, meta: { label: 'Attendance' } });
q.enqueue({ key: 'att:1:2:2026-12-18', method: 'POST', url: '/attendance', body: { status: 'late' }, meta: { label: 'Attendance' } });
check('dedupe: same key replaces (no duplicate submissions)', q.pending().length === 1);
check('dedupe keeps newest body', q.pending()[0].body.status === 'late');

q.enqueue({ key: 'att:1:3:2026-12-18', method: 'POST', url: '/attendance', body: { status: 'absent' } });
check('distinct keys queue separately', q.pending().length === 2);

// flush: network error keeps item
let calls = 0;
let mode = 'network';
const doFetch = async (entry) => {
  calls += 1;
  if (mode === 'network') throw new TypeError('fetch failed');
  if (mode === 'ok') return { status: 200, json: async () => ({ ok: true }) };
  if (mode === 'conflict') return { status: 409, json: async () => ({ detail: 'changed by someone else' }) };
  if (mode === 'server') return { status: 503, json: async () => ({ detail: 'down' }) };
  return { status: 400, json: async () => ({ detail: 'bad' }) };
};

let res = await q.flush(doFetch);
check('network failure keeps items queued', res.kept >= 1 && q.pending().length === 2, JSON.stringify(res));
check('flush stops at first network failure (offline)', calls === 1, `calls=${calls}`);

// flush: success syncs and clears
mode = 'ok';
res = await q.flush(doFetch);
check('successful replay clears queue', res.synced === 2 && q.pending().length === 0, JSON.stringify(res));

// flush: server 4xx -> visible failed, not silently dropped
q.enqueue({ key: 'lp:abc', method: 'POST', url: '/lesson-plans', body: { subject: 'X' }, meta: { label: 'Lesson draft' } });
mode = 'conflict';
res = await q.flush(doFetch);
check('server rejection moves to FAILED (visible)', res.failed === 1 && q.failed().length === 1 && q.pending().length === 0, JSON.stringify(res));
check('failure records the server message', q.failed()[0].error === 'changed by someone else', q.failed()[0].error);

// 5xx stays queued (retry later)
q.enqueue({ key: 'att:9:9:d', method: 'POST', url: '/attendance', body: {} });
mode = 'server';
res = await q.flush(doFetch);
check('5xx server error stays queued for retry', res.kept === 1 && q.pending().length === 1, JSON.stringify(res));
q.discard('att:9:9:d');
check('discard removes a pending item', q.pending().length === 0);

// retryFailed moves back to pending and can succeed
mode = 'ok';
q.retryFailed('lp:abc');
check('retryFailed re-queues a failed item', q.failed().length === 0 && q.pending().length === 1);
res = await q.flush(doFetch);
check('retried item syncs successfully', res.synced === 1 && q.pending().length === 0 && q.failed().length === 0, JSON.stringify(res));

// discardFailed
q.enqueue({ key: 'lp:bad', method: 'POST', url: '/lesson-plans', body: {} });
mode = 'conflict';
await q.flush(doFetch);
q.discardFailed('lp:bad');
check('discardFailed removes a rejected item', q.failed().length === 0);

// validation
let threw = false;
try { q.enqueue({ key: '', method: 'POST', url: '/x' }); } catch { threw = true; }
check('enqueue validates required fields', threw);

console.log('');
if (fails.length) { console.log(`FAIL: ${fails.length}/${checks} offline queue checks failed`); process.exit(1); }
console.log(`PASS: ${checks} offline queue checks`);
process.exit(0);
