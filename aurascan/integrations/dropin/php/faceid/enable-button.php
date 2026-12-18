<?php
/*
 * AuraScan drop-in kit (optional): "Enable face sign-in" for users who are already signed in.
 * Add ONE line to your profile / account page:   <?php include __DIR__ . '/faceid/enable-button.php'; ?>
 * Not needed if the administrator links everyone in the AuraScan dashboard.
 */
require_once __DIR__ . '/lib.php';
$__fc = faceid_cfg();
$__cfg = json_encode(['url' => rtrim($__fc['faceid_url'], '/'), 'key' => $__fc['public_key'], 'kit' => faceid_kit_url()],
    JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_SLASHES);
?>
<div id="faceid-enable" style="margin:14px 0;padding:14px;border:1px solid #ddd;border-radius:10px;font-family:inherit">
  <b>Face sign-in</b> <span id="faceid-state" style="color:#888"></span>
  <div style="margin-top:8px"><button type="button" id="faceid-on" style="padding:8px 14px;border:0;border-radius:8px;background:#4f46e5;color:#fff;cursor:pointer" disabled>Enable face sign-in</button>
  <button type="button" id="faceid-off" style="padding:8px 14px;border:1px solid #ccc;border-radius:8px;background:#fff;cursor:pointer;display:none">Turn off</button></div>
  <div id="faceid-emsg" style="font-size:14px;margin-top:8px"></div>
</div>
<script>
(function () {
  var C = <?= $__cfg ?>, $ = function (id) { return document.getElementById(id); }, fa = null;
  function say(t, ok) { $("faceid-emsg").style.color = ok ? "#15803d" : "#b91c1c"; $("faceid-emsg").textContent = t; }
  function state() {
    fetch(C.kit + "/enable.php", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (d) {
      $("faceid-state").textContent = d.enabled ? "(on)" : "(off)";
      $("faceid-on").textContent = d.enabled ? "Re-scan my face" : "Enable face sign-in";
      $("faceid-off").style.display = d.enabled ? "" : "none";
    });
  }
  var s = document.createElement("script"); s.src = C.url + "/static/faceauth.js";
  s.onload = function () { fa = new FaceAuth({ apiUrl: C.url, apiKey: C.key, appName: document.title }); $("faceid-on").disabled = false; };
  document.head.appendChild(s);
  $("faceid-on").onclick = async function () {
    try {
      var sc = await fa.scan({ title: "Set up face sign-in" });
      var r = await fetch(C.kit + "/enable.php", { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ challenge_id: sc.challenge_id }) });
      var d = await r.json(); say(d.message || d.error, r.ok); state();
    } catch (e) { if (e.code !== "cancelled") say(e.message); }
  };
  $("faceid-off").onclick = async function () {
    if (!confirm("Turn off face sign-in and delete your face data?")) return;
    var r = await fetch(C.kit + "/enable.php", { method: "DELETE", credentials: "same-origin" });
    var d = await r.json(); say(d.message || d.error, r.ok); state();
  };
  state();
})();
</script>
