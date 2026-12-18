/*!
 * FaceAuth SDK — live face-scan sign-up, face / password sign-in and member search
 * for any website. Works with the AuraScan server (/api/v1).
 *
 *   <script src="https://YOUR-SERVER/static/faceauth.js"></script>
 *   <script>
 *     const fa = new FaceAuth({ apiUrl: "https://YOUR-SERVER", apiKey: "pk_..." });
 *
 *     // SIGN-UP — always a LIVE face scan (uploaded pictures are refused).
 *     // Include `password` when your app's mode is face_or_password / face_and_password.
 *     const r = await fa.signup({ name, email, username, password, phone, metadata: {...} });
 *
 *     // SIGN-IN — the dialog follows your API key's sign-in mode automatically:
 *     //   face_only          → face scan only
 *     //   face_or_password   → user chooses: scan face  OR  username + password
 *     //   face_and_password  → username + password, then face scan
 *     const s = await fa.login();
 *     if (s.verified) sendToYourBackend(s.token);   // backend → POST /api/v1/token/verify
 *
 *     // MEMBER SEARCH — the only place a picture is used (needs secret key / admin)
 *     const photo = await fa.capture();             // camera snapshot or uploaded picture
 *   </script>
 *
 * Closing a dialog rejects the promise with err.code === "cancelled".
 */
(function (global) {
  "use strict";

  const CSS = `
  .fa-overlay{--fa-bg:#fff;--fa-text:#0b1220;--fa-muted:#667085;--fa-line:#e5e8f0;--fa-soft:#f4f6fb;position:fixed;inset:0;background:rgba(5,8,18,.6);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);display:flex;align-items:center;justify-content:center;z-index:2147483000;font-family:Inter,"Segoe UI Variable","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;padding:16px;animation:faIn .2s;-webkit-font-smoothing:antialiased}
  html[data-theme="dark"] .fa-overlay,.fa-overlay.fa-dark{--fa-bg:#0e1424;--fa-text:#e8ebf7;--fa-muted:#8a93ad;--fa-line:#1d2742;--fa-soft:#121a2e}
  @keyframes faIn{from{opacity:0}}
  @keyframes faPop{from{opacity:0;transform:translateY(14px) scale(.97)}}
  @keyframes faScan{0%{top:6%}50%{top:90%}100%{top:6%}}
  @keyframes faSpin{to{transform:rotate(360deg)}}
  .fa-card{background:var(--fa-bg);color:var(--fa-text);border:1px solid var(--fa-line);border-radius:24px;width:100%;max-width:440px;padding:22px;box-shadow:0 30px 80px -10px rgba(0,0,0,.5);position:relative;max-height:96vh;overflow:auto;animation:faPop .28s cubic-bezier(.2,.8,.2,1)}
  .fa-card::before{content:"";position:absolute;left:0;right:0;top:0;height:4px;background:var(--fa-grad);border-radius:24px 24px 0 0}
  .fa-card h3{margin:0 0 4px;font-size:20px;padding-right:36px;letter-spacing:-.02em;font-weight:800}
  .fa-card p.fa-sub{margin:0 0 16px;color:var(--fa-muted);font-size:13px}
  .fa-x{position:absolute;top:16px;right:16px;border:1px solid var(--fa-line);background:var(--fa-soft);width:34px;height:34px;border-radius:50%;cursor:pointer;font-size:14px;color:var(--fa-muted)}
  .fa-x:hover{color:#e5484d}
  .fa-stage{position:relative;aspect-ratio:3/4;max-height:52vh;width:100%;background:radial-gradient(circle at 50% 40%,#151d36,#05070f);border-radius:18px;overflow:hidden;display:flex;align-items:center;justify-content:center}
  .fa-stage video,.fa-stage img.fa-still{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
  .fa-stage video{transform:scaleX(-1)}
  .fa-stage::after{content:"";position:absolute;left:18%;right:18%;height:2px;top:6%;background:linear-gradient(90deg,transparent,#22d3ee,transparent);box-shadow:0 0 18px 3px rgba(34,211,238,.55);animation:faScan 2.6s ease-in-out infinite;pointer-events:none;opacity:.85}
  .fa-oval{position:absolute;width:64%;aspect-ratio:3/4;border-radius:50%;box-shadow:0 0 0 999px rgba(5,8,18,.5);border:3px solid rgba(255,255,255,.85);transition:border-color .2s,box-shadow .2s;pointer-events:none}
  .fa-oval.ok{border-color:#22c55e;box-shadow:0 0 0 999px rgba(5,8,18,.5),0 0 30px rgba(34,197,94,.55)}.fa-oval.bad{border-color:#f59e0b}
  .fa-msg{position:absolute;left:12px;right:12px;bottom:12px;text-align:center;background:rgba(5,8,18,.7);backdrop-filter:blur(8px);border:1px solid rgba(255,255,255,.1);color:#fff;padding:11px;border-radius:14px;font-weight:650;font-size:14px}
  .fa-arrow{position:absolute;top:42%;font-size:44px;color:#fff;text-shadow:0 2px 14px rgba(34,211,238,.8);display:none}
  .fa-ph{color:#94a3b8;text-align:center;padding:24px;font-size:14px;z-index:1}
  .fa-ph::before{content:"";display:block;width:30px;height:30px;margin:0 auto 12px;border-radius:50%;border:3px solid rgba(255,255,255,.15);border-top-color:#22d3ee;animation:faSpin .8s linear infinite}
  .fa-row{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}
  .fa-btn{flex:1;border:1px solid var(--fa-line);background:var(--fa-bg);color:var(--fa-text);padding:12px 14px;border-radius:13px;font-weight:700;cursor:pointer;font-size:14px;display:inline-flex;align-items:center;justify-content:center;gap:8px;white-space:nowrap;line-height:1.2;font-family:inherit;margin:0;transition:transform .12s,filter .2s,border-color .2s}
  .fa-btn:hover{border-color:var(--fa-color)}
  .fa-btn:active{transform:translateY(1px)}
  .fa-btn.fa-p{background:var(--fa-grad);border-color:transparent;color:#fff;box-shadow:0 8px 20px -8px var(--fa-color)}
  .fa-btn.fa-p:hover{filter:brightness(1.08)}
  .fa-btn:disabled{opacity:.5;cursor:not-allowed}
  .fa-big{flex-direction:column;padding:18px 12px;gap:6px;white-space:normal}
  .fa-big span{font-size:30px}.fa-big small{font-weight:500;color:var(--fa-muted);font-size:12px}
  .fa-big.fa-p small{color:rgba(255,255,255,.85)}
  .fa-field{display:block;margin-top:12px;font-size:12px;font-weight:700;color:var(--fa-muted)}
  .fa-field input{display:block;width:100%;box-sizing:border-box;margin-top:6px;padding:11px 12px;border:1px solid var(--fa-line);background:var(--fa-bg);color:var(--fa-text);border-radius:12px;font:inherit;font-size:14px;font-weight:400}
  .fa-field input:focus{outline:none;border-color:var(--fa-color);box-shadow:0 0 0 4px color-mix(in srgb,var(--fa-color) 25%,transparent)}
  .fa-link{background:none;border:none;color:var(--fa-color);font-weight:700;cursor:pointer;font-size:13px;padding:0;font-family:inherit}
  .fa-steps{display:flex;gap:6px;margin-top:14px}
  .fa-steps span{flex:1;height:6px;border-radius:99px;background:var(--fa-line);transition:background .3s}
  .fa-steps span.done{background:#22c55e}.fa-steps span.cur{background:var(--fa-grad)}
  .fa-alert{margin-top:12px;padding:11px 13px;border-radius:13px;font-size:13px;line-height:1.45}
  .fa-alert.err{background:rgba(229,72,77,.12);color:#e5484d}.fa-alert.ok{background:rgba(18,161,80,.12);color:#12a150}.fa-alert.warn{background:rgba(224,135,0,.13);color:#c27400}.fa-alert.info{background:color-mix(in srgb,var(--fa-color) 12%,transparent);color:var(--fa-text)}
  .fa-result{text-align:center;padding:18px 0 4px}
  .fa-result .fa-ico{width:76px;height:76px;border-radius:50%;margin:0 auto 12px;display:flex;align-items:center;justify-content:center;font-size:36px;color:#fff;animation:faPop .4s cubic-bezier(.2,1.4,.4,1)}
  .fa-or{display:flex;align-items:center;gap:10px;color:var(--fa-muted);font-size:12px;margin:14px 0 0}.fa-or::before,.fa-or::after{content:"";flex:1;height:1px;background:var(--fa-line)}
  .fa-foot{margin-top:14px;text-align:center;font-size:11px;color:var(--fa-muted)}
  `;

  function injectCSS() {
    if (document.getElementById("fa-sdk-css")) return;
    const s = document.createElement("style");
    s.id = "fa-sdk-css";
    s.textContent = CSS;
    document.head.appendChild(s);
  }
  const opts_grad = (c) => (String(c).toLowerCase() === "#6366f1" ? "linear-gradient(135deg,#8b5cf6,#6366f1 45%,#06b6d4)" : c);
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const cancelled = () => Object.assign(new Error("User cancelled"), { code: "cancelled" });
  const fileToDataURL = (f) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });

  class FaceAuth {
    /**
     * @param {object} opts
     * @param {string} [opts.apiUrl]    Server base URL (default: same origin)
     * @param {string} [opts.apiKey]    Public key (pk_...) — its sign-in mode is set in the admin dashboard
     * @param {string} [opts.authToken] Admin session token (dashboard use)
     * @param {string} [opts.color]     Brand colour
     * @param {string} [opts.appName]   Shown in dialogs
     */
    constructor(opts = {}) {
      this.apiUrl = (opts.apiUrl || "").replace(/\/$/, "");
      this.apiKey = opts.apiKey || "";
      this.authToken = opts.authToken || "";
      this.color = opts.color || "#6366f1";
      this.theme = opts.theme || "";   // "dark" forces the dark pop-up
      this.appName = opts.appName || "";
      this._cfg = null;
      injectCSS();
    }

    /* ------------------------------------------------------------------ API */
    async request(path, body, method) {
      const headers = { "Content-Type": "application/json" };
      if (this.apiKey) headers["X-API-Key"] = this.apiKey;
      if (this.authToken) { headers["X-Auth-Token"] = this.authToken; path += (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(this.authToken); }
      if (this.apiKey) path += (path.includes("?") ? "&" : "?") + "api_key=" + encodeURIComponent(this.apiKey);
      const r = await fetch(this.apiUrl + "/api/v1" + path, { method: method || (body ? "POST" : "GET"), headers, body: body ? JSON.stringify(body) : undefined });
      let data = null;
      try { data = await r.json(); } catch {}
      if (!r.ok) {
        const d = data && data.detail;
        const msg = typeof d === "string" ? d : d && d.message ? d.message : Array.isArray(d) ? d.map((x) => x.msg).join("; ") : r.statusText;
        throw Object.assign(new Error(msg), { status: r.status, data });
      }
      return data;
    }
    /** Sign-in rules for this API key: { login_mode, password_login, two_step, password_required_at_signup, ... } */
    async config() { return this._cfg || (this._cfg = await this.request("/config")); }
    /** Username/email + password sign-in without UI (for your own login form). Only works if the mode allows it. */
    passwordLogin(identifier, password) { return this.request("/login", { identifier, password }); }
    verifyToken(token, consume = true) { return this.request("/token/verify", { token, consume }); }
    searchImage(image, opts = {}) { return this.request("/search", { image, ...opts }); }

    /* ---------------------------------------------------------- UI plumbing */
    _dialog(title, sub) {
      const ov = document.createElement("div");
      ov.className = "fa-overlay";
      ov.style.setProperty("--fa-color", this.color);
      ov.style.setProperty("--fa-grad", opts_grad(this.color));
      if (this.theme === "dark" || (this.theme === "auto" && matchMedia("(prefers-color-scheme: dark)").matches)) ov.classList.add("fa-dark");
      ov.innerHTML = `<div class="fa-card" role="dialog" aria-modal="true"><button class="fa-x" aria-label="Close">✕</button>
        <h3 class="fa-title">${esc(title)}</h3><p class="fa-sub">${esc(sub)}</p><div class="fa-body"></div>
        <div class="fa-foot">🔒 Secured by AuraScan${this.appName ? " · " + esc(this.appName) : ""}</div></div>`;
      document.body.appendChild(ov);
      const ui = {
        ov, body: ov.querySelector(".fa-body"), stream: null, closed: false, onClose: null,
        head: (t, s) => { ov.querySelector(".fa-title").textContent = t; ov.querySelector(".fa-sub").textContent = s || ""; },
        stopCam: () => { if (ui.stream) { ui.stream.getTracks().forEach((t) => t.stop()); ui.stream = null; } },
        close: () => { if (ui.closed) return; ui.closed = true; ui.stopCam(); ov.remove(); },
      };
      ov.querySelector(".fa-x").onclick = () => { ui.close(); ui.onClose && ui.onClose(); };
      return ui;
    }
    async _camera(ui, video) {
      if (ui.stream) { video.srcObject = ui.stream; return video.play(); }
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error("Camera not available. A live face scan needs a camera and a secure (HTTPS) connection.");
      ui.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } }, audio: false });
      video.srcObject = ui.stream;
      await video.play();
    }
    _grab(video, maxW = 640, q = 0.85) {
      const w = video.videoWidth, h = video.videoHeight, sc = Math.min(1, maxW / w);
      const c = document.createElement("canvas");
      c.width = Math.round(w * sc); c.height = Math.round(h * sc);
      c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
      return c.toDataURL("image/jpeg", q);
    }
    _result(ui, ok, title, text, btn = "Continue") {
      return new Promise((res) => {
        ui.body.innerHTML = `<div class="fa-result"><div class="fa-ico" style="background:${ok ? "#22c55e" : "#ef4444"}">${ok ? "✓" : "✕"}</div><h3>${esc(title)}</h3><p class="fa-sub">${esc(text)}</p></div><div class="fa-row"><button class="fa-btn fa-p">${esc(btn)}</button></div>`;
        ui.body.querySelector(".fa-p").onclick = () => res();
      });
    }

    /* ======================================================= LIVE FACE SCAN */
    /**
     * Runs the live scan inside a dialog. Resolves with { challenge_id, preview } once the
     * person has looked straight, turned their head both ways and looked straight again.
     */
    _scan(ui) {
      return new Promise((resolve, reject) => {
        const run = async () => {
          ui.body.innerHTML = `<div class="fa-stage"><div class="fa-ph">Starting camera…</div><video playsinline muted></video><div class="fa-oval"></div><div class="fa-arrow" style="left:8px">◀</div><div class="fa-arrow" style="right:8px">▶</div><div class="fa-msg">Preparing…</div></div><div class="fa-steps"></div><div class="fa-err"></div>`;
          const $ = (s) => ui.body.querySelector(s);
          const video = $("video"), msg = $(".fa-msg"), oval = $(".fa-oval");
          try { await this._camera(ui, video); }
          catch (e) { $(".fa-ph").innerHTML = "📷 " + esc(e.message.includes("ermission") ? "Camera permission was denied. Allow camera access to continue." : e.message); msg.style.display = "none"; oval.style.display = "none"; return; }
          $(".fa-ph") && $(".fa-ph").remove();
          const ch = await this.request("/scan/start", {});
          $(".fa-steps").innerHTML = ch.steps.map(() => "<span></span>").join("");
          const arrows = ui.body.querySelectorAll(".fa-arrow");
          const paint = (idx, instr) => {
            ui.body.querySelectorAll(".fa-steps span").forEach((s, i) => (s.className = i < idx ? "done" : i === idx ? "cur" : ""));
            const turn = /LEFT/.test(instr) ? 0 : /RIGHT/.test(instr) ? 1 : -1;  // on-screen arrows (preview is mirrored)
            arrows.forEach((a, i) => (a.style.display = i === turn ? "block" : "none"));
          };
          paint(0, ch.steps[0].instruction); msg.textContent = ch.steps[0].instruction;
          const deadline = Date.now() + ch.expires_in * 1000 - 3000;
          let preview = null;
          while (!ui.closed && Date.now() < deadline) {
            if (video.readyState >= 2) {
              const frame = this._grab(video, 480, 0.8);
              const r = await this.request("/scan/frame", { challenge_id: ch.challenge_id, image: frame });
              if (r.step_index === 1 && !preview) preview = frame;
              paint(r.step_index, r.instruction || "");
              const warn = r.message && r.message !== "✓";
              oval.className = "fa-oval " + (warn ? "bad" : "ok");
              msg.textContent = warn ? r.message : r.instruction;
              if (r.passed) { msg.textContent = "✓ Live face confirmed"; arrows.forEach((a) => (a.style.display = "none")); await sleep(400); return resolve({ challenge_id: ch.challenge_id, preview: preview || frame }); }
            }
            await sleep(160);
          }
          if (ui.closed) return;
          $(".fa-err").innerHTML = `<div class="fa-alert warn">Time's up. <button class="fa-link fa-retry">Try again</button></div>`;
          $(".fa-retry").onclick = () => run().catch(fail);
        };
        const fail = (e) => { if (!ui.closed) reject(e); };
        ui.onClose = () => reject(cancelled());
        run().catch(fail);
      });
    }

    /** Standalone live scan (e.g. admin enrolment). Resolves { challenge_id, preview }. */
    async scan(opt = {}) {
      const ui = this._dialog(opt.title || "Live face scan", opt.subtitle || "Follow the instructions on screen. Photos cannot be used.");
      try { const r = await this._scan(ui); ui.close(); return r; }
      catch (e) { ui.close(); throw e; }
    }

    /* ============================================================= SIGN-UP */
    /**
     * Registers a new member with a LIVE face scan.
     * @param {object} fields name (required), email, username, password, phone, external_id, person_code, role, group_name, metadata
     * @returns {Promise<{ok, person, token, faces_added}>}
     */
    async signup(fields = {}, opt = {}) {
      if (!fields.name) throw new Error("FaceAuth.signup: 'name' is required");
      const cfg = await this.config();
      if (cfg.password_required_at_signup && !fields.password)
        throw Object.assign(new Error("A password is required for this application (sign-in mode: " + cfg.login_mode_label + ")"), { code: "password_required" });
      const ui = this._dialog(opt.title || "Scan your face to register", opt.subtitle || "A live scan is required. Uploaded photos are not accepted.");
      try {
        ui.body.innerHTML = `<div class="fa-alert info">You'll be asked to <b>look straight</b>, <b>turn your head left and right</b>, then <b>look straight</b> again. This proves you're a real person, not a photo.</div>
          <ul style="font-size:13px;color:#475569;line-height:1.8;padding-left:18px;margin:12px 0 0"><li>Good, even lighting on your face</li><li>Remove sunglasses, hats or masks</li><li>Only you in the camera view</li></ul>
          <div class="fa-row"><button class="fa-btn fa-p fa-go">📷 Start face scan</button></div>`;
        await new Promise((res, rej) => { ui.body.querySelector(".fa-go").onclick = res; ui.onClose = () => rej(cancelled()); });
        for (;;) {
          const scan = await this._scan(ui);
          ui.body.innerHTML = `<div class="fa-result"><h3>Creating your account…</h3></div>`;
          try {
            const res = await this.request("/signup", { ...fields, challenge_id: scan.challenge_id });
            ui.stopCam();
            await this._result(ui, true, "You're registered!", `${res.person.name}, your face is set up for sign-in.`);
            ui.close();
            return res;
          } catch (e) {
            if (e.status === 409 || e.status === 400) {
              ui.stopCam();
              await this._result(ui, false, "Can't complete sign-up", e.message, "Close");
              ui.close(); throw e;
            }
            ui.body.innerHTML = `<div class="fa-alert err">${esc(e.message)}</div><div class="fa-row"><button class="fa-btn fa-p fa-go">Scan again</button></div>`;
            await new Promise((res, rej) => { ui.body.querySelector(".fa-go").onclick = res; ui.onClose = () => rej(cancelled()); });
          }
        }
      } catch (e) { ui.close(); throw e; }
    }

    /* ============================================================== SIGN-IN */
    /**
     * Sign-in dialog. Adapts to the API key's mode.
     * @param {object} [opt] { identifier, password, method: "face"|"password" (face_or_password only), title,
     *                          faceOnly: true = never offer AuraScan's own password (your page has its own form) }
     * @returns {Promise<{verified, method, person, token, expires_in}>}
     */
    async login(opt = {}) {
      const cfg = await this.config();
      const mode = cfg.login_mode;
      const ui = this._dialog(opt.title || "Sign in", this.appName ? `to ${this.appName}` : "");
      const done = async (res) => {
        ui.stopCam();
        await this._result(ui, true, `Welcome, ${res.person.name.split(" ")[0]}!`, res.method === "password" ? "Signed in with password." : `Identity verified by live face scan${res.score ? " (" + Math.round(res.score * 100) + "% match)" : ""}.`);
        ui.close(); return res;
      };
      const wait = (sel) => new Promise((res, rej) => { ui.onClose = () => rej(cancelled()); ui.body.querySelector(sel).onclick = res; });

      const faceStep = async (extra = {}) => {
        for (;;) {
          ui.head(extra.pending_token ? "Step 2 of 2 · Face scan" : "Sign in with your face", "Follow the instructions on screen");
          const scan = await this._scan(ui);
          ui.body.innerHTML = `<div class="fa-result"><h3>Verifying…</h3></div>`;
          const res = await this.request("/login", { ...extra, challenge_id: scan.challenge_id });
          if (res.verified) return res;
          if (extra.pending_token) {  // pending token is single-use: restart from password
            ui.stopCam();
            ui.body.innerHTML = `<div class="fa-alert err">${esc(res.reason || "Face does not match")}</div><div class="fa-row"><button class="fa-btn fa-p fa-again">Start again</button></div>`;
            await wait(".fa-again");
            return null;
          }
          ui.body.innerHTML = `<div class="fa-result"><div class="fa-ico" style="background:#ef4444">✕</div><h3>Not recognised</h3><p class="fa-sub">${esc(res.reason || "")}</p></div><div class="fa-row">${mode === "face_or_password" && !opt.faceOnly ? '<button class="fa-btn fa-pw">Use password</button>' : ""}<button class="fa-btn fa-p fa-again">Try again</button></div>`;
          const choice = await new Promise((r2, rj) => {
            ui.onClose = () => rj(cancelled());
            ui.body.querySelector(".fa-again").onclick = () => r2("again");
            const pw = ui.body.querySelector(".fa-pw"); if (pw) pw.onclick = () => r2("pw");
          });
          if (choice === "pw") { ui.stopCam(); return "pw"; }
        }
      };

      const pwForm = (title, sub, cta, alt, err) => new Promise((resolve, reject) => {
        ui.head(title, sub);
        ui.body.innerHTML = `<form class="fa-pwf"><label class="fa-field">Username or email<input name="id" autocomplete="username" required value="${esc(opt.identifier || "")}"></label>
          <label class="fa-field">Password<input name="pw" type="password" autocomplete="current-password" required></label>
          <div class="fa-err">${err ? `<div class="fa-alert err">${esc(err)}</div>` : ""}</div><div class="fa-row"><button class="fa-btn fa-p" type="submit">${esc(cta)}</button></div></form>
          ${alt ? `<div class="fa-or">or</div><div class="fa-row"><button class="fa-btn fa-alt">🙂 ${esc(alt)}</button></div>` : ""}`;
        const f = ui.body.querySelector(".fa-pwf");
        ui.onClose = () => reject(cancelled());
        f.onsubmit = (e) => { e.preventDefault(); opt.identifier = f.id.value.trim(); resolve({ identifier: f.id.value.trim(), password: f.pw.value }); };
        if (alt) ui.body.querySelector(".fa-alt").onclick = () => resolve("face");
        setTimeout(() => (opt.identifier ? f.pw : f.id).focus(), 50);
      });

      try {
        /* ---------- face only ---------- */
        if (mode === "face_only") {
          for (;;) { const r = await faceStep({ identifier: opt.identifier }); if (r && r !== "pw") return await done(r); }
        }
        /* ---------- face + password (2-step) ---------- */
        if (mode === "face_and_password") {
          let preset = opt.identifier && opt.password ? { identifier: opt.identifier, password: opt.password } : null, err = "";
          for (;;) {
            const cred = preset || await pwForm("Step 1 of 2 · Password", "Then you'll scan your face", "Continue", null, err);
            preset = null; err = "";
            const r1 = await this.request("/login", { identifier: cred.identifier, password: cred.password });
            if (!r1.pending_token) { err = r1.reason || "Sign-in failed"; continue; }
            const r2 = await faceStep({ pending_token: r1.pending_token });
            if (r2 && r2.verified) return await done(r2);
          }
        }
        /* ---------- face OR password ---------- */
        let method = opt.method, err = "";
        if (opt.identifier && opt.password) {
          const r = await this.request("/login", { identifier: opt.identifier, password: opt.password });
          if (r.verified) return await done(r);
          method = "password"; err = r.reason || "";
        }
        for (;;) {
          if (!method) {
            ui.head("Sign in", "Choose how you want to sign in");
            ui.body.innerHTML = `<div class="fa-row"><button class="fa-btn fa-big fa-p fa-f"><span>🙂</span>Scan my face<small>Fast and password-free</small></button><button class="fa-btn fa-big fa-pw"><span>🔑</span>Username & password<small>Use your password</small></button></div>`;
            method = await new Promise((r, rj) => { ui.onClose = () => rj(cancelled()); ui.body.querySelector(".fa-f").onclick = () => r("face"); ui.body.querySelector(".fa-pw").onclick = () => r("password"); });
          }
          if (method === "face") {
            const r = await faceStep({ identifier: opt.identifier });
            if (r === "pw") { method = "password"; continue; }
            if (r && r.verified) return await done(r);
          } else {
            const cred = await pwForm("Sign in with password", "", "Sign in", "Scan my face instead", err);
            err = "";
            if (cred === "face") { method = "face"; continue; }
            const r = await this.request("/login", { identifier: cred.identifier, password: cred.password });
            if (r.verified) return await done(r);
            err = r.reason || "Sign-in failed";
          }
        }
      } catch (e) {
        if (e.code !== "cancelled" && !ui.closed) { ui.stopCam(); await this._result(ui, false, "Sign-in error", e.message, "Close"); }
        ui.close(); throw e;
      }
    }

    /* ======================================== CAPTURE (member search only) */
    /** Camera snapshot OR uploaded picture as a data URL — for SEARCHING member information only. */
    capture(opt = {}) {
      return new Promise((resolve, reject) => {
        const ui = this._dialog(opt.title || "Find a member", opt.subtitle || "Take a snapshot or upload a picture to look up the member's information.");
        ui.onClose = () => reject(cancelled());
        ui.body.innerHTML = `<div class="fa-stage"><div class="fa-ph">Starting camera…</div><video playsinline muted></video><div class="fa-oval"></div></div>
          <div class="fa-row"><button class="fa-btn fa-p fa-snap" disabled>📸 Snapshot</button><label class="fa-btn">🖼 Upload picture<input type="file" accept="image/*" hidden></label></div>`;
        const $ = (s) => ui.body.querySelector(s);
        const video = $("video");
        this._camera(ui, video).then(() => { $(".fa-ph").remove(); $(".fa-snap").disabled = false; })
          .catch((e) => { $(".fa-ph").textContent = "📷 " + e.message + " You can still upload a picture."; $(".fa-oval").style.display = "none"; });
        $(".fa-snap").onclick = () => { const d = this._grab(video, 960, 0.9); ui.close(); resolve(d); };
        $("input[type=file]").onchange = async (e) => { const f = e.target.files[0]; if (!f) return; const d = await fileToDataURL(f); ui.close(); resolve(d); };
      });
    }

    /** Capture + search (needs a SECRET key or admin token — trusted devices only). */
    async search(opt = {}) {
      const image = await this.capture(opt);
      const res = await this.searchImage(image, { top_k: opt.top_k || 5, all_faces: !!opt.all_faces, reason: opt.reason || "" });
      return { ...res, image };
    }
  }

  global.FaceAuth = FaceAuth;
})(typeof window !== "undefined" ? window : this);
