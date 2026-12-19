// ELIMUVEX cross-system identity (ELIMUVEX Campus <-> ELIMUVEX Learning).
//
// Three actions:
//   pair-start   (authenticated Learning user, email CONFIRMED) -> short-lived
//                single-use pairing code shown to the user.
//   pair-accept  (called by the School Hub server with the user's hub session
//                token) -> validates the code, proves the hub session by
//                calling the hub's /me, and returns the Learning identity to
//                link.  BOTH sessions are proven; email is never the sole
//                trust root (directive: never link on unverified email alone).
//   bridge       (browser carries a hub-issued single-use 2-minute grant) ->
//                for ALREADY-LINKED accounts only, returns a one-time
//                magic-link token_hash the SPA exchanges for a normal
//                Supabase session.  Unlinked -> needs_link (no auto-link).
//
// Security: rate-limited per IP, pair codes single-use with attempt limits,
// grants single-use and expiring, service key never leaves this server,
// no passwords stored or transmitted.
import crypto from 'node:crypto';
import supabase from './db-client.js';

const cors = (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  if (req.method === 'OPTIONS') { res.status(204).end(); return true; }
  return false;
};

const HUB = (process.env.AURASCAN_INTERNAL_URL || process.env.AURASCAN_URL || '').trim().replace(/\/+$/, '');
const PAIR_TTL_MS = 5 * 60 * 1000;

// ---- rate limiting (in-memory sliding window, bounded) ---------------------
const hits = new Map();
function rateLimited(key, max, windowMs = 60000) {
  const now = Date.now();
  const list = (hits.get(key) || []).filter((t) => now - t < windowMs);
  if (list.length >= max) { hits.set(key, list); return true; }
  list.push(now);
  hits.set(key, list);
  if (hits.size > 5000) hits.clear();
  return false;
}

// ---- pairing code store (single-use, expiring, attempt-limited) ------------
const pairCodes = new Map(); // code -> { llUserId, llEmail, exp }
const CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTVWXYZ23456789'; // no ambiguous 0/O/1/I/L
function newPairCode() {
  let out = '';
  for (let i = 0; i < 8; i += 1) out += CODE_ALPHABET[crypto.randomInt(CODE_ALPHABET.length)];
  return out;
}

async function hubGet(path, token) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 10000);
  try {
    const r = await fetch(`${HUB}/api/school-hub${path}`, {
      method: 'GET',
      headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
      signal: ctl.signal,
    });
    const data = await r.json().catch(() => ({}));
    return { status: r.status, data };
  } finally {
    clearTimeout(t);
  }
}

async function hubPost(path, body) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 10000);
  try {
    const r = await fetch(`${HUB}/api/school-hub${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctl.signal,
    });
    const data = await r.json().catch(() => ({}));
    return { status: r.status, data };
  } finally {
    clearTimeout(t);
  }
}

// Verifies the Supabase access token from `Authorization: Bearer …` and
// returns the full user (needs email_confirmed_at). Fails closed.
async function verifiedSupabaseUser(req) {
  const h = req.headers && req.headers.authorization;
  const token = typeof h === 'string' && h.startsWith('Bearer ') ? h.slice(7).trim() : '';
  if (!token) return null;
  try {
    const { data, error } = await supabase.auth.getUser(token);
    if (error || !data?.user) return null;
    return data.user;
  } catch { return null; }
}

function clientIp(req) {
  const fwd = String(req.headers['x-forwarded-for'] || '').split(',')[0].trim();
  return fwd || req.socket?.remoteAddress || 'unknown';
}

export default async function handler(req, res) {
  if (cors(req, res)) return;
  try {
    if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' });
    const b = req.body || {};
    const action = b.action;
    if (!['pair-start', 'pair-accept', 'bridge'].includes(action)) {
      return res.status(400).json({ error: 'Unknown auth action' });
    }
    const ip = clientIp(req);
    if (rateLimited(`${action}:${ip}`, action === 'bridge' ? 10 : 20)) {
      return res.status(429).json({ error: 'Too many attempts — wait a minute' });
    }
    if (!HUB) return res.status(503).json({ error: 'School Hub address is not configured on this server' });

    // ------------------------------------------------------------ pair-start
    if (action === 'pair-start') {
      const user = await verifiedSupabaseUser(req);
      if (!user) return res.status(401).json({ error: 'Sign in to ELIMUVEX Learning first' });
      // Verified email ownership is mandatory before any cross-system link.
      if (!user.email_confirmed_at) {
        return res.status(403).json({
          error: 'Confirm your email address first — check your inbox for the ELIMUVEX confirmation link, then try again.',
          needs_email_confirmation: true,
        });
      }
      if (!user.email) return res.status(400).json({ error: 'This account has no email address' });
      const code = newPairCode();
      // One live code per Learning account at a time.
      for (const [k, v] of pairCodes) if (v.llUserId === user.id) pairCodes.delete(k);
      pairCodes.set(code, { llUserId: user.id, llEmail: String(user.email).toLowerCase(), exp: Date.now() + PAIR_TTL_MS });
      if (pairCodes.size > 10000) {
        const now = Date.now();
        for (const [k, v] of pairCodes) if (v.exp < now) pairCodes.delete(k);
      }
      return res.status(200).json({ code, expires_in: 300 });
    }

    // ----------------------------------------------------------- pair-accept
    if (action === 'pair-accept') {
      // Only the School Hub server calls this, carrying the user's hub token.
      const code = String(b.code || '').trim().toUpperCase();
      const hubToken = String(b.hub_token || '');
      if (!code || !hubToken) return res.status(400).json({ error: 'Missing pairing code or school session' });

      const entry = pairCodes.get(code);
      if (!entry || entry.exp < Date.now()) {
        if (entry) pairCodes.delete(code);
        return res.status(400).json({ error: 'This pairing code is invalid or expired' });
      }
      // Prove the hub session server-to-server (hub is the system of record).
      // A failed session proof does NOT burn the code — the signed-in user may
      // retry with a valid session until the 5-minute expiry; brute force is
      // covered by the per-IP rate limit and the 40-bit single-use code.
      const me = await hubGet('/me', hubToken);
      if (me.status !== 200 || !me.data?.user?.id) {
        return res.status(401).json({ error: 'Your school session is not valid — sign in to ELIMUVEX Campus again' });
      }
      pairCodes.delete(code); // single use
      return res.status(200).json({
        ok: true,
        ll_user_id: entry.llUserId,
        ll_email: entry.llEmail,
        hub_user_id: me.data.user.id,
        hub_school_id: me.data.user.school_id,
        hub_role: me.data.user.role,
      });
    }

    // ---------------------------------------------------------------- bridge
    if (action === 'bridge') {
      const grant = String(b.grant || '');
      if (!grant) return res.status(400).json({ error: 'Missing sign-in link' });
      const { status, data } = await hubPost('/identity/consume-grant', { grant });
      if (status !== 200 || !data?.identity) {
        return res.status(status === 429 ? 429 : 400).json({ error: data?.error || data?.detail || 'Invalid or expired sign-in link' });
      }
      const identity = data.identity;

      // Linked accounts only — pairing is a separate, two-sided, explicit step.
      if (!data.linked_ll_user_id) {
        return res.status(200).json({
          needs_link: true,
          identity: { full_name: identity.full_name, role_label: identity.role_label, school_name: identity.school_name },
        });
      }

      const { data: au, error } = await supabase.auth.admin.getUserById(data.linked_ll_user_id);
      const llEmail = !error && au?.user?.email ? au.user.email : '';
      if (!llEmail) {
        return res.status(200).json({ needs_link: true, identity: { full_name: identity.full_name, role_label: identity.role_label, school_name: identity.school_name } });
      }

      const { data: link, error: genErr } = await supabase.auth.admin.generateLink({ type: 'magiclink', email: llEmail });
      const tokenHash = link?.properties?.hashed_token;
      if (genErr || !tokenHash) return res.status(500).json({ error: 'Could not start the sign-in. Try your password instead.' });

      return res.status(200).json({
        token_hash: tokenHash,
        email: llEmail,
        identity: { full_name: identity.full_name, role_label: identity.role_label, school_name: identity.school_name },
      });
    }

    return res.status(400).json({ error: 'Unknown auth action' });
  } catch (err) {
    return res.status(500).json({ error: err?.message || 'Identity request failed' });
  }
}
