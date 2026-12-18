/*
 * AuraScan universal button: add face sign-in to ANY existing login page (PHP, Node, Python, .NET, Java, Ruby, Go, HTML...).
 *
 * Login page (one line, under the username/password form):
 *   <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>
 *
 * Profile page, optional "Enable face sign-in" for users who are already signed in:
 *   <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-enable="/faceid/enable"></script>
 *
 * Options (data-*):
 *   data-key      public key (pk_..., "face_only" mode recommended: your own form keeps handling passwords)
 *   data-login    YOUR server's drop-in endpoint that receives {token} and signs the person in
 *   data-enable   YOUR server's drop-in endpoint for linking a signed-in user's face (GET status, POST {challenge_id}, DELETE)
 *   data-text     button text (default "Sign in with face")
 *   data-target   CSS selector to put the button in (default: right after the form that has the password box)
 *   data-color    button / pop-up colour to match the site (default: the AuraScan gradient)
 *   data-theme    "dark" or "auto" for a dark scan pop-up (default light)
 *
 * The page talks to YOUR server only with same-origin requests. Common CSRF tokens (Laravel, Django,
 * Rails, Spring, ASP.NET) are sent automatically.
 */
(function () {
  "use strict";
  var me = document.currentScript || (function () { var s = document.getElementsByTagName("script"); return s[s.length - 1]; })();
  var ds = me.dataset || {};
  var FACEID = me.src.replace(/\/static\/faceid-button\.js.*$/, "");
  var KEY = ds.key || "";

  function el(tag, css, text) { var e = document.createElement(tag); if (css) e.style.cssText = css; if (text) e.textContent = text; return e; }
  function cookie(name) { var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)")); return m ? decodeURIComponent(m[1]) : ""; }
  function meta(name) { var m = document.querySelector('meta[name="' + name + '"]'); return m ? m.getAttribute("content") : ""; }
  function csrfHeaders() {
    var h = { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" };
    var t = meta("csrf-token");                                  // Laravel, Rails
    if (t) { h["X-CSRF-TOKEN"] = t; h["X-CSRF-Token"] = t; }
    var dj = cookie("csrftoken"); if (dj) h["X-CSRFToken"] = dj; // Django
    var xs = cookie("XSRF-TOKEN"); if (xs) h["X-XSRF-TOKEN"] = xs; // Laravel / Angular / Spring
    var sp = meta("_csrf"), sph = meta("_csrf_header"); if (sp && sph) h[sph] = sp; // Spring Security
    var av = document.querySelector('input[name="__RequestVerificationToken"]'); if (av) h["RequestVerificationToken"] = av.value; // ASP.NET
    return h;
  }
  function call(method, url, body) {
    return fetch(url, { method: method, credentials: "same-origin", headers: csrfHeaders(), body: body ? JSON.stringify(body) : undefined })
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { d.__ok = r.ok; return d; }); });
  }
  function placeholder() {
    var box = el("div", "margin:14px 0;text-align:center;font-family:inherit");
    var target = ds.target && document.querySelector(ds.target);
    if (target) { target.appendChild(box); return box; }
    var pw = document.querySelector("input[type=password]"), form = pw && pw.form;
    if (form && form.parentNode) form.parentNode.insertBefore(box, form.nextSibling);
    else me.parentNode.insertBefore(box, me.nextSibling);
    return box;
  }
  function loadSdk(cb, fail) {
    if (window.FaceAuth) return cb();
    var s = document.createElement("script");
    s.src = FACEID + "/static/faceauth.js";
    s.onload = cb; s.onerror = fail;
    document.head.appendChild(s);
  }
  var COLOR = ds.color || "";
  var BG = COLOR || "linear-gradient(135deg,#8b5cf6,#6366f1 45%,#06b6d4)";
  var BTN = "display:inline-flex;align-items:center;justify-content:center;gap:9px;padding:11px 20px;border:0;border-radius:12px;background:" + BG + ";color:#fff;font-weight:650;font-size:15px;cursor:pointer;box-shadow:0 8px 20px -8px rgba(99,102,241,.7);font-family:inherit;line-height:1.2";
  var ICO = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><circle cx="12" cy="10" r="3"/><path d="M7.5 17.5c1.2-2 2.7-2.8 4.5-2.8s3.3.8 4.5 2.8"/></svg>';

  function loginButton() {
    var box = placeholder();
    box.appendChild(el("div", "color:#888;font-size:13px;margin:8px 0", "\u2014 or \u2014"));
    var btn = el("button", BTN); btn.type = "button";
    btn.innerHTML = ICO; btn.appendChild(document.createTextNode(ds.text || "Sign in with face"));
    btn.type = "button"; btn.disabled = true;
    var msg = el("div", "color:#b91c1c;font-size:14px;margin-top:8px");
    box.appendChild(btn); box.appendChild(msg);
    var fa;
    loadSdk(function () { fa = new FaceAuth({ apiUrl: FACEID, apiKey: KEY, appName: document.title, color: COLOR || undefined, theme: ds.theme || "" }); btn.disabled = false; },
            function () { msg.textContent = "Face sign-in is unavailable right now. Please use your password."; });
    btn.onclick = function () {
      msg.textContent = "";
      fa.login({ method: "face", faceOnly: true }).then(function (r) {
        if (!r || !r.verified) return;
        return call("POST", ds.login, { token: r.token }).then(function (d) {
          if (d.__ok && d.redirect) location.href = d.redirect;
          else msg.textContent = d.error || d.message || "Face sign-in failed.";
        });
      }).catch(function (e) { if (!e || e.code !== "cancelled") msg.textContent = (e && e.message) || "Face sign-in failed."; });
    };
  }

  function enableButton() {
    var box = placeholder();
    box.style.cssText = "margin:14px 0;padding:14px;border:1px solid #ddd;border-radius:10px;font-family:inherit;text-align:left";
    var title = el("b", "", "Face sign-in "), state = el("span", "color:#888");
    var on = el("button", BTN.replace("padding:11px 20px", "padding:9px 15px"), "Enable face sign-in");
    var off = el("button", "padding:9px 15px;border:1px solid #d5dae6;border-radius:12px;background:#fff;color:#334155;font-weight:600;cursor:pointer;margin-left:6px;display:none;font-family:inherit", "Turn off");
    var msg = el("div", "font-size:14px;margin-top:8px");
    on.type = off.type = "button"; on.disabled = true;
    var row = el("div", "margin-top:8px"); row.appendChild(on); row.appendChild(off);
    box.appendChild(title); box.appendChild(state); box.appendChild(row); box.appendChild(msg);
    function say(t, ok) { msg.style.color = ok ? "#15803d" : "#b91c1c"; msg.textContent = t || ""; }
    function refresh() {
      call("GET", ds.enable).then(function (d) {
        state.textContent = d.enabled ? "(on)" : "(off)";
        on.textContent = d.enabled ? "Re-scan my face" : "Enable face sign-in";
        off.style.display = d.enabled ? "" : "none";
      });
    }
    var fa;
    loadSdk(function () { fa = new FaceAuth({ apiUrl: FACEID, apiKey: KEY, appName: document.title, color: COLOR || undefined, theme: ds.theme || "" }); on.disabled = false; },
            function () { say("AuraScan is unavailable right now."); });
    on.onclick = function () {
      fa.scan({ title: "Set up face sign-in" }).then(function (s) {
        return call("POST", ds.enable, { challenge_id: s.challenge_id }).then(function (d) { say(d.message || d.error, d.__ok); refresh(); });
      }).catch(function (e) { if (!e || e.code !== "cancelled") say(e && e.message); });
    };
    off.onclick = function () {
      if (!confirm("Turn off face sign-in and delete your face data?")) return;
      call("DELETE", ds.enable).then(function (d) { say(d.message || d.error, d.__ok); refresh(); });
    };
    refresh();
  }

  function start() { if (ds.enable) enableButton(); else if (ds.login) loginButton(); else console.error("faceid-button.js: add data-login or data-enable"); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
