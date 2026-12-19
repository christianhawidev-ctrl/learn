// ELIMUVEX cross-system sign-in bridge: POST /learnlive/api/auth { action: "bridge", grant }.
//
// The School Hub (ELIMUVEX Campus) issues a single-use, 2-minute signed grant
// to a signed-in school user; the browser carries it here as ?bridge=….
// This server redeems the grant against the hub over the internal address,
// resolves the matching ELIMUVEX Learning (Supabase) account by the link or
// by email equality, records the link (email must match — enforced hub-side),
// and returns a one-time magic-link token_hash the SPA exchanges with
// supabase.auth.verifyOtp for a normal session.
//
// Security: rate-limited per IP, no passwords stored or transmitted, no
// service key ever leaves the server, grants are single-use and expire in
// 2 minutes, and the link can only bind accounts that share the same email.
import supabase from './db-client.js';

const cors = (req, res) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');
  if (req.method === 'OPTIONS') { res.status(204).end(); return true; }
  return false;
};

const HUB = (process.env.AURASCAN_INTERNAL_URL || process.env.AURASCAN_URL || '').trim().replace(/\/+$/, '');

// In-memory sliding-window limit: IP -> [timestamps]. 10 bridge attempts / minute.
const hits = new Map();
function rateLimited(ip) {
  const now = Date.now();
  const list = (hits.get(ip) || []).filter((t) => now - t < 60000);
  if (list.length >= 10) { hits.set(ip, list); return true; }
  list.push(now);
  hits.set(ip, list);
  if (hits.size > 5000) hits.clear(); // bound memory
  return false;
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

async function findProfileByEmail(email) {
  for (const e of [...new Set([String(email || '').toLowerCase(), String(email || '')])]) {
    if (!e) continue;
    const { data } = await supabase.from('profiles').select('id,email,full_name').eq('email', e).maybeSingle();
    if (data) return data;
  }
  return null;
}

export default async function handler(req, res) {
  if (cors(req, res)) return;
  try {
    if (req.method !== 'POST') return res.status(405).json({ error: 'Method not allowed' });
    const b = req.body || {};
    if (b.action !== 'bridge') return res.status(400).json({ error: 'Unknown auth action' });

    const fwd = String(req.headers['x-forwarded-for'] || '').split(',')[0].trim();
    const ip = fwd || req.socket?.remoteAddress || 'unknown';
    if (rateLimited(ip)) return res.status(429).json({ error: 'Too many attempts — wait a minute' });

    const grant = String(b.grant || '');
    if (!grant) return res.status(400).json({ error: 'Missing sign-in link' });
    if (!HUB) return res.status(503).json({ error: 'School Hub address is not configured on this server' });

    const { status, data } = await hubPost('/identity/consume-grant', { grant });
    if (status !== 200 || !data?.identity) {
      return res.status(status === 429 ? 429 : 400).json({ error: data?.error || data?.detail || 'Invalid or expired sign-in link' });
    }

    const identity = data.identity;
    const hubEmail = String(identity.email || '').trim().toLowerCase();

    // 1) Already linked -> use that account's current email.
    // 2) Otherwise resolve by the hub account's email (same human, same email).
    let llEmail = '';
    if (data.linked_ll_user_id) {
      const { data: au, error } = await supabase.auth.admin.getUserById(data.linked_ll_user_id);
      if (!error && au?.user?.email) llEmail = au.user.email;
    }
    if (!llEmail && hubEmail) {
      const prof = await findProfileByEmail(hubEmail);
      if (prof) {
        llEmail = prof.email || hubEmail;
        // Record the link now (hub re-checks the email equality server-side).
        if (data.bind_token && String(prof.id)) {
          try {
            await hubPost('/identity/bind', {
              bind_token: data.bind_token,
              ll_user_id: prof.id,
              ll_email: llEmail,
            });
          } catch { /* best effort: sign-in still works without a stored link */ }
        }
      }
    }

    if (!llEmail) {
      return res.status(200).json({
        needs_account: true,
        email: hubEmail,
        identity: { full_name: identity.full_name, role_label: identity.role_label, school_name: identity.school_name },
      });
    }

    const { data: link, error } = await supabase.auth.admin.generateLink({ type: 'magiclink', email: llEmail });
    const tokenHash = link?.properties?.hashed_token;
    if (error || !tokenHash) return res.status(500).json({ error: 'Could not start the sign-in. Try your password instead.' });

    return res.status(200).json({
      token_hash: tokenHash,
      email: llEmail,
      identity: { full_name: identity.full_name, role_label: identity.role_label, school_name: identity.school_name },
    });
  } catch (err) {
    return res.status(500).json({ error: err?.message || 'Sign-in bridge failed' });
  }
}
