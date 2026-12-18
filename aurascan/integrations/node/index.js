"use strict";
/**
 * AuraScan client for Node.js 18+ (Express, Next.js, NestJS, Fastify, Koa ...). No dependencies.
 *
 *   const { FaceId } = require("faceid-node");
 *   const faceid = new FaceId({
 *     url: "https://faceid.myorg.ac.ke",
 *     secretKey: process.env.FACEID_SECRET_KEY,        // sk_...   server only
 *     clientId: process.env.FACEID_CLIENT_ID,          // fid_...  single sign-on
 *     clientSecret: process.env.FACEID_CLIENT_SECRET,  // fsec_...
 *   });
 */
const crypto = require("crypto");

class FaceIdError extends Error {
  constructor(message, status = 0, data = {}) { super(message); this.status = status; this.data = data; }
}

const b64u = (buf) => Buffer.from(buf).toString("base64url");
const rand = (n) => b64u(crypto.randomBytes(n));

class FaceId {
  constructor({ url, secretKey, clientId, clientSecret, scopes = "openid profile email", timeoutMs = 15000 } = {}) {
    if (!url) throw new Error("FaceId: url is required");
    Object.assign(this, { url: url.replace(/\/+$/, ""), secretKey, clientId, clientSecret, scopes, timeoutMs });
    this._disc = null; this._jwks = null;
  }

  async _http(method, url, { body, headers = {} } = {}) {
    const r = await fetch(url, { method, headers: { Accept: "application/json", ...headers }, body, signal: AbortSignal.timeout(this.timeoutMs) });
    const text = await r.text();
    let data = {}; try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text }; }
    if (!r.ok) {
      const d = data.detail ?? data.error_description ?? data.error ?? text;
      throw new FaceIdError(typeof d === "object" ? d.message || JSON.stringify(d) : String(d), r.status, data);
    }
    return data;
  }

  _api(method, path, body) {
    if (!this.secretKey) throw new FaceIdError("FaceId: secretKey is not configured");
    return this._http(method, `${this.url}/api/v1${path}`, {
      body: body === undefined ? undefined : JSON.stringify(body),
      headers: { "Content-Type": "application/json", "X-API-Key": this.secretKey },
    });
  }

  /* ----------------------------- SDK flow & members ----------------------------- */
  /** Verify the one-time token from the browser SDK → { valid, payload: { sub, name, email, external_id, method } } */
  verifyToken(token, consume = true) { return this._api("POST", "/token/verify", { token, consume }); }
  /** Link a passed LIVE face scan (challenge_id from fa.scan() in the browser) to one of your users. */
  linkFace(challengeId, person) { return this._api("POST", "/signup", { ...person, challenge_id: challengeId }); }
  addFaces(personId, challengeId) { return this._api("POST", `/persons/${personId}/faces`, { challenge_id: challengeId }); }
  async lookup(identifier) {
    try { return (await this._api("GET", `/persons/lookup?identifier=${encodeURIComponent(identifier)}`)).person; }
    catch (e) { if (e.status === 404) return null; throw e; }
  }
  person(personId) { return this._api("GET", `/persons/${personId}`); }
  /** Identify people in a picture (data URL). The reason is stored in AuraScan's audit log. */
  searchImage(image, reason, topK = 5) { return this._api("POST", "/search", { image, reason, top_k: topK }); }
  setPassword(personId, password) { return this._api("PUT", `/persons/${personId}/password`, { password }); }
  deletePerson(personId) { return this._api("DELETE", `/persons/${personId}`); }
  health() { return this._http("GET", `${this.url}/api/v1/health`); }

  /* ----------------------------- Single sign-on (OIDC) ----------------------------- */
  async discovery() { return this._disc || (this._disc = await this._http("GET", `${this.url}/.well-known/openid-configuration`)); }

  /** → { url, state, nonce, codeVerifier }. Keep state, nonce and codeVerifier in the session. */
  async authorizationUrl(redirectUri, extra = {}) {
    const d = await this.discovery();
    const state = rand(32), nonce = rand(32), codeVerifier = rand(48);
    const challenge = b64u(crypto.createHash("sha256").update(codeVerifier).digest());
    const q = new URLSearchParams({ response_type: "code", client_id: this.clientId, redirect_uri: redirectUri, scope: this.scopes,
      state, nonce, code_challenge: challenge, code_challenge_method: "S256", ...extra });
    return { url: `${d.authorization_endpoint}?${q}`, state, nonce, codeVerifier };
  }

  /** Exchange the ?code= for tokens and return the VERIFIED id_token claims. */
  async exchangeCode(code, redirectUri, codeVerifier, nonce) {
    const d = await this.discovery();
    const basic = Buffer.from(`${encodeURIComponent(this.clientId)}:${encodeURIComponent(this.clientSecret || "")}`).toString("base64");
    const tok = await this._http("POST", d.token_endpoint, {
      body: new URLSearchParams({ grant_type: "authorization_code", code, redirect_uri: redirectUri, code_verifier: codeVerifier }).toString(),
      headers: { "Content-Type": "application/x-www-form-urlencoded", Authorization: `Basic ${basic}` },
    });
    return { claims: await this.verifyIdToken(tok.id_token, nonce), accessToken: tok.access_token, idToken: tok.id_token };
  }

  async verifyIdToken(jwt, nonce) {
    const [h, p, s] = String(jwt).split(".");
    if (!s) throw new FaceIdError("Malformed id_token");
    const head = JSON.parse(Buffer.from(h, "base64url")), claims = JSON.parse(Buffer.from(p, "base64url"));
    if (head.alg !== "RS256") throw new FaceIdError("Unexpected algorithm");
    const d = await this.discovery();
    const findKey = async (refresh) => {
      if (refresh || !this._jwks) this._jwks = await this._http("GET", d.jwks_uri);
      return this._jwks.keys.find((k) => k.kid === head.kid);
    };
    const jwk = (await findKey(false)) || (await findKey(true));
    if (!jwk) throw new FaceIdError("No matching signing key");
    const ok = crypto.verify("RSA-SHA256", Buffer.from(`${h}.${p}`), crypto.createPublicKey({ key: jwk, format: "jwk" }), Buffer.from(s, "base64url"));
    if (!ok) throw new FaceIdError("id_token signature is invalid");
    if (claims.iss !== d.issuer) throw new FaceIdError("id_token issuer mismatch");
    if (![].concat(claims.aud).includes(this.clientId)) throw new FaceIdError("id_token audience mismatch");
    if ((claims.exp || 0) < Date.now() / 1000 - 60) throw new FaceIdError("id_token expired");
    if (nonce !== undefined && claims.nonce !== nonce) throw new FaceIdError("id_token nonce mismatch");
    return claims;
  }
}

/**
 * Express helper: adds /auth/faceid/redirect, /auth/faceid/callback and /auth/faceid/token.
 * Requires express-session (or any req.session) and express.json().
 *
 *   faceIdExpress(app, faceid, {
 *     baseUrl: "https://portal.myschool.ac.ke",
 *     findUser: async (claims) => db.users.findOne({ id: claims.external_id }) || db.users.findOne({ email: claims.email }),
 *     onLogin: (req, user, claims) => { req.session.userId = user.id; },
 *   });
 */
function faceIdExpress(app, faceid, { baseUrl, prefix = "/auth/faceid", findUser, onLogin, successRedirect = "/", failureRedirect = "/login" }) {
  const redirectUri = `${baseUrl.replace(/\/+$/, "")}${prefix}/callback`;
  const fail = (res, msg) => res.redirect(`${failureRedirect}?error=${encodeURIComponent(msg)}`);

  app.get(`${prefix}/redirect`, async (req, res, next) => {
    try {
      const extra = req.query.step_up ? { acr_values: "face" } : {};
      const a = await faceid.authorizationUrl(redirectUri, extra);
      req.session.faceid = { state: a.state, nonce: a.nonce, codeVerifier: a.codeVerifier, stepUp: !!req.query.step_up };
      res.redirect(a.url);
    } catch (e) { next(e); }
  });

  app.get(`${prefix}/callback`, async (req, res) => {
    const saved = req.session.faceid || {}; delete req.session.faceid;
    if (req.query.error) return fail(res, req.query.error === "access_denied" ? "Sign-in was cancelled." : String(req.query.error_description || req.query.error));
    if (!saved.state || saved.state !== req.query.state) return fail(res, "Sign-in session expired. Please try again.");
    try {
      const { claims } = await faceid.exchangeCode(String(req.query.code), redirectUri, saved.codeVerifier, saved.nonce);
      if (saved.stepUp && !(claims.amr || []).includes("face")) return fail(res, "A live face scan is required.");
      const user = await findUser(claims);
      if (!user) return fail(res, "No account in this system is linked to your face.");
      await onLogin(req, user, claims);
      res.redirect(successRedirect);
    } catch (e) { fail(res, "Could not complete AuraScan sign-in."); }
  });

  app.post(`${prefix}/token`, async (req, res) => {
    try {
      const r = await faceid.verifyToken(String(req.body?.token || ""));
      if (!r.valid) return res.status(401).json({ message: r.reason });
      const m = r.payload.method || "";
      const claims = { ...r.payload, preferred_username: r.payload.username, amr: m.includes("face") ? (m.includes("password") ? ["pwd", "face"] : ["face"]) : ["pwd"] };
      const user = await findUser(claims);
      if (!user) return res.status(403).json({ message: "No account in this system is linked to your face." });
      await onLogin(req, user, claims);
      res.json({ ok: true, redirect: successRedirect });
    } catch (e) { res.status(502).json({ message: e.message }); }
  });
}

module.exports = { FaceId, FaceIdError, faceIdExpress };
