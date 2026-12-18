<?php
/*
 * AuraScan drop-in kit: the "Sign in with face" button. No need to edit.
 *
 * Add ONE line to your existing login page, under the login form:
 *   PHP page:   <?php include __DIR__ . '/faceid/button.php'; ?>
 *   HTML page:  <script src="/faceid/button.php"></script>
 */
require_once __DIR__ . '/lib.php';
$__fc = faceid_cfg();
$__cfg = json_encode([
    'url' => rtrim($__fc['faceid_url'], '/'),
    'key' => $__fc['public_key'],
    'kit' => faceid_kit_url(),
    'text' => $__fc['button_text'],
], JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_SLASHES);

$__js = <<<JS
(function () {
  var C = $__cfg;
  function el(tag, css, html) { var e = document.createElement(tag); if (css) e.style.cssText = css; if (html) e.innerHTML = html; return e; }
  function mount() {
    var box = document.getElementById("faceid-box");
    if (!box) {                                   // HTML page: place it right after the password form
      box = el("div"); box.id = "faceid-box";
      var pw = document.querySelector("input[type=password]"), form = pw && pw.form;
      if (form && form.parentNode) form.parentNode.insertBefore(box, form.nextSibling); else document.body.appendChild(box);
    }
    box.style.cssText = "margin:14px 0;text-align:center;font-family:inherit";
    box.appendChild(el("div", "color:#888;font-size:13px;margin:8px 0", "&mdash; or &mdash;"));
    var btn = el("button", "display:inline-flex;align-items:center;gap:8px;padding:10px 18px;border:0;border-radius:8px;background:#4f46e5;color:#fff;font-weight:600;font-size:15px;cursor:pointer");
    btn.type = "button"; btn.disabled = true; btn.textContent = "\u{1F642} " + C.text;
    var msg = el("div", "color:#b91c1c;font-size:14px;margin-top:8px");
    box.appendChild(btn); box.appendChild(msg);
    var fa = null;
    var s = document.createElement("script");
    s.src = C.url + "/static/faceauth.js";
    s.onload = function () { fa = new FaceAuth({ apiUrl: C.url, apiKey: C.key, appName: document.title }); btn.disabled = false; };
    s.onerror = function () { msg.textContent = "Face sign-in is unavailable right now. Please use your password."; };
    document.head.appendChild(s);
    btn.onclick = async function () {
      msg.textContent = "";
      try {
        var r = await fa.login({ method: "face", faceOnly: true });
        if (!r || !r.verified) return;
        var res = await fetch(C.kit + "/login.php", { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token: r.token }) });
        var d = await res.json().catch(function () { return {}; });
        if (res.ok && d.redirect) { location.href = d.redirect; } else { msg.textContent = d.error || "Face sign-in failed."; }
      } catch (e) { if (!e || e.code !== "cancelled") msg.textContent = (e && e.message) || "Face sign-in failed."; }
    };
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
JS;

if (realpath($_SERVER['SCRIPT_FILENAME'] ?? '') === realpath(__FILE__)) {   // loaded as <script src=".../button.php">
    header('Content-Type: application/javascript; charset=utf-8');
    echo $__js;
    return;
}
echo '<div id="faceid-box"></div><script>' . $__js . '</script>';
