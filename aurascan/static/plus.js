/* AuraScan Plus: extra pages. Loaded after app.js; reuses its helpers (api, esc, toast, openModal, img, S, pages, route...). */
"use strict";
const isAdmin = () => S.user && S.user.role === "admin";
const isStaff = () => S.user && S.user.role !== "viewer";
const onPage = (name) => (location.hash.slice(1) || "dashboard").split("?")[0] === name;
const later = (fn, ms) => S.timers.push(setTimeout(fn, ms));
const tabsBar = (tabs, cur) => `<div class="tabs" role="tablist">${tabs.map(([k, v]) => `<button data-ptab="${k}" class="${k === cur ? "on" : ""}">${v}</button>`).join("")}</div>`;
const yes = (b) => (b ? `<span class="badge b-green">Yes</span>` : `<span class="badge b-gray">No</span>`);

Object.assign(BADGES, {
  door_open: ["b-green", "Door opened"], door_error: ["b-red", "Door error"], rollcall: ["b-red", "Roll call"],
  passage: ["b-blue", "Passage"], back_in: ["b-green", "Back in"],
});

const CP_KINDS = {
  gate: ["🚪", "Gate / entrance"], classroom: ["🏫", "Classroom"], bus: ["🚌", "School bus / van"], dining: ["🍽", "Dining hall"],
  library: ["📚", "Library"], exam: ["📝", "Exam room"], assembly: ["🆘", "Emergency assembly point"], office: ["🏢", "Office / room"], other: ["📍", "Other"],
};
const DIRS = { both: "In and out (first = in, later = out)", in: "Entry only (never checks out)", out: "Exit only (always checks out)" };
let CP_CACHE = [];
async function loadCheckpoints() { try { CP_CACHE = await api("/api/checkpoints"); } catch { CP_CACHE = []; } return CP_CACHE; }
const cpOptions = (sel, blank = "— none —") => `<option value="">${blank}</option>` + CP_CACHE.map((c) => `<option ${c.name === sel ? "selected" : ""}>${esc(c.name)}</option>`).join("");

/* =====================================================================
   CAMERAS & CHECK-POINTS
   ===================================================================== */
async function pageCameras(el) {
  const cur = (location.hash.split("?")[1] || "").replace("tab=", "") || "cams";
  el.innerHTML = `
  <div class="page-head"><div><h1>Cameras & Check-points</h1><p class="muted">Connect CCTV / IP cameras that run all day without a browser, and name each place a camera watches.</p></div></div>
  ${tabsBar([["cams", "📹 CCTV / IP cameras"], ["cps", "📍 Check-points"], ["pass", "🚶 Movement log"]], cur)}
  <div id="ptab"></div>`;
  const show = (k) => {
    $$("[data-ptab]").forEach((b) => b.classList.toggle("on", b.dataset.ptab === k));
    history.replaceState(null, "", "#cameras?tab=" + k);
    S.timers.forEach(clearTimeout); S.timers = [];
    ({ cams: tabCams, cps: tabCheckpoints, pass: tabPassages }[k] || tabCams)($("#ptab"));
  };
  $$("[data-ptab]").forEach((b) => (b.onclick = () => show(b.dataset.ptab)));
  await loadCheckpoints();
  show(cur);
}

const CAM_ST = { live: ["b-green", "Live"], offline: ["b-red", "Offline"], reconnecting: ["b-amber", "Reconnecting"], starting: ["b-blue", "Connecting…"], disabled: ["b-gray", "Turned off"], stopped: ["b-gray", "Stopped"] };
async function tabCams(el) {
  el.innerHTML = `
  <div class="card" style="margin-bottom:16px"><div style="display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap">
    <div><h2 style="margin:0">Server cameras</h2><p class="small muted" style="margin:4px 0 0">Hikvision, Dahua, Uniview, any ONVIF/RTSP CCTV camera, a phone running an IP-camera app, or a USB webcam on this computer. Same recognition and anti-spoofing as the Live page.</p></div>
    ${isAdmin() ? `<button class="btn primary" id="cam-add">+ Add camera</button>` : ""}</div></div>
  <div id="cam-grid" class="grid" style="grid-template-columns:repeat(auto-fill,minmax(320px,1fr))"><div class="spinner"></div></div>`;
  if ($("#cam-add")) $("#cam-add").onclick = () => cameraModal(null, load);
  let cams = [];
  const card = (c) => {
    const st = c.stale && c.status === "live" ? ["b-amber", "No new frames"] : CAM_ST[c.status] || ["b-gray", c.status];
    return `<div class="card" style="padding:0;overflow:hidden">
      <div style="aspect-ratio:16/9;background:#0b1220;position:relative;display:flex;align-items:center;justify-content:center">
        ${c.status === "live" ? `<img data-prev="${c.id}" src="${img(`/api/cameras/${c.id}/preview.jpg`)}&t=${Date.now()}" style="width:100%;height:100%;object-fit:contain" onerror="this.style.opacity=.2">` : `<div class="muted small" style="color:#94a3b8;padding:20px;text-align:center">${esc(c.error || (c.enabled ? "Connecting…" : "Camera turned off"))}</div>`}
        <span class="badge ${st[0]}" style="position:absolute;left:10px;top:10px">${st[1]}</span>
        ${c.status === "live" ? `<span class="badge b-gray" style="position:absolute;right:10px;top:10px">${c.proc_fps} fps · ${c.faces} face${c.faces === 1 ? "" : "s"}</span>` : ""}
      </div>
      <div style="padding:14px 16px">
        <div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><b>${esc(c.name)}</b>
          ${isAdmin() ? `<div style="display:flex;gap:6px"><button class="btn small" data-cedit="${c.id}">Edit</button><button class="btn small danger" data-cdel="${c.id}">✕</button></div>` : ""}</div>
        <div class="small muted" style="margin-top:3px">📍 ${esc(c.checkpoint || c.name)} · <span style="word-break:break-all">${esc(c.url)}</span></div>
        <div style="margin-top:10px;display:flex;flex-direction:column;gap:4px">${(c.recent || []).length ? c.recent.map((r) => `<div class="small" style="display:flex;justify-content:space-between;gap:8px"><span>${statusBadge(r.status)} <b>${esc(r.status === "spoof" ? "posing as " + (r.impersonated || "?") : r.name || "")}</b>${r.action ? ` <span class="muted">${esc({ check_in: "in", check_out: "out", passage: "passage", back_in: "back in", seen: "seen" }[r.action] || r.action)}</span>` : ""}</span><span class="muted">${esc(r.ts)}</span></div>`).join("") : `<div class="small muted">No one recognised yet</div>`}</div>
      </div></div>`;
  };
  const load = async () => {
    if (!onPage("cameras") || !$("#cam-grid")) return;
    try { cams = await api("/api/cameras"); } catch (e) { return; }
    $("#cam-grid").innerHTML = cams.length ? cams.map(card).join("") : `<div class="card"><div class="empty">No server cameras yet.${isAdmin() ? " Click <b>+ Add camera</b> to connect your CCTV." : ""}<div class="small muted" style="margin-top:8px">The Live Recognition page still works with any laptop / phone camera as before.</div></div></div>`;
    $$("[data-cedit]").forEach((b) => (b.onclick = () => cameraModal(cams.find((c) => c.id == b.dataset.cedit), load)));
    $$("[data-cdel]").forEach((b) => (b.onclick = async () => { if (confirm("Remove this camera?")) { await api(`/api/cameras/${b.dataset.cdel}`, { method: "DELETE" }); load(); } }));
  };
  const tick = () => {
    if (!onPage("cameras") || !$("#cam-grid")) return;
    $$("[data-prev]").forEach((i) => { const n = new Image(); n.onload = () => (i.src = n.src); n.src = `${img(`/api/cameras/${i.dataset.prev}/preview.jpg`)}&t=${Date.now()}`; });
    later(tick, 1000);
  };
  const refresh = async () => { await load(); later(refresh, 5000); };
  await refresh(); later(tick, 1000);
}

const CAM_BRANDS = {
  hikvision: { label: "Hikvision / HiLook", url: (h, u, p, ch, s) => `rtsp://${u}:${p}@${h}:554/Streaming/Channels/${ch}0${s === "main" ? 1 : 2}` },
  dahua: { label: "Dahua / Imou / Amcrest", url: (h, u, p, ch, s) => `rtsp://${u}:${p}@${h}:554/cam/realmonitor?channel=${ch}&subtype=${s === "main" ? 0 : 1}` },
  uniview: { label: "Uniview (UNV)", url: (h, u, p, ch, s) => `rtsp://${u}:${p}@${h}:554/unicast/c${ch}/s${s === "main" ? 0 : 1}/live` },
  tplink: { label: "TP-Link Tapo / VIGI", url: (h, u, p, ch, s) => `rtsp://${u}:${p}@${h}:554/stream${s === "main" ? 1 : 2}` },
  ipwebcam: { label: "Phone: “IP Webcam” app (Android)", url: (h) => `http://${h.includes(":") ? h : h + ":8080"}/video` },
  usb: { label: "USB webcam on this computer", url: (h, u, p, ch) => `usb:${Math.max(0, ch - 1)}` },
  custom: { label: "Other / I have the full address", url: null },
};
function cameraModal(cam, done) {
  const editing = !!cam;
  const close = openModal(`<div class="modal-head"><h2>${editing ? "Edit camera" : "Add a CCTV / IP camera"}</h2><button class="x" data-close>✕</button></div>
  <form id="camf" class="form-grid">
    <label class="full">Camera name<input name="name" required value="${esc(cam?.name || "")}" placeholder="e.g. Main gate camera"></label>
    ${editing ? "" : `<label class="full">Camera type<select id="brand">${Object.entries(CAM_BRANDS).map(([k, b]) => `<option value="${k}">${b.label}</option>`).join("")}</select></label>
    <label id="f-host">Camera IP address<input id="host" placeholder="192.168.1.64"></label>
    <label id="f-ch">Channel<input id="ch" type="number" min="1" value="1"></label>
    <label id="f-user">User name<input id="user" value="admin" autocomplete="off"></label>
    <label id="f-pass">Password<input id="pass" type="password" autocomplete="new-password"></label>
    <label id="f-stream" class="full">Quality<select id="stream"><option value="sub">Sub-stream (recommended: smooth, less CPU)</option><option value="main">Main stream (sharper, more CPU)</option></select></label>`}
    <label class="full">Stream address<input name="url" id="url" required value="${esc(cam?.url || "")}" placeholder="rtsp://user:password@192.168.1.64:554/..."><span class="small muted">Filled in for you from the boxes above. You can also paste any RTSP / HTTP / MJPEG address.</span></label>
    <label>Check-point (where it is)<select name="checkpoint">${cpOptions(cam?.checkpoint, "— same as camera name —")}</select></label>
    <label>Frames checked per second<input name="fps" type="number" min="0.5" max="15" step="0.5" value="${cam?.fps || 4}"></label>
    <label class="switch full"><input type="checkbox" name="enabled" ${!cam || cam.enabled ? "checked" : ""}><i></i>Camera on</label>
    <div class="full" id="cam-test-out"></div>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button type="button" class="btn" id="cam-test">Test connection</button><button class="btn primary">${editing ? "Save" : "Add camera"}</button></div>
  </form>`);
  const build = () => {
    const b = CAM_BRANDS[$("#brand").value];
    ["host", "ch", "user", "pass", "stream"].forEach((k) => ($("#f-" + k).style.display = ""));
    if ($("#brand").value === "usb") ["host", "user", "pass", "stream"].forEach((k) => ($("#f-" + k).style.display = "none"));
    if ($("#brand").value === "ipwebcam") ["ch", "user", "pass", "stream"].forEach((k) => ($("#f-" + k).style.display = "none"));
    if (!b.url) { ["host", "ch", "user", "pass", "stream"].forEach((k) => ($("#f-" + k).style.display = "none")); return; }
    const h = $("#host").value.trim() || "CAMERA-IP";
    $("#url").value = b.url(h, encodeURIComponent($("#user").value.trim()), encodeURIComponent($("#pass").value), +$("#ch").value || 1, $("#stream").value);
  };
  if (!editing) { $$("#brand,#host,#ch,#user,#pass,#stream").forEach((x) => (x.oninput = x.onchange = build)); build(); }
  $("#cam-test").onclick = async () => {
    const out = $("#cam-test-out");
    out.innerHTML = `<div class="callout">⏳ Connecting to the camera… (up to 15 seconds)</div>`;
    try {
      const r = await api("/api/cameras/test", { method: "POST", body: { url: $("#url").value, camera_id: cam?.id || null } });
      out.innerHTML = `<div class="callout ok">✓ Connected · ${r.width}×${r.height} · ${r.faces} face${r.faces === 1 ? "" : "s"} visible right now</div><img src="${r.image}" style="width:100%;border-radius:12px;margin-top:8px">`;
    } catch (e) { out.innerHTML = `<div class="callout bad">✕ ${esc(e.message)}</div>`; }
  };
  $("#camf").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const body = { name: f.get("name"), url: f.get("url"), checkpoint: f.get("checkpoint") || "", fps: +f.get("fps") || 4, enabled: !!f.get("enabled") };
    try { await api(editing ? `/api/cameras/${cam.id}` : "/api/cameras", { method: editing ? "PUT" : "POST", body }); toast(editing ? "Camera saved" : "Camera added: connecting…", "ok"); close(); done(); }
    catch (err) { toast(err.message, "err"); }
  };
}

async function tabCheckpoints(el) {
  el.innerHTML = `<div class="grid two">
    <div class="card"><h2>Check-points</h2><p class="small muted">Type the check-point name as the <b>Location</b> on the Live page, or pick it for a CCTV camera. Unlisted locations keep the normal rules.</p><div id="cp-list"><div class="spinner"></div></div></div>
    <div class="card"><h2 id="cp-title">Add a check-point</h2>
      <form id="cpf" style="display:flex;flex-direction:column;gap:10px">
        <input type="hidden" name="id">
        <label>Name<input name="name" required placeholder="e.g. Main Gate IN, Bus 2, Dining Hall"></label>
        <label>Type<select name="kind">${Object.entries(CP_KINDS).map(([k, [i, n]]) => `<option value="${k}">${i} ${n}</option>`).join("")}</select></label>
        <label class="switch"><input type="checkbox" name="counts_attendance" checked><i></i>Counts for attendance (check-in / check-out)</label>
        <label>Direction<select name="direction">${Object.entries(DIRS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
        <div class="callout small" id="cp-hint"></div>
        ${isAdmin() ? `<div style="display:flex;gap:8px"><button class="btn primary" style="flex:1">Save check-point</button><button type="button" class="btn" id="cp-new">New</button></div>` : `<div class="small muted">Only administrators can change check-points.</div>`}
      </form></div></div>`;
  const f = $("#cpf");
  const hint = () => {
    const k = f.kind.value;
    $("#cp-hint").innerHTML = { gate: "Use two check-points (IN and OUT) with two cameras for exact arrival and leaving times.", bus: "Records who boarded which bus and when. Turn off <i>counts for attendance</i> to keep it as a passage only.", dining: "Meal check: everyone recognised here is logged as a passage. Attendance is not changed.", exam: "Shows the registered photo next to the live face on the Live page so the invigilator can confirm the right student is sitting the exam.", assembly: "During an emergency roll call, anyone this camera recognises is ticked <b>safe</b> automatically.", classroom: "Lesson attendance by room (full period attendance arrives with the Schools update).", library: "Logs library visits as passages." }[k] || "Logs who passed and when.";
    if (["dining", "assembly", "exam", "library"].includes(k) && !f.id.value) f.counts_attendance.checked = false;
  };
  f.kind.onchange = hint; hint();
  const reset = () => { f.reset(); f.id.value = ""; $("#cp-title").textContent = "Add a check-point"; hint(); };
  if ($("#cp-new")) $("#cp-new").onclick = reset;
  const load = async () => {
    const cps = await loadCheckpoints();
    $("#cp-list").innerHTML = cps.length ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Type</th><th>Attendance</th><th>Direction</th><th>Today</th><th></th></tr></thead><tbody>${cps.map((c) => `<tr><td><b>${esc(c.name)}</b></td><td>${(CP_KINDS[c.kind] || ["📍", c.kind]).join(" ")}</td><td>${yes(c.counts_attendance)}</td><td class="small">${esc({ both: "In & out", in: "Entry", out: "Exit" }[c.direction])}</td><td>${c.today}</td>
      <td style="white-space:nowrap">${isAdmin() ? `<button class="btn small" data-cpe="${c.id}">Edit</button> <button class="btn small danger" data-cpd="${c.id}">✕</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No check-points yet</div>`;
    $$("[data-cpe]").forEach((b) => (b.onclick = () => { const c = cps.find((x) => x.id == b.dataset.cpe); f.id.value = c.id; f.name.value = c.name; f.kind.value = c.kind; f.counts_attendance.checked = !!c.counts_attendance; f.direction.value = c.direction; $("#cp-title").textContent = "Edit check-point"; hint(); }));
    $$("[data-cpd]").forEach((b) => (b.onclick = async () => { if (confirm("Delete this check-point? Cameras using it go back to normal rules.")) { await api(`/api/checkpoints/${b.dataset.cpd}`, { method: "DELETE" }); load(); } }));
  };
  f.onsubmit = async (e) => {
    e.preventDefault();
    const body = { name: f.name.value, kind: f.kind.value, counts_attendance: f.counts_attendance.checked, direction: f.direction.value };
    try { await api(f.id.value ? `/api/checkpoints/${f.id.value}` : "/api/checkpoints", { method: f.id.value ? "PUT" : "POST", body }); toast("Check-point saved", "ok"); reset(); load(); }
    catch (err) { toast(err.message, "err"); }
  };
  load();
}

async function tabPassages(el) {
  el.innerHTML = `<div class="card"><div class="toolbar">
      <label>Check-point<select id="ps-cp">${cpOptions("", "All check-points")}</select></label>
      <label>Date<input type="date" id="ps-day" value="${today()}"></label>
      <button class="btn" id="ps-go" style="align-self:end">↻ Refresh</button></div><div id="ps-table"></div></div>`;
  const load = async () => {
    const rows = await api(`/api/passages?checkpoint=${encodeURIComponent($("#ps-cp").value)}&day=${$("#ps-day").value}&limit=1000`);
    $("#ps-table").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Time</th><th>Name</th><th>Check-point</th><th>Type</th><th>Result</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.ts.slice(11, 19))}</b> <span class="muted small">${esc(r.ts.slice(0, 10))}</span></td><td><b>${esc(r.name)}</b></td><td>${esc(r.checkpoint)}</td><td>${(CP_KINDS[r.kind] || ["📍", r.kind]).join(" ")}</td><td>${esc({ check_in: "Checked in", check_out: "Checked out", passage: "Passed", back_in: "Back in", seen: "Seen" }[r.action] || r.action || "")}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No movement recorded for this day</div>`;
  };
  $("#ps-cp").onchange = load; $("#ps-day").onchange = load; $("#ps-go").onclick = load;
  load();
}

/* =====================================================================
   DOORS & GATES
   ===================================================================== */
const DOOR_KINDS = {
  test: ["🧪", "Test mode (no hardware)", "Shows exactly what would happen: perfect for trying it out first."],
  http: ["📡", "Wi-Fi / network relay (ESP32, Arduino, Shelly, Sonoff, any web relay)", "AuraScan calls a web address to switch the relay ON (and optionally OFF)."],
  hikvision: ["🔐", "Hikvision access controller / face terminal", "Uses the controller's built-in “open door” command (ISAPI)."],
  serial: ["🔌", "USB relay board (CH340 / LCUS)", "A cheap USB relay plugged into this computer drives the magnetic lock or gate motor."],
};
async function pageDoors(el) {
  el.innerHTML = `
  <div class="page-head"><div><h1>Doors & Gates</h1><p class="muted">Open a gate, door or turnstile automatically for live, recognised people who are allowed in. Fake faces and denied people never open it.</p></div>
    ${isAdmin() ? `<button class="btn primary" id="door-add">+ Add door / gate</button>` : ""}</div>
  <div class="card"><div id="door-list"><div class="spinner"></div></div></div>
  <div class="card" style="margin-top:16px"><h2>How it works</h2><div class="kv-list">
    <span>1. Camera</span><div>A Live page or CCTV camera at the door sees a face.</div>
    <span>2. Checks</span><div>Registered ✓ · access allowed ✓ · <b>real live face</b> (anti-spoofing) ✓ · role / group / hours rules ✓</div>
    <span>3. Opens</span><div>AuraScan switches the relay for a few seconds, then it locks again. Every opening is in the Access Log.</div>
    <span>Fail-safe</span><div>Fit locks so they can always be opened from inside by hand, and on fire alarm / power cut, as building rules require.</div></div></div>`;
  if ($("#door-add")) $("#door-add").onclick = () => doorModal(null, load);
  const load = async () => {
    const ds = await api("/api/doors");
    $("#door-list").innerHTML = ds.length ? `<div class="table-wrap"><table><thead><tr><th>Door</th><th>Type</th><th>Opens at check-points</th><th>Who</th><th>Last opened</th><th></th></tr></thead><tbody>${ds.map((d) => `<tr>
      <td><b>${esc(d.name)}</b>${d.enabled ? "" : ` <span class="badge b-gray">Off</span>`}<div class="small muted">${d.open_seconds}s</div></td>
      <td>${(DOOR_KINDS[d.kind] || ["", d.kind])[0]} ${esc((DOOR_KINDS[d.kind] || ["", d.kind])[1].split(" (")[0])}</td>
      <td class="small">${esc(d.checkpoints || "— manual only —")}</td>
      <td class="small">${esc(d.allowed_roles || "All roles")}${d.allowed_groups ? " · " + esc(d.allowed_groups) : ""}${d.hours ? `<div class="muted">🕑 ${esc(d.hours)}</div>` : ""}</td>
      <td class="small">${d.last_opened ? `${esc(d.last_opened.slice(5, 16))}<div class="${/^FAILED/.test(d.last_result) ? "" : "muted"}" style="${/^FAILED/.test(d.last_result) ? "color:var(--red)" : ""}">${esc(d.last_result || "")}</div>` : `<span class="muted">Never</span>`}</td>
      <td style="white-space:nowrap">${isStaff() ? `<button class="btn small primary" data-dopen="${d.id}">Open now</button>` : ""} ${isAdmin() ? `<button class="btn small" data-dedit="${d.id}">Edit</button> <button class="btn small danger" data-ddel="${d.id}">✕</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No doors yet.${isAdmin() ? " Click <b>+ Add door / gate</b>. Start with <b>Test mode</b> to try it without hardware." : ""}</div>`;
    $$("[data-dopen]").forEach((b) => (b.onclick = async () => { b.disabled = true; try { const r = await api(`/api/doors/${b.dataset.dopen}/open`, { method: "POST" }); toast("Opened · " + r.result, "ok"); } catch (e) { toast(e.message, "err"); } b.disabled = false; load(); }));
    $$("[data-dedit]").forEach((b) => (b.onclick = () => doorModal(ds.find((d) => d.id == b.dataset.dedit), load)));
    $$("[data-ddel]").forEach((b) => (b.onclick = async () => { if (confirm("Remove this door?")) { await api(`/api/doors/${b.dataset.ddel}`, { method: "DELETE" }); load(); } }));
  };
  await loadCheckpoints();
  load();
}
function doorModal(d, done) {
  const cfg = d?.config || {};
  const cps = (d?.checkpoints || "").split(",").map((x) => x.trim()).filter(Boolean);
  const close = openModal(`<div class="modal-head"><h2>${d ? "Edit door" : "Add a door / gate"}</h2><button class="x" data-close>✕</button></div>
  <form id="dform" class="form-grid">
    <label class="full">Name<input name="name" required value="${esc(d?.name || "")}" placeholder="e.g. Main gate, Staff room door, Turnstile 1"></label>
    <label class="full">How it is connected<select name="kind">${Object.entries(DOOR_KINDS).map(([k, [i, n]]) => `<option value="${k}" ${k === (d?.kind || "test") ? "selected" : ""}>${i} ${n}</option>`).join("")}</select><span class="small muted" id="dk-hint"></span></label>
    <div class="full form-grid" data-k="http" style="grid-column:1/-1">
      <label class="full">Relay ON address<input name="url" value="${esc(cfg.url || "")}" placeholder="http://192.168.1.50/relay/0?turn=on"></label>
      <label>Method<select name="method">${["GET", "POST", "PUT"].map((m) => `<option ${m === (cfg.method || "GET") ? "selected" : ""}>${m}</option>`).join("")}</select></label>
      <label>Login<select name="auth">${[["none", "None"], ["basic", "Basic"], ["digest", "Digest"]].map(([k, v]) => `<option value="${k}" ${k === (cfg.auth || "none") ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label class="full">Relay OFF address (optional: blank if the relay switches off by itself)<input name="close_url" value="${esc(cfg.close_url || "")}" placeholder="http://192.168.1.50/relay/0?turn=off"></label>
      <label class="full">Body (optional)<input name="body" value="${esc(cfg.body || "")}" placeholder='{"on":true}'></label>
      <label class="full">Headers (optional, JSON)<input name="headers" value="${esc(cfg.headers || "")}" placeholder='{"Content-Type":"application/json"}'></label>
    </div>
    <div class="full form-grid" data-k="hikvision" style="grid-column:1/-1">
      <label>Controller IP<input name="host" value="${esc(cfg.host || "")}" placeholder="192.168.1.70"></label>
      <label>Door number<input name="door_no" type="number" min="1" value="${esc(cfg.door_no || 1)}"></label>
    </div>
    <div class="full form-grid" data-k="serial" style="grid-column:1/-1">
      <label>USB port<input name="port" value="${esc(cfg.port || "COM3")}" placeholder="COM3 or /dev/ttyUSB0"></label>
      <label>Relay channel<input name="channel" type="number" min="1" max="8" value="${esc(cfg.channel || 1)}"></label>
    </div>
    <div class="full form-grid" data-k="http hikvision" style="grid-column:1/-1">
      <label>User name<input name="username" value="${esc(cfg.username || "")}" autocomplete="off"></label>
      <label>Password<input name="password" type="password" value="${esc(cfg.password || "")}" autocomplete="new-password"></label>
    </div>
    <label class="full">Open automatically at these check-points<div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:6px">${CP_CACHE.map((c) => `<label class="badge b-gray" style="cursor:pointer"><input type="checkbox" name="cp" value="${esc(c.name)}" ${cps.includes(c.name) ? "checked" : ""}> ${esc(c.name)}</label>`).join("") || `<span class="small muted">No check-points yet: add them under Cameras & Check-points.</span>`}</div><span class="small muted">The camera's Location must match the check-point name. Leave all unticked for “Open now” button only.</span></label>
    <label>Unlock for (seconds)<input name="open_seconds" type="number" min="1" max="120" value="${d?.open_seconds || 3}"></label>
    <label>Opening hours (blank = always)<input name="hours" value="${esc(d?.hours || "")}" placeholder="06:00-18:30"></label>
    <label>Only these roles (blank = all)<input name="allowed_roles" value="${esc(d?.allowed_roles || "")}" placeholder="Staff, Teacher"></label>
    <label>Only these groups (blank = all)<input name="allowed_groups" value="${esc(d?.allowed_groups || "")}" placeholder="Form 4, Finance"></label>
    <label class="switch full"><input type="checkbox" name="enabled" ${!d || d.enabled ? "checked" : ""}><i></i>Door active</label>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn primary">Save</button></div>
  </form>`);
  const f = $("#dform");
  const sync = () => {
    $$("[data-k]", f).forEach((x) => (x.style.display = x.dataset.k.split(" ").includes(f.kind.value) ? "" : "none"));
    $("#dk-hint").textContent = DOOR_KINDS[f.kind.value][2];
  };
  f.kind.onchange = sync; sync();
  f.onsubmit = async (e) => {
    e.preventDefault();
    const g = (n) => (f[n] ? f[n].value : "");
    const k = f.kind.value;
    const config = k === "http" ? { url: g("url"), method: g("method"), auth: g("auth"), close_url: g("close_url"), body: g("body"), headers: g("headers"), username: g("username"), password: g("password") }
      : k === "hikvision" ? { host: g("host"), door_no: +g("door_no") || 1, username: g("username"), password: g("password") }
      : k === "serial" ? { port: g("port"), channel: +g("channel") || 1 } : {};
    const body = { name: g("name"), kind: k, config, checkpoints: $$("input[name=cp]:checked", f).map((x) => x.value).join(","), open_seconds: +g("open_seconds") || 3, hours: g("hours"), allowed_roles: g("allowed_roles"), allowed_groups: g("allowed_groups"), enabled: f.enabled.checked };
    try { await api(d ? `/api/doors/${d.id}` : "/api/doors", { method: d ? "PUT" : "POST", body }); toast("Door saved", "ok"); close(); done(); }
    catch (err) { toast(err.message, "err"); }
  };
}

/* =====================================================================
   EMERGENCY ROLL CALL
   ===================================================================== */
async function pageRollcall(el) {
  const st = await api("/api/rollcall");
  if (st.active) return rollcallActive(el, st.active.id);
  const on = await api("/api/onsite");
  const t = T();
  el.innerHTML = `
  <div class="page-head"><div><h1>Emergency Roll Call</h1><p class="muted">Fire, evacuation or drill: see who is on site right now and tick everyone off at the assembly point by face.</p></div></div>
  <div class="grid two">
    <div class="card" style="border:2px solid var(--red)">
      <div style="display:flex;align-items:center;gap:14px"><div style="font-size:44px">🆘</div><div><h2 style="margin:0">Start a roll call</h2><div class="small muted">Everyone who checked in today and has not checked out becomes the list to account for.</div></div></div>
      <div class="grid stats" style="margin:14px 0"><div class="card stat" style="--c:var(--red)"><span class="label">On site now</span><span class="value">${on.count}</span><span class="sub">checked in, not out</span></div></div>
      ${isStaff() ? `<label>Title<input id="rc-title" value="Emergency roll call"></label>
      <div class="seg" style="margin:10px 0" id="rc-scope"><button class="on" data-s="onsite">People on site (${on.count})</button><button data-s="all">Everyone registered</button></div>
      <button class="btn danger" id="rc-start" style="width:100%;font-size:17px;padding:14px;background:var(--red);color:#fff;border-color:var(--red)">🆘 START ROLL CALL</button>
      <p class="small muted" style="margin-top:8px">Tip: name a camera's check-point type <b>Emergency assembly point</b> and it ticks people off automatically.</p>` : `<div class="callout warn">View-only accounts cannot start a roll call.</div>`}
    </div>
    <div class="card"><h2>On site now (${on.count})</h2>${on.people.length ? `<div class="table-wrap" style="max-height:420px;overflow:auto"><table><thead><tr><th>Name</th><th>${esc(t.group)}</th><th>In at</th></tr></thead><tbody>${on.people.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="small muted">${esc(p.role || "")}</div></td><td>${esc(p.group_name || "")}</td><td>${esc(timeOf(p.check_in))}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nobody is checked in right now</div>`}</div>
  </div>
  <div class="card" style="margin-top:16px"><h2>Past roll calls</h2>${st.history.length ? `<div class="table-wrap"><table><thead><tr><th>Started</th><th>Title</th><th>Safe</th><th>Missing</th><th>Ended</th><th></th></tr></thead><tbody>${st.history.map((r) => `<tr><td>${esc(r.started_at)}</td><td><b>${esc(r.title)}</b><div class="small muted">by ${esc(r.started_by)}</div></td><td>${r.safe}/${r.expected}</td><td>${r.expected - r.safe ? `<span class="badge b-red">${r.expected - r.safe}</span>` : `<span class="badge b-green">0</span>`}</td><td class="small">${esc(r.ended_at || "")}</td><td style="white-space:nowrap"><button class="btn small" data-rcpdf="${r.id}">PDF</button> <button class="btn small" data-rccsv="${r.id}">CSV</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No roll calls yet. Running a practice drill each term is a good habit.</div>`}</div>`;
  let scope = "onsite";
  $$("#rc-scope button").forEach((b) => (b.onclick = () => { scope = b.dataset.s; $$("#rc-scope button").forEach((x) => x.classList.toggle("on", x === b)); }));
  if ($("#rc-start")) $("#rc-start").onclick = async () => {
    if (!confirm("Start the roll call now?")) return;
    try { const r = await api("/api/rollcall/start", { method: "POST", body: { title: $("#rc-title").value, scope } }); toast(`Roll call started: ${r.expected} to account for`, "ok"); rollcallActive(el, r.id); }
    catch (e) { toast(e.message, "err"); }
  };
  $$("[data-rcpdf]").forEach((b) => (b.onclick = () => download(`/api/rollcall/${b.dataset.rcpdf}/export?fmt=pdf`, `rollcall-${b.dataset.rcpdf}.pdf`)));
  $$("[data-rccsv]").forEach((b) => (b.onclick = () => download(`/api/rollcall/${b.dataset.rccsv}/export?fmt=csv`, `rollcall-${b.dataset.rccsv}.csv`)));
}

async function rollcallActive(el, rid) {
  el.innerHTML = `
  <div class="page-head"><div><h1 style="color:var(--red)">🆘 Roll call in progress</h1><p class="muted" id="rc-sub"></p></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="rc-pdf">⬇ PDF</button>${isStaff() ? `<button class="btn danger" id="rc-end">End roll call</button>` : ""}</div></div>
  <div class="grid stats" id="rc-stats"></div>
  <div class="grid two" style="margin-top:16px">
    <div class="card"><h2>Scan faces at the assembly point</h2>
      <div class="video-box" style="position:relative;aspect-ratio:4/3;background:#0b1220;border-radius:14px;overflow:hidden"><video id="rc-video" playsinline muted style="width:100%;height:100%;object-fit:cover"></video><div id="rc-flash" style="position:absolute;left:0;right:0;bottom:0;padding:12px;font-weight:800;font-size:18px;color:#fff;text-align:center"></div></div>
      ${isStaff() ? `<div style="display:flex;gap:8px;margin-top:10px"><button class="btn primary" id="rc-cam">◉ Start camera</button><select id="rc-camsel"><option value="">Front camera</option><option value="__back">Back camera (phone)</option></select></div>` : ""}
      <p class="small muted">Point a phone or laptop at people as they arrive. Each recognised face is ticked safe instantly. Or tick names by hand on the right.</p></div>
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px"><h2 style="margin:0">People</h2><input id="rc-q" placeholder="Search name…" style="max-width:180px"></div>
      <div class="seg" style="margin:10px 0" id="rc-f"><button class="on" data-f="missing">Missing</button><button data-f="safe">Safe</button><button data-f="">All</button></div>
      <div id="rc-list" style="max-height:540px;overflow:auto"></div></div>
  </div>`;
  let D = null, filt = "missing", scanning = false, flashT = 0;
  const render = () => {
    if (!D || !$("#rc-list")) return;
    $("#rc-sub").textContent = `${D.title} · started ${D.started_at.slice(11, 16)} by ${D.started_by}`;
    const pct = D.expected ? Math.round((D.safe / D.expected) * 100) : 100;
    $("#rc-stats").innerHTML = `<div class="card stat" style="--c:var(--red)"><span class="label">Missing</span><span class="value" style="color:var(--red)">${D.missing}</span><span class="sub">not yet accounted for</span></div>
      <div class="card stat" style="--c:var(--green)"><span class="label">Safe</span><span class="value" style="color:var(--green)">${D.safe}</span><span class="sub">${pct}% accounted for</span></div>
      <div class="card stat"><span class="label">Expected</span><span class="value">${D.expected}</span><span class="sub">on the list</span></div>`;
    const q = ($("#rc-q").value || "").toLowerCase();
    const rows = D.people.filter((p) => (!filt || p.status === filt) && (!q || p.name.toLowerCase().includes(q)));
    $("#rc-list").innerHTML = rows.length ? rows.map((p) => `<div class="feed-item" style="align-items:center">${avatar(p)}<div style="flex:1;min-width:0"><b>${esc(p.name)}</b><div class="small muted">${esc(p.group_name || p.role || "")}${p.phone ? " · 📞 " + esc(p.phone) : ""}${p.status === "safe" ? ` · ✓ ${esc((p.marked_at || "").slice(11, 16))} ${esc(p.method === "face" ? "by face" : "by hand")}` : ""}</div></div>
      ${isStaff() ? (p.status === "safe" ? `<button class="btn small" data-mk="${p.person_id}" data-st="missing">Undo</button>` : `<button class="btn small primary" data-mk="${p.person_id}" data-st="safe">✓ Safe</button>`) : statusBadge(p.status === "safe" ? "present" : "absent")}</div>`).join("") : `<div class="empty">${filt === "missing" ? "🎉 Everyone is accounted for" : "Nobody here"}</div>`;
    $$("[data-mk]").forEach((b) => (b.onclick = async () => { await api(`/api/rollcall/${rid}/mark`, { method: "POST", body: { person_id: +b.dataset.mk, status: b.dataset.st } }); load(); }));
  };
  const load = async () => { try { D = await api(`/api/rollcall/${rid}`); if (D.ended_at) return route(); render(); } catch (e) { toast(e.message, "err"); } };
  const poll = async () => { if (!onPage("rollcall") || !$("#rc-list")) return; await load(); later(poll, 3000); };
  $$("#rc-f button").forEach((b) => (b.onclick = () => { filt = b.dataset.f; $$("#rc-f button").forEach((x) => x.classList.toggle("on", x === b)); render(); }));
  $("#rc-q").oninput = render;
  $("#rc-pdf").onclick = () => download(`/api/rollcall/${rid}/export?fmt=pdf`, `rollcall-${rid}.pdf`);
  if ($("#rc-end")) $("#rc-end").onclick = async () => {
    if (D && D.missing && !confirm(`${D.missing} people are still missing. End the roll call anyway?`)) return;
    const r = await api(`/api/rollcall/${rid}/end`, { method: "POST" });
    toast(`Roll call ended: ${r.safe}/${r.expected} safe`, r.missing ? "err" : "ok");
    download(`/api/rollcall/${rid}/export?fmt=pdf`, `rollcall-${rid}.pdf`);
    route();
  };
  const scanLoop = async () => {
    if (!scanning || !onPage("rollcall")) return;
    const v = $("#rc-video");
    if (v && v.readyState >= 2) {
      try {
        const r = await api(`/api/rollcall/${rid}/scan`, { method: "POST", body: { image: grabFrame(v, 640, 0.8).data } });
        const hit = r.faces.find((f) => f.status === "safe");
        if (hit) {
          $("#rc-flash").style.background = "rgba(22,163,74,.85)"; $("#rc-flash").textContent = `✓ ${hit.name}${hit.new ? " is SAFE" : " (already safe)"}`; flashT = Date.now();
          if (hit.new) { try { speechSynthesis.speak(new SpeechSynthesisUtterance(`${hit.name}, safe`)); } catch {} load(); }
        } else if (r.faces.length && Date.now() - flashT > 1500) { $("#rc-flash").style.background = "rgba(217,119,6,.85)"; $("#rc-flash").textContent = "Face not recognised: tick by hand"; flashT = Date.now(); }
        else if (Date.now() - flashT > 2500) { $("#rc-flash").style.background = "transparent"; $("#rc-flash").textContent = ""; }
      } catch (e) { if (/ended/.test(e.message)) return route(); }
    }
    later(scanLoop, 350);
  };
  if ($("#rc-cam")) $("#rc-cam").onclick = async () => {
    try { await openCamera($("#rc-video"), $("#rc-camsel").value); scanning = true; $("#rc-cam").disabled = true; scanLoop(); }
    catch (e) { toast("Camera error: " + e.message, "err"); }
  };
  await poll();
}

/* =====================================================================
   Register pages + navigation
   ===================================================================== */
Object.assign(pages, { cameras: pageCameras, doors: pageDoors, rollcall: pageRollcall });

/* Live page: check-point suggestions for the Location box */
document.addEventListener("focusin", async (e) => {
  if (e.target.id !== "cam-name") return;
  if (!$("#cp-dl")) { await loadCheckpoints(); document.body.insertAdjacentHTML("beforeend", `<datalist id="cp-dl">${CP_CACHE.map((c) => `<option value="${esc(c.name)}">${esc((CP_KINDS[c.kind] || ["", ""])[1])}</option>`).join("")}</datalist>`); }
  e.target.setAttribute("list", "cp-dl");
});

/* Banner when a roll call is running (any page) */
let RC_BANNER = 0;
async function rollcallBanner() {
  if (!S.user) return;
  try {
    const st = await api("/api/rollcall");
    const b = $("#rc-banner");
    if (st.active && !onPage("rollcall")) {
      if (!b) document.body.insertAdjacentHTML("afterbegin", `<div id="rc-banner" onclick="location.hash='rollcall'" style="position:fixed;z-index:60;left:50%;transform:translateX(-50%);top:10px;background:var(--red);color:#fff;padding:9px 16px;border-radius:999px;font-weight:800;cursor:pointer;box-shadow:0 8px 30px rgba(220,38,38,.45)">🆘 Roll call in progress: open</div>`);
    } else if (b) b.remove();
  } catch {}
}
setInterval(rollcallBanner, 10000);
window.addEventListener("hashchange", () => setTimeout(rollcallBanner, 300));

/* =====================================================================
   PHASE B: guardian fields on the person form
   ===================================================================== */
window.PERSON_FIELDS = window.PERSON_FIELDS || [];
window.PERSON_SAVE = window.PERSON_SAVE || [];
PERSON_FIELDS.push((p) => `<div class="full" style="border-top:1px dashed var(--line-2);padding-top:10px;margin-top:2px"><b class="small">👪 Parent / guardian <span class="muted" style="font-weight:400">(for arrival, absence and emergency messages)</span></b></div>
  <label>Guardian name<input name="guardian_name" value="${esc(p.guardian_name || "")}" placeholder="e.g. Mary Achieng"></label>
  <label>Guardian phone<input name="guardian_phone" value="${esc(p.guardian_phone || "")}" placeholder="0712 345 678"></label>
  <label>Second phone (optional)<input name="guardian2_phone" value="${esc(p.guardian2_phone || "")}"></label>
  <label>Guardian email (optional)<input name="guardian_email" type="email" value="${esc(p.guardian_email || "")}"></label>`);
PERSON_SAVE.push(async (id, fd) => {
  if (!fd.has("guardian_phone")) return;
  await api(`/api/people/${id}/guardian`, { method: "PUT", body: { guardian_name: fd.get("guardian_name") || "", guardian_phone: fd.get("guardian_phone") || "", guardian2_phone: fd.get("guardian2_phone") || "", guardian_email: fd.get("guardian_email") || "" } });
});

/* =====================================================================
   MESSAGES (SMS / WhatsApp)
   ===================================================================== */
const MSG_KIND = { arrival: "Arrival", departure: "Departure", late: "Late", absent: "Absent", spoof: "Spoof alert", unknown: "Unknown alert", rollcall: "Roll call", broadcast: "Broadcast", test: "Test", receipt: "M-PESA receipt", licence: "Licence", manual: "Manual" };
const MSG_ST = { sent: ["b-green", "Sent"], queued: ["b-blue", "Sending…"], failed: ["b-red", "Failed"] };
async function pageMessages(el) {
  const cur = (location.hash.split("?")[1] || "").replace("tab=", "") || "log";
  const tabs = [["log", "📨 Messages"], ...(isAdmin() ? [["send", "📣 Send to parents / groups"], ["setup", "⚙️ Set up SMS & WhatsApp"]] : [])];
  el.innerHTML = `<div class="page-head"><div><h1>SMS & WhatsApp</h1><p class="muted">Tell parents when their child arrives, leaves, is late or absent. Alert security about fake faces. Message everyone in an emergency.</p></div></div>
    ${tabsBar(tabs, cur)}<div id="ptab"></div>`;
  const show = (k) => { $$("[data-ptab]").forEach((b) => b.classList.toggle("on", b.dataset.ptab === k)); history.replaceState(null, "", "#messages?tab=" + k); S.timers.forEach(clearTimeout); S.timers = []; ({ log: msgLog, send: msgSend, setup: msgSetup }[k] || msgLog)($("#ptab")); };
  $$("[data-ptab]").forEach((b) => (b.onclick = () => show(b.dataset.ptab)));
  show(tabs.some(([k]) => k === cur) ? cur : "log");
}
async function msgLog(el) {
  const st = await api("/api/messages/stats");
  const off = st.sms === "off" && st.whatsapp === "off";
  el.innerHTML = `${off ? `<div class="callout warn" style="margin-bottom:14px">📵 Messages are turned off.${isAdmin() ? ` <a onclick="location.hash='messages?tab=setup'" style="font-weight:700;margin-left:6px">Set up SMS / WhatsApp →</a>` : " Ask an administrator to set them up."}</div>` : ""}
  <div class="grid stats" style="margin-bottom:16px">
    <div class="card stat" style="--c:var(--green)"><span class="label">Sent today</span><span class="value">${st.today.sent || 0}</span><span class="sub">${esc(st.sms)} SMS · ${esc(st.whatsapp)} WhatsApp</span></div>
    <div class="card stat" style="--c:var(--red)"><span class="label">Failed today</span><span class="value">${st.today.failed || 0}</span><span class="sub">${st.today.queued || 0} waiting</span></div>
    <div class="card stat" style="--c:var(--primary)"><span class="label">Guardian phones</span><span class="value">${st.with_guardian_phone}</span><span class="sub">of ${st.people} active people</span></div>
    ${isAdmin() && st.sms === "africastalking" ? `<div class="card stat" style="--c:var(--amber)"><span class="label">SMS balance</span><span class="value" id="bal" style="font-size:22px">…</span><span class="sub">Africa's Talking</span></div>` : ""}
  </div>
  <div class="card"><div class="toolbar"><label>Status<select id="m-st"><option value="">All</option><option value="sent">Sent</option><option value="failed">Failed</option><option value="queued">Sending</option></select></label>
    <label>Type<select id="m-kind"><option value="">All</option>${Object.entries(MSG_KIND).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
    <button class="btn" id="m-go" style="align-self:end">↻ Refresh</button></div><div id="m-table"></div></div>`;
  if ($("#bal")) api("/api/messages/balance").then((r) => ($("#bal").textContent = r.balance || "—")).catch(() => ($("#bal").textContent = "—"));
  const load = async () => {
    const rows = await api(`/api/messages?status=${$("#m-st").value}&kind=${$("#m-kind").value}&limit=500`);
    $("#m-table").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Time</th><th>To</th><th>Type</th><th>Message</th><th>Status</th><th></th></tr></thead><tbody>${rows.map((m) => `<tr>
      <td class="small"><b>${esc(m.ts.slice(11, 16))}</b> ${esc(m.ts.slice(5, 10))}</td><td class="small">${m.channel === "whatsapp" ? "🟢 " : "💬 "}${esc(m.to_number)}${m.person_name ? `<div class="muted">${esc(m.person_name)}</div>` : ""}</td>
      <td class="small">${esc(MSG_KIND[m.kind] || m.kind)}</td><td class="small" style="max-width:380px;word-break:break-word;overflow-wrap:anywhere">${esc(m.body)}${m.error ? `<div style="color:var(--red)">${esc(m.error)}</div>` : ""}</td>
      <td>${statusBadgeX(MSG_ST, m.status)}${m.cost ? `<div class="small muted">${esc(m.cost)}</div>` : ""}</td><td>${m.status === "failed" && isStaff() ? `<button class="btn small" data-retry="${m.id}">Retry</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No messages yet</div>`;
    $$("[data-retry]").forEach((b) => (b.onclick = async () => { await api(`/api/messages/${b.dataset.retry}/retry`, { method: "POST" }); toast("Sending again…"); later(load, 2500); }));
  };
  $("#m-st").onchange = load; $("#m-kind").onchange = load; $("#m-go").onclick = load;
  load();
}
const statusBadgeX = (map, s) => { const b = map[s] || ["b-gray", s]; return `<span class="badge ${b[0]}">${esc(b[1])}</span>`; };
async function msgSend(el) {
  const meta = await api("/api/people/meta");
  const t = T();
  el.innerHTML = `<div class="grid two"><div class="card"><h2>Send a message</h2>
    <form id="bf" style="display:flex;flex-direction:column;gap:10px">
      <label>Send to<select name="target"><option value="guardians">Parents / guardians</option><option value="people">The people themselves (their own phone)</option><option value="phones">These phone numbers…</option></select></label>
      <div class="form-grid" id="bf-filter"><label>Role<select name="role"><option value="">All roles</option>${meta.roles.map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
        <label>${esc(t.group)}<select name="group"><option value="">All</option>${meta.groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select></label></div>
      <label id="bf-phones" style="display:none">Phone numbers (comma or new line)<textarea name="phones" rows="3" placeholder="0712 345 678, 0733 111 222"></textarea></label>
      <label>Send by<select name="channel"><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option><option value="both">SMS and WhatsApp</option></select></label>
      <label>Message<textarea name="message" rows="5" maxlength="900" placeholder="Dear parent of {name}, school closes on Friday at 12 noon."></textarea><span class="small muted"><span id="bf-len">0</span> characters · <code>{name}</code> becomes each person's name · one SMS = 160 characters</span></label>
      <div class="callout small" id="bf-count">Choose who to send to…</div>
      <button class="btn primary">📣 Send</button></form></div>
    <div class="card"><h2>Tips</h2><div class="kv-list"><span>Parents</span><div>Add a guardian phone on each ${esc(t.person.toLowerCase())}'s form (People → Edit).</div><span>Cost</span><div>Each SMS is charged by your provider (about KES 0.8 with Africa's Talking). WhatsApp is charged per conversation by Meta.</div><span>WhatsApp</span><div>Business-started WhatsApp messages need an approved template outside the 24-hour window. Set the template name under Set up.</div></div></div></div>`;
  const f = $("#bf");
  const preview = async () => {
    $("#bf-phones").style.display = f.target.value === "phones" ? "" : "none"; $("#bf-filter").style.display = f.target.value === "phones" ? "none" : "";
    $("#bf-len").textContent = f.message.value.length;
    try { const r = await api("/api/messages/broadcast", { method: "POST", body: { message: "", target: f.target.value, role: f.role.value, group: f.group.value, phones: f.phones.value, channel: f.channel.value, dry_run: true } });
      $("#bf-count").innerHTML = r.recipients ? `Will send <b>${r.recipients}</b> message${r.recipients === 1 ? "" : "s"}.` : `<span style="color:var(--red)">Nobody to send to: no phone numbers saved for this choice.</span>`; } catch (e) { $("#bf-count").textContent = e.message; }
  };
  $$("select,textarea", f).forEach((x) => (x.oninput = x.onchange = preview)); preview();
  f.onsubmit = async (e) => {
    e.preventDefault();
    if (!f.message.value.trim()) return toast("Write the message first", "err");
    if (!confirm($("#bf-count").textContent + " Send now?")) return;
    try { const r = await api("/api/messages/broadcast", { method: "POST", body: { message: f.message.value, target: f.target.value, role: f.role.value, group: f.group.value, phones: f.phones.value, channel: f.channel.value } }); toast(`${r.queued} messages sending`, "ok"); f.message.value = ""; preview(); }
    catch (err) { toast(err.message, "err"); }
  };
}
async function msgSetup(el) {
  const s = await api("/api/settings");
  const on = (k) => (s[k] === "1" ? "checked" : "");
  const v = (k) => esc(s[k] || "");
  el.innerHTML = `<form id="ms"><div class="grid two">
    <div class="card"><h2>1. SMS provider</h2>
      <label>Provider<select name="msg_provider"><option value="off">Off</option><option value="africastalking">Africa's Talking (Kenya & Africa: recommended)</option><option value="twilio">Twilio (worldwide)</option><option value="webhook">My own SMS gateway (webhook)</option></select></label>
      <div data-p="africastalking" class="form-grid" style="margin-top:10px"><label>Username<input name="at_username" value="${v("at_username")}" placeholder="your AT app username (or sandbox)"></label><label>API key<input name="at_api_key" type="password" value="${v("at_api_key")}"></label>
        <label>Sender ID (optional)<input name="at_sender_id" value="${v("at_sender_id")}" placeholder="e.g. MYSCHOOL (approved by AT)"></label><label>Environment<select name="at_env"><option value="live">Live</option><option value="sandbox">Sandbox (testing)</option></select></label>
        <div class="full small muted">Sign up free at africastalking.com → create an app → Settings → API key. Top up with M-PESA.</div></div>
      <div data-p="twilio" class="form-grid" style="margin-top:10px"><label>Account SID<input name="tw_sid" value="${v("tw_sid")}"></label><label>Auth token<input name="tw_token" type="password" value="${v("tw_token")}"></label><label class="full">SMS sender number<input name="tw_from_sms" value="${v("tw_from_sms")}" placeholder="+1555…"></label></div>
      <div data-p="webhook" style="margin-top:10px"><label>Webhook URL<input name="msg_webhook_url" value="${v("msg_webhook_url")}" placeholder="https://…"></label><div class="small muted">AuraScan POSTs JSON <code>{"to","message","channel","org"}</code>.</div></div>
      <label style="margin-top:10px">Country code for local numbers<input name="msg_country_code" value="${v("msg_country_code")}" style="max-width:120px"></label>
      <h2 style="margin-top:18px">2. WhatsApp (optional)</h2>
      <label>WhatsApp provider<select name="wa_provider"><option value="off">Off</option><option value="meta">Meta WhatsApp Cloud API</option><option value="twilio">Twilio WhatsApp</option></select></label>
      <div data-w="meta" class="form-grid" style="margin-top:10px"><label>Access token<input name="wa_token" type="password" value="${v("wa_token")}"></label><label>Phone number ID<input name="wa_phone_id" value="${v("wa_phone_id")}"></label>
        <label>Template name (optional)<input name="wa_template" value="${v("wa_template")}" placeholder="attendance_notice"></label><label>Template language<input name="wa_lang" value="${v("wa_lang")}"></label></div>
      <div data-w="twilio" style="margin-top:10px"><label>Twilio WhatsApp sender<input name="tw_from_wa" value="${v("tw_from_wa")}" placeholder="+14155238886"></label></div>
      <div style="margin-top:16px"><b class="small">Send a test message</b><div style="display:flex;gap:8px;margin-top:6px;align-items:center"><input id="t-to" placeholder="0712 345 678" style="flex:1;min-width:0"><select id="t-ch" style="width:auto"><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option></select><button type="button" class="btn" id="t-go">Send test</button></div></div>
    </div>
    <div class="card"><h2>3. Automatic messages</h2>
      <label class="switch"><input type="checkbox" name="notify_arrival" ${on("notify_arrival")}><i></i>Parents: when their child <b>arrives</b></label>
      <label class="switch"><input type="checkbox" name="notify_late" ${on("notify_late")}><i></i>Parents: when the arrival is <b>late</b></label>
      <label class="switch"><input type="checkbox" name="notify_departure" ${on("notify_departure")}><i></i>Parents: when their child <b>leaves</b></label>
      <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap"><label class="switch"><input type="checkbox" name="notify_absent" ${on("notify_absent")}><i></i>Parents: <b>not arrived</b> by</label><input type="time" name="absent_time" value="${v("absent_time")}" style="width:120px"></div>
      <div class="form-grid" style="margin-top:10px"><label>Only for these roles<input name="msg_roles" value="${v("msg_roles")}" placeholder="Student (blank = everyone)"></label>
        <label>Parents get<select name="msg_parent_channel"><option value="sms">SMS</option><option value="whatsapp">WhatsApp</option><option value="both">Both</option></select></label></div>
      <label class="switch" style="margin-top:6px"><input type="checkbox" name="msg_fallback_person" ${on("msg_fallback_person")}><i></i>No guardian phone? Message the person's own phone (good for firms)</label>
      <h2 style="margin-top:18px">Security & emergency</h2>
      <label>Security phone numbers<input name="alert_phones" value="${v("alert_phones")}" placeholder="0712 345 678, 0733 000 111"></label>
      <label class="switch"><input type="checkbox" name="sms_alert_spoof" ${on("sms_alert_spoof")}><i></i>Fake face (photo / screen) at a camera</label>
      <label class="switch"><input type="checkbox" name="sms_alert_unknown" ${on("sms_alert_unknown")}><i></i>Unknown person at a camera</label>
      <label class="switch"><input type="checkbox" name="sms_alert_rollcall" ${on("sms_alert_rollcall")}><i></i>Emergency roll call started</label>
      <details style="margin-top:12px"><summary style="cursor:pointer;font-weight:700">✏️ Edit message wording</summary><div style="display:flex;flex-direction:column;gap:8px;margin-top:8px">
        ${["arrival", "late", "departure", "absent", "spoof", "unknown", "rollcall"].map((k) => `<label>${esc(MSG_KIND[k])}<textarea name="tpl_${k}" rows="2">${v("tpl_" + k)}</textarea></label>`).join("")}
        <div class="small muted">Words in {braces} are filled in: {name} {org} {time} {date} {camera} {group} {count}</div></div></details>
    </div></div>
    <div style="display:flex;justify-content:flex-end;margin-top:14px"><button class="btn primary">Save message settings</button></div></form>`;
  const f = $("#ms");
  f.msg_provider.value = s.msg_provider || "off"; f.wa_provider.value = s.wa_provider || "off"; f.at_env.value = s.at_env || "live"; f.msg_parent_channel.value = s.msg_parent_channel || "sms";
  const sync = () => { $$("[data-p]", f).forEach((x) => (x.style.display = x.dataset.p === f.msg_provider.value ? "" : "none")); $$("[data-w]", f).forEach((x) => (x.style.display = x.dataset.w === f.wa_provider.value ? "" : "none")); };
  f.msg_provider.onchange = f.wa_provider.onchange = sync; sync();
  const collect = () => { const b = {}; $$("input[name],select[name],textarea[name]", f).forEach((x) => (b[x.name] = x.type === "checkbox" ? (x.checked ? "1" : "0") : x.value)); return b; };
  f.onsubmit = async (e) => { e.preventDefault(); try { await saveSettings(collect()); toast("Message settings saved", "ok"); } catch (err) { toast(err.message, "err"); } };
  $("#t-go").onclick = async () => {
    try { await saveSettings(collect()); const r = await api("/api/messages/test", { method: "POST", body: { to: $("#t-to").value, channel: $("#t-ch").value } }); toast(`✓ Sent to ${r.to}${r.cost ? " · " + r.cost : ""}`, "ok"); }
    catch (err) { toast(err.message, "err"); }
  };
}

/* =====================================================================
   PAYMENTS (M-PESA)
   ===================================================================== */
const PAY_ST = { paid: ["b-green", "Paid"], pending: ["b-blue", "Waiting for PIN…"], failed: ["b-red", "Failed"], cancelled: ["b-amber", "Cancelled"] };
async function pagePayments(el) {
  const cur = (location.hash.split("?")[1] || "").replace("tab=", "") || "list";
  const tabs = [["list", "💳 Payments"], ...(isAdmin() ? [["setup", "⚙️ Set up M-PESA"]] : [])];
  el.innerHTML = `<div class="page-head"><div><h1>M-PESA Payments</h1><p class="muted">Send an M-PESA PIN prompt to any phone: fees, lunch, trips, ID cards, visitor parking. The result appears here automatically.</p></div></div>${tabsBar(tabs, cur)}<div id="ptab"></div>`;
  const show = (k) => { $$("[data-ptab]").forEach((b) => b.classList.toggle("on", b.dataset.ptab === k)); history.replaceState(null, "", "#payments?tab=" + k); S.timers.forEach(clearTimeout); S.timers = []; ({ list: payList, setup: paySetup }[k] || payList)($("#ptab")); };
  $$("[data-ptab]").forEach((b) => (b.onclick = () => show(b.dataset.ptab)));
  show(tabs.some(([k]) => k === cur) ? cur : "list");
}
async function payList(el) {
  el.innerHTML = `<div class="grid two" style="grid-template-columns:minmax(280px,380px) 1fr">
    <div class="card"><h2>Request a payment</h2>${isStaff() ? `<form id="pf" style="display:flex;flex-direction:column;gap:10px">
      <label>Payer's M-PESA phone<input name="phone" required placeholder="0712 345 678" inputmode="tel"></label>
      <label>Amount (KES)<input name="amount" type="number" min="1" step="1" required placeholder="500"></label>
      <label>For<input name="description" maxlength="13" placeholder="Lunch / Fees / Trip" value="Payment"></label>
      <label>Account / reference<input name="reference" maxlength="12" placeholder="e.g. admission no."></label>
      <label>Person (optional)<input name="person" list="pay-people" placeholder="type a name…"><datalist id="pay-people"></datalist></label>
      <button class="btn primary">📲 Send M-PESA prompt</button><div id="pf-live"></div></form>` : `<div class="callout warn">View-only accounts cannot request payments.</div>`}</div>
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0">Payments</h2><div class="small muted" id="pay-tot"></div>
      <div style="display:flex;gap:6px"><input type="date" id="pay-day"><button class="btn small" id="pay-csv">⬇ CSV</button></div></div><div id="pay-table" style="margin-top:10px"></div></div></div>`;
  let people = [];
  if ($("#pf")) api("/api/people").then((ps) => { people = ps; $("#pay-people").innerHTML = ps.map((p) => `<option value="${esc(p.name)}">${esc(p.person_code || "")} ${esc(p.group_name || "")}</option>`).join(""); });
  const load = async () => {
    if (!$("#pay-table")) return;
    const r = await api(`/api/payments?day=${$("#pay-day").value}&limit=500`);
    $("#pay-tot").innerHTML = `Today: <b>KES ${Number(r.paid_today).toLocaleString()}</b> from ${r.paid_today_count} payment${r.paid_today_count === 1 ? "" : "s"}`;
    $("#pay-table").innerHTML = r.items.length ? `<div class="table-wrap"><table><thead><tr><th>Time</th><th>Phone</th><th>KES</th><th>For</th><th>Status</th><th>Receipt</th></tr></thead><tbody>${r.items.map((p) => `<tr>
      <td class="small"><b>${esc(p.ts.slice(11, 16))}</b> ${esc(p.ts.slice(5, 10))}</td><td class="small">${esc(p.phone)}${p.person_name ? `<div class="muted">${esc(p.person_name)}</div>` : ""}</td><td><b>${Number(p.amount).toLocaleString()}</b></td>
      <td class="small">${esc(p.description || "")}<div class="muted">${esc(p.reference || "")}${p.purpose === "licence" ? " · licence" : ""}</div></td><td>${statusBadgeX(PAY_ST, p.status)}${p.status !== "paid" && p.result_desc ? `<div class="small muted">${esc(p.result_desc)}</div>` : ""}</td><td class="small"><b>${esc(p.receipt || "")}</b></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No payments yet</div>`;
    if (r.items.some((p) => p.status === "pending")) later(load, 4000);
  };
  $("#pay-day").onchange = load;
  $("#pay-csv").onclick = () => download(`/api/payments/export/csv?start=${$("#pay-day").value}&end=${$("#pay-day").value}`, "mpesa-payments.csv");
  if ($("#pf")) $("#pf").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target; const per = people.find((p) => p.name === f.person.value);
    const btn = $("button", f); btn.disabled = true;
    try {
      const r = await api("/api/payments/stk", { method: "POST", body: { phone: f.phone.value, amount: +f.amount.value, description: f.description.value, reference: f.reference.value || (per && per.person_code) || "", person_id: per ? per.id : null } });
      $("#pf-live").innerHTML = `<div class="callout">📲 ${esc(r.message)}</div>`;
      const poll = async () => {
        if (!$("#pf-live")) return;
        const p = await api(`/api/payments/${r.id}`);
        if (p.status === "pending") return later(poll, 3000);
        $("#pf-live").innerHTML = p.status === "paid" ? `<div class="callout ok">✓ Paid KES ${Number(p.amount).toLocaleString()}${p.receipt ? " · receipt <b>" + esc(p.receipt) + "</b>" : ""}</div>` : `<div class="callout bad">✕ ${esc(p.result_desc || p.status)}</div>`;
        load();
      };
      later(poll, 5000); load();
    } catch (err) { toast(err.message, "err"); }
    btn.disabled = false;
  };
  load();
}
async function paySetup(el) {
  const s = await api("/api/settings");
  const v = (k) => esc(s[k] || "");
  el.innerHTML = `<form id="mf" class="grid two"><div class="card"><h2>Safaricom Daraja</h2>
    <div class="form-grid"><label>Environment<select name="mpesa_env"><option value="sandbox">Sandbox (testing)</option><option value="live">Live (real money)</option></select></label>
      <label>Type<select name="mpesa_type"><option value="paybill">Paybill</option><option value="till">Till number (Buy Goods)</option></select></label>
      <label>Consumer key<input name="mpesa_key" value="${v("mpesa_key")}"></label><label>Consumer secret<input name="mpesa_secret" type="password" value="${v("mpesa_secret")}"></label>
      <label id="sc-l">Paybill number<input name="mpesa_shortcode" value="${v("mpesa_shortcode")}" placeholder="174379 in sandbox"></label><label>Passkey<input name="mpesa_passkey" type="password" value="${v("mpesa_passkey")}"></label>
      <label data-till>Till number<input name="mpesa_till" value="${v("mpesa_till")}"></label>
      <label>Default account name<input name="mpesa_account" maxlength="12" value="${v("mpesa_account")}"></label>
      <label class="full">Public https address (optional)<input name="public_url" value="${v("public_url")}" placeholder="https://aurascan.myschool.ac.ke"><span class="small muted">Not needed: AuraScan checks the result with Safaricom itself every few seconds. With a public address, results arrive instantly.</span></label></div>
    <button class="btn primary" style="margin-top:12px">Save M-PESA settings</button></div>
    <div class="card"><h2>How to get these</h2><div class="kv-list"><span>1</span><div>Go to <b>developer.safaricom.co.ke</b>, sign up, and create an app with <i>Lipa na M-PESA Sandbox</i>. Copy the consumer key and secret.</div>
      <span>2</span><div>Test with sandbox shortcode <b>174379</b> and the sandbox passkey from the Daraja “Test credentials” page.</div>
      <span>3</span><div>To go live, apply for <i>Go Live</i> on the portal with your Paybill / Till. Safaricom emails the live passkey.</div>
      <span>Till</span><div>For a Till, the “Paybill number” box is your <b>store / head-office number</b>, and the Till box is the till that receives the money.</div></div></div></form>`;
  const f = $("#mf");
  f.mpesa_env.value = s.mpesa_env || "sandbox"; f.mpesa_type.value = s.mpesa_type || "paybill";
  const sync = () => { $("[data-till]", f).style.display = f.mpesa_type.value === "till" ? "" : "none"; $("#sc-l").firstChild.textContent = f.mpesa_type.value === "till" ? "Store / head-office number" : "Paybill number"; };
  f.mpesa_type.onchange = sync; sync();
  f.onsubmit = async (e) => { e.preventDefault(); const b = {}; $$("input[name],select[name]", f).forEach((x) => (b[x.name] = x.value)); try { await saveSettings(b); toast("M-PESA settings saved", "ok"); } catch (err) { toast(err.message, "err"); } };
}

/* =====================================================================
   LICENCE
   ===================================================================== */
const LIC_ST = { active: ["b-green", "Licensed"], trial: ["b-blue", "Free trial"], trial_ended: ["b-red", "Trial ended"], expired: ["b-red", "Expired"], over_limit: ["b-amber", "Over plan limit"], wrong_install: ["b-red", "Key for another install"],
  revoked: ["b-red", "Revoked"], checkin_overdue: ["b-red", "Check-in overdue"], clock: ["b-red", "Clock wrong"] };
const LIMITED_KEEPS = "Recognition, attendance, doors, roll call, pick-up checks, alerts to guardians, visitors, kiosks and devices, backups, viewing records and exporting your data";
const LIMITED_PAUSED = "adding / registering people, imports, reports and insights, payroll, bulk SMS, settings changes and new set-up";
async function licCheckNow(after) {
  try { const r = await api("/api/licence/checkin", { method: "POST" }); toast(r.message || (r.checked ? "Checked" : "Could not check"), r.checked && !r.limited ? "ok" : "err"); after && after(r); }
  catch (e) { toast(e.message, "err"); }
}
async function pageLicence(el) {
  const L = await api("/api/licence");
  const s = isAdmin() ? await api("/api/settings") : {};
  const ci = L.checkin || {}, sel = L.seller || {};
  el.innerHTML = `<div class="page-head"><div><h1>Licence</h1><p class="muted">Your AuraScan plan from <b>${esc(sel.name || "your supplier")}</b>. Safety features always keep working: if the licence has a problem, AuraScan only goes into <b>Limited mode</b>.</p></div></div>
  ${L.limited ? `<div class="callout bad" style="margin-bottom:16px"><div><b style="font-size:15px">⛔ Limited mode</b><div style="margin-top:4px">${esc(L.limited_reason)}</div>
    <div class="small" style="margin-top:8px">✔ <b>Still working:</b> ${LIMITED_KEEPS}.<br>⏸ <b>Paused:</b> ${LIMITED_PAUSED}.</div>
    <div style="display:flex;gap:8px;margin-top:10px;flex-wrap:wrap"><button class="btn small" id="lc-now2">↻ Check now</button>${sel.contact ? `<span class="small">Contact: <b>${esc(sel.contact)}</b></span>` : ""}</div></div></div>` : ""}
  <div class="grid two"><div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2 style="margin:0">Status</h2>${statusBadgeX(LIC_ST, L.state)}</div>
    <div class="kv-list" style="margin-top:14px">${!L.org ? `<span>Trial</span><div>${L.trial_days_left ?? 0} day(s) left of 30</div>` : `<span>Licensed to</span><div><b>${esc(L.org)}</b></div><span>Plan</span><div>${esc(L.plan)}</div><span>Valid until</span><div>${esc(L.expires)} (${L.days_left} days)</div><span>People</span><div>${L.people} active${L.max_people ? ` of ${L.max_people}` : " · unlimited"}</div>`}
      <span>Install ID</span><div><code>${esc(L.install_id)}</code> <button class="btn small ghost" id="lc-copy" title="Copy">Copy</button></div>
      <span>Supplier</span><div>${esc(sel.name || "-")}${sel.contact ? `<div class="small muted">${esc(sel.contact)}</div>` : ""}</div>
      <span>Supplier key</span><div>${L.fingerprint ? `<code class="small">${esc(L.fingerprint)}</code>` : `<span style="color:var(--red)">missing (app/license_pub.pem): ask your supplier for the supplier key pack</span>`}</div></div>
    ${L.reminder && !L.limited ? `<div class="callout warn" style="margin-top:12px">${esc(L.reminder)}</div>` : ""}
    ${ci.required ? `<h2 style="margin-top:18px">Licence check-in</h2><div class="kv-list"><span>Checks every</span><div>6 hours while online (must succeed at least every ${ci.every_days} days)</div>
      <span>Last check-in</span><div>${esc(ci.last || "not yet")}</div><span>Pass valid until</span><div>${esc(ci.until || "-")}</div>
      ${ci.error ? `<span>Last problem</span><div style="color:var(--red)">${esc(ci.error)}</div>` : ""}</div>
      <button class="btn" id="lc-now" style="margin-top:10px">↻ Check now</button>` : ""}
    ${isAdmin() ? `<h2 style="margin-top:18px">Enter a licence key</h2><textarea id="lk" rows="3" placeholder="AURA1.…" style="width:100%;font-family:monospace;font-size:12px"></textarea><button class="btn primary" id="lk-go" style="margin-top:8px">Activate</button>` : ""}
  </div>
  <div class="card"><h2>Renew with M-PESA</h2>${L.vendor_url ? `<div id="plans"><div class="spinner"></div></div>` : `<p class="muted small">Send your <b>Install ID</b> to your AuraScan supplier to get a licence key, then paste it on the left.</p>`}
    ${isAdmin() ? `<details style="margin-top:14px"><summary style="cursor:pointer;font-weight:700">Supplier address</summary><p class="small muted">Normally filled in automatically from your licence. Only change it if your supplier tells you to.</p><div style="display:flex;gap:8px;margin-top:8px"><input id="vurl" value="${esc(s.lic_supplier_url || "")}" placeholder="${esc(L.vendor_url || "https://seller.example.co.ke")}"><button class="btn" id="vurl-go">Save</button></div></details>` : ""}
  </div></div>`;
  if ($("#lc-copy")) $("#lc-copy").onclick = () => { navigator.clipboard?.writeText(L.install_id); toast("Install ID copied", "ok"); };
  ["#lc-now", "#lc-now2"].forEach((id) => { if ($(id)) $(id).onclick = () => licCheckNow(() => route()); });
  if ($("#lk-go")) $("#lk-go").onclick = async () => { try { const r = await api("/api/licence", { method: "POST", body: { key: $("#lk").value } }); toast(r.limited ? "Key saved, but: " + r.limited_reason : "Licence activated", r.limited ? "err" : "ok"); route(); } catch (e) { toast(e.message, "err"); } };
  if ($("#vurl-go")) $("#vurl-go").onclick = async () => { try { const r = await api("/api/licence/supplier", { method: "POST", body: { url: $("#vurl").value.trim() } }); toast(r.message || "Saved", r.checked === false ? "err" : "ok"); route(); } catch (e) { toast(e.message, "err"); } };
  if (L.vendor_url && $("#plans")) {
    try {
      const P = await api("/api/licence/plans");
      $("#plans").innerHTML = `<p class="small muted">From <b>${esc(P.seller)}</b></p><div style="display:flex;flex-direction:column;gap:8px">${Object.entries(P.plans).map(([k, p]) => `<label class="card" style="padding:10px 14px;display:flex;gap:10px;align-items:center;cursor:pointer;box-shadow:none;border:1px solid var(--line)"><input type="radio" name="plan" value="${k}" ${k === (L.plan || "standard") ? "checked" : ""}><div style="flex:1"><b>${esc(p.label || k)}</b><div class="small muted">${p.max_people ? "Up to " + p.max_people + " people" : "Unlimited people"}</div></div><b>KES ${Number(p.price_month).toLocaleString()}/month</b></label>`).join("")}</div>
        ${isAdmin() ? `<div class="form-grid" style="margin-top:10px"><label>Months<select id="rm">${[1, 3, 6, 12].map((m) => `<option ${m === 12 ? "selected" : ""}>${m}</option>`).join("")}</select></label><label>M-PESA phone<input id="rp" placeholder="0712 345 678"></label></div><button class="btn primary" id="rgo" style="margin-top:10px;width:100%">📲 Pay with M-PESA</button><div id="rlive" style="margin-top:8px"></div>` : ""}`;
      if ($("#rgo")) $("#rgo").onclick = async () => {
        try {
          const r = await api("/api/licence/renew", { method: "POST", body: { plan: $("input[name=plan]:checked").value, months: +$("#rm").value, phone: $("#rp").value } });
          $("#rlive").innerHTML = `<div class="callout">📲 ${esc(r.message)}</div>`;
          const poll = async () => { if (!$("#rlive")) return; try { const st = await api(`/api/licence/renew/${r.ref}`); if (st.status === "pending") return later(poll, 4000);
            if (st.installed) { toast("Paid: licence installed ✓", "ok"); route(); } else $("#rlive").innerHTML = `<div class="callout bad">✕ ${esc(st.result || st.status)}</div>`; } catch (e) { later(poll, 5000); } };
          later(poll, 6000);
        } catch (e) { toast(e.message, "err"); }
      };
    } catch (e) { $("#plans").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; }
  }
}

/* licence banner: Limited mode (everyone) / reminders (admins) */
(async function licenceBanner() {
  const wait = () => new Promise((r) => setTimeout(r, 1500));
  for (let i = 0; i < 20 && !(S.user && S.banners); i++) await wait();
  if (!S.user) return;
  try {
    const L = await api("/api/licence");
    S.banners = (S.banners || []).filter((h) => !h.includes("lic-banner"));
    if (L.limited) {
      S.banners.push(`<div id="lic-banner" class="readonly-banner app-banner" style="background:var(--soft-red);color:var(--red-ink);flex-wrap:wrap;gap:8px">⛔ <b>Limited mode.</b> ${esc(L.limited_reason)} <span class="small">Recognition, attendance, doors and roll call keep working.</span>
        <span style="margin-left:auto;display:flex;gap:10px"><a style="font-weight:750;cursor:pointer" onclick="licCheckNow(()=>location.reload())">↻ Check now</a><a style="font-weight:750;cursor:pointer" onclick="location.hash='licence'">Licence →</a></span></div>`);
    } else if (L.reminder && S.user.role === "admin") {
      S.banners.push(`<div id="lic-banner" class="readonly-banner app-banner" style="background:var(--soft-amber);color:var(--amber-ink)">🔑 ${esc(L.reminder)} <a style="margin-left:auto;font-weight:750;cursor:pointer" onclick="location.hash='licence'">Licence →</a></div>`);
    }
    showBanners();
  } catch {}
})();

Object.assign(pages, { messages: pageMessages, payments: pagePayments, licence: pageLicence });

/* =====================================================================
   FACE DEVICES & GATE TABLETS  (external terminals: ZKTeco / Hikvision / Dahua / any system,
   and Android gate tablets). They work side by side with AuraScan's own cameras.
   ===================================================================== */
const DEV_BRANDS = {
  zkteco: ["🟦", "ZKTeco / Biotime face terminal", "The terminal sends every scan to AuraScan (ADMS “Cloud server” setting). Nothing to install on the terminal."],
  hikvision: ["🟥", "Hikvision face terminal (DS-K1T…)", "AuraScan reads scans from the terminal over the network (ISAPI) and can send people + faces to it."],
  dahua: ["🟧", "Dahua face terminal (ASI…)", "AuraScan reads scans from the terminal over the network and can send people + faces to it."],
  webhook: ["🔗", "Any other device or system (web link)", "Any terminal, door controller, app or script reports a recognised person by calling a private AuraScan link."],
};
const DEV_ST = { online: ["b-green", "Online"], waiting: ["b-amber", "Waiting for approval"], offline: ["b-red", "Offline"], new: ["b-gray", "Not connected yet"] };
let DEV_SRV = null;
async function devServer() { if (!DEV_SRV) { try { DEV_SRV = await api("/api/devices/server-info"); } catch { DEV_SRV = { ips: [], http_port: 8000 }; } } return DEV_SRV; }
const ago = (ts) => { if (!ts) return "never"; const s = (Date.now() - new Date(ts.replace(" ", "T")).getTime()) / 1000; return s < 90 ? "just now" : s < 3600 ? Math.round(s / 60) + " min ago" : s < 86400 ? Math.round(s / 3600) + " h ago" : ts.slice(0, 16); };

async function pageDevices(el) {
  const cur = (location.hash.split("?")[1] || "").replace("tab=", "") || "devices";
  const tabs = [["devices", "📟 Face terminals"], ["tablets", "📱 Gate tablets"], ["punches", "🧾 Device scans"]];
  el.innerHTML = `<div class="page-head"><div><h1>Face Devices & Tablets</h1><p class="muted">Use AuraScan's own cameras, <b>or</b> your own face-scanning terminals (ZKTeco, Hikvision, Dahua, any brand), <b>or</b> Android gate tablets: all at the same time. Every scan lands in the same attendance, alerts, SMS and reports.</p></div></div>
    ${tabsBar(tabs, cur)}<div id="ptab"></div>`;
  const show = (k) => { $$("[data-ptab]").forEach((b) => b.classList.toggle("on", b.dataset.ptab === k)); history.replaceState(null, "", "#devices?tab=" + k); S.timers.forEach(clearTimeout); S.timers = []; ({ devices: devList, tablets: tabletList, punches: devPunches }[k] || devList)($("#ptab")); };
  $$("[data-ptab]").forEach((b) => (b.onclick = () => show(b.dataset.ptab)));
  show(tabs.some(([k]) => k === cur) ? cur : "devices");
}

async function devList(el) {
  const [ds, srv] = await Promise.all([api("/api/devices"), devServer()]);
  await loadCheckpoints();
  const waiting = ds.filter((d) => !d.approved);
  el.innerHTML = `
  ${waiting.map((d) => `<div class="callout warn" style="margin-bottom:12px"><div style="font-size:22px">📟</div><div style="flex:1"><b>A new ZKTeco terminal is calling AuraScan</b>: serial <b>${esc(d.serial)}</b> from ${esc(d.last_ip || "?")}${d.info ? ` · ${esc(d.info.split(",")[0])}` : ""}.<div class="small">Approve it only if it is yours. Its scans are kept on the terminal until you do.</div></div>${isAdmin() ? `<button class="btn primary small" data-dvapprove="${d.id}">Approve</button> <button class="btn small danger" data-dvdel="${d.id}">Ignore</button>` : ""}</div>`).join("")}
  <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px"><h2 style="margin:0">Face terminals</h2>${isAdmin() ? `<button class="btn primary" id="dv-add">+ Add a face terminal</button>` : ""}</div>
  ${ds.filter((d) => d.approved).length ? `<div class="table-wrap"><table><thead><tr><th>Terminal</th><th>Status</th><th>Check-point</th><th>Scans today</th><th>People on terminal</th><th></th></tr></thead><tbody>${ds.filter((d) => d.approved).map((d) => {
    const st = d.enabled ? (d.online ? "online" : d.status === "offline" ? "offline" : d.last_seen ? "offline" : "new") : null;
    const b = st ? DEV_ST[st] : ["b-gray", "Turned off"];
    const sy = d.sync || {};
    return `<tr>
      <td><b>${esc(d.name)}</b><div class="small muted">${DEV_BRANDS[d.brand][0]} ${esc(DEV_BRANDS[d.brand][1].split(" (")[0])}${d.host ? " · " + esc(d.host) : ""}${d.serial ? " · SN " + esc(d.serial) : ""}</div></td>
      <td><span class="badge ${b[0]}">${b[1]}</span><div class="small muted">last contact ${esc(ago(d.last_seen))}</div>${d.error ? `<div class="small" style="color:var(--red);max-width:260px">${esc(d.error)}</div>` : ""}</td>
      <td>${esc(d.checkpoint || d.name)}<div class="small muted">${d.use_device_inout ? "uses the terminal's in/out keys" : "AuraScan decides in/out"}</div></td>
      <td><b>${d.punches_today}</b>${d.unmatched ? `<div><a href="javascript:void 0" class="small" data-dvun="${d.id}" style="color:var(--amber-ink)">⚠ ${d.unmatched} unknown user number${d.unmatched > 1 ? "s" : ""}</a></div>` : ""}</td>
      <td class="small">${d.brand === "webhook" ? `<span class="muted">n/a</span>` : d.sync_people ? `${sy.ok || 0} sent${sy.queued ? ` · ${sy.queued} on the way` : ""}${sy.error ? ` · <a href="javascript:void 0" data-dvsync="${d.id}" style="color:var(--red)">${sy.error} problem${sy.error > 1 ? "s" : ""}</a>` : ""}<div><a href="javascript:void 0" data-dvsync="${d.id}">details</a></div>` : `<span class="muted">Not sending people</span>`}</td>
      <td style="white-space:nowrap">${isAdmin() ? `<button class="btn small" data-dvtest="${d.id}">Test</button> <button class="btn small" data-dvpunch="${d.id}" title="Pretend the terminal recognised someone">Try a scan</button> ${d.brand !== "webhook" && d.sync_people ? `<button class="btn small" data-dvsyncnow="${d.id}">Send people now</button> ` : ""}<button class="btn small" data-dvedit="${d.id}">Edit</button> <button class="btn small danger" data-dvdel="${d.id}">✕</button>` : ""}</td></tr>`;
  }).join("")}</tbody></table></div>` : `<div class="empty">No face terminals yet.${isAdmin() ? ` Click <b>+ Add a face terminal</b>. You can keep using AuraScan's own cameras at the same time.` : ""}</div>`}</div>
  <div class="grid two" style="margin-top:16px">
    <div class="card"><h2>Which should I use?</h2><div class="kv-list">
      <span>AuraScan cameras</span><div>Any webcam, phone, tablet or CCTV. Best anti-spoofing (live face check) and the cheapest.</div>
      <span>Face terminals</span><div>Wall-mounted ZKTeco / Hikvision / Dahua units. Work even when the AuraScan computer is off: they store scans and send them later.</div>
      <span>Gate tablets</span><div>A cheap Android tablet at the gate. Keeps working when the Wi-Fi drops and uploads afterwards.</div>
      <span>All together</span><div>Yes. A person scanned by a terminal and then a camera a few seconds later is counted <b>once</b>.</div></div></div>
    <div class="card"><h2>This computer's address</h2><p class="small muted" style="margin-top:0">Terminals on the same network connect to:</p>
      <div class="kv-list"><span>IP address</span><div><b>${esc(srv.ips.join(", ") || "see ipconfig")}</b></div><span>Port</span><div><b>${srv.http_port}</b></div>${srv.public ? `<span>Public link</span><div>${esc(srv.public)}</div>` : ""}</div>
      <p class="small muted">Give this computer a fixed IP in your router (DHCP reservation) so terminals always find it.</p></div>
  </div>`;
  const reload = () => devList(el);
  if ($("#dv-add")) $("#dv-add").onclick = () => devModal(null, reload);
  $$("[data-dvapprove]").forEach((b) => (b.onclick = async () => { const d = ds.find((x) => x.id == b.dataset.dvapprove); await api(`/api/devices/${d.id}/approve`, { method: "POST" }); toast("Approved: now give it a name", "ok"); devModal({ ...d, approved: 1 }, reload); reload(); }));
  $$("[data-dvedit]").forEach((b) => (b.onclick = () => devModal(ds.find((d) => d.id == b.dataset.dvedit), reload)));
  $$("[data-dvdel]").forEach((b) => (b.onclick = async () => { if (confirm("Remove this terminal from AuraScan? Its past scans stay in the records.")) { await api(`/api/devices/${b.dataset.dvdel}`, { method: "DELETE" }); reload(); } }));
  $$("[data-dvtest]").forEach((b) => (b.onclick = async () => { b.disabled = true; try { const r = await api(`/api/devices/${b.dataset.dvtest}/test`, { method: "POST" }); toast(r.message, r.ok ? "ok" : "err"); } catch (e) { toast(e.message, "err"); } b.disabled = false; reload(); }));
  $$("[data-dvsyncnow]").forEach((b) => (b.onclick = async () => { b.disabled = true; try { const r = await api(`/api/devices/${b.dataset.dvsyncnow}/sync`, { method: "POST" }); toast(`Sent ${r.pushed} · removed ${r.removed}${r.errors ? ` · ${r.errors} problem(s)` : ""}`, r.errors ? "err" : "ok"); } catch (e) { toast(e.message, "err"); } b.disabled = false; reload(); }));
  $$("[data-dvsync]").forEach((b) => (b.onclick = () => devSyncModal(ds.find((d) => d.id == b.dataset.dvsync))));
  $$("[data-dvun]").forEach((b) => (b.onclick = () => devUnmatchedModal(ds.find((d) => d.id == b.dataset.dvun), reload)));
  $$("[data-dvpunch]").forEach((b) => (b.onclick = () => devPunchModal(ds.find((d) => d.id == b.dataset.dvpunch), reload)));
  if (onPage("devices")) later(() => { if (onPage("devices") && $("#modal").classList.contains("hidden") && $("[data-ptab=devices].on")) reload(); }, 20000);
}

function devSteps(brand, d, srv) {
  const ip = srv.ips[0] || "THIS-COMPUTER-IP", port = srv.http_port || 8000;
  const link = d?.webhook_path ? (srv.public || `http://${ip}:${port}`) + d.webhook_path : "";
  if (brand === "zkteco") return `<ol class="small" style="margin:6px 0 0 18px;line-height:1.7">
    <li>On the terminal: <b>Menu → Comm. → Cloud Server Setting</b> (some models: <b>ADMS</b>).</li>
    <li>Server address: <b>${esc(ip)}</b> · Port: <b>${port}</b> · HTTPS: <b>off</b> · Domain name: <b>off</b>.</li>
    <li>Save and restart the terminal. Within a minute it appears here as <b>waiting for approval</b>. Click <b>Approve</b>.</li>
    <li>The terminal's <b>User ID</b> must be the person's <b>ID number</b> in AuraScan (or turn on “use AuraScan numbers”).</li></ol>`;
  if (brand === "hikvision") return `<ol class="small" style="margin:6px 0 0 18px;line-height:1.7">
    <li>Find the terminal's IP address (on the terminal: <b>Comm. → Network</b>) and its admin password.</li>
    <li>Type them below and click <b>Save</b>, then <b>Test</b>. AuraScan checks for new scans every few seconds.</li>
    <li>Optional, instant: in the terminal's web page → <b>Network → Advanced → HTTP Listening</b>, set<br>${d?.webhook_path ? `<code style="word-break:break-all">${esc(link)}</code>` : "<i>(the link appears after saving)</i>"}</li>
    <li>The terminal's <b>Employee No.</b> must match the person's <b>ID number</b> in AuraScan, or turn on “Send people to the terminal”.</li></ol>`;
  if (brand === "dahua") return `<ol class="small" style="margin:6px 0 0 18px;line-height:1.7">
    <li>Find the terminal's IP address and admin password (on the terminal: <b>Connection → Network</b>).</li>
    <li>Type them below, <b>Save</b>, then <b>Test</b>. AuraScan reads new scans every few seconds.</li>
    <li>The terminal's <b>User ID</b> must match the person's <b>ID number</b> in AuraScan, or turn on “Send people to the terminal”.</li></ol>`;
  return `<ol class="small" style="margin:6px 0 0 18px;line-height:1.7">
    <li>Save first to get this device's private link.</li>
    <li>Your device / system calls it each time it recognises someone:<br>${link ? `<code style="word-break:break-all">${esc(link)}</code> <button type="button" class="btn small" data-copy="${esc(link)}">Copy</button>` : "<i>(link appears after saving)</i>"}</li>
    <li>Send <b>user_id</b> (the ID number), optionally <b>time</b>, <b>direction</b> (in/out) and <b>result</b> (granted / denied / unknown), as JSON, a form or in the link:<br><code>${link ? esc(link) : "…/event"}?user_id=S200&direction=in</code></li></ol>`;
}

async function devModal(d, done) {
  const srv = await devServer();
  const close = openModal(`<div class="modal-head"><h2>${d ? "Edit face terminal" : "Add a face terminal"}</h2><button class="x" data-close>✕</button></div>
  <form id="dvform" class="form-grid">
    <label class="full">Make<select name="brand" ${d ? "disabled" : ""}>${Object.entries(DEV_BRANDS).map(([k, [i, n]]) => `<option value="${k}" ${k === (d?.brand || "zkteco") ? "selected" : ""}>${i} ${n}</option>`).join("")}</select><span class="small muted" id="dv-hint"></span></label>
    <div class="full callout" style="display:block" id="dv-steps"></div>
    <label>Name<input name="name" required value="${esc(d?.name || "")}" placeholder="e.g. Main gate terminal"></label>
    <label>Check-point (where it is)<input name="checkpoint" list="dv-cps" value="${esc(d?.checkpoint || "")}" placeholder="e.g. Main Entrance"><datalist id="dv-cps">${CP_CACHE.map((c) => `<option value="${esc(c.name)}">`).join("")}</datalist></label>
    <label data-b="zkteco">Serial number<input name="serial" value="${esc(d?.serial || "")}" placeholder="Menu → System Info → Device Info"></label>
    <label data-b="zkteco">Only accept from IP (optional)<input name="allowed_ip" value="${esc(d?.allowed_ip || "")}" placeholder="192.168.1.201"></label>
    <label data-b="hikvision dahua">Terminal IP address<input name="host" value="${esc(d?.host || "")}" placeholder="192.168.1.64"></label>
    <label data-b="hikvision dahua">User name<input name="username" value="${esc(d?.username || "admin")}" autocomplete="off"></label>
    <label data-b="hikvision dahua">Password<input name="password" type="password" value="${esc(d?.password || "")}" autocomplete="new-password"></label>
    <label>Terminal user number =<select name="id_field"><option value="code" ${d?.id_field !== "id" ? "selected" : ""}>Person's ID number in AuraScan</option><option value="id" ${d?.id_field === "id" ? "selected" : ""}>AuraScan's own number (#)</option></select></label>
    <label class="switch full"><input type="checkbox" name="use_device_inout" ${!d || d.use_device_inout ? "checked" : ""}><i></i>Use the terminal's check-in / check-out keys (if people press them)</label>
    <label class="switch full" data-b="zkteco hikvision dahua"><input type="checkbox" name="sync_people" ${d?.sync_people ? "checked" : ""}><i></i>Send people + their face (from AuraScan's live scans) to the terminal, and remove people who leave or are blocked</label>
    <label class="full" data-b="zkteco hikvision dahua">Only send these roles (blank = everyone)<input name="sync_roles" value="${esc(d?.sync_roles || "")}" placeholder="Staff, Teacher"></label>
    <label class="switch full"><input type="checkbox" name="enabled" ${!d || d.enabled ? "checked" : ""}><i></i>Terminal active</label>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end">${d && ["hikvision", "zkteco"].includes(d.brand) ? `<button type="button" class="btn" id="dv-import">Read user list from terminal</button>` : ""}<button class="btn primary">Save</button></div>
  </form>`);
  const f = $("#dvform");
  const sync = () => {
    const b = f.brand.value;
    $$("[data-b]", f).forEach((x) => (x.style.display = x.dataset.b.split(" ").includes(b) ? "" : "none"));
    $("#dv-hint").textContent = DEV_BRANDS[b][2];
    $("#dv-steps").innerHTML = `<b>How to connect</b>${devSteps(b, d, srv)}`;
    $$("#dv-steps [data-copy]").forEach((x) => (x.onclick = () => { navigator.clipboard?.writeText(x.dataset.copy); toast("Copied", "ok"); }));
  };
  f.brand.onchange = sync; sync();
  if ($("#dv-import")) $("#dv-import").onclick = async () => { try { const r = await api(`/api/devices/${d.id}/import-users`, { method: "POST" }); toast(r.message || `Read ${r.count} users: their names now show next to unknown user numbers`, "ok"); } catch (e) { toast(e.message, "err"); } };
  f.onsubmit = async (e) => {
    e.preventDefault();
    const g = (n) => f[n].value.trim();
    const body = { name: g("name"), brand: f.brand.value, host: g("host"), username: g("username"), password: f.password.value, serial: g("serial"), checkpoint: g("checkpoint"), id_field: g("id_field"),
      use_device_inout: f.use_device_inout.checked, sync_people: f.sync_people.checked, sync_roles: g("sync_roles"), allowed_ip: g("allowed_ip"), enabled: f.enabled.checked };
    try {
      const r = await api(d ? `/api/devices/${d.id}` : "/api/devices", { method: d ? "PUT" : "POST", body });
      toast("Terminal saved", "ok"); close(); done();
      if (!d && r.webhook_path) devModal(r, done);          // show the private link straight away
      else if (["hikvision", "dahua"].includes(r.brand)) { const t = await api(`/api/devices/${r.id}/test`, { method: "POST" }); toast(t.message, t.ok ? "ok" : "err"); done(); }
    } catch (err) { toast(err.message, "err"); }
  };
}

async function devSyncModal(d) {
  const rows = await api(`/api/devices/${d.id}/sync`);
  const ST = { ok: ["b-green", "On terminal"], queued: ["b-blue", "On the way"], error: ["b-red", "Problem"] };
  openModal(`<div class="modal-head"><h2>People on ${esc(d.name)}</h2><button class="x" data-close>✕</button></div>
  <p class="small muted">Only people with a live face scan in AuraScan, access allowed and active are sent. The photo is the one taken during their AuraScan live scan.</p>
  ${rows.length ? `<div class="table-wrap" style="max-height:60vh;overflow:auto"><table><thead><tr><th>Name</th><th>Terminal no.</th><th>State</th><th>Last sent</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.name)}</b></td><td>${esc(r.user_key || "—")}</td><td><span class="badge ${(ST[r.state] || ST.error)[0]}">${(ST[r.state] || ST.error)[1]}</span>${r.error ? `<div class="small" style="color:var(--red)">${esc(r.error)}</div>` : ""}</td><td class="small">${esc(r.synced_at || "")}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nobody sent yet. People need a face scan in AuraScan first.</div>`}
  <div style="display:flex;justify-content:flex-end;margin-top:12px">${isAdmin() ? `<button class="btn" id="dvs-force">Send everyone again</button>` : ""}</div>`);
  if ($("#dvs-force")) $("#dvs-force").onclick = async () => { const r = await api(`/api/devices/${d.id}/sync?force=true`, { method: "POST" }); toast(`Sent ${r.pushed}${r.errors ? ` · ${r.errors} problem(s)` : ""}`, r.errors ? "err" : "ok"); devSyncModal(d); };
}

async function devUnmatchedModal(d, done) {
  const [rows, people] = await Promise.all([api(`/api/devices/${d.id}/unmatched`), api("/api/people")]);
  const opts = `<option value="">Choose a person…</option>${people.map((p) => `<option value="${p.id}">${esc(p.name)}${p.person_code ? " · " + esc(p.person_code) : ""}</option>`).join("")}`;
  const close = openModal(`<div class="modal-head"><h2>Unknown user numbers on ${esc(d.name)}</h2><button class="x" data-close>✕</button></div>
  <p class="small muted">The terminal recognised these people, but their user number doesn't match anyone's ID number in AuraScan. Link each to a person (or add them) and their earlier scans are recorded.</p>
  ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Terminal no.</th><th>Name on terminal</th><th>Scans</th><th>Link to</th><th></th></tr></thead><tbody>${rows.map((r, i) => `<tr><td><b>${esc(r.user_key)}</b></td><td>${esc(r.name || "—")}</td><td>${r.punches}<div class="small muted">last ${esc(r.last.slice(5, 16))}</div></td>
    <td><select id="un-p${i}" style="min-width:180px">${opts}</select><div class="small muted" style="margin-top:4px">or add as new: <input id="un-n${i}" value="${esc(r.name || "")}" placeholder="Full name" style="width:150px"></div></td>
    <td>${isStaff() ? `<button class="btn small primary" data-unl="${i}">Link</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">All user numbers are matched 🎉</div>`}`);
  $$("[data-unl]").forEach((b) => (b.onclick = async () => {
    const i = b.dataset.unl, pid = $(`#un-p${i}`).value;
    try { const r = await api(`/api/devices/${d.id}/link`, { method: "POST", body: { user_key: rows[i].user_key, person_id: pid ? +pid : null, create_name: pid ? "" : $(`#un-n${i}`).value } }); toast(`Linked · ${r.replayed} earlier scan(s) recorded${pid ? "" : ". Add a face scan for them in People to use AuraScan cameras too"}`, "ok"); close(); done(); }
    catch (e) { toast(e.message, "err"); }
  }));
}

async function devPunchModal(d, done) {
  const people = await api("/api/people");
  const close = openModal(`<div class="modal-head"><h2>Try a scan: ${esc(d.name)}</h2><button class="x" data-close>✕</button></div>
  <p class="small muted">Pretend the terminal recognised someone, to check attendance, SMS to parents and alerts work, without standing in front of it.</p>
  <form id="tpform" class="form-grid"><label class="full">Person<select name="pid">${people.map((p) => `<option value="${p.id}">${esc(p.name)}${p.person_code ? " · " + esc(p.person_code) : ""}</option>`).join("")}</select></label>
  <label class="full">Direction<select name="dir"><option value="">Let AuraScan decide</option><option value="in">In</option><option value="out">Out</option></select></label>
  <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Record test scan</button></div></form>`);
  $("#tpform").onsubmit = async (e) => {
    e.preventDefault();
    try { const r = await api(`/api/devices/${d.id}/test-punch`, { method: "POST", body: { person_id: +e.target.pid.value, direction: e.target.dir.value } });
      toast(r.message || `${r.name}: ${({ check_in: "checked in", check_out: "checked out", back_in: "back in", seen: "already recorded (counted once)", passage: "passage recorded" })[r.action] || r.type}`, r.duplicate ? "err" : "ok"); close(); done(); }
    catch (err) { toast(err.message, "err"); }
  };
}

async function devPunches(el) {
  const ds = await api("/api/devices");
  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  el.innerHTML = `<div class="card"><div style="display:flex;gap:10px;flex-wrap:wrap;align-items:end;margin-bottom:12px">
    <label>Terminal<select id="dp-dev"><option value="0">All terminals</option>${ds.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}</select></label>
    <label>Day<input type="date" id="dp-day" value="${today}"></label>
    <label class="switch" style="margin-bottom:6px"><input type="checkbox" id="dp-un"><i></i>Only unknown user numbers</label>
    <button class="btn" id="dp-go">↻ Refresh</button></div><div id="dp-t"><div class="spinner"></div></div></div>`;
  const R = { granted: ["b-green", "Recognised"], denied: ["b-red", "Refused"], unknown: ["b-amber", "Not recognised"] };
  const load = async () => {
    const rows = await api(`/api/device-punches?device_id=${$("#dp-dev").value}&day=${$("#dp-day").value}&unmatched=${$("#dp-un").checked}`);
    $("#dp-t").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>Time</th><th>Terminal</th><th>User no.</th><th>Person</th><th>Result</th><th>Recorded as</th></tr></thead><tbody>${rows.map((r) => `<tr><td><b>${esc(r.ts.slice(11, 19))}</b><div class="small muted">received ${esc((r.received_at || "").slice(11, 19))}</div></td><td>${esc(r.device || "")}</td><td>${esc(r.user_key.startsWith("unknown-") ? "—" : r.user_key)}</td><td>${r.person_id ? `<b>${esc(r.name)}</b>` : `<span class="muted">${r.user_key.startsWith("unknown-") ? "Face not recognised" : "Not linked"}</span>`}</td><td><span class="badge ${(R[r.result] || R.unknown)[0]}">${(R[r.result] || R.unknown)[1]}</span> <span class="small muted">${esc(r.method || "")}${r.direction ? " · " + esc(r.direction) : ""}</span></td><td>${esc({ check_in: "Checked in", check_out: "Checked out", back_in: "Back in", seen: "Already recorded", passage: "Passage" }[r.action] || "")}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No terminal scans for this day</div>`;
  };
  ["#dp-dev", "#dp-day", "#dp-un"].forEach((s) => ($(s).onchange = load)); $("#dp-go").onclick = load;
  load();
}

async function tabletList(el) {
  const [ks, srv, st] = await Promise.all([api("/api/kiosks"), devServer(), isAdmin() ? api("/api/settings") : Promise.resolve({})]);
  await loadCheckpoints();
  const urls = srv.kiosk_urls.length ? srv.kiosk_urls : [];
  el.innerHTML = `
  <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px"><h2 style="margin:0">Gate tablets</h2>${isAdmin() ? `<button class="btn primary" id="kt-add">+ Add a gate tablet</button>` : ""}</div>
  ${ks.length ? `<div class="table-wrap"><table><thead><tr><th>Tablet</th><th>Status</th><th>Check-point</th><th>Offline uploads</th><th></th></tr></thead><tbody>${ks.map((k) => `<tr>
    <td><b>${esc(k.name)}</b>${k.enabled ? "" : ` <span class="badge b-gray">Off</span>`}<div class="small muted">${esc((k.info || "").replace(/Mozilla\/5.0 \(|\).*$/g, "").slice(0, 60))}</div></td>
    <td>${k.paired ? `<span class="badge ${k.online ? "b-green" : "b-red"}">${k.online ? "Online" : "Offline"}</span><div class="small muted">last contact ${esc(ago(k.last_seen))}${k.battery ? " · 🔋 " + esc(k.battery) : ""}</div>${k.queued ? `<div class="small" style="color:var(--amber-ink)">📦 ${k.queued} saved offline, uploading</div>` : ""}` : k.pair_code ? `<span class="badge b-blue">Pair code</span> <b style="font-size:20px;letter-spacing:3px">${esc(k.pair_code)}</b><div class="small muted">valid 30 minutes</div>` : `<span class="badge b-gray">Not paired</span>`}</td>
    <td>${esc(k.checkpoint || k.name)}</td><td>${k.backlog_total || 0}</td>
    <td style="white-space:nowrap">${isAdmin() ? `<button class="btn small" data-ktcode="${k.id}">${k.paired ? "Pair again" : "New code"}</button> <button class="btn small" data-ktedit="${k.id}">Edit</button> <button class="btn small danger" data-ktdel="${k.id}">✕</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No gate tablets yet. Any Android tablet or phone (Android 8+, front camera) works.</div>`}</div>
  <div class="grid two" style="margin-top:16px">
    <div class="card"><h2>Set up a tablet (5 minutes)</h2><ol class="small" style="margin:0 0 0 18px;line-height:1.8">
      <li>Start AuraScan with <b>START-AURASCAN-HTTPS.bat</b> (tablet cameras need https).</li>
      <li>On the tablet open Chrome at:<br>${urls.length ? urls.map((u) => `<code>${esc(u)}</code>`).join("<br>") : `<code>https://THIS-COMPUTER-IP:8443/kiosk</code>`}<br><span class="muted">Accept the security warning once (“Advanced → Proceed”).</span></li>
      <li>Click <b>+ Add a gate tablet</b> here and type the 6-digit code on the tablet.</li>
      <li>Chrome menu ⋮ → <b>Add to Home screen</b>: it opens full-screen like an app.</li>
      <li>Optional: Android <b>Settings → Security → App pinning</b> so nobody can leave the gate screen.</li></ol></div>
    <div class="card"><h2>When the Wi-Fi drops</h2><p class="small" style="margin-top:0;line-height:1.6">The tablet keeps taking photos of faces at the gate and stores them safely on the tablet (up to ${esc(st.kiosk_offline_hours || "72")} hours). When the network is back it uploads them: AuraScan recognises each one, checks it is a real face, and records the arrival at the <b>time it really happened</b>, even if the tablet's clock is wrong.</p>
      ${isAdmin() ? `<form id="kt-set" class="form-grid" style="margin-top:10px"><label>Exit PIN for tablets<input name="pin" type="password" value="${esc(st.kiosk_exit_pin || "")}" placeholder="blank = admin password" autocomplete="new-password"></label>
      <label>Keep offline photos for (hours)<input name="hours" type="number" min="1" max="720" value="${esc(st.kiosk_offline_hours || "72")}"></label>
      <div class="full small muted">To leave the gate screen on a tablet, hold the logo (top-left) for 3 seconds.</div>
      <div class="full" style="display:flex;justify-content:flex-end"><button class="btn">Save</button></div></form>` : ""}</div>
  </div>`;
  const reload = () => tabletList(el);
  const kModal = (k) => {
    const close = openModal(`<div class="modal-head"><h2>${k ? "Edit gate tablet" : "Add a gate tablet"}</h2><button class="x" data-close>✕</button></div>
    <form id="ktform" class="form-grid"><label class="full">Name<input name="name" required value="${esc(k?.name || "")}" placeholder="e.g. Main gate tablet"></label>
    <label class="full">Check-point (where it stands)<input name="checkpoint" list="kt-cps" value="${esc(k?.checkpoint || "")}" placeholder="e.g. Main Entrance"><datalist id="kt-cps">${CP_CACHE.map((c) => `<option value="${esc(c.name)}">`).join("")}</datalist><span class="small muted">Use a check-point set to “Entry only” / “Exit only” for separate in and out tablets.</span></label>
    <label class="switch full"><input type="checkbox" name="enabled" ${!k || k.enabled ? "checked" : ""}><i></i>Tablet active</label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">${k ? "Save" : "Create pair code"}</button></div></form>`);
    $("#ktform").onsubmit = async (e) => {
      e.preventDefault(); const f = e.target;
      try { const r = await api(k ? `/api/kiosks/${k.id}` : "/api/kiosks", { method: k ? "PUT" : "POST", body: { name: f.name.value, checkpoint: f.checkpoint.value, enabled: f.enabled.checked } }); close(); reload(); if (!k) showCode(r); }
      catch (err) { toast(err.message, "err"); }
    };
  };
  const showCode = (k) => openModal(`<div class="modal-head"><h2>Pair “${esc(k.name)}”</h2><button class="x" data-close>✕</button></div>
    <div style="text-align:center;padding:10px 0 4px"><p class="muted">On the tablet, open the gate page and type:</p><div style="font-size:52px;font-weight:800;letter-spacing:12px;margin:8px 0">${esc(k.pair_code)}</div><p class="small muted">Valid for 30 minutes, works once.</p>
    ${urls.length ? `<p class="small">Gate page: ${urls.map((u) => `<code>${esc(u)}</code>`).join(" or ")}</p>` : ""}</div>`);
  if ($("#kt-add")) $("#kt-add").onclick = () => kModal(null);
  $$("[data-ktedit]").forEach((b) => (b.onclick = () => kModal(ks.find((k) => k.id == b.dataset.ktedit))));
  $$("[data-ktdel]").forEach((b) => (b.onclick = async () => { if (confirm("Remove this tablet? It will stop working until paired again.")) { await api(`/api/kiosks/${b.dataset.ktdel}`, { method: "DELETE" }); reload(); } }));
  $$("[data-ktcode]").forEach((b) => (b.onclick = async () => { const r = await api(`/api/kiosks/${b.dataset.ktcode}/pair-code`, { method: "POST" }); reload(); showCode(r); }));
  if ($("#kt-set")) $("#kt-set").onsubmit = async (e) => { e.preventDefault(); try { await api("/api/settings", { method: "PUT", body: { kiosk_exit_pin: e.target.pin.value, kiosk_offline_hours: String(e.target.hours.value || 72) } }); toast("Saved", "ok"); } catch (err) { toast(err.message, "err"); } };
  if (onPage("devices")) later(() => { if (onPage("devices") && $("#modal").classList.contains("hidden") && $("[data-ptab=tablets].on")) reload(); }, 20000);
}
Object.assign(pages, { devices: pageDevices });
