/*
 * AuraScan drop-in for an EXISTING Node.js app (Express, Connect, Koa via koa-connect, plain http + any session library).
 * Nothing in your app or database changes. You add:
 *   1. this file
 *   2. one line in your server:   app.use(require("./faceid-dropin")(require("./faceid-config")));
 *   3. one line on your login page:
 *      <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>
 *
 * Needs Node 18+ (built-in fetch) and a session (req.session), e.g. express-session / cookie-session.
 *
 * faceid-config.js example:
 *   module.exports = {
 *     faceidUrl: "https://faceid.myorg.ac.ke",
 *     secretKey: process.env.FACEID_SECRET_KEY,
 *     // Find YOUR user by the value the admin typed into AuraScan's "External ID" (read-only query)
 *     findUser: async (externalId) => (await db.query("SELECT * FROM users WHERE admission_no = ?", [externalId]))[0],
 *     // Sign in exactly like your password login: req.session key -> user field
 *     session: { userId: "id", role: "role" },
 *     afterLogin: "/dashboard",
 *     // Optional: "Enable face sign-in" on the profile page
 *     currentUser: async (req) => req.session.userId && (await db.query("SELECT * FROM users WHERE id = ?", [req.session.userId]))[0],
 *     matchField: "admission_no", nameField: "name", emailField: "email",
 *   };
 */
"use strict";

module.exports = function faceidDropIn(cfg) {
  const base = String(cfg.faceidUrl || "").replace(/\/+$/, "");
  const prefix = (cfg.prefix || "/faceid").replace(/\/+$/, "");
  if (!base || !cfg.secretKey || typeof cfg.findUser !== "function") {
    throw new Error("faceid-dropin: faceidUrl, secretKey and findUser are required");
  }

  async function api(method, path, body) {
    const r = await fetch(base + "/api/v1" + path, {
      method, headers: { "X-API-Key": cfg.secretKey, "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined,
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      const e = new Error((d.detail && (d.detail.message || d.detail)) || "AuraScan error " + r.status);
      e.status = r.status; throw e;
    }
    return d;
  }
  async function lookup(ext) {
    try {
      const p = (await api("GET", "/persons/lookup?identifier=" + encodeURIComponent(ext))).person;
      return p && String(p.external_id) === String(ext) ? p : null;
    } catch (e) { if (e.status === 404) return null; throw e; }
  }
  function send(res, status, data) {
    res.statusCode = status;
    res.setHeader("Content-Type", "application/json");
    res.setHeader("Cache-Control", "no-store");
    res.end(JSON.stringify(data));
  }
  async function readBody(req) {
    const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
    if (req.readableEnded || req.complete && req._body || (req.body && typeof req.body === "object" && Object.keys(req.body).length))
      return obj(req.body);                                              // already parsed (express.json / body-parser)
    const chunks = [];
    let size = 0;
    for await (const c of req) { size += c.length; if (size > 65536) return {}; chunks.push(c); }
    try { return obj(JSON.parse(Buffer.concat(chunks).toString() || "{}")); } catch { return {}; }
  }
  const regenerate = (req) => new Promise((ok) => (req.session && typeof req.session.regenerate === "function")
    ? req.session.regenerate(() => ok()) : ok());
  const save = (req) => new Promise((ok) => (req.session && typeof req.session.save === "function")
    ? req.session.save(() => ok()) : ok());

  async function login(req, res) {
    const { token } = await readBody(req);
    let r;
    try { r = await api("POST", "/token/verify", { token: String(token || "") }); }
    catch (e) { return send(res, 502, { error: "Could not reach the AuraScan server. Please use your password." }); }
    if (!r.valid) return send(res, 401, { error: `Face sign-in failed: ${r.reason || "not verified"}. Please try again.` });
    const ext = String((r.payload && r.payload.external_id) || "").trim();
    const user = ext ? await cfg.findUser(ext) : null;
    if (!user) return send(res, 403, { error: "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator." });
    if (!req.session) return send(res, 500, { error: "faceid-dropin: no req.session. Add your session middleware before it." });
    await regenerate(req);                                         // fresh session id after sign-in
    for (const [key, field] of Object.entries(cfg.session || {})) req.session[key] = user[field];
    Object.assign(req.session, cfg.sessionFixed || {});
    req.session.faceidLogin = { method: r.payload.method || "face", at: Date.now() };
    if (typeof cfg.onLogin === "function") await cfg.onLogin(req, user);
    await save(req);
    send(res, 200, { ok: true, redirect: cfg.afterLogin || "/" });
  }

  async function enable(req, res) {
    if (typeof cfg.currentUser !== "function") return send(res, 404, { error: "Self-service is not enabled" });
    const user = await cfg.currentUser(req);
    if (!user) return send(res, 401, { error: "Please sign in with your password first." });
    const ext = String(user[cfg.matchField || "id"]);                // from YOUR database, never from the browser
    try {
      const existing = await lookup(ext);
      if (req.method === "GET") return send(res, 200, { enabled: !!existing });
      if (req.method === "DELETE") {
        if (existing) await api("DELETE", "/persons/" + existing.id);
        return send(res, 200, { ok: true, message: "Face sign-in turned off and your face data deleted." });
      }
      const { challenge_id } = await readBody(req);
      if (!challenge_id) return send(res, 400, { error: "Missing face scan" });
      if (existing) await api("POST", `/persons/${existing.id}/faces`, { challenge_id });
      else await api("POST", "/signup", {
        challenge_id, external_id: ext, person_code: ext,
        name: String(user[cfg.nameField || "name"] || ext),
        email: String(user[cfg.emailField || "email"] || ""),
      });
      send(res, 200, { ok: true, message: "Face sign-in is now enabled for your account." });
    } catch (e) { send(res, e.status && e.status < 500 ? 400 : 502, { error: e.message }); }
  }

  return function faceidMiddleware(req, res, next) {
    const path = (req.originalUrl || req.url || "").split("?")[0];
    let handler = null;
    if (path === prefix + "/login" && req.method === "POST") handler = login;
    else if (path === prefix + "/enable" && ["GET", "POST", "DELETE"].includes(req.method)) handler = enable;
    if (!handler) return next ? next() : send(res, 404, { error: "Not found" });
    handler(req, res).catch((e) => send(res, 500, { error: "AuraScan drop-in error: " + e.message }));
  };
};
