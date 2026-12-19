/* AuraScan: console frontend (vanilla JS, no build step) */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
const timeOf = (ts) => (ts ? ts.slice(11, 16) : "—");

/* ---------- Light / dark theme ---------- */
function setTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  localStorage.setItem("as_theme", t);
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-theme-toggle]")) setTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
});

const S = { token: localStorage.getItem("fid_token"), user: null, settings: {}, streams: [], timers: [] };

/* ---------- Terminology per organisation type ---------- */
function T() {
  const school = (S.settings.org_type || "school") === "school";
  return school
    ? { people: "Students & Staff", person: "Person", group: "Class / Form", code: "Admission / Staff No.", roles: ["Student", "Teacher", "Staff", "Visitor"] }
    : { people: "Employees", person: "Employee", group: "Department", code: "Employee No.", roles: ["Employee", "Manager", "Contractor", "Intern", "Visitor"] };
}

const MODES = { face_only: "Face scan only", face_or_password: "Face scan OR username & password", face_and_password: "Password AND face scan (2-step)" };

/* ---------- API ---------- */
async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: {}, credentials: "same-origin" };
  if (S.token) {
    // Send the session token by header AND query string: some preview proxies strip headers.
    o.headers["X-Auth-Token"] = S.token;
    path += (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(S.token);
  }
  if (opts.body instanceof FormData) o.body = opts.body;
  else if (opts.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opts.body); }
  const r = await fetch(path, o);
  if (r.status === 401 && !path.includes("/auth/login")) {
    logout("Your session could not be verified. Please sign in again.");
    throw new Error("Session expired");
  }
  if (!r.ok) {
    let msg = r.status === 429 ? "Too many attempts. Please wait and try again." : r.statusText;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {}
    throw new Error(msg);
  }
  const ct = r.headers.get("content-type") || "";
  return ct.includes("json") ? r.json() : r.text();
}
const img = (path) => `${path}?token=${encodeURIComponent(S.token)}`;

function toast(msg, kind = "") {
  const t = document.createElement("div");
  t.className = "toast " + kind; t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), 3800);
}

/* ---------- Camera helpers ---------- */
async function openCamera(video, deviceId) {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error(window.isSecureContext ? "This browser cannot use the camera." : `Browsers only allow the camera on a secure link. On the computer running AuraScan, open http://localhost:${location.port || 80} instead of ${location.host}. On other PCs, phones and tablets, start AuraScan with START-AURASCAN-HTTPS and open the https:// address (or use a Cloudflare tunnel link).`);
  const facing = deviceId === "__back" ? "environment" : "user";
  if (deviceId && deviceId.startsWith("__")) deviceId = "";
  const stream = await navigator.mediaDevices.getUserMedia({
    video: deviceId ? { deviceId: { exact: deviceId }, width: { ideal: 1280 }, height: { ideal: 720 } } : { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: facing },
    audio: false,
  });
  S.streams.push(stream);
  video.srcObject = stream;
  await video.play();
  return stream;
}
function stopCameras() {
  S.streams.forEach((s) => s.getTracks().forEach((t) => t.stop()));
  S.streams = [];
  S.timers.forEach(clearTimeout); S.timers = [];
}
function grabFrame(video, maxW = 640, quality = 0.85) {
  const w = video.videoWidth, h = video.videoHeight;
  const sc = Math.min(1, maxW / w);
  const c = document.createElement("canvas");
  c.width = Math.round(w * sc); c.height = Math.round(h * sc);
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  return { data: c.toDataURL("image/jpeg", quality), w: c.width, h: c.height };
}
const fileToDataURL = (f) => new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(f); });

/* ---------- Auth ---------- */
function logout(message) {
  stopCameras();
  fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
  localStorage.removeItem("fid_token"); S.token = null;
  $("#login-error").textContent = typeof message === "string" ? message : "";
  $("#app-view").classList.add("hidden"); $("#login-view").classList.remove("hidden");
  stopAlerts();
  loginBranding();
}
async function loginBranding() {
  try {
    const b = await (await fetch("/api/public/branding")).json();
    setAccent(b.accent);
    if (b.org_name && b.org_name !== "My Organization") {
      $("#login-org").classList.remove("hidden"); $("#login-org-name").textContent = b.org_name;
      if (b.logo) { $("#login-org-logo").src = b.logo; $("#login-org-logo").classList.remove("hidden"); }
    }
  } catch {}
}
function setAccent(a) {
  a = a || "aurora";
  if (a === "aurora") document.documentElement.removeAttribute("data-accent"); else document.documentElement.setAttribute("data-accent", a);
  localStorage.setItem("as_accent", a === "aurora" ? "" : a);
}
$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    const r = await api("/api/auth/login", { method: "POST", body: { username: f.get("username"), password: f.get("password") } });
    S.token = r.token; localStorage.setItem("fid_token", r.token);
    $("#login-error").textContent = "";
    boot();
  } catch (err) { $("#login-error").textContent = err.message === "Failed to fetch" ? "Cannot reach the server. Check your connection." : err.message; }
});
$("#logout").onclick = () => logout();

async function boot() {
  if (!S.token) return logout();
  try {
    S.user = await api("/api/auth/me");
    S.settings = await api("/api/settings");
  } catch (e) {
    if (S.token) logout("Could not load your account: " + e.message);
    return;
  }
  $("#login-view").classList.add("hidden"); $("#app-view").classList.remove("hidden");
  $("#who").textContent = S.user.username;
  $("#who-role").textContent = S.user.role === "admin" ? "Administrator" : S.user.role.charAt(0).toUpperCase() + S.user.role.slice(1);
  $("#who-av").textContent = initials(S.user.full_name || S.user.username);
  if (S.user.full_name) $("#who").textContent = S.user.full_name;
  document.body.className = document.body.className.replace(/\brole-\w+/g, "").trim() + " role-" + S.user.role;
  applyBranding();
  route();
  startAlerts();
  maybeSetupWizard();
}
async function applyBranding() {
  $("#org-name-side").textContent = S.settings.org_name;
  $("#nav-people").textContent = T().people;
  document.title = `${S.settings.org_name} · AuraScan`;
  setAccent(S.settings.accent);
  try {
    const b = await (await fetch("/api/public/branding")).json();
    const box = $("#side-logo");
    if (b.logo) { box.outerHTML = `<img class="org-logo" id="side-logo" src="${b.logo}" alt="">`; }
    else if (box.tagName === "IMG") box.outerHTML = `<span class="logo" id="side-logo"></span>`;
  } catch {}
}

/* ---------- Security alerts: bell, sound, device notifications ---------- */
const AL = { since: +localStorage.getItem("as_alert_seen") || 0, latest: 0, items: [], timer: null, first: true };
function stopAlerts() { clearInterval(AL.timer); AL.timer = null; }
function startAlerts() { stopAlerts(); pollAlerts(); AL.timer = setInterval(pollAlerts, 12000); }
function beep() {
  if (localStorage.getItem("as_alert_sound") === "0") return;
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [0, 0.18].forEach((t) => { const o = ctx.createOscillator(), g = ctx.createGain(); o.type = "sine"; o.frequency.value = 880; g.gain.setValueAtTime(0.0001, ctx.currentTime + t); g.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + t + 0.15); o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.16); });
  } catch {}
}
const ALERT_LABEL = { unknown: "Unknown face", denied: "Access denied", signup_blocked: "Blocked sign-up", spoof: "Spoof attempt (photo / screen)" };
async function pollAlerts() {
  if (!S.token) return;
  try {
    const r = await api(`/api/alerts?since=${AL.since}`);
    AL.items = r.items; AL.latest = r.latest_id;
    if (!AL.since) { AL.since = r.latest_id; localStorage.setItem("as_alert_seen", AL.since); }
    const unread = r.items.filter((i) => i.id > AL.since);
    $$("[data-bell]").forEach((b) => {
      const c = $(".count", b); c.textContent = unread.length > 9 ? "9+" : unread.length; c.classList.toggle("hidden", !unread.length);
    });
    const fresh = unread.filter((i) => i.id > (AL.lastNotified || AL.since));
    if (fresh.length && !AL.first) {
      const top = fresh[0];
      $$("[data-bell]").forEach((b) => { b.classList.remove("ring"); void b.offsetWidth; b.classList.add("ring"); });
      toast(`🚨 ${ALERT_LABEL[top.type] || top.type}${top.type === "unknown" ? "" : (top.type === "spoof" ? ": posing as " : ": ") + top.name} at ${top.camera || "camera"}`, "err");
      beep();
      if (window.Notification && Notification.permission === "granted" && document.hidden) {
        try { new Notification("AuraScan alert", { body: `${ALERT_LABEL[top.type] || top.type} at ${top.camera || "camera"}`, icon: "/static/icons/icon-192.png", tag: "aurascan-" + top.id }); } catch {}
      }
    }
    if (unread.length) AL.lastNotified = Math.max(AL.lastNotified || 0, unread[0].id);
    AL.first = false;
  } catch {}
}
document.addEventListener("click", (e) => {
  const bell = e.target.closest("[data-bell]");
  const panel = $("#alert-panel");
  if (panel && !e.target.closest("#alert-panel") && !bell) panel.remove();
  if (!bell) return;
  if (panel) return panel.remove();
  const r = bell.getBoundingClientRect();
  const p = document.createElement("div");
  p.className = "alert-panel"; p.id = "alert-panel";
  p.style.top = Math.min(r.bottom + 8, innerHeight - 120) + "px";
  p.style.left = Math.max(12, Math.min(r.left, innerWidth - 392)) + "px";
  p.innerHTML = `<div class="ap-head"><b>Security alerts</b><div style="display:flex;gap:6px">${window.Notification && Notification.permission === "default" ? `<button class="btn small" id="ap-notify">🔔 Phone/PC alerts</button>` : ""}<button class="btn small" id="ap-read">Mark all read</button></div></div>
    ${AL.items.length ? AL.items.map((i) => `<div class="alert-item ${i.id > AL.since ? "new" : ""}">${i.snapshot ? `<img src="${img(`/api/events/${i.id}/snapshot`)}" alt="">` : `<div class="ph">⚠</div>`}
      <div style="min-width:0"><b>${esc(ALERT_LABEL[i.type] || i.type)}</b>${i.type === "unknown" ? "" : ` · ${i.type === "spoof" ? "posing as " : ""}${esc(i.name)}`}<div class="small muted">${esc(i.camera || "")} · ${esc(i.ts)}</div></div></div>`).join("") : `<div class="empty">No security alerts. All clear.</div>`}
    <div style="padding:8px"><a onclick="location.hash='events';document.getElementById('alert-panel')?.remove()">Open the access log →</a></div>`;
  document.body.appendChild(p);
  $("#ap-read").onclick = () => { AL.since = AL.latest; localStorage.setItem("as_alert_seen", AL.since); p.remove(); pollAlerts(); };
  if ($("#ap-notify")) $("#ap-notify").onclick = async () => { const res = await Notification.requestPermission(); toast(res === "granted" ? "Device alerts turned on" : "Device alerts blocked by the browser", res === "granted" ? "ok" : "err"); p.remove(); };
});

/* ---------- Install as an app (phones, tablets, PCs) ---------- */
let installEvt = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); installEvt = e; $("#install-app")?.classList.add("show"); });
$("#install-app").onclick = async () => { if (!installEvt) return; installEvt.prompt(); await installEvt.userChoice; installEvt = null; $("#install-app").classList.remove("show"); };

/* ---------- Router ---------- */
const pages = { dashboard: pageDashboard, live: pageLive, people: pagePeople, search: pageSearch, attendance: pageAttendance, reports: pageReports, events: pageEvents, developers: pageDevelopers, settings: pageSettings };
function route() {
  stopCameras();
  document.body.classList.remove("kiosk");
  const name = (location.hash.slice(1) || "dashboard").split("?")[0];
  const fn = pages[name] || pageDashboard;
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.page === name));
  $("#nav a.active")?.scrollIntoView?.({ block: "nearest", inline: "center" });
  const m = $("#main");
  m.innerHTML = `<div class="spinner"></div>`;
  m.style.animation = "none"; void m.offsetHeight; m.style.animation = "";
  window.scrollTo(0, 0);
  fn(m).then(showBanners).catch((e) => toast(e.message, "err"));
}
function showBanners() {
  $$("#main > .app-banner").forEach((x) => x.remove());
  (S.banners || []).slice().reverse().forEach((h) => $("#main").insertAdjacentHTML("afterbegin", h));
}
window.addEventListener("hashchange", route);
$$("#nav a").forEach((a) => (a.onclick = () => (location.hash = a.dataset.page)));

/* ---------- Modal ---------- */
function openModal(html, onClose) {
  $("#modal-card").innerHTML = html;
  $("#modal").classList.remove("hidden");
  const close = () => { $("#modal").classList.add("hidden"); $("#modal-card").innerHTML = ""; onClose && onClose(); };
  $$("[data-close]", $("#modal-card")).forEach((b) => (b.onclick = close));
  $("#modal").onclick = (e) => { if (e.target.id === "modal") close(); };
  return close;
}
function viewImage(src, title = "") {
  openModal(`<div class="modal-head"><h2>${esc(title)}</h2><button class="x" data-close>✕</button></div><img src="${src}" style="width:100%;border-radius:12px">`);
}

/* ---------- Shared bits ---------- */
const initials = (n) => (n || "?").split(/\s+/).map((x) => x[0]).slice(0, 2).join("").toUpperCase();
const avatar = (p) => p.thumb_face_id ? `<img class="avatar" src="${img(`/api/faces/${p.thumb_face_id}/image`)}">` : `<div class="avatar">${esc(initials(p.name))}</div>`;
const BADGES = { present: ["b-green", "Present"], late: ["b-amber", "Late"], absent: ["b-red", "Absent"], granted: ["b-green", "Access granted"], denied: ["b-red", "Access denied"], unknown: ["b-amber", "Unknown"],
  signup: ["b-blue", "Face sign-up"], login_success: ["b-green", "Face login ✓"], login_failed: ["b-red", "Face login ✕"], search: ["b-indigo", "Member lookup"], signup_blocked: ["b-red", "Sign-up blocked (duplicate face)"], spoof: ["b-red", "Spoof blocked"] };
const statusBadge = (s) => { const b = BADGES[s]; return `<span class="badge ${b ? b[0] : "b-gray"}">${esc(b ? b[1] : s)}</span>`; };

/* =====================================================================
   DASHBOARD
   ===================================================================== */
const ICON = {
  people: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/></svg>`,
  check: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.1V12a10 10 0 1 1-5.9-9.1"/><path d="m22 4-10 10-3-3"/></svg>`,
  clock: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>`,
  away: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="m17 8 5 5M22 8l-5 5"/></svg>`,
  shield: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M12 8v4M12 16h.01"/></svg>`,
};
function countUp(root) {
  $$("[data-count]", root).forEach((el) => {
    const end = +el.dataset.count, t0 = performance.now(), dur = 700;
    if (!end) return;
    const tick = (t) => { const p = Math.min(1, (t - t0) / dur); el.textContent = Math.round(end * (1 - Math.pow(1 - p, 3))) + (el.dataset.suffix || ""); if (p < 1) requestAnimationFrame(tick); };
    el.textContent = "0"; requestAnimationFrame(tick);
  });
}
function greeting() { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; }

async function pageDashboard(el) {
  const s = await api("/api/stats");
  const t = T();
  const max = Math.max(1, ...s.week.map((w) => w.present));
  const rate = s.total_people ? Math.round((s.present_today / s.total_people) * 100) : 0;
  const C = 2 * Math.PI * 50;
  const stat = (c, ico, label, val, sub) => `<div class="card stat" style="--c:${c}"><span class="ico">${ICON[ico]}</span><span class="label">${label}</span><span class="value" data-count="${val}">${val}</span><span class="sub">${sub}</span></div>`;
  el.innerHTML = `
  <div class="page-head"><div><p class="muted" style="margin:0 0 4px;font-weight:600">${new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</p>
    <h1>${greeting()}, <span class="grad-text">${esc(S.user.username)}</span></h1><p class="muted">Here is what is happening at ${esc(S.settings.org_name)} today.</p></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" onclick="location.hash='people'">+ Register ${esc(t.person.toLowerCase())}</button><button class="btn primary" onclick="location.hash='live'">◉ Start recognition</button></div></div>
  <div class="grid stats">
    ${stat("var(--primary)", "people", esc(t.people), s.total_people, `${s.enrolled} with face enrolled`)}
    ${stat("var(--green)", "check", "Present today", s.present_today, `${rate}% attendance rate`)}
    ${stat("var(--amber)", "clock", "Late arrivals", s.late_today, `after ${esc(S.settings.late_time)}`)}
    ${stat("var(--red)", "away", "Absent", s.absent_today, "not yet seen today")}
    ${stat("var(--violet)", "shield", "Security alerts", s.unknown_today + s.denied_today + (s.spoof_today || 0), `${s.unknown_today} unknown · ${s.denied_today} denied${s.spoof_today ? ` · ${s.spoof_today} spoof` : ""}`)}
  </div>
  <div class="grid two" style="margin-top:16px">
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center"><h2>Attendance, last 7 days</h2><span class="badge b-indigo">${s.week.reduce((a, w) => a + w.present, 0)} check-ins</span></div>
      <div class="bars">${s.week.map((w) => `<div class="bar" title="${w.present} present"><b>${w.present}</b><div class="fill" style="height:${(w.present / max) * 130}px"></div><span>${new Date(w.day + "T00:00").toLocaleDateString(undefined, { weekday: "short" })}</span></div>`).join("")}</div>
    </div>
    <div class="card"><h2>Today at a glance</h2>
      <div class="donut-wrap">
        <svg class="donut" viewBox="0 0 120 120"><circle class="track" cx="60" cy="60" r="50"/><circle class="val" id="donut-val" cx="60" cy="60" r="50" stroke-dasharray="${C}" stroke-dashoffset="${C}"/><text x="60" y="68" text-anchor="middle">${rate}%</text></svg>
        <div class="legend"><div><i style="background:var(--green)"></i><b>${s.present_today}</b> <span class="muted">present</span></div><div><i style="background:var(--amber)"></i><b>${s.late_today}</b> <span class="muted">late</span></div><div><i style="background:var(--red)"></i><b>${s.absent_today}</b> <span class="muted">absent</span></div></div>
      </div>
      <div style="margin-top:20px">${s.groups.length ? `<div class="muted small" style="font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin-bottom:10px">By ${esc(t.group.toLowerCase())}</div>` + s.groups.map((g) => `<div style="margin-bottom:12px"><div style="display:flex;justify-content:space-between;margin-bottom:5px"><b>${esc(g.grp)}</b><span class="muted">${g.present}/${g.total}</span></div><div class="progress"><div style="width:${g.total ? (g.present / g.total) * 100 : 0}%"></div></div></div>`).join("") : `<div class="muted small">No ${esc(t.group.toLowerCase())}s yet.</div>`}</div>
    </div>
  </div>
  <div class="card" style="margin-top:16px"><div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px"><h2 style="margin:0">Recent activity</h2><a onclick="location.hash='events'">View all →</a></div>
    ${eventsTable(s.recent_events)}
  </div>
  ${s.total_people === 0 ? `<div class="card" style="margin-top:16px;border:2px dashed var(--ring)"><h2>👋 Getting started</h2><ol class="muted" style="line-height:1.9;margin:0"><li>Go to <b>Settings</b> and set your organisation name and type (School or Company).</li><li>Open <b>${esc(t.people)}</b> and register people with a live face scan.</li><li>Open <b>Live Recognition</b> at the entrance. Attendance and access events are logged automatically.</li><li>Review <b>Attendance</b> and export reports anytime.</li></ol></div>` : ""}
  `;
  countUp(el);
  requestAnimationFrame(() => setTimeout(() => { const d = $("#donut-val"); if (d) d.style.strokeDashoffset = C * (1 - rate / 100); }, 60));
}

function eventsTable(rows) {
  if (!rows.length) return `<div class="empty">No activity yet</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Time</th><th>Snapshot</th><th>Name</th><th>Result</th><th>Match</th><th>Camera</th></tr></thead><tbody>
  ${rows.map((e) => `<tr><td>${esc(e.ts.slice(0, 10))} <b>${esc(e.ts.slice(11, 19))}</b></td>
    <td>${e.snapshot ? `<img class="snap" src="${img(`/api/events/${e.id}/snapshot`)}" onclick="viewImage(this.src,'${esc(e.name)} — ${esc(e.ts)}')">` : `<span class="muted">—</span>`}</td>
    <td><b>${esc(e.name)}</b></td><td>${statusBadge(e.type)}</td><td>${e.type === "unknown" || e.type === "signup" || !e.confidence ? "—" : Math.round(e.confidence * 100) + "%"}</td><td class="muted">${esc(e.camera)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

/* =====================================================================
   LIVE RECOGNITION
   ===================================================================== */
async function pageLive(el) {
  const camName = localStorage.getItem("fid_cam_name") || "Main Entrance";
  el.innerHTML = `
  <div class="page-head"><div><h1>Live Recognition</h1><p class="muted">Point the camera at the entrance. Recognised people are checked in automatically.</p></div>
    <div class="toolbar" style="margin:0">
      <label>Location<input id="cam-name" value="${esc(camName)}" style="width:170px"></label>
      <label>Camera<select id="cam-select" style="width:200px"><option value="">Default camera</option><option value="__front">Front camera (phone / tablet)</option><option value="__back">Back camera (phone / tablet)</option></select></label>
      <label class="check"><input type="checkbox" id="log-on" checked> Log attendance</label>
      <label class="check"><input type="checkbox" id="voice-on" ${localStorage.getItem("fid_voice") === "1" ? "checked" : ""}> Voice greeting</label>
    </div></div>
  <div class="live">
    <div>
      <div class="video-box" id="vbox">
        <div class="live-status"><span class="dot" id="live-dot"></span><span id="live-text">Camera off</span></div>
        <div class="placeholder" id="ph"><b>Camera is off</b>Click “Start camera” to begin. Attendance is only recorded from the live camera, not from photos.</div>
        <video id="video" playsinline muted style="transform:scaleX(-1)"></video>
        <img id="still" class="hidden">
        <canvas id="overlay"></canvas>
      </div>
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap">
        <button class="btn primary" id="start">▶ Start camera</button>
        <button class="btn" id="stop" disabled>■ Stop</button>
        <button class="btn" id="kiosk" style="margin-left:auto">⛶ Kiosk mode</button>
      </div>
    </div>
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="welcome" id="welcome"><div class="big">Ready</div><div class="meta">Waiting for faces…</div></div>
      <div class="card"><h2>Live feed</h2><div class="feed" id="feed"><div class="muted small">Detections will appear here.</div></div></div>
    </div>
  </div>`;

  const video = $("#video"), canvas = $("#overlay"), still = $("#still");
  let running = false, busy = false, welcomeTimer = null, fps = 0, frames = 0, lastFpsT = performance.now();
  let lastResultT = 0, lastPrompt = "", lastPromptT = 0;

  try {
    const devs = (await navigator.mediaDevices?.enumerateDevices?.()) || [];
    devs.filter((d) => d.kind === "videoinput").forEach((d, i) => $("#cam-select").insertAdjacentHTML("beforeend", `<option value="${d.deviceId}">${esc(d.label || "Camera " + (i + 1))}</option>`));
  } catch {}
  $("#cam-name").onchange = (e) => localStorage.setItem("fid_cam_name", e.target.value);
  $("#voice-on").onchange = (e) => localStorage.setItem("fid_voice", e.target.checked ? "1" : "0");

  const setStatus = (on, text) => { $("#live-dot").classList.toggle("on", on); $("#live-text").textContent = text; };

  function draw(res, mirror) {
    canvas.width = res.width; canvas.height = res.height;
    const ctx = canvas.getContext("2d");
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const lw = Math.max(2, res.width / 250);
    for (const f of res.faces) {
      let [x, y, w, h] = f.box;
      if (mirror) x = res.width - x - w;
      const col = { granted: "#22c55e", denied: "#ef4444", unknown: "#f59e0b", too_far: "#94a3b8", verifying: "#6366f1", challenge: "#8b5cf6", spoof: "#be123c" }[f.status] || "#94a3b8";
      ctx.strokeStyle = col; ctx.lineWidth = lw;
      ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, h, 8) : ctx.rect(x, y, w, h); ctx.stroke();
      const label = f.status === "too_far" ? "Move closer" : f.status === "verifying" ? "Checking it's really you…" : f.status === "challenge" ? (f.prompt || "Turn your head") : f.status === "spoof" ? "⚠ Fake face" : `${f.name}${f.confidence && f.status !== "unknown" ? "  " + Math.round(f.confidence * 100) + "%" : ""}`;
      const fs = Math.max(12, Math.max(res.width, res.height) / 50);
      ctx.font = `600 ${fs}px Inter, system-ui, sans-serif`;
      const tw = ctx.measureText(label).width + 12;
      const lx = Math.max(0, Math.min(x - lw / 2, res.width - tw));
      const ly = y - fs - 8 < 0 ? y + h : y - fs - 8;
      ctx.fillStyle = col; ctx.fillRect(lx, ly, tw, fs + 8);
      ctx.fillStyle = "#fff"; ctx.fillText(label, lx + 6, ly + fs);
    }
  }

  function speak(text) {
    if (!$("#voice-on").checked || !window.speechSynthesis) return;
    speechSynthesis.cancel();
    speechSynthesis.speak(new SpeechSynthesisUtterance(text));
  }

  function handle(res) {
    const order = { spoof: -1, granted: 0, denied: 1, unknown: 2, challenge: 3, verifying: 4, too_far: 5 };
    const faces = [...res.faces].sort((a, b) => order[a.status] - order[b.status]);
    const logged = faces.filter((f) => f.logged);
    for (const f of logged) {
      const now = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      const desc = f.status === "granted" ? ({ check_in: "Checked in", check_out: "Checked out", seen: "Seen again", passage: "Passed check-point", back_in: "Back in" }[f.action] || "Recognised") + (f.live ? " · live ✓" : "") : f.status === "denied" ? "Access denied" : f.status === "spoof" ? `Spoof blocked · posing as ${f.impersonated || "someone"}` : "Unknown face";
      const feed = $("#feed");
      if (feed.querySelector(".muted")) feed.innerHTML = "";
      feed.insertAdjacentHTML("afterbegin", `<div class="feed-item"><div class="avatar" style="background:${f.status === "granted" ? "var(--soft-green);color:var(--green-ink)" : f.status === "denied" || f.status === "spoof" ? "var(--soft-red);color:var(--red-ink)" : "var(--soft-amber);color:var(--amber-ink)"}">${f.status === "unknown" ? "?" : f.status === "spoof" ? "!" : esc(initials(f.name))}</div><div><b>${esc(f.name)}</b><div class="small muted">${desc}${f.group ? " · " + esc(f.group) : ""}</div></div><span class="t">${now}</span></div>`);
      while (feed.children.length > 40) feed.lastChild.remove();
    }
    const top = logged[0] || null;
    if (top) {
      const w = $("#welcome");
      w.className = "welcome " + top.status;
      const t = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      if (top.status === "granted") {
        const msg = top.action === "check_out" ? `Goodbye, ${top.name.split(" ")[0]}!` : `Welcome, ${top.name.split(" ")[0]}!`;
        w.innerHTML = `<div class="big">${esc(msg)}</div><div class="meta">${esc(top.role || "")}${top.group ? " · " + esc(top.group) : ""}${top.person_code ? " · " + esc(top.person_code) : ""}</div><div class="meta">${top.action === "check_out" ? "Checked out" : top.action === "check_in" ? "Checked in" : top.action === "passage" ? "Recorded at this check-point" : top.action === "back_in" ? "Back in" : "Already checked in"} at ${t} · match ${Math.round(top.confidence * 100)}%</div>${(top.doors || []).map((d) => `<div class="meta"><b>${d.opened ? "🔓 " + esc(d.name) + " opening" : "🔒 " + esc(d.name) + " stays shut: " + esc(d.reason)}</b></div>`).join("")}${top.rollcall ? `<div class="meta"><b>🆘 Roll call: marked SAFE</b></div>` : ""}${top.verify && top.verify.face_id ? `<div class="meta" style="display:flex;align-items:center;gap:10px;margin-top:6px"><img src="${img(`/api/faces/${top.verify.face_id}/image`)}" style="width:64px;height:64px;border-radius:12px;object-fit:cover;border:2px solid #fff"><span>📝 Registered photo: check it is the same person</span></div>` : ""}`;
        speak(top.action === "check_out" ? `Goodbye ${top.name}` : `Welcome ${top.name}`);
      } else if (top.status === "denied") {
        w.innerHTML = `<div class="big">⛔ Access denied</div><div class="meta">${esc(top.name)} is not permitted entry. Event logged at ${t}.</div>`;
        speak("Access denied");
      } else if (top.status === "spoof") {
        w.innerHTML = `<div class="big">🚫 Fake face detected</div><div class="meta">A photo, phone screen or video was shown to the camera. Nobody was checked in. Snapshot saved at ${t}.</div>`;
        speak("Fake face detected. Please show your real face.");
      } else {
        w.innerHTML = `<div class="big">⚠ Unknown person</div><div class="meta">Face not registered. Snapshot saved to the access log at ${t}.</div>`;
        speak("Unknown person. Please see the front desk.");
      }
      clearTimeout(welcomeTimer);
      welcomeTimer = setTimeout(() => { const w = $("#welcome"); if (w) { w.className = "welcome"; w.innerHTML = `<div class="big">Ready</div><div class="meta">Waiting for faces…</div>`; } }, 5000);
      lastResultT = Date.now();
      return;
    }
    // Head-turn check (only shown when the automatic check is unsure, or in Strict mode)
    const ch = faces.find((f) => f.status === "challenge");
    if (ch && Date.now() - lastResultT > 1500) {
      const w = $("#welcome");
      const p = ch.prompt || "Please turn your head slightly";
      const arrow = /straight/i.test(p) ? "🙂" : "↔️";
      w.className = "welcome challenge";
      w.innerHTML = `<div class="big">${arrow} ${esc(p)}</div><div class="meta">Quick liveness check for ${esc(ch.name || "you")}${ch.liveness && ch.liveness.seconds_left != null ? ` · ${ch.liveness.seconds_left}s` : ""}</div>`;
      if (p !== lastPrompt || Date.now() - lastPromptT > 6000) { speak(p); lastPrompt = p; lastPromptT = Date.now(); }
      clearTimeout(welcomeTimer);
      welcomeTimer = setTimeout(() => { const w = $("#welcome"); if (w) { w.className = "welcome"; w.innerHTML = `<div class="big">Ready</div><div class="meta">Waiting for faces…</div>`; } }, 2500);
    }
  }

  async function loop() {
    if (!running) return;
    if (!busy && video.readyState >= 2) {
      busy = true;
      try {
        const fr = grabFrame(video, 640, 0.8);
        const res = await api("/api/recognize", { method: "POST", body: { image: fr.data, camera: $("#cam-name").value || "Camera", log: $("#log-on").checked } });
        if (!running) return;
        draw(res, true); handle(res);
        frames++;
        const n = performance.now();
        if (n - lastFpsT > 1000) { fps = (frames * 1000) / (n - lastFpsT); frames = 0; lastFpsT = n; }
        setStatus(true, `Live · ${res.faces.length} face${res.faces.length === 1 ? "" : "s"} · ${fps.toFixed(1)} fps`);
      } catch (e) { setStatus(false, "Error: " + e.message); }
      busy = false;
    }
    S.timers.push(setTimeout(loop, 120));
  }

  $("#start").onclick = async () => {
    try {
      still.classList.add("hidden"); video.classList.remove("hidden");
      await openCamera(video, $("#cam-select").value);
      $("#ph").classList.add("hidden");
      running = true; $("#start").disabled = true; $("#stop").disabled = false;
      setStatus(true, "Starting…");
      loop();
    } catch (e) { toast("Camera error: " + e.message + " — try opening the app in a new browser tab.", "err"); }
  };
  $("#stop").onclick = () => {
    running = false; stopCameras();
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    $("#ph").classList.remove("hidden"); $("#start").disabled = false; $("#stop").disabled = true;
    setStatus(false, "Camera off");
  };
  $("#kiosk").onclick = () => {
    document.body.classList.toggle("kiosk");
    if (document.body.classList.contains("kiosk")) { document.documentElement.requestFullscreen?.().catch(() => {}); toast("Kiosk mode — press Esc or the button again to exit"); }
    else document.exitFullscreen?.().catch(() => {});
  };
  document.onfullscreenchange = () => { if (!document.fullscreenElement) document.body.classList.remove("kiosk"); };
}

/* =====================================================================
   PEOPLE
   ===================================================================== */
async function pagePeople(el) {
  const t = T();
  const meta = await api("/api/people/meta");
  el.innerHTML = `
  <div class="page-head"><div><h1>${esc(t.people)}</h1><p class="muted">Register people and enrol their faces with a live face scan (photos are not accepted).</p></div>
    <div style="display:flex;gap:8px"><label class="btn" style="flex-direction:row" data-write>⇪ Import CSV<input type="file" id="csv" accept=".csv" hidden></label><button class="btn primary" id="add" data-write>+ Register ${esc(t.person.toLowerCase())}</button></div></div>
  <div class="card">
    <div class="toolbar">
      <input id="q" placeholder="Search name, ID, email…" style="flex:1;min-width:220px">
      <select id="f-role"><option value="">All roles</option>${[...new Set([...t.roles, ...meta.roles])].map((r) => `<option>${esc(r)}</option>`).join("")}</select>
      <select id="f-group"><option value="">All ${esc(t.group.toLowerCase())}s</option>${meta.groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select>
    </div>
    <div class="table-wrap" id="ptable"></div>
  </div>`;
  const load = async () => {
    const rows = await api(`/api/people?q=${encodeURIComponent($("#q").value)}&role=${encodeURIComponent($("#f-role").value)}&group=${encodeURIComponent($("#f-group").value)}`);
    $("#ptable").innerHTML = rows.length ? `<table><thead><tr><th>Name</th><th>${esc(t.code)}</th><th>Role</th><th>${esc(t.group)}</th><th>Face data</th><th>Access</th><th></th></tr></thead><tbody>
      ${rows.map((p) => `<tr><td><div class="person-cell">${avatar(p)}<div><b>${esc(p.name)}</b><div class="small muted">${esc(p.email || p.phone || "")}</div></div></div></td>
        <td>${esc(p.person_code || "—")}</td><td>${p.role ? `<span class="badge b-indigo">${esc(p.role)}</span>` : "—"}</td><td>${esc(p.group_name || "—")}</td>
        <td>${p.face_count ? `<span class="badge b-green">Face ✓</span>` : `<span class="badge b-red">No face scan</span>`} ${p.has_password ? `<span class="badge b-gray" title="Can sign in with password">🔑</span>` : ""}</td>
        <td>${!p.active ? `<span class="badge b-gray">Inactive</span>` : p.access_allowed ? `<span class="badge b-green">Allowed</span>` : `<span class="badge b-red">Blocked</span>`}</td>
        <td style="text-align:right;white-space:nowrap"><button class="btn small" data-edit="${p.id}">${S.user.role === "viewer" ? "View" : "Edit / Faces"}</button> <button class="btn small danger" data-write data-del="${p.id}" data-name="${esc(p.name)}">Delete</button></td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">No ${esc(t.people.toLowerCase())} found. Click “Register” to add the first one.</div>`;
    $$("[data-edit]").forEach((b) => (b.onclick = () => personModal(+b.dataset.edit, load)));
    $$("[data-del]").forEach((b) => (b.onclick = async () => {
      if (!confirm(`Delete ${b.dataset.name} and all their face data and attendance records?`)) return;
      await api(`/api/people/${b.dataset.del}`, { method: "DELETE" }); toast("Deleted", "ok"); load();
    }));
  };
  let deb; $("#q").oninput = () => { clearTimeout(deb); deb = setTimeout(load, 250); };
  $("#f-role").onchange = load; $("#f-group").onchange = load;
  $("#add").onclick = () => personModal(null, load);
  $("#csv").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const lines = (await f.text()).split(/\r?\n/).filter((l) => l.trim());
    const head = lines.shift().toLowerCase().split(",").map((h) => h.trim());
    const idx = (k) => head.findIndex((h) => h.includes(k));
    const map = { name: idx("name"), person_code: Math.max(idx("code"), idx("id"), idx("no")), role: idx("role"), group_name: Math.max(idx("group"), idx("class"), idx("dep")), email: idx("email"), phone: idx("phone") };
    if (map.name < 0) return toast("CSV needs a 'name' column", "err");
    let ok = 0, bad = 0;
    for (const l of lines) {
      const c = l.split(",").map((x) => x.trim().replace(/^"|"$/g, ""));
      const body = { access_allowed: true, active: true };
      for (const [k, i] of Object.entries(map)) body[k] = i >= 0 ? c[i] || "" : "";
      try { await api("/api/people", { method: "POST", body }); ok++; } catch { bad++; }
    }
    toast(`Imported ${ok} people${bad ? `, ${bad} skipped` : ""}. Now do a live face scan for each person.`, "ok");
    e.target.value = ""; load();
  };
  load();
}

async function personModal(id, onDone) {
  const t = T();
  const p = id ? await api(`/api/people/${id}`) : { name: "", person_code: "", role: t.roles[0], group_name: "", email: "", phone: "", notes: "", username: "", external_id: "", access_allowed: 1, active: 1, faces: [] };
  const meta = await api("/api/people/meta");
  let scan = null; // { challenge_id, preview } from a live face scan
  const close = openModal(`
    <div class="modal-head"><h2>${id ? "Edit " + esc(p.name) : "Register new " + esc(t.person.toLowerCase())}</h2><button class="x" data-close>✕</button></div>
    <div class="enroll">
      <form id="pform" class="form-grid">
        <label class="full">Full name *<input name="name" required value="${esc(p.name)}"></label>
        <label>${esc(t.code)}<input name="person_code" value="${esc(p.person_code)}"></label>
        <label>Role<input name="role" list="roles" value="${esc(p.role)}"><datalist id="roles">${[...new Set([...t.roles, ...meta.roles])].map((r) => `<option>${esc(r)}</option>`).join("")}</datalist></label>
        <label>${esc(t.group)}<input name="group_name" list="groups" value="${esc(p.group_name)}" placeholder="${S.settings.org_type === "firm" ? "e.g. Finance" : "e.g. Form 2 East"}"><datalist id="groups">${meta.groups.map((g) => `<option>${esc(g)}</option>`).join("")}</datalist></label>
        <label>Phone<input name="phone" value="${esc(p.phone)}"></label>
        <label>Email<input name="email" type="email" value="${esc(p.email)}"></label>
        <label>Username<input name="username" value="${esc(p.username || "")}"></label>
        <label>${p.has_password ? "New password (leave empty to keep)" : "Password (optional)"}<input name="password" type="password" autocomplete="new-password" placeholder="${p.has_password ? "•••••••• (set)" : "for username/password sign-in"}"></label>
        <label>External ID <span class="muted" style="font-weight:400">(other system)</span><input name="external_id" value="${esc(p.external_id || "")}"></label>
        <label class="full">Notes<textarea name="notes" rows="2">${esc(p.notes)}</textarea></label>
        ${(window.PERSON_FIELDS || []).map((fn) => { try { return fn(p, t); } catch { return ""; } }).join("")}
        ${p.metadata && p.metadata !== "{}" ? `<div class="full"><b class="small">Extra details (from integration)</b><pre class="small" style="background:var(--panel-2);padding:8px;border-radius:8px;margin:4px 0 0;white-space:pre-wrap">${esc(JSON.stringify(JSON.parse(p.metadata || "{}"), null, 2))}</pre></div>` : ""}
        <label class="check"><input type="checkbox" name="access_allowed" ${p.access_allowed ? "checked" : ""}> Access allowed</label>
        <label class="check"><input type="checkbox" name="active" ${p.active ? "checked" : ""}> Active</label>
        ${id && p.recent_attendance?.length ? `<div class="full"><b class="small">Recent attendance</b><div class="small muted" style="margin-top:4px">${p.recent_attendance.slice(0, 7).map((a) => `${a.day}: ${timeOf(a.check_in)}–${timeOf(a.check_out)}${a.late ? " (late)" : ""}`).join("<br>")}</div></div>` : ""}
      </form>
      <div>
        <div class="card" style="box-shadow:none;border:1px solid var(--line)">
          <h2 style="margin-bottom:6px">Face data</h2>
          <p class="muted small" style="margin:0 0 10px">Faces are enrolled <b>only from a live face scan</b>: the person looks straight, turns their head left and right, then looks straight again. Uploaded photos are not accepted.</p>
          <div class="thumbs" id="thumbs"></div>
          <button class="btn primary block" id="escan" style="margin-top:12px">📷 ${p.faces?.length ? "Add another live face scan" : "Start live face scan"}</button>
          <div class="msgs" id="emsgs"></div>
        </div>
      </div>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:18px"><button class="btn" data-close>Cancel</button><button class="btn primary" id="psave">${id ? "Save changes" : "Register"}</button></div>
  `);

  const renderThumbs = () => {
    $("#thumbs").innerHTML =
      (p.faces || []).map((f) => `<div class="thumb"><img src="${img(`/api/faces/${f.id}/image`)}"><button data-df="${f.id}" title="Delete">✕</button></div>`).join("") +
      (scan ? `<div class="thumb pending" title="New scan, saved when you click Save"><img src="${scan.preview}" style="transform:scaleX(-1)"><button data-dp="1" title="Discard">✕</button></div>` : "") +
      (!(p.faces || []).length && !scan ? `<span class="muted small">No face data yet.</span>` : "");
    $$("[data-df]").forEach((b) => (b.onclick = async () => { await api(`/api/faces/${b.dataset.df}`, { method: "DELETE" }); p.faces = p.faces.filter((f) => f.id != b.dataset.df); renderThumbs(); }));
    $$("[data-dp]").forEach((b) => (b.onclick = () => { scan = null; renderThumbs(); $("#emsgs").innerHTML = ""; }));
  };
  renderThumbs();
  $("#escan").onclick = async () => {
    try {
      const fa = new FaceAuth({ authToken: S.token, appName: S.settings.org_name });
      $("#modal").style.visibility = "hidden";
      scan = await fa.scan({ title: `Live face scan${p.name ? " · " + p.name : ""}`, subtitle: "Ask the person to follow the on-screen instructions." });
      $("#emsgs").innerHTML = `<div class="ok">✓ Live scan captured. Click ${id ? "Save" : "Register"} to enrol it.</div>`;
      renderThumbs();
    } catch (e) { if (e.code !== "cancelled") toast(e.message, "err"); }
    finally { $("#modal").style.visibility = ""; }
  };

  $("#psave").onclick = async () => {
    const f = $("#pform");
    if (!f.reportValidity()) return;
    const fd = new FormData(f);
    const body = { username: fd.get("username"), external_id: fd.get("external_id"), password: fd.get("password"), name: fd.get("name"), person_code: fd.get("person_code"), role: fd.get("role"), group_name: fd.get("group_name"), email: fd.get("email"), phone: fd.get("phone"), notes: fd.get("notes"), access_allowed: !!fd.get("access_allowed"), active: !!fd.get("active") };
    $("#psave").disabled = true; $("#psave").textContent = "Saving…";
    try {
      const saved = id ? await api(`/api/people/${id}`, { method: "PUT", body }) : await api("/api/people", { method: "POST", body });
      id = saved.id;
      for (const fn of window.PERSON_SAVE || []) { try { await fn(saved.id, fd); } catch (e) { toast(e.message, "err"); } }
      if (scan) {
        try {
          const r = await api(`/api/v1/persons/${saved.id}/faces`, { method: "POST", body: { challenge_id: scan.challenge_id } });
          (r.warnings || []).forEach((w) => toast("⚠ " + w));
        } catch (e) {
          scan = null; renderThumbs();
          $("#emsgs").innerHTML = `<div class="e">✕ ${esc(e.message)}</div>`;
          toast(`${saved.name} saved, but the face scan was not enrolled: ${e.message}`, "err");
          $("#psave").disabled = false; $("#psave").textContent = "Save changes";
          onDone && onDone(); return;
        }
      }
      toast(`${saved.name} saved${scan ? " · live face scan enrolled" : ""}`, "ok");
      close(); onDone && onDone();
    } catch (e) { toast(e.message, "err"); $("#psave").disabled = false; $("#psave").textContent = id ? "Save changes" : "Register"; }
  };
}

/* =====================================================================
   ATTENDANCE
   ===================================================================== */
async function pageAttendance(el) {
  const t = T();
  const meta = await api("/api/people/meta");
  el.innerHTML = `
  <div class="page-head"><div><h1>Attendance</h1><p class="muted">Daily register generated from face recognition. You can also mark people manually.</p></div></div>
  <div class="card">
    <div class="toolbar">
      <label>Date<input type="date" id="a-day" value="${today()}"></label>
      <label>Role<select id="a-role"><option value="">All</option>${[...new Set([...t.roles, ...meta.roles])].map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
      <label>${esc(t.group)}<select id="a-group"><option value="">All</option>${meta.groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select></label>
      <div id="a-sum" style="display:flex;gap:6px;margin-left:auto;align-self:center"></div>
    </div>
    <div class="table-wrap" id="a-table"></div>
  </div>
  <div class="card" style="margin-top:16px"><div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap"><div><h2 style="margin:0 0 4px">Export the daily register</h2><p class="muted small" style="margin:0">One row per person per day. For Excel and PDF reports with charts, open <a onclick="location.hash='reports'">Reports →</a></p></div>
    <div class="toolbar" style="margin:0"><label>From<input type="date" id="x-from" value="${today().slice(0, 8)}01"></label><label>To<input type="date" id="x-to" value="${today()}"></label><button class="btn" id="x-go">⇩ CSV</button><button class="btn primary" onclick="location.hash='reports'">📊 Excel / PDF report</button></div></div>
  </div>`;
  const load = async () => {
    const d = await api(`/api/attendance?day=${$("#a-day").value}&role=${encodeURIComponent($("#a-role").value)}&group=${encodeURIComponent($("#a-group").value)}`);
    const s = d.summary;
    $("#a-sum").innerHTML = `<span class="badge b-gray">Total ${s.total}</span><span class="badge b-green">Present ${s.present}</span><span class="badge b-amber">Late ${s.late}</span><span class="badge b-red">Absent ${s.absent}</span>`;
    $("#a-table").innerHTML = d.rows.length ? `<table><thead><tr><th>Name</th><th>${esc(t.code)}</th><th>${esc(t.group)}</th><th>Status</th><th>Check in</th><th>Check out</th><th>Source</th><th>Mark</th></tr></thead><tbody>
      ${d.rows.map((r) => `<tr><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.role || "")}</div></td><td>${esc(r.person_code || "—")}</td><td>${esc(r.group_name || "—")}</td>
        <td>${statusBadge(r.status)}</td><td>${timeOf(r.check_in)}</td><td>${timeOf(r.check_out)}</td><td class="muted small">${esc(r.camera || "")}</td>
        <td><div class="seg">${["present", "late", "absent"].map((st) => `<button class="${r.status === st ? "on" : ""}" data-pid="${r.person_id}" data-st="${st}">${st[0].toUpperCase() + st.slice(1)}</button>`).join("")}</div></td></tr>`).join("")}
      </tbody></table>` : `<div class="empty">No active people match these filters.</div>`;
    $$("[data-st]").forEach((b) => (b.onclick = async () => { await api("/api/attendance/manual", { method: "POST", body: { person_id: +b.dataset.pid, day: $("#a-day").value, status: b.dataset.st } }); load(); }));
  };
  ["a-day", "a-role", "a-group"].forEach((i) => ($("#" + i).onchange = load));
  $("#x-go").onclick = async () => {
    try {
      const csv = await api(`/api/attendance/export?start=${$("#x-from").value}&end=${$("#x-to").value}&role=${encodeURIComponent($("#a-role").value)}&group=${encodeURIComponent($("#a-group").value)}`);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
      a.download = `attendance_${$("#x-from").value}_to_${$("#x-to").value}.csv`; a.click();
    } catch (e) { toast(e.message, "err"); }
  };
  load();
}

/* =====================================================================
   ACCESS LOG
   ===================================================================== */
async function pageEvents(el) {
  el.innerHTML = `
  <div class="page-head"><div><h1>Access Log</h1><p class="muted">Every recognition event, including unknown faces, denied entries and blocked spoof attempts, with snapshots.</p></div>
    ${S.user.role === "admin" ? `<button class="btn danger" id="clear">Clear log</button>` : ""}</div>
  <div class="card">
    <div class="toolbar">
      <label>Type<select id="e-type"><option value="">All events</option><option value="granted">Access granted</option><option value="denied">Access denied</option><option value="unknown">Unknown faces</option><option value="spoof">Spoof attempts</option><option value="login_success">Face login: success</option><option value="login_failed">Face login: failed</option><option value="signup">Face sign-ups</option><option value="search">Face searches</option></select></label>
      <label>Date<input type="date" id="e-day"></label>
      <button class="btn" id="e-refresh" style="align-self:end">↻ Refresh</button>
    </div>
    <div id="e-table"></div>
  </div>`;
  const load = async () => { $("#e-table").innerHTML = eventsTable(await api(`/api/events?type=${$("#e-type").value}&day=${$("#e-day").value}&limit=500`)); };
  $("#e-type").onchange = load; $("#e-day").onchange = load; $("#e-refresh").onclick = load;
  if ($("#clear")) $("#clear").onclick = async () => { if (confirm("Delete all access log events and snapshots?")) { await api("/api/events", { method: "DELETE" }); load(); } };
  load();
}

/* =====================================================================
   SETTINGS (tabbed)
   ===================================================================== */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ACCENTS = { aurora: "linear-gradient(135deg,#8b5cf6,#6366f1,#06b6d4)", ocean: "linear-gradient(135deg,#0ea5e9,#2563eb,#22d3ee)", emerald: "linear-gradient(135deg,#10b981,#059669,#14b8a6)", sunset: "linear-gradient(135deg,#f97316,#e11d48,#f59e0b)", royal: "linear-gradient(135deg,#a855f7,#7c3aed,#ec4899)" };
const ROLE_INFO = { admin: ["Administrator", "b-indigo", "Everything, including settings, staff, backups and the audit log"], operator: ["Operator", "b-blue", "Runs cameras, registers people, edits attendance"], viewer: ["Viewer", "b-gray", "Read-only: dashboards, reports and logs"] };
const fmtBytes = (b) => (b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1e3)) + " KB");
const daysPicker = (val, name = "wd") => `<div class="days-pick">${DAYS.map((d, i) => `<label><input type="checkbox" name="${name}" value="${i}" ${String(val).split(",").includes(String(i)) ? "checked" : ""}><span>${d.slice(0, 2)}</span></label>`).join("")}</div>`;
const readDays = (root, name = "wd") => $$(`input[name="${name}"]:checked`, root).map((x) => x.value).join(",");

async function pageSettings(el) {
  const s = (S.settings = await api("/api/settings"));
  const admin = S.user.role === "admin";
  const tabs = [["org", "🏢 Organisation"], ["recog", "🎯 Recognition"], ...(admin ? [["staff", "👥 Staff & roles"], ["alerts", "🔔 Alerts"], ["backups", "💾 Backups"], ["audit", "📜 Audit log"], ["system", "🖥 System & devices"]] : [["system", "🖥 Devices"]]), ["me", "🔑 My account"]];
  const cur = (location.hash.split("?")[1] || "").replace("tab=", "") || "org";
  el.innerHTML = `
  <div class="page-head"><div><h1>Settings</h1><p class="muted">Organisation, recognition, staff, alerts, backups and devices.</p></div></div>
  <div class="tabs" role="tablist">${tabs.map(([k, v]) => `<button data-tab="${k}" class="${k === cur ? "on" : ""}">${v}</button>`).join("")}</div>
  <div id="tab-body"></div>`;
  const show = (k) => {
    $$("[data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === k));
    history.replaceState(null, "", "#settings?tab=" + k);
    const body = $("#tab-body");
    ({ org: tabOrg, recog: tabRecog, staff: tabStaff, alerts: tabAlerts, backups: tabBackups, audit: tabAudit, system: tabSystem, me: tabMe }[k] || tabOrg)(body, s, admin);
  };
  $$("[data-tab]").forEach((b) => (b.onclick = () => show(b.dataset.tab)));
  show(tabs.some(([k]) => k === cur) ? cur : "org");
}
async function saveSettings(body) {
  S.settings = await api("/api/settings", { method: "PUT", body });
  applyBranding(); toast("Settings saved", "ok");
}
const lockIf = (admin) => (admin ? "" : "disabled");

function tabOrg(el, s, admin) {
  el.innerHTML = `<div class="grid two">
    <div class="card"><h2>Organisation</h2>
      <form id="oform" class="form-grid">
        <label class="full">Organisation name<input name="org_name" value="${esc(s.org_name)}" ${lockIf(admin)}></label>
        <label>Organisation type<select name="org_type" ${lockIf(admin)}><option value="school" ${s.org_type === "school" ? "selected" : ""}>School / College</option><option value="firm" ${s.org_type === "firm" ? "selected" : ""}>Company / Firm</option></select></label>
        <label>Late after<input type="time" name="late_time" value="${esc(s.late_time)}" ${lockIf(admin)}></label>
        <label>Check-out after (minutes)<input type="number" name="checkout_gap_minutes" min="1" value="${esc(s.checkout_gap_minutes)}" ${lockIf(admin)}></label>
        <div class="full"><label style="margin-bottom:8px">Working days <span class="hint">Absences are only counted on these days</span></label>${daysPicker(s.work_days || "0,1,2,3,4")}</div>
        <div class="full"><button class="btn primary" ${lockIf(admin)}>Save</button>${admin ? "" : ' <span class="muted small">Only administrators can change settings.</span>'}</div>
      </form></div>
    <div class="card"><h2>Branding</h2>
      <p class="muted small" style="margin-top:0">Your logo appears on the sign-in page, sidebar, reports and the installed app.</p>
      <div style="display:flex;align-items:center;gap:14px;margin-bottom:14px"><div id="logo-prev" style="width:72px;height:72px;border-radius:18px;border:1px dashed var(--line-2);display:flex;align-items:center;justify-content:center;overflow:hidden;background:#fff"></div>
        <div style="display:flex;flex-direction:column;gap:8px">${admin ? `<label class="btn small" style="cursor:pointer;flex-direction:row">⤒ Upload logo<input type="file" id="logo-file" accept="image/*" class="hidden"></label><button class="btn small ghost" id="logo-del">Remove</button>` : ""}</div></div>
      <label style="margin-bottom:8px">Accent colour</label>
      <div class="accent-pick">${Object.entries(ACCENTS).map(([k, g]) => `<button type="button" title="${k}" data-acc="${k}" class="${(s.accent || "aurora") === k ? "on" : ""}" style="background:${g}" ${lockIf(admin)}></button>`).join("")}</div>
      <p class="hint">Light and dark themes both follow the accent. Each person switches theme with the ☀/☾ button.</p>
    </div></div>`;
  const prev = async () => { const b = await (await fetch("/api/public/branding")).json(); $("#logo-prev").innerHTML = b.logo ? `<img src="${b.logo}" style="width:100%;height:100%;object-fit:contain">` : `<span class="logo" style="width:44px;height:44px"></span>`; };
  prev();
  $("#oform").onsubmit = async (e) => { e.preventDefault(); const f = Object.fromEntries(new FormData(e.target)); delete f.wd; f.work_days = readDays(e.target) || "0,1,2,3,4"; try { await saveSettings(f); } catch (err) { toast(err.message, "err"); } };
  $$("[data-acc]").forEach((b) => (b.onclick = async () => { $$("[data-acc]").forEach((x) => x.classList.remove("on")); b.classList.add("on"); setAccent(b.dataset.acc); await saveSettings({ accent: b.dataset.acc }); }));
  if (admin) {
    $("#logo-file").onchange = async (e) => { const f = e.target.files[0]; if (!f) return; try { await api("/api/branding/logo", { method: "POST", body: { image: await fileToDataURL(f) } }); toast("Logo updated", "ok"); prev(); applyBranding(); } catch (err) { toast(err.message, "err"); } };
    $("#logo-del").onclick = async () => { await api("/api/branding/logo", { method: "DELETE" }); toast("Logo removed"); prev(); applyBranding(); };
  }
}

function tabRecog(el, s, admin) {
  el.innerHTML = `<div class="card"><h2>Recognition & face login</h2>
    <form id="rform" class="form-grid">
      <label class="full">Match strictness: <span id="thr-v">${s.match_threshold}</span>
        <input type="range" name="match_threshold" min="0.30" max="0.70" step="0.01" value="${s.match_threshold}" oninput="document.getElementById('thr-v').textContent=this.value" ${lockIf(admin)}>
        <span class="hint">Higher means fewer false matches but may miss some people. Recommended 0.40–0.48.</span></label>
      <label>Min face size (px)<input type="number" name="min_face_size" min="20" value="${esc(s.min_face_size)}" ${lockIf(admin)}></label>
      <label>Event cooldown per person (s)<input type="number" name="event_cooldown_seconds" min="5" value="${esc(s.event_cooldown_seconds)}" ${lockIf(admin)}></label>
      <label>Unknown-face cooldown (s)<input type="number" name="unknown_cooldown_seconds" min="5" value="${esc(s.unknown_cooldown_seconds)}" ${lockIf(admin)}></label>
      <div class="full" style="border-top:1px solid var(--line);padding-top:12px"><b>Anti-spoofing at entrance cameras</b> <span class="hint" id="lv-state"></span></div>
      <label class="full">Liveness check<select name="gate_liveness" ${lockIf(admin)}>
        ${[["standard", "Standard (recommended): automatic photo/screen check, head turn only when unsure"], ["strict", "Strict: everyone turns their head once (high-security doors)"], ["off", "Off: no liveness check (not recommended)"]].map(([k, v]) => `<option value="${k}" ${(s.gate_liveness || "standard") === k ? "selected" : ""}>${v}</option>`).join("")}</select>
        <span class="hint">Stops people checking in a friend with a printed photo, a phone or tablet screen, or a video. Adds about 0.3 s per person.</span></label>
      <label class="full">Liveness strictness: <span id="lvt-v">${s.liveness_threshold || "0.55"}</span>
        <input type="range" name="liveness_threshold" min="0.30" max="0.85" step="0.05" value="${s.liveness_threshold || "0.55"}" oninput="document.getElementById('lvt-v').textContent=this.value" ${lockIf(admin)}>
        <span class="hint">Higher catches more fakes but asks more real people to turn their head. Recommended 0.50–0.65.</span></label>
      <label>Min face size for the check (px)<input type="number" name="liveness_min_face" min="40" max="400" value="${esc(s.liveness_min_face || "80")}" ${lockIf(admin)}><span class="hint">Smaller faces are asked to step closer.</span></label>
      <label>Frames that must agree<input type="number" name="liveness_frames" min="1" max="10" value="${esc(s.liveness_frames || "2")}" ${lockIf(admin)}><span class="hint">2–3 is fast and safe.</span></label>
      <div class="full" style="border-top:1px solid var(--line);padding-top:12px"><b>Face login / sign-up (integration API)</b></div>
      <label class="full">Face login strictness: <span id="lthr-v">${s.login_threshold}</span>
        <input type="range" name="login_threshold" min="0.35" max="0.75" step="0.01" value="${s.login_threshold}" oninput="document.getElementById('lthr-v').textContent=this.value" ${lockIf(admin)}>
        <span class="hint">Used to unlock accounts. Recommended 0.45–0.55. Sign-up and face sign-in always need a live scan.</span></label>
      <label>Default sign-in mode<select name="default_login_mode" ${lockIf(admin)}>${Object.entries(MODES).map(([k, v]) => `<option value="${k}" ${s.default_login_mode === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label>Minimum password length<input type="number" name="password_min_length" min="6" max="64" value="${esc(s.password_min_length)}" ${lockIf(admin)}></label>
      <label>Block duplicate faces at sign-up<select name="block_duplicate_faces" ${lockIf(admin)}><option value="1" ${s.block_duplicate_faces === "1" ? "selected" : ""}>Yes</option><option value="0" ${s.block_duplicate_faces === "0" ? "selected" : ""}>No</option></select></label>
      <div class="full"><button class="btn primary" ${lockIf(admin)}>Save</button></div>
    </form></div>`;
  $("#rform").onsubmit = async (e) => { e.preventDefault(); try { await saveSettings(Object.fromEntries(new FormData(e.target))); } catch (err) { toast(err.message, "err"); } };
  api("/api/liveness/status").then((r) => { const el = $("#lv-state"); if (el) el.innerHTML = r.available ? `<span class="badge b-green">Anti-spoof models loaded</span>` : `<span class="badge b-red">Models missing: ${esc(r.error || "")}</span>`; }).catch(() => {});
}

async function tabStaff(el) {
  el.innerHTML = `<div class="grid two">
    <div class="card"><h2>Staff accounts</h2><div id="users"><div class="spinner"></div></div></div>
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><h2>Add a staff member</h2>
        <form id="uform" style="display:flex;flex-direction:column;gap:10px">
          <label>Full name<input name="full_name" placeholder="e.g. Grace Wanjiku"></label>
          <label>Username<input name="username" required pattern="[A-Za-z0-9_.@\\-]{3,40}" placeholder="grace"></label>
          <label>Password<input name="password" type="password" minlength="8" required placeholder="At least 8 characters"></label>
          <label>Role<select name="role">${Object.entries(ROLE_INFO).map(([k, [n]]) => `<option value="${k}" ${k === "operator" ? "selected" : ""}>${n}</option>`).join("")}</select></label>
          <button class="btn primary">+ Add staff member</button>
        </form></div>
      <div class="card"><h2>What each role can do</h2>${Object.values(ROLE_INFO).map(([n, b, d]) => `<div style="display:flex;gap:10px;align-items:flex-start;margin-bottom:10px"><span class="badge ${b}" style="min-width:96px;justify-content:center">${n}</span><span class="small muted">${d}</span></div>`).join("")}</div>
    </div></div>`;
  const load = async () => {
    const us = await api("/api/users/full");
    $("#users").innerHTML = `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Role</th><th>Status</th><th>Last sign-in</th><th></th></tr></thead><tbody>${us.map((u) => {
      const me = u.id === S.user.id;
      return `<tr><td><div style="display:flex;gap:10px;align-items:center"><span class="avatar" style="width:34px;height:34px;font-size:12px">${initials(u.full_name || u.username)}</span><div><b>${esc(u.full_name || u.username)}</b><div class="small muted">@${esc(u.username)}${me ? " · you" : ""}</div></div></div></td>
        <td><select data-role="${u.id}" ${me ? "disabled" : ""} style="width:auto">${Object.entries(ROLE_INFO).map(([k, [n]]) => `<option value="${k}" ${u.role === k ? "selected" : ""}>${n}</option>`).join("")}</select></td>
        <td>${me ? `<span class="badge b-green">Active</span>` : `<label class="switch"><input type="checkbox" data-act="${u.id}" ${u.active ? "checked" : ""}><i></i>${u.active ? "Active" : "Disabled"}</label>`}</td>
        <td class="small muted">${esc(u.last_login || "never")}</td>
        <td style="text-align:right;white-space:nowrap"><button class="btn small" data-pw="${u.id}">Reset password</button> ${me ? "" : `<button class="btn small danger" data-du="${u.id}">Remove</button>`}</td></tr>`; }).join("")}</tbody></table></div>`;
    const put = async (id, body, msg) => { try { await api(`/api/users/${id}`, { method: "PUT", body }); toast(msg, "ok"); } catch (e) { toast(e.message, "err"); } load(); };
    $$("[data-role]").forEach((x) => (x.onchange = () => put(x.dataset.role, { role: x.value }, "Role updated")));
    $$("[data-act]").forEach((x) => (x.onchange = () => put(x.dataset.act, { active: x.checked }, x.checked ? "Account enabled" : "Account disabled. They are signed out now.")));
    $$("[data-pw]").forEach((x) => (x.onclick = () => { const p = prompt("New password for this account (at least 8 characters):"); if (p) put(x.dataset.pw, { password: p }, "Password reset"); }));
    $$("[data-du]").forEach((x) => (x.onclick = async () => { if (confirm("Remove this staff account permanently?")) { await api(`/api/users/${x.dataset.du}`, { method: "DELETE" }); toast("Removed"); load(); } }));
  };
  $("#uform").onsubmit = async (e) => { e.preventDefault(); try { await api("/api/users", { method: "POST", body: Object.fromEntries(new FormData(e.target)) }); e.target.reset(); toast("Staff member added", "ok"); load(); } catch (err) { toast(err.message, "err"); } };
  load();
}

function tabAlerts(el, s) {
  const on = (k) => (s[k] === "1" ? "checked" : "");
  el.innerHTML = `<div class="grid two">
    <div class="card"><h2>Security alerts</h2>
      <form id="aform" class="form-grid">
        <div class="full" style="display:flex;flex-direction:column;gap:12px">
          <label class="switch"><input type="checkbox" name="alert_unknown" ${on("alert_unknown")}><i></i>Alert when an unknown face is seen</label>
          <label class="switch"><input type="checkbox" name="alert_denied" ${on("alert_denied")}><i></i>Alert when access is denied</label>
          <label class="switch"><input type="checkbox" name="alert_spoof" ${on("alert_spoof")}><i></i>Alert when someone tries a photo, phone screen or video at a camera</label>
        </div>
        <label>Minimum gap between alerts (s)<input type="number" name="alert_min_interval" min="5" value="${esc(s.alert_min_interval)}"></label>
        <div></div>
        <div class="full" style="border-top:1px solid var(--line);padding-top:12px"><b>Chat / webhook</b> <span class="hint">Slack, Microsoft Teams, Discord, Google Chat, Zapier, n8n or your own system</span></div>
        <label class="full">Webhook URL<input name="alert_webhook_url" value="${esc(s.alert_webhook_url || "")}" placeholder="https://hooks.slack.com/services/..."></label>
        <div class="full" style="border-top:1px solid var(--line);padding-top:12px"><b>E-mail</b> <span class="hint">Includes the camera snapshot</span></div>
        <label class="full">Send to (comma separated)<input name="alert_email_to" value="${esc(s.alert_email_to || "")}" placeholder="security@school.ac.ke, head@school.ac.ke"></label>
        <label>SMTP server<input name="smtp_host" value="${esc(s.smtp_host || "")}" placeholder="smtp.gmail.com"></label>
        <label>Port<input name="smtp_port" value="${esc(s.smtp_port || "587")}"></label>
        <label>Username<input name="smtp_user" value="${esc(s.smtp_user || "")}" autocomplete="off"></label>
        <label>Password / app password<input name="smtp_pass" type="password" value="${esc(s.smtp_pass || "")}" autocomplete="new-password"></label>
        <label>From address<input name="smtp_from" value="${esc(s.smtp_from || "")}" placeholder="alerts@school.ac.ke"></label>
        <label>Security<select name="smtp_security">${[["starttls", "STARTTLS (port 587)"], ["ssl", "SSL/TLS (port 465)"], ["none", "None"]].map(([k, v]) => `<option value="${k}" ${s.smtp_security === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
        <div class="full" style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn primary">Save</button><button type="button" class="btn" id="t-hook">Send test to webhook</button><button type="button" class="btn" id="t-mail">Send test e-mail</button></div>
      </form></div>
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><h2>On this device</h2>
        <div style="display:flex;flex-direction:column;gap:12px">
          <label class="switch"><input type="checkbox" id="snd" ${localStorage.getItem("as_alert_sound") === "0" ? "" : "checked"}><i></i>Play a sound</label>
          <button class="btn" id="notif">🔔 Allow pop-up notifications</button>
          <p class="hint" style="margin:0">The 🔔 bell in the sidebar shows new alerts on every signed-in screen, including phones. Notifications also appear when AuraScan is in the background.</p>
        </div></div>
      <div class="callout"><span>💡</span><div><b>Gmail:</b> turn on 2-step verification, create an <i>App password</i>, then use smtp.gmail.com, port 587, STARTTLS.<br><b>Outlook / Office 365:</b> smtp.office365.com, port 587, STARTTLS.</div></div>
    </div></div>`;
  const collect = () => { const f = Object.fromEntries(new FormData($("#aform"))); f.alert_unknown = $("[name=alert_unknown]").checked ? "1" : "0"; f.alert_denied = $("[name=alert_denied]").checked ? "1" : "0"; f.alert_spoof = $("[name=alert_spoof]").checked ? "1" : "0"; return f; };
  $("#aform").onsubmit = async (e) => { e.preventDefault(); try { await saveSettings(collect()); } catch (err) { toast(err.message, "err"); } };
  const test = (channel, b) => async () => { b.disabled = true; try { await api("/api/settings", { method: "PUT", body: collect() }); const r = await api("/api/alerts/test", { method: "POST", body: { channel } }); toast(r.message || "Test sent", "ok"); } catch (e) { toast(e.message, "err"); } b.disabled = false; };
  $("#t-hook").onclick = test("webhook", $("#t-hook")); $("#t-mail").onclick = test("email", $("#t-mail"));
  $("#snd").onchange = (e) => { localStorage.setItem("as_alert_sound", e.target.checked ? "1" : "0"); if (e.target.checked) beep(); };
  $("#notif").onclick = async () => { if (!window.Notification) return toast("This browser does not support notifications", "err"); const r = await Notification.requestPermission(); toast(r === "granted" ? "Notifications on" : "Notifications blocked. Allow them in the browser's site settings.", r === "granted" ? "ok" : "err"); };
}

async function tabBackups(el, s) {
  el.innerHTML = `<div class="grid two">
    <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><h2 style="margin:0">Backups</h2><div style="display:flex;gap:8px"><label class="btn" style="cursor:pointer;flex-direction:row">⤒ Restore from file<input type="file" id="bk-up" accept=".zip" class="hidden"></label><button class="btn primary" id="bk-new">💾 Back up now</button></div></div>
      <div id="bk-list" style="margin-top:12px"><div class="spinner"></div></div></div>
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><h2>Automatic backups</h2>
        <form id="bkform" style="display:flex;flex-direction:column;gap:12px">
          <label class="switch"><input type="checkbox" name="auto_backup" ${s.auto_backup === "1" ? "checked" : ""}><i></i>Back up automatically every day</label>
          <label>Keep the last<select name="backup_keep">${[3, 7, 14, 30, 60].map((n) => `<option ${String(n) === s.backup_keep ? "selected" : ""}>${n}</option>`).join("")}</select></label>
          <label class="switch"><input type="checkbox" name="backup_snapshots" ${s.backup_snapshots === "1" ? "checked" : ""}><i></i>Include camera snapshots (bigger files)</label>
          <button class="btn">Save</button>
        </form></div>
      <div class="callout"><span>🛟</span><div>A backup holds <b>everyone's face data, attendance, staff, settings and logo</b> in one .zip file. Copy it to a flash drive or cloud storage. Restoring always makes a safety backup first, so you can undo it.</div></div>
    </div></div>`;
  const load = async () => {
    const list = await api("/api/backups");
    $("#bk-list").innerHTML = list.length ? `<div class="table-wrap"><table><thead><tr><th>Backup</th><th>People</th><th>Size</th><th></th></tr></thead><tbody>${list.map((b) => `<tr><td><b>${esc(b.created)}</b><div class="small muted">${{ auto: "Automatic", manual: "Manual", "pre-restore": "Safety copy before restore", uploaded: "Uploaded" }[b.kind] || b.kind}</div></td><td>${b.people ?? "—"}</td><td>${fmtBytes(b.size)}</td>
      <td style="text-align:right;white-space:nowrap"><button class="btn small" data-dl="${esc(b.name)}">⇩ Download</button> <button class="btn small" data-rs="${esc(b.name)}">Restore</button> <button class="btn small danger" data-rm="${esc(b.name)}">✕</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No backups yet. Press “Back up now”.</div>`;
    $$("[data-dl]").forEach((b) => (b.onclick = () => download(`/api/backups/${encodeURIComponent(b.dataset.dl)}`, b.dataset.dl).catch((e) => toast(e.message, "err"))));
    $$("[data-rm]").forEach((b) => (b.onclick = async () => { if (confirm("Delete this backup file?")) { await api(`/api/backups/${encodeURIComponent(b.dataset.rm)}`, { method: "DELETE" }); load(); } }));
    $$("[data-rs]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Restore this backup? Current data will be replaced (a safety copy is made first).")) return;
      try { const r = await api(`/api/backups/${encodeURIComponent(b.dataset.rs)}/restore`, { method: "POST" }); toast(`Restored. Safety copy: ${r.safety_backup}`, "ok"); setTimeout(() => location.reload(), 1200); } catch (e) { toast(e.message, "err"); }
    }));
  };
  $("#bk-new").onclick = async (e) => { e.target.disabled = true; try { const r = await api("/api/backups", { method: "POST", body: {} }); toast(`Backup created (${fmtBytes(r.size)})`, "ok"); load(); } catch (err) { toast(err.message, "err"); } e.target.disabled = false; };
  $("#bk-up").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    if (!confirm(`Restore "${f.name}"? Current data will be replaced (a safety copy is made first).`)) return;
    const fd = new FormData(); fd.append("file", f);
    try {
      const r = await fetch("/api/backups/restore?token=" + encodeURIComponent(S.token), { method: "POST", body: fd, headers: { "X-Auth-Token": S.token } });
      const j = await r.json(); if (!r.ok) throw new Error(j.detail || r.statusText);
      toast("Backup restored", "ok"); setTimeout(() => location.reload(), 1200);
    } catch (err) { toast(err.message, "err"); }
  };
  $("#bkform").onsubmit = async (e) => { e.preventDefault(); const f = e.target; try { await saveSettings({ auto_backup: f.auto_backup.checked ? "1" : "0", backup_keep: f.backup_keep.value, backup_snapshots: f.backup_snapshots.checked ? "1" : "0" }); } catch (err) { toast(err.message, "err"); } };
  load();
}

async function tabAudit(el) {
  el.innerHTML = `<div class="card"><div class="toolbar" style="margin:0 0 12px"><input id="au-q" placeholder="Search actions…" style="max-width:260px"><input type="date" id="au-d"><select id="au-u" style="width:auto"><option value="">All staff</option></select><span class="hint" style="margin-left:auto">Who did what and when. Kept permanently and included in backups.</span></div><div id="au-list"><div class="spinner"></div></div></div>`;
  try { (await api("/api/users/full")).forEach((u) => $("#au-u").insertAdjacentHTML("beforeend", `<option>${esc(u.username)}</option>`)); } catch {}
  const icon = (a) => (/fail|denied|lock/i.test(a) ? "b-red" : /delet|remov|restor|disabl/i.test(a) ? "b-amber" : /sign/i.test(a) ? "b-gray" : "b-indigo");
  const load = async () => {
    const rows = await api(`/api/audit?q=${encodeURIComponent($("#au-q").value)}&day=${$("#au-d").value}&username=${encodeURIComponent($("#au-u").value)}`);
    $("#au-list").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Details</th><th>From</th></tr></thead><tbody>${rows.map((r) => `<tr><td class="small" style="white-space:nowrap">${esc(r.ts)}</td><td><b>${esc(r.username || "—")}</b>${r.role ? `<div class="small muted">${esc(r.role)}</div>` : ""}</td><td><span class="badge ${icon(r.action)}">${esc(r.action)}</span></td><td class="small">${esc(r.detail || "")}</td><td class="small muted">${esc(r.ip || "")}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No matching activity.</div>`;
  };
  let t; $("#au-q").oninput = () => { clearTimeout(t); t = setTimeout(load, 300); };
  $("#au-d").onchange = load; $("#au-u").onchange = load;
  load();
}

async function tabSystem(el, s, admin) {
  const secure = window.isSecureContext;
  const ua = navigator.userAgent;
  const dev = /iPhone|iPad|iPod/.test(ua) ? "ios" : /Android/.test(ua) ? "android" : "desktop";
  let si = null;
  if (admin) { try { si = await api("/api/system"); } catch {} }
  const urls = si ? si.lan_urls : [];
  el.innerHTML = `<div class="grid two">
    <div style="display:flex;flex-direction:column;gap:16px">
      <div class="card"><h2>Use AuraScan on phones, tablets and other computers</h2>
        ${urls.length ? `<p class="muted small" style="margin-top:0">Any device on the same Wi-Fi or network can open:</p>${urls.map((u) => `<div style="display:flex;gap:8px;align-items:center;margin-bottom:8px"><code style="flex:1;padding:9px 12px;border-radius:10px;background:var(--panel-2);border:1px solid var(--line);font-size:14px">${esc(u)}</code><button class="btn small" data-copy="${esc(u)}">Copy</button></div>`).join("")}` : `<p class="muted small">Open this same address on the other device.</p>`}
        ${si && !si.https && si.https_urls?.length ? `<div class="callout ok" style="margin-top:10px"><span>📱</span><div><b>For phone and tablet cameras use the secure address:</b>${si.https_urls.map((u) => `<div style="display:flex;gap:8px;align-items:center;margin-top:8px"><code style="flex:1;padding:8px 10px;border-radius:9px;background:var(--panel);font-size:14px">${esc(u)}</code><button class="btn small" data-copy="${esc(u)}">Copy</button></div>`).join("")}<div class="hint" style="margin-top:6px">First visit on each device: tap “Advanced → Proceed”.</div></div></div>` : ""}
        ${si && !si.https && !si.https_urls?.length ? `<div class="callout warn" style="margin-top:10px"><span>📷</span><div><b>Cameras on phones and tablets need HTTPS.</b> Start AuraScan with <b>START-AURASCAN-HTTPS</b> (Windows) or <code>./run.sh --https</code> (Mac/Linux), then open the <code>https://</code> address. Tap “Advanced → Proceed” once. Viewing reports works without it.</div></div>` : ""}
        ${si && si.https ? `<div class="callout ok" style="margin-top:10px"><span>🔒</span><div>HTTPS is on, so cameras work on phones and tablets.</div></div>` : ""}
      </div>
      <div class="card"><h2>Install as an app</h2>
        <div class="callout ${secure ? "" : "warn"}" style="margin-bottom:12px"><span>${secure ? "✅" : "ℹ️"}</span><div>${secure ? "This connection can install AuraScan as an app with its own icon." : "Installing needs HTTPS or localhost. Use the HTTPS start option first."}</div></div>
        <div class="kv-list">
          <span>${dev === "ios" ? "👉 " : ""}iPhone / iPad</span><div>Safari → Share <b>⎙</b> → <b>Add to Home Screen</b></div>
          <span>${dev === "android" ? "👉 " : ""}Android</span><div>Chrome → menu <b>⋮</b> → <b>Install app</b></div>
          <span>${dev === "desktop" ? "👉 " : ""}Windows / Mac / Linux</span><div>Chrome or Edge → install icon <b>⊕</b> in the address bar${installEvt ? ` or <button class="btn small" onclick="document.getElementById('install-app').click()">Install now</button>` : ""}</div>
        </div></div>
    </div>
    <div style="display:flex;flex-direction:column;gap:16px">
      ${si ? `<div class="card"><h2>System</h2><div class="kv-list">
        <span>ELIMUVEX Vision</span><b>v${esc(si.version)}</b>
        <span>Computer</span><div>${esc(si.hostname)} · ${esc(si.os)} (${esc(si.machine)})</div>
        <span>Python / OpenCV</span><div>${esc(si.python)} / ${esc(si.opencv)}</div>
        <span>Running for</span><div>${si.uptime_s > 86400 ? Math.floor(si.uptime_s / 86400) + " days" : si.uptime_s > 3600 ? Math.floor(si.uptime_s / 3600) + " hours" : Math.max(1, Math.floor(si.uptime_s / 60)) + " minutes"}</div>
        <span>Records</span><div>${si.counts.people} people · ${si.counts.faces} faces · ${si.counts.attendance} attendance · ${si.counts.events} events</div>
        <span>Data size</span><div>${fmtBytes(si.data_bytes)} <span class="muted small">(${esc(si.data_dir)})</span></div>
        <span>Disk free</span><div>${fmtBytes(si.disk_free)} of ${fmtBytes(si.disk_total)}</div>
        <span>Last backup</span><div>${esc(si.last_backup || "never")}</div>
      </div></div>
      <div class="card"><h2>Security check</h2><div style="display:flex;flex-direction:column;gap:8px">
        ${[[!si.default_password, "Default admin password changed"], [s.auto_backup === "1", "Daily automatic backups"], [si.https || ["localhost", "127.0.0.1"].includes(location.hostname), "Encrypted connection (HTTPS)"], [true, "Sign-in lockout after repeated wrong passwords"], [true, "Every admin action recorded in the audit log"]].map(([ok, t]) => `<div style="display:flex;gap:10px;align-items:center"><span class="badge ${ok ? "b-green" : "b-amber"}" style="min-width:28px;justify-content:center">${ok ? "✓" : "!"}</span>${t}</div>`).join("")}
      </div></div>` : ""}
      <div class="card"><h2>This device</h2><div class="kv-list"><span>Browser</span><div class="small">${esc(ua.slice(0, 120))}</div><span>Secure</span><div>${secure ? "Yes" : "No, so the camera may be blocked"}</div><span>Camera API</span><div>${navigator.mediaDevices?.getUserMedia ? "Available" : "Not available"}</div><span>Screen</span><div>${screen.width}×${screen.height} @${devicePixelRatio}x</div></div></div>
    </div></div>`;
  $$("[data-copy]").forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText(b.dataset.copy).then(() => toast("Copied", "ok"), () => toast(b.dataset.copy)); }));
}

function tabMe(el) {
  el.innerHTML = `<div class="grid two"><div class="card"><h2>Change my password</h2>
    <form id="pwform" style="display:flex;flex-direction:column;gap:10px;max-width:420px">
      <label>Current password<input type="password" name="old" required autocomplete="current-password"></label>
      <label>New password<input type="password" name="new" minlength="8" required autocomplete="new-password" placeholder="At least 8 characters"></label>
      <label>Repeat new password<input type="password" name="new2" minlength="8" required autocomplete="new-password"></label>
      <button class="btn primary">Update password</button>
    </form></div>
    <div class="card"><h2>Signed in as</h2><div class="kv-list"><span>Username</span><b>${esc(S.user.username)}</b><span>Role</span><div><span class="badge ${ROLE_INFO[S.user.role]?.[1] || "b-gray"}">${ROLE_INFO[S.user.role]?.[0] || S.user.role}</span></div><span>Can</span><div class="small">${ROLE_INFO[S.user.role]?.[2] || ""}</div></div></div></div>`;
  $("#pwform").onsubmit = async (e) => {
    e.preventDefault(); const f = new FormData(e.target);
    if (f.get("new") !== f.get("new2")) return toast("The new passwords do not match", "err");
    try { await api("/api/auth/password", { method: "POST", body: { old_password: f.get("old"), new_password: f.get("new") } }); toast("Password updated", "ok"); e.target.reset(); S.banners = (S.banners || []).filter((h) => !h.includes("pw-banner")); showBanners(); }
    catch (err) { toast(err.message, "err"); }
  };
}

/* ---------- First-run setup wizard + default-password warning ---------- */
async function maybeSetupWizard() {
  let st; try { st = await api("/api/setup/status"); } catch { return; }
  if (S.user.role === "admin" && !st.setup_done) return setupWizard(st);
  S.banners = [];
  if (st.default_password) S.banners.push(`<div id="pw-banner" class="readonly-banner app-banner" style="background:var(--soft-red);color:var(--red-ink)">⚠ You are still using the default admin password. <a style="margin-left:auto;font-weight:750" onclick="location.hash='settings?tab=me'">Change it now →</a></div>`);
  if (S.user.role === "viewer") S.banners.push(`<div id="ro-banner" class="readonly-banner app-banner">👁 View-only account. You can see everything but cannot make changes.</div>`);
  showBanners();
}
function setupWizard(st) {
  const s = S.settings; let step = 0;
  const data = { org_name: s.org_name === "My Organization" ? "" : s.org_name, org_type: s.org_type, late_time: s.late_time, work_days: s.work_days || "0,1,2,3,4", accent: s.accent || "aurora" };
  const m = {}; m.close = openModal(`<div class="wiz-top"><h2>Welcome to AuraScan ✨</h2><div style="opacity:.9">Let's set things up. It takes about a minute.</div><div class="wiz-steps">${[0, 1, 2, 3].map((i) => `<span data-st="${i}"></span>`).join("")}</div></div><div class="wiz-body" id="wz"></div><div class="wiz-foot"><button class="btn ghost" id="wz-back">Back</button><div style="display:flex;gap:8px"><button class="btn ghost" id="wz-skip">Skip setup</button><button class="btn primary" id="wz-next">Next →</button></div></div>`, () => $("#modal-card").classList.remove("wizard"));
  $("#modal-card").classList.add("wizard");
  const render = () => {
    $$("[data-st]").forEach((x) => x.classList.toggle("on", +x.dataset.st <= step));
    $("#wz-back").style.visibility = step ? "visible" : "hidden";
    $("#wz-next").textContent = step === 3 ? "Finish ✓" : "Next →";
    const wz = $("#wz");
    if (step === 0) wz.innerHTML = `<label>Organisation name<input id="w-name" value="${esc(data.org_name)}" placeholder="e.g. Mombasa Academy or Pwani Logistics Ltd" autofocus></label>
      <label style="margin:16px 0 8px">Type</label><div class="type-pick"><label><input type="radio" name="w-type" value="school" ${data.org_type === "school" ? "checked" : ""}><b>🎓 School / College</b><span class="small muted">Students, teachers, classes</span></label><label><input type="radio" name="w-type" value="firm" ${data.org_type === "firm" ? "checked" : ""}><b>🏢 Company / Firm</b><span class="small muted">Employees, visitors, departments</span></label></div>`;
    if (step === 1) wz.innerHTML = `<label>Arrivals after this time count as late<input type="time" id="w-late" value="${esc(data.late_time)}" style="max-width:180px"></label><label style="margin:18px 0 8px">Working days</label>${daysPicker(data.work_days, "wwd")}<p class="hint">Absences are only counted on working days. You can change this later in Settings.</p>`;
    if (step === 2) wz.innerHTML = `<label style="margin-bottom:8px">Pick your colour</label><div class="accent-pick">${Object.entries(ACCENTS).map(([k, g]) => `<button type="button" data-wacc="${k}" class="${data.accent === k ? "on" : ""}" style="background:${g}"></button>`).join("")}</div>
      <label style="margin:18px 0 8px">Logo (optional)</label><label class="btn" style="cursor:pointer;flex-direction:row;width:max-content">⤒ Upload logo<input type="file" id="w-logo" accept="image/*" class="hidden"></label><span class="hint" id="w-logo-ok"></span>`;
    if (step === 3) wz.innerHTML = st.default_password ? `<div class="callout warn" style="margin-bottom:14px"><span>🔐</span><div>Everyone knows <b>admin / admin123</b>. Choose your own password to protect face data.</div></div><label>New admin password<input type="password" id="w-pw" minlength="8" placeholder="At least 8 characters" autocomplete="new-password"></label><label style="margin-top:10px">Repeat it<input type="password" id="w-pw2" autocomplete="new-password"></label>` : `<div class="callout ok"><span>✅</span><div>Your admin password is already private. You're ready to go.</div></div>`;
    $$("[data-wacc]").forEach((b) => (b.onclick = () => { $$("[data-wacc]").forEach((x) => x.classList.remove("on")); b.classList.add("on"); data.accent = b.dataset.wacc; setAccent(data.accent); }));
    if ($("#w-logo")) $("#w-logo").onchange = async (e) => { try { await api("/api/branding/logo", { method: "POST", body: { image: await fileToDataURL(e.target.files[0]) } }); $("#w-logo-ok").textContent = " ✓ Logo uploaded"; } catch (err) { toast(err.message, "err"); } };
  };
  const collect = () => {
    if (step === 0) { data.org_name = $("#w-name").value.trim(); data.org_type = ($("input[name=w-type]:checked") || {}).value || "school"; }
    if (step === 1) { data.late_time = $("#w-late").value || "08:00"; data.work_days = readDays($("#wz"), "wwd") || "0,1,2,3,4"; }
  };
  $("#wz-back").onclick = () => { collect(); step--; render(); };
  $("#wz-skip").onclick = async () => { await api("/api/settings", { method: "PUT", body: { setup_done: "1" } }).catch(() => {}); m.close(); maybeSetupWizard(); };
  $("#wz-next").onclick = async () => {
    collect();
    if (step === 0 && !data.org_name) return toast("Enter your organisation's name", "err");
    if (step < 3) { step++; return render(); }
    if (st.default_password) {
      const p = $("#w-pw").value;
      if (p.length < 8) return toast("Password must be at least 8 characters", "err");
      if (p !== $("#w-pw2").value) return toast("The passwords do not match", "err");
      try { await api("/api/auth/password", { method: "POST", body: { old_password: "admin123", new_password: p } }); } catch (e) { return toast(e.message, "err"); }
    }
    S.settings = await api("/api/settings", { method: "PUT", body: { ...data, setup_done: "1" } });
    m.close(); applyBranding(); route(); toast("All set! Welcome to AuraScan 🎉", "ok");
  };
  render();
}

/* =====================================================================
   FACE SEARCH — find a person's details from a face
   ===================================================================== */
async function pageSearch(el) {
  el.innerHTML = `
  <div class="page-head"><div><h1>Face Search</h1><p class="muted">Look up a member's information. This is the only place where a snapshot or uploaded picture is used, and every lookup is logged.</p></div></div>
  <div class="live">
    <div>
      <div class="video-box" style="aspect-ratio:4/3">
        <div class="placeholder" id="sph"><b>Scan or upload a face</b>Start the camera and press “Scan”, or upload any photo (group photos work too).</div>
        <video id="svideo" playsinline muted style="transform:scaleX(-1)"></video>
        <img id="sstill" class="hidden">
        <canvas id="soverlay"></canvas>
      </div>
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap;align-items:center">
        <button class="btn" id="scam">▶ Camera</button>
        <button class="btn primary" id="sscan" disabled>🔎 Scan face</button>
        <label class="btn" style="flex-direction:row">🖼 Upload photo<input type="file" id="sup" accept="image/*" hidden></label>
        <label class="check" style="margin-left:auto"><input type="checkbox" id="sall"> Search all faces in photo</label>
      </div>
    </div>
    <div class="card" style="align-self:start"><h2>Results</h2><div id="sres"><div class="muted small">Results will appear here.</div></div></div>
  </div>`;
  const video = $("#svideo"), canvas = $("#soverlay"), still = $("#sstill");
  const run = async (data, mirror) => {
    $("#sres").innerHTML = `<div class="muted">Searching…</div>`;
    try {
      const r = await api("/api/v1/search", { method: "POST", body: { image: data, top_k: 5, all_faces: $("#sall").checked } });
      canvas.width = r.width || 1; canvas.height = r.height || 1;
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      r.faces.forEach((f, i) => {
        let [x, y, w, h] = f.box; if (mirror) x = r.width - x - w;
        ctx.strokeStyle = f.match ? "#22c55e" : "#f59e0b"; ctx.lineWidth = Math.max(2, r.width / 250);
        ctx.strokeRect(x, y, w, h);
        const fs = Math.max(14, Math.max(r.width, r.height) / 40);
        ctx.font = `700 ${fs}px Inter, sans-serif`; ctx.fillStyle = ctx.strokeStyle;
        ctx.fillRect(x, Math.max(0, y - fs - 8), fs * 1.6, fs + 8); ctx.fillStyle = "#fff"; ctx.fillText(String(i + 1), x + fs * 0.4, Math.max(fs, y - 6));
      });
      if (!r.faces.length) return ($("#sres").innerHTML = `<div class="empty">${esc(r.message || "No face detected")}</div>`);
      $("#sres").innerHTML = r.faces.map((f, i) => `
        <div style="margin-bottom:14px"><div class="small muted" style="margin-bottom:6px">Face #${i + 1} · searched ${r.database_size} people</div>
        ${f.candidates.length ? f.candidates.map((c, j) => resultCard(c, j === 0 && f.match)).join("") : `<div class="feed-item"><div class="avatar" style="background:var(--soft-amber);color:var(--amber-ink)">?</div><div><b>No match</b><div class="small muted">This person is not registered</div></div></div>`}</div>`).join("");
      $$("[data-open]").forEach((b) => (b.onclick = () => personModal(+b.dataset.open)));
    } catch (e) { $("#sres").innerHTML = `<div class="error">${esc(e.message)}</div>`; }
  };
  const resultCard = (c, best) => {
    const p = c.person;
    const conf = { high: "b-green", match: "b-indigo", possible: "b-amber" }[c.confidence];
    return `<div class="feed-item" style="align-items:flex-start;${best ? "border-color:var(--green);background:var(--soft-green)" : ""}">
      <img class="avatar" style="width:56px;height:56px;border-radius:12px" src="${img(`/api/v1/persons/${p.id}/photo`)}">
      <div style="flex:1;min-width:0"><b>${esc(p.name)}</b> <span class="badge ${conf}">${Math.round(c.score * 100)}% ${c.confidence}</span>
        <div class="small muted">${[p.person_code, p.role, p.group].filter(Boolean).map(esc).join(" · ")}</div>
        <div class="small">${[p.email, p.phone, p.username && "@" + p.username].filter(Boolean).map(esc).join(" · ")}</div>
        ${Object.keys(p.metadata || {}).length ? `<div class="small muted">${Object.entries(p.metadata).map(([k, v]) => `${esc(k)}: <b>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</b>`).join(" · ")}</div>` : ""}
        <div class="small muted">${c.last_seen ? `Last activity ${esc(c.last_seen.ts)} (${esc(c.last_seen.type)})` : "No activity yet"} · ${c.days_attended} day(s) attended · ${p.access_allowed && p.active ? "Access allowed" : "Blocked/inactive"}</div>
        <button class="btn small" style="margin-top:6px" data-open="${p.id}">Open profile</button></div></div>`;
  };
  $("#scam").onclick = async () => {
    try { still.classList.add("hidden"); video.classList.remove("hidden"); await openCamera(video); $("#sph").classList.add("hidden"); $("#sscan").disabled = false; }
    catch (e) { toast("Camera error: " + e.message + " — try opening the app in a new tab.", "err"); }
  };
  $("#sscan").onclick = () => { if (video.readyState >= 2) run(grabFrame(video, 960, 0.9).data, true); };
  $("#sup").onchange = async (e) => {
    const f = e.target.files[0]; if (!f) return;
    stopCameras(); $("#sscan").disabled = true;
    const data = await fileToDataURL(f);
    video.classList.add("hidden"); still.src = data; still.classList.remove("hidden"); $("#sph").classList.add("hidden");
    run(data, false); e.target.value = "";
  };
}

/* =====================================================================
   DEVELOPERS — API keys & integration guide
   ===================================================================== */
async function pageDevelopers(el) {
  const admin = S.user.role === "admin";
  const O = location.origin;
  el.innerHTML = `
  <div class="page-head"><div><h1>Developers / API</h1><p class="muted">Connect live face sign-up, face or password sign-in, and member lookup to your other systems.</p></div>
    <div style="display:flex;gap:8px"><a class="btn" href="/demo" target="_blank">▶ Live demo app</a><a class="btn" href="/docs" target="_blank">📘 API reference</a></div></div>

  <div class="grid stats" style="margin-bottom:16px">
    <div class="card stat" style="--c:var(--primary)"><span class="label">Rule 1 · Sign-up</span><span style="font-weight:700">Live face scan only</span><span class="sub">The person turns their head left and right on camera. Uploaded or printed photos are refused.</span></div>
    <div class="card stat" style="--c:var(--green)"><span class="label">Rule 2 · Sign-in</span><span style="font-weight:700">Set per connected system</span><span class="sub">Face only · Face OR password · Password AND face</span></div>
    <div class="card stat" style="--c:var(--amber)"><span class="label">Rule 3 · Pictures</span><span style="font-weight:700">Only for member lookup</span><span class="sub">A snapshot or upload finds a member's info. Secret key required, and every lookup is logged.</span></div>
  </div>

  <div class="card"><h2>Connected systems (API keys)</h2>
    <p class="muted small" style="margin-top:-6px">Create one <b>public key (pk_)</b> per system for its website or app, and choose that system's <b>sign-in mode</b>. A <b>secret key (sk_)</b> stays on the system's server, where it verifies sign-in tokens and looks up members.</p>
    <div id="keys" class="table-wrap"></div>
    ${admin ? `<form id="kform" class="toolbar" style="margin:14px 0 0">
      <label>System name<input name="name" placeholder="e.g. School portal" required style="min-width:200px"></label>
      <label>Key type<select name="kind" id="kkind"><option value="public">Public (pk_), website / app</option><option value="secret">Secret (sk_), server only</option></select></label>
      <label id="kmode-l">Sign-in mode<select name="login_mode">${Object.entries(MODES).map(([k, v]) => `<option value="${k}" ${k === (S.settings.default_login_mode || "face_or_password") ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <button class="btn primary" style="align-self:end">+ Create key</button></form><div id="newkey"></div>` : `<p class="muted small">Only admins can manage keys.</p>`}
  </div>

  ${admin ? `<div class="card" style="margin-top:16px;border:1.5px solid var(--ring)"><h2>🔌 Connect an existing system, without changing it</h2>
    <p class="muted small" style="margin-top:-6px">For an organisation that already has a portal, HR, ERP or member system on <b>any platform</b>. Fill this in once and download a kit with every setting already filled in.
    Their database is only <b>read</b>, and their users, passwords and login page stay as they are. They add one small file and <b>one line</b> on the login page. Not sure what it is built with? Choose <b>All platforms</b>.</p>
    <form id="dform">
      <div class="grid two" style="gap:10px">
        <label class="small">System name<input name="name" required placeholder="e.g. Green Hills School portal"></label>
        <label class="small">Built with<select name="platform" id="dplat"><option value="all">Not sure: all platforms</option></select></label>
        <label class="small">AuraScan address (their server and their users must reach it)<input name="faceid_url" required value="${esc(O)}"></label>
        <label class="small">After a face sign-in, go to (their page)<input name="after_login" value="/dashboard" required></label>
      </div>
      <div id="ddb">
        <h3 style="margin:14px 0 6px;font-size:14px">Their existing database <span class="muted">(read-only, same login their system uses. Leave blank to fill in later)</span></h3>
        <div class="grid two" style="gap:10px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">
          <label class="small">Type<select name="db_type" id="ddbt"></select></label>
          <label class="small dnet">Host<input name="db_host" value="localhost"></label>
          <label class="small dnet">Port<input name="db_port" placeholder="default"></label>
          <label class="small"><span id="ddbn">Database name</span><input name="db_name" placeholder="e.g. school_portal"></label>
          <label class="small dnet">User<input name="db_user" autocomplete="off"></label>
          <label class="small dnet">Password<input name="db_pass" type="password" autocomplete="new-password"></label>
        </div>
      </div>
      <h3 style="margin:14px 0 6px;font-size:14px">How people are matched and signed in</h3>
      <div class="grid two" style="gap:10px">
        <label class="small dtbl">Users table<input name="users_table" value="users" required></label>
        <label class="small">Match column: what the admin types into <b>External ID</b><input name="match_column" value="id" required placeholder="admission_no, staff_no, id, email"></label>
        <label class="small dtbl" style="grid-column:1/-1">What their password login stores in the session, one per line: <code>session key = column</code>
          <textarea name="session" rows="3" placeholder="user_id = id&#10;role = role">user_id = id
role = role</textarea></label>
        <label class="small dtbl">Name column (optional)<input name="name_column" value="name"></label>
        <label class="small dtbl">Email column (optional)<input name="email_column" value="email"></label>
      </div>
      <div style="display:flex;gap:10px;align-items:center;margin-top:14px"><button class="btn primary">⬇ Create keys and download kit</button><span class="muted small">Creates a public key (face scan only) and a secret key for this system.</span></div>
    </form>
    <div id="dout"></div>
  </div>` : ""}

  <div class="card" style="margin-top:16px"><h2>Single sign-on: “Sign in with AuraScan” (OpenID Connect)</h2>
    <p class="muted small" style="margin-top:-6px">For <b>any</b> system that supports OpenID Connect / OAuth2 login, such as Laravel, WordPress, Moodle, Nextcloud, Odoo, Keycloak, Azure / Entra, Okta, Auth0, Django, Spring, .NET, Node and mobile apps. Usually <b>no coding</b> is needed: register the system here, then paste these values into its "OpenID Connect" settings.</p>
    <div class="grid two" style="gap:10px;margin-bottom:10px">
      <label class="small"><b>Discovery URL</b> (most systems only need this)<div style="display:flex;gap:6px;margin-top:4px"><input readonly id="disc" value="${O}/.well-known/openid-configuration"><button class="btn small" data-copy="#disc">Copy</button></div></label>
      <label class="small"><b>Issuer</b><div style="display:flex;gap:6px;margin-top:4px"><input readonly id="iss" value="${O}"><button class="btn small" data-copy="#iss">Copy</button></div></label>
    </div>
    <details class="small muted" style="margin-bottom:10px"><summary style="cursor:pointer"><b>Manual endpoints</b> (for systems without discovery)</summary>
      <table style="margin-top:6px"><tbody>
        <tr><td>Authorization</td><td><code>${O}/oauth/authorize</code></td></tr><tr><td>Token</td><td><code>${O}/oauth/token</code></td></tr>
        <tr><td>User info</td><td><code>${O}/oauth/userinfo</code></td></tr><tr><td>JWKS (keys)</td><td><code>${O}/oauth/jwks</code></td></tr>
        <tr><td>Scopes</td><td><code>openid profile email phone</code></td></tr><tr><td>Signing</td><td>RS256 · client_secret_basic / client_secret_post · PKCE (S256)</td></tr>
        <tr><td>Useful claims</td><td><code>sub</code> (AuraScan id), <code>external_id</code> (your user ID), <code>email</code>, <code>preferred_username</code>, <code>name</code>, <code>role</code>, <code>group</code>, <code>amr</code> (face / pwd)</td></tr>
      </tbody></table></details>
    <div id="sso" class="table-wrap"></div>
    ${admin ? `<form id="sform" class="toolbar" style="margin:14px 0 0;align-items:flex-start">
      <label>System name<input name="name" placeholder="e.g. Staff portal (Laravel)" required style="min-width:200px"></label>
      <label style="flex:1;min-width:260px">Redirect / callback URL(s), one per line<textarea name="redirect_uris" rows="2" required placeholder="https://portal.myschool.ac.ke/auth/faceid/callback" style="width:100%"></textarea></label>
      <label>Sign-in mode<select name="login_mode">${Object.entries(MODES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></label>
      <label class="check" style="align-self:center"><input type="checkbox" name="allow_signup"> Allow self sign-up</label>
      <button class="btn primary" style="align-self:end">+ Register system</button></form><div id="newsso"></div>` : ""}
  </div>

  <div class="grid two" style="margin-top:16px">
    <div class="card"><h2>Endpoints</h2>
      <table><tbody>
        <tr><td style="width:120px"><b>Sign-in rules</b></td><td class="small">What this key allows (the SDK reads it automatically)<br><code style="font-size:11px">GET /api/v1/config</code></td></tr>
        <tr><td><b>Live face scan</b></td><td class="small">Start a scan, then stream camera frames until it passes<br><code style="font-size:11px">POST /api/v1/scan/start · /api/v1/scan/frame</code></td></tr>
        <tr><td><b>Sign-up</b></td><td class="small">Details + <b>passed live scan</b> (+ password if the mode needs one). Duplicate faces are rejected<br><code style="font-size:11px">POST /api/v1/signup</code></td></tr>
        <tr><td><b>Sign-in</b></td><td class="small">Face scan, password, or both (according to the key's mode). Returns a signed token<br><code style="font-size:11px">POST /api/v1/login</code></td></tr>
        <tr><td><b>Verify token</b></td><td class="small">The system's backend confirms the sign-in before unlocking the account<br><code style="font-size:11px">POST /api/v1/token/verify</code></td></tr>
        <tr><td><b>Member lookup</b></td><td class="small"><b>The only place pictures are used.</b> Secret key required<br><code style="font-size:11px">POST /api/v1/search · /api/v1/search/upload</code></td></tr>
        <tr><td><b>Manage</b></td><td class="small">Look up, add a live face scan, reset a password, delete (right to erasure)<br><code style="font-size:11px">/api/v1/persons/…</code></td></tr>
      </tbody></table>
    </div>
    <div class="card"><h2>Sign-in modes explained</h2>
      <div class="feed">
        <div class="feed-item"><div class="avatar">🙂</div><div><b>Face scan only</b><div class="small muted">For systems that need face alone, e.g. gates, kiosks, staff clock-in. Sign-up collects no password.</div></div></div>
        <div class="feed-item"><div class="avatar">🙂🔑</div><div><b>Face OR password</b><div class="small muted">The user picks either one. A password is set at sign-up, so they can still get in if the camera is unavailable.</div></div></div>
        <div class="feed-item"><div class="avatar">🔑+🙂</div><div><b>Password AND face (2-step)</b><div class="small muted">For high-security systems such as finance, records and exams. Password first, then a live face scan of the same person.</div></div></div>
      </div>
    </div>
  </div>

  <div class="card" style="margin-top:16px"><h2>Quick start</h2>
    <div class="seg" id="lang" style="margin-bottom:10px">${["Website (JS SDK)", "Backend: Python", "Backend: Node.js", "Backend: PHP", "cURL"].map((l, i) => `<button class="${i ? "" : "on"}" data-i="${i}">${l}</button>`).join("")}</div>
    <pre id="code" class="codeblock"></pre>
  </div>`;
  const snippets = [
`<script src="${O}/static/faceauth.js"></script>
<script>
  // Public key for THIS system. Its sign-in mode is set in Admin → Developers / API.
  const fa = new FaceAuth({ apiUrl: "${O}", apiKey: "pk_YOUR_PUBLIC_KEY", appName: "My School Portal" });

  // SIGN-UP: your form collects the details, then the SDK runs the LIVE face scan.
  async function signUp(form) {
    const cfg = await fa.config();                       // { login_mode, password_required_at_signup, ... }
    const r = await fa.signup({
      name: form.name, email: form.email, username: form.username, phone: form.phone,
      password: cfg.password_required_at_signup ? form.password : undefined,
      external_id: "USER-1234", metadata: { class: "Form 3" }
    });
    console.log("Registered member", r.person.id);
  }

  // SIGN-IN: the dialog follows the key's mode automatically
  //   face_only → face scan · face_or_password → choose · face_and_password → password then face
  async function signIn() {
    const r = await fa.login();
    if (r.verified) {
      await fetch("/my-backend/face-login", { method: "POST", headers: {"Content-Type":"application/json"},
                                               body: JSON.stringify({ token: r.token }) });
      location.href = "/dashboard";                      // unlocked 🔓
    }
  }

  // Use your own buttons instead (face_or_password mode):
  //   fa.login({ method: "face" })                       → face scan
  //   fa.passwordLogin(username, password)               → no dialog, returns { verified, token }
  // 2-step mode with your own form:
  //   fa.login({ identifier: username, password })       → checks password, then opens the face scan
</script>`,
`# pip install requests
import requests
API, SK = "${O}/api/v1", "sk_YOUR_SECRET_KEY"
H = {"X-API-Key": SK}

# 1) Confirm a sign-in token sent by your frontend
def face_login(token):
    r = requests.post(f"{API}/token/verify", json={"token": token}, headers=H).json()
    if not r["valid"]:
        raise PermissionError(r["reason"])
    p = r["payload"]   # sub (member id), email, username, method ("face" | "password" | "password+face"), liveness...
    return p           # → create your session

# 2) Look up a member's information from a picture (only use of pictures)
with open("visitor.jpg", "rb") as f:
    res = requests.post(f"{API}/search/upload", headers=H, files={"file": f},
                        data={"reason": "Visitor at main gate"}).json()
m = res["faces"][0]["match"] if res["faces"] else None
print(m["person"] if m else "No matching member")

# 3) Reset a member's password
requests.put(f"{API}/persons/12/password", json={"password": "NewPass2026"}, headers=H)`,
`// Node 18+ (Express)
const API = "${O}/api/v1", SK = process.env.FACEID_SECRET_KEY;
const H = { "Content-Type": "application/json", "X-API-Key": SK };

app.post("/my-backend/face-login", async (req, res) => {
  const r = await fetch(API + "/token/verify", { method: "POST", headers: H,
    body: JSON.stringify({ token: req.body.token }) }).then(r => r.json());
  if (!r.valid) return res.status(401).json({ error: r.reason });
  req.session.member = { id: r.payload.sub, email: r.payload.email, method: r.payload.method };
  res.json({ ok: true });                                  // unlocked ✅
});

// Member lookup by picture (staff-only route)
app.post("/my-backend/lookup", express.text({ limit: "10mb" }), async (req, res) => {
  const r = await fetch(API + "/search", { method: "POST", headers: H,
    body: JSON.stringify({ image: req.body, top_k: 3, reason: "Front desk lookup" }) }).then(r => r.json());
  res.json(r.faces[0]?.match?.person || null);
});`,
`<?php
$sk = "sk_YOUR_SECRET_KEY";
function faceid($path, $body, $sk) {
  $ch = curl_init("${O}/api/v1" . $path);
  curl_setopt_array($ch, [CURLOPT_POST => true, CURLOPT_RETURNTRANSFER => true,
    CURLOPT_HTTPHEADER => ["Content-Type: application/json", "X-API-Key: $sk"],
    CURLOPT_POSTFIELDS => json_encode($body)]);
  return json_decode(curl_exec($ch), true);
}

// Confirm the sign-in token (login.php)
$r = faceid("/token/verify", ["token" => $_POST["token"]], $sk);
if ($r["valid"]) {
  $_SESSION["member_id"] = $r["payload"]["sub"];      // unlocked
} else { http_response_code(401); exit($r["reason"]); }

// Member lookup by uploaded picture (staff page)
$ch = curl_init("${O}/api/v1/search/upload");
curl_setopt_array($ch, [CURLOPT_POST => true, CURLOPT_RETURNTRANSFER => true,
  CURLOPT_HTTPHEADER => ["X-API-Key: $sk"],
  CURLOPT_POSTFIELDS => ["file" => new CURLFile($_FILES["photo"]["tmp_name"]), "reason" => "Records office"]]);
$member = json_decode(curl_exec($ch), true)["faces"][0]["match"]["person"] ?? null;`,
`# Sign-in rules for a key
curl ${O}/api/v1/config -H "X-API-Key: pk_..."

# Password sign-in (face_or_password mode)
curl -X POST ${O}/api/v1/login -H "X-API-Key: pk_..." -H "Content-Type: application/json" \\
  -d '{"identifier":"jane@mail.com","password":"MyPass2026"}'

# 2-step mode: the password step returns a pending_token → then send it with a passed face scan
curl -X POST ${O}/api/v1/login -H "X-API-Key: pk_..." -H "Content-Type: application/json" \\
  -d '{"pending_token":"...","challenge_id":"..."}'

# Verify a sign-in token (server)
curl -X POST ${O}/api/v1/token/verify -H "X-API-Key: sk_..." -H "Content-Type: application/json" -d '{"token":"eyJ..."}'

# Member lookup by picture (server, secret key)
curl -X POST ${O}/api/v1/search/upload -H "X-API-Key: sk_..." -F file=@visitor.jpg -F reason="Gate check"

# Sign-up and face sign-in need a LIVE scan (/scan/start + /scan/frame from a camera);
# the JS SDK does this for you. Uploaded pictures are refused.`];
  const show = (i) => { $("#code").textContent = snippets[i]; $$("#lang button").forEach((b) => b.classList.toggle("on", +b.dataset.i === i)); };
  $$("#lang button").forEach((b) => (b.onclick = () => show(+b.dataset.i)));
  show(0);
  $$("[data-copy]").forEach((b) => (b.onclick = (e) => { e.preventDefault(); const i = $(b.dataset.copy); i.select(); navigator.clipboard?.writeText(i.value); toast("Copied", "ok"); }));
  if (!admin) return;
  const loadSSO = async () => {
    const cs = await api("/api/v1/sso-clients");
    $("#sso").innerHTML = cs.length ? `<table><thead><tr><th>System</th><th>Client ID</th><th>Redirect URLs</th><th>Sign-in mode</th><th>Self sign-up</th><th>Last used</th><th></th></tr></thead><tbody>${cs.map((c) => `<tr style="${c.active ? "" : "opacity:.45"}">
      <td><b>${esc(c.name)}</b></td><td><code style="font-size:11px">${esc(c.client_id)}</code></td>
      <td class="small">${c.redirect_uris.split("\n").map(esc).join("<br>")}</td>
      <td><select data-sm="${c.id}" ${c.active ? "" : "disabled"} style="width:auto">${Object.entries(MODES).map(([m, v]) => `<option value="${m}" ${c.login_mode === m ? "selected" : ""}>${v}</option>`).join("")}</select></td>
      <td><input type="checkbox" data-su="${c.id}" ${c.allow_signup ? "checked" : ""} ${c.active ? "" : "disabled"}></td>
      <td class="small muted">${esc(c.last_used || "never")}</td>
      <td style="white-space:nowrap">${c.active ? `<button class="btn small" data-se="${c.id}">Edit URLs</button> <button class="btn small" data-sr="${c.id}">New secret</button> <button class="btn small danger" data-sd="${c.id}">Disable</button>` : "disabled"}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">No single sign-on systems yet. Register one below.</div>`;
    $$("[data-sm]").forEach((x) => (x.onchange = async () => { await api(`/api/v1/sso-clients/${x.dataset.sm}`, { method: "PUT", body: { login_mode: x.value } }); toast("Sign-in mode updated", "ok"); }));
    $$("[data-su]").forEach((x) => (x.onchange = async () => { await api(`/api/v1/sso-clients/${x.dataset.su}`, { method: "PUT", body: { allow_signup: x.checked } }); toast(x.checked ? "Self sign-up allowed" : "Self sign-up turned off", "ok"); }));
    $$("[data-sd]").forEach((b) => (b.onclick = async () => { if (confirm("Disable this system? Its users will no longer be able to sign in with AuraScan.")) { await api(`/api/v1/sso-clients/${b.dataset.sd}`, { method: "DELETE" }); loadSSO(); } }));
    $$("[data-se]").forEach((b) => (b.onclick = async () => {
      const c = cs.find((x) => x.id === +b.dataset.se);
      const v = prompt("Redirect / callback URLs (separate with commas):", c.redirect_uris.split("\n").join(", "));
      if (v !== null) { try { await api(`/api/v1/sso-clients/${c.id}`, { method: "PUT", body: { redirect_uris: v } }); toast("Saved", "ok"); loadSSO(); } catch (e) { toast(e.message, "err"); } }
    }));
    $$("[data-sr]").forEach((b) => (b.onclick = async () => {
      if (!confirm("Create a new client secret? The old one stops working immediately.")) return;
      const r = await api(`/api/v1/sso-clients/${b.dataset.sr}/rotate-secret`, { method: "POST" });
      $("#newsso").innerHTML = `<div class="card tint-ok" style="margin-top:10px"><b>New client secret. Copy it now, it won't be shown again:</b><div style="display:flex;gap:8px;margin-top:8px"><input readonly value="${esc(r.client_secret)}" id="ns"><button class="btn" data-copy="#ns">Copy</button></div></div>`;
      $$("#newsso [data-copy]").forEach((x) => (x.onclick = () => { $("#ns").select(); navigator.clipboard?.writeText($("#ns").value); toast("Copied", "ok"); }));
    }));
  };
  $("#sform").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      const r = await api("/api/v1/sso-clients", { method: "POST", body: { name: f.get("name"), redirect_uris: f.get("redirect_uris"), login_mode: f.get("login_mode"), allow_signup: !!f.get("allow_signup") } });
      $("#newsso").innerHTML = `<div class="card tint-ok" style="margin-top:10px"><b>“${esc(r.name)}” is registered. Copy these into the system's OpenID Connect settings now. The secret won't be shown again.</b>
        <div class="grid two" style="gap:8px;margin-top:8px">
          <label class="small">Client ID<div style="display:flex;gap:6px"><input readonly id="ncid" value="${esc(r.client_id)}"><button class="btn small" data-copy="#ncid">Copy</button></div></label>
          <label class="small">Client secret<div style="display:flex;gap:6px"><input readonly id="ncs" value="${esc(r.client_secret)}"><button class="btn small" data-copy="#ncs">Copy</button></div></label>
          <label class="small">Discovery URL<div style="display:flex;gap:6px"><input readonly id="ndu" value="${O}/.well-known/openid-configuration"><button class="btn small" data-copy="#ndu">Copy</button></div></label>
          <label class="small">Scopes<div style="display:flex;gap:6px"><input readonly id="nsc" value="openid profile email"><button class="btn small" data-copy="#nsc">Copy</button></div></label>
        </div></div>`;
      $$("#newsso [data-copy]").forEach((b) => (b.onclick = () => { const i = $(b.dataset.copy); i.select(); navigator.clipboard?.writeText(i.value); toast("Copied", "ok"); }));
      e.target.reset(); loadSSO();
    } catch (err) { toast(err.message, "err"); }
  };
  loadSSO();
  $("#kkind").onchange = (e) => ($("#kmode-l").style.visibility = e.target.value === "public" ? "visible" : "hidden");
  const loadKeys = async () => {
    const ks = await api("/api/v1/keys");
    $("#keys").innerHTML = ks.length ? `<table><thead><tr><th>System</th><th>Type</th><th>Sign-in mode</th><th>Key</th><th>Last used</th><th></th></tr></thead><tbody>${ks.map((k) => `<tr style="${k.active ? "" : "opacity:.45"}">
      <td><b>${esc(k.name)}</b></td><td><span class="badge ${k.kind === "secret" ? "b-red" : "b-blue"}">${k.kind}</span></td>
      <td>${k.kind === "public" ? `<select data-km="${k.id}" ${k.active ? "" : "disabled"} style="width:auto">${Object.entries(MODES).map(([m, v]) => `<option value="${m}" ${k.login_mode === m ? "selected" : ""}>${v}</option>`).join("")}</select>` : `<span class="muted small">All server functions</span>`}</td>
      <td><code>${esc(k.prefix)}…</code></td><td class="small muted">${esc(k.last_used || "never")}</td>
      <td>${k.active ? `<button class="btn small danger" data-rk="${k.id}">Revoke</button>` : "revoked"}</td></tr>`).join("")}</tbody></table>` : `<div class="empty">No keys yet. Create one below.</div>`;
    $$("[data-rk]").forEach((b) => (b.onclick = async () => { if (confirm("Revoke this key? The connected system will stop working.")) { await api(`/api/v1/keys/${b.dataset.rk}`, { method: "DELETE" }); loadKeys(); } }));
    $$("[data-km]").forEach((sel) => (sel.onchange = async () => { await api(`/api/v1/keys/${sel.dataset.km}`, { method: "PUT", body: { login_mode: sel.value } }); toast("Sign-in mode updated", "ok"); }));
  };
  $("#kform").onsubmit = async (e) => {
    e.preventDefault();
    const r = await api("/api/v1/keys", { method: "POST", body: Object.fromEntries(new FormData(e.target)) });
    $("#newkey").innerHTML = `<div class="card tint-ok" style="margin-top:10px"><b>Copy the new ${r.kind} key for “${esc(r.name)}” now. It won't be shown again:</b><div style="display:flex;gap:8px;margin-top:8px"><input readonly value="${esc(r.key)}" id="nk"><button class="btn" id="cp">Copy</button></div></div>`;
    $("#cp").onclick = () => { $("#nk").select(); navigator.clipboard?.writeText(r.key); toast("Copied", "ok"); };
    e.target.reset(); loadKeys();
  };
  loadKeys();
  if (admin) setupDropinWizard();
}

async function setupDropinWizard() {
  const f = $("#dform");
  if (!f) return;
  const opts = await api("/api/v1/dropin/options");
  $("#dplat").innerHTML += Object.entries(opts.platforms).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  $("#ddbt").innerHTML = Object.entries(opts.databases).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  const sync = () => {
    const p = f.platform.value, own = ["laravel", "wordpress", "django"].includes(p);   // these use their own user model
    $("#ddb").style.display = own ? "none" : "";
    $$(".dtbl", f).forEach((x) => (x.style.display = own ? "none" : ""));
    const lite = f.db_type.value === "sqlite";
    $$(".dnet", f).forEach((x) => (x.style.display = lite ? "none" : ""));
    $("#ddbn").textContent = lite ? "Database file path" : "Database name";
    f.match_column.placeholder = p === "wordpress" ? "id, user_login, user_email or a user-meta field" : p === "django" ? "username, email, id or profile__staff_no" : "admission_no, staff_no, id, email";
  };
  f.platform.onchange = f.db_type.onchange = sync; sync();
  f.onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    const session = {};
    String(d.session || "").split(/\n/).map((l) => l.trim()).filter(Boolean).forEach((l) => {
      const m = l.split(/\s*[=:]\s*/); if (m[0] && m[1]) session[m[0]] = m[1];
    });
    if (!Object.keys(session).length) session.user_id = "id";
    d.session = session;
    const btn = f.querySelector("button.primary"); btn.disabled = true;
    try {
      const r = await api("/api/v1/dropin/package", { method: "POST", body: d });
      const bin = atob(r.zip_base64), bytes = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
      const url = URL.createObjectURL(new Blob([bytes], { type: "application/zip" }));
      const line = r.php_line && r.platforms.length === 1 ? r.php_line : r.login_line;
      $("#dout").innerHTML = `<div class="card tint-ok" style="margin-top:12px">
        <b>✅ Kit ready for “${esc(d.name)}”.</b> <a class="btn primary small" href="${url}" download="${esc(r.filename)}" id="dl">⬇ Download ${esc(r.filename)}</a>
        <p class="small" style="margin:10px 0 4px">Open <b>START-HERE.txt</b> inside the zip. The <b>one line</b> for their login page:</p>
        <div style="display:flex;gap:6px"><input readonly id="dline" value="${esc(line)}"><button class="btn small" data-copy="#dline">Copy</button></div>
        <p class="small" style="margin:10px 0 4px">Optional, for their profile page ("Enable face sign-in"):</p>
        <div style="display:flex;gap:6px"><input readonly id="deline" value="${esc(r.enable_line)}"><button class="btn small" data-copy="#deline">Copy</button></div>
        <p class="small muted" style="margin-top:10px">The keys are shown once and are inside the zip. Keep the zip safe: it contains the <b>secret key</b> (${esc(r.secret_key.slice(0, 10))}…).
        Then link people: <b>People → External ID</b> = their <b>${esc(d.match_column)}</b>, plus a live face scan.</p></div>`;
      $$("#dout [data-copy]").forEach((b) => (b.onclick = () => { const i = $(b.dataset.copy); i.select(); navigator.clipboard?.writeText(i.value); toast("Copied", "ok"); }));
      $("#dl").click();
      toast("Kit created", "ok");
    } catch (err) { toast(err.message, "err"); }
    finally { btn.disabled = false; }
  };
}


/* =====================================================================
   REPORTS: charts + Excel / PDF / CSV exports
   ===================================================================== */
async function download(path, fallbackName) {
  const sep = path.includes("?") ? "&" : "?";
  const r = await fetch(path + sep + "token=" + encodeURIComponent(S.token), { headers: { "X-Auth-Token": S.token }, credentials: "same-origin" });
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail; } catch {} throw new Error(m); }
  const cd = r.headers.get("content-disposition") || "";
  const name = (cd.match(/filename="?([^"]+)"?/) || [])[1] || fallbackName;
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await r.blob()); a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
}
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
function presetRange(k) {
  const t = new Date(); t.setHours(12); const d = new Date(t);
  const monday = (x) => { const y = new Date(x); y.setDate(y.getDate() - ((y.getDay() + 6) % 7)); return y; };
  switch (k) {
    case "today": return [iso(t), iso(t)];
    case "week": return [iso(monday(t)), iso(t)];
    case "lastweek": { const m = monday(t); m.setDate(m.getDate() - 7); const e = new Date(m); e.setDate(e.getDate() + 6); return [iso(m), iso(e)]; }
    case "month": return [iso(new Date(t.getFullYear(), t.getMonth(), 1, 12)), iso(t)];
    case "lastmonth": return [iso(new Date(t.getFullYear(), t.getMonth() - 1, 1, 12)), iso(new Date(t.getFullYear(), t.getMonth(), 0, 12))];
    case "30": d.setDate(d.getDate() - 29); return [iso(d), iso(t)];
    case "year": return [iso(new Date(t.getFullYear(), 0, 1, 12)), iso(t)];
  }
}
const rateColor = (r) => (r == null ? "var(--muted)" : r >= 90 ? "var(--green)" : r >= 75 ? "var(--amber)" : "var(--red)");

function dailyChart(daily) {
  const W = 820, H = 250, L = 34, B = 26, T = 12, R = 8;
  const max = Math.max(1, ...daily.map((d) => d.present + d.late));
  const step = (W - L - R) / daily.length, bw = Math.max(3, Math.min(34, step * 0.62));
  const y = (v) => T + (H - T - B) * (1 - v / max);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => Math.round(max * f));
  const every = Math.ceil(daily.length / 14);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Daily attendance">
    ${[...new Set(ticks)].map((v) => `<line class="grid-l" x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}"/><text class="axis" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("")}
    ${daily.map((d, i) => { const x = L + i * step + (step - bw) / 2; const hp = (H - T - B) * d.present / max, hl = (H - T - B) * d.late / max;
      return `<g><title>${d.day} (${d.weekday})\n${d.present} on time · ${d.late} late · ${d.absent} absent${d.rate != null ? "\n" + d.rate + "% attendance" : ""}</title>
        ${!d.work && !d.present && !d.late ? `<rect class="off" x="${x}" y="${H - B - 3}" width="${bw}" height="3" rx="1.5"/>` : ""}
        <rect class="hbar" x="${x}" y="${H - B - hp}" width="${bw}" height="${hp}" rx="${Math.min(5, bw / 3)}"><animate attributeName="height" from="0" to="${hp}" dur=".6s" fill="freeze"/><animate attributeName="y" from="${H - B}" to="${H - B - hp}" dur=".6s" fill="freeze"/></rect>
        ${hl ? `<rect x="${x}" y="${H - B - hp - hl}" width="${bw}" height="${hl}" rx="${Math.min(5, bw / 3)}" fill="var(--amber)" opacity=".9"/>` : ""}
        ${i % every === 0 ? `<text class="axis" x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${daily.length > 10 ? d.day.slice(8) : d.weekday}</text>` : ""}</g>`; }).join("")}
  </svg>`;
}
function arrivalsChart(a) {
  if (!a.length) return `<div class="empty">No arrivals in this period.</div>`;
  const W = 420, H = 200, B = 24, T = 10;
  const max = Math.max(1, ...a.map((x) => x.count)), step = W / a.length, bw = Math.min(30, step * 0.7);
  return `<svg class="chart" viewBox="0 0 ${W} ${H}">${a.map((x, i) => { const h = (H - B - T) * x.count / max, X = i * step + (step - bw) / 2;
    return `<g><title>${x.slot}: ${x.count} arrival${x.count === 1 ? "" : "s"}</title><rect class="hbar" x="${X}" y="${H - B - h}" width="${bw}" height="${Math.max(h, 2)}" rx="4"/>${a.length <= 12 || i % 2 === 0 ? `<text class="axis" x="${X + bw / 2}" y="${H - 7}" text-anchor="middle">${x.slot}</text>` : ""}</g>`; }).join("")}</svg>`;
}

async function pageReports(el) {
  const t = T();
  const meta = await api("/api/people/meta");
  const st = { range: presetRange("month"), preset: "month", sort: "name", dir: 1, q: "", data: null };
  el.innerHTML = `
  <div class="page-head"><div><h1>Reports</h1><p class="muted">Attendance trends, punctuality and per-person records. Download them for meetings, parents or HR.</p></div>
    <div class="export-row">
      <button class="btn" data-x="csv">⇩ CSV</button>
      <button class="btn" data-x="pdf">📄 PDF</button>
      <button class="btn primary" data-x="xlsx">📊 Excel</button>
    </div></div>
  <div class="card" style="margin-bottom:16px">
    <div class="toolbar" style="margin:0">
      <div class="presets">${[["today", "Today"], ["week", "This week"], ["lastweek", "Last week"], ["month", "This month"], ["lastmonth", "Last month"], ["30", "Last 30 days"], ["year", "This year"]].map(([k, v]) => `<button class="btn small ${k === "month" ? "primary" : ""}" data-p="${k}">${v}</button>`).join("")}</div>
      <label>From<input type="date" id="r-from"></label><label>To<input type="date" id="r-to"></label>
      <label>Role<select id="r-role"><option value="">All</option>${[...new Set([...t.roles, ...meta.roles])].map((r) => `<option>${esc(r)}</option>`).join("")}</select></label>
      <label>${esc(t.group)}<select id="r-group"><option value="">All</option>${meta.groups.map((g) => `<option>${esc(g)}</option>`).join("")}</select></label>
    </div>
  </div>
  <div id="r-body"><div class="spinner"></div></div>`;
  const setRange = () => { $("#r-from").value = st.range[0]; $("#r-to").value = st.range[1]; };
  setRange();
  const q = () => `start=${$("#r-from").value}&end=${$("#r-to").value}&role=${encodeURIComponent($("#r-role").value)}&group=${encodeURIComponent($("#r-group").value)}`;
  $$("[data-p]").forEach((b) => (b.onclick = () => { $$("[data-p]").forEach((x) => x.classList.remove("primary")); b.classList.add("primary"); st.range = presetRange(b.dataset.p); setRange(); load(); }));
  ["r-from", "r-to", "r-role", "r-group"].forEach((i) => ($("#" + i).onchange = () => { if (i.startsWith("r-f") || i.startsWith("r-t")) $$("[data-p]").forEach((x) => x.classList.remove("primary")); load(); }));
  $$("[data-x]").forEach((b) => (b.onclick = async () => {
    const old = b.innerHTML; b.disabled = true; b.innerHTML = "Preparing…";
    try { await download(`/api/reports/export?fmt=${b.dataset.x}&${q()}`, `report.${b.dataset.x}`); toast("Report downloaded", "ok"); }
    catch (e) { toast(e.message, "err"); } finally { b.disabled = false; b.innerHTML = old; }
  }));

  function peopleTable() {
    const d = st.data;
    let rows = d.people.filter((p) => !st.q || (p.name + " " + p.code + " " + p.group).toLowerCase().includes(st.q));
    rows.sort((a, b) => { const x = a[st.sort], y = b[st.sort]; return (x == null ? -1 : y == null ? 1 : typeof x === "number" ? x - y : String(x).localeCompare(String(y))) * st.dir; });
    const th = (k, label) => `<th class="sort" data-s="${k}">${label}${st.sort === k ? (st.dir > 0 ? " ↑" : " ↓") : ""}</th>`;
    $("#r-people").innerHTML = rows.length ? `<div class="table-wrap"><table><thead><tr>${th("name", "Name")}${th("group", esc(t.group))}${th("present", "On time")}${th("late", "Late")}${th("absent", "Absent")}${th("rate", "Attendance")}${th("avg_arrival", "Avg arrival")}</tr></thead><tbody>
      ${rows.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="small muted">${esc(p.code || p.role || "")}</div></td><td>${esc(p.group || "—")}</td><td>${p.present}</td><td>${p.late ? `<span class="badge b-amber">${p.late}</span>` : 0}</td><td>${p.absent ? `<span class="badge b-red">${p.absent}</span>` : 0}</td>
        <td><div style="display:flex;align-items:center;gap:10px"><div class="meter" style="flex:1"><i style="width:${p.rate || 0}%;background:${rateColor(p.rate)}"></i></div><span class="rate-pill" style="color:${rateColor(p.rate)}">${p.rate == null ? "—" : p.rate + "%"}</span></div></td><td>${esc(p.avg_arrival || "—")}</td></tr>`).join("")}
      </tbody></table></div>` : `<div class="empty">No people match.</div>`;
    $$("[data-s]").forEach((h) => (h.onclick = () => { st.dir = st.sort === h.dataset.s ? -st.dir : 1; st.sort = h.dataset.s; peopleTable(); }));
  }

  async function load() {
    $("#r-body").innerHTML = `<div class="spinner"></div>`;
    let d;
    try { d = st.data = await api(`/api/reports/summary?${q()}`); } catch (e) { $("#r-body").innerHTML = `<div class="callout bad">${esc(e.message)}</div>`; return; }
    const k = d.totals;
    const stat = (c, ico, label, val, sub, suffix = "") => `<div class="card stat" style="--c:${c}"><span class="ico">${ICON[ico]}</span><span class="label">${label}</span><span class="value" ${typeof val === "number" ? `data-count="${val}" data-suffix="${suffix}"` : ""}>${val}${typeof val === "number" ? suffix : ""}</span><span class="sub">${sub}</span></div>`;
    const atRisk = d.people.filter((p) => p.rate != null && p.rate < 75).length;
    $("#r-body").innerHTML = `
    <div class="grid stats">
      ${stat("var(--primary)", "check", "Attendance rate", k.rate == null ? "—" : Math.round(k.rate), `${k.attended} of ${k.expected} expected days`, "%")}
      ${stat("var(--green)", "clock", "On time", k.punctuality == null ? "—" : Math.round(k.punctuality), `${k.late} late arrivals`, "%")}
      ${stat("var(--blue)", "clock", "Average arrival", k.avg_arrival || "—", `${k.work_days} working day${k.work_days === 1 ? "" : "s"}`)}
      ${stat("var(--red)", "away", "Absences", k.absences, `${atRisk} ${atRisk === 1 ? "person" : "people"} below 75%`)}
      ${stat("var(--violet)", "shield", "Security alerts", k.unknown + k.denied + (k.spoof || 0), `${k.unknown} unknown · ${k.denied} denied${k.spoof ? ` · ${k.spoof} spoof` : ""}`)}
    </div>
    <div class="grid two" style="margin-top:16px">
      <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px"><h2 style="margin:0">Daily attendance</h2>
        <div class="legend" style="flex-direction:row;gap:14px;font-size:12px"><span><i style="background:var(--primary)"></i>On time</span><span><i style="background:var(--amber)"></i>Late</span></div></div>
        <div style="margin-top:12px">${dailyChart(d.daily)}</div></div>
      <div class="card"><h2>Arrival times</h2>${arrivalsChart(d.arrivals)}<p class="hint" style="margin:8px 0 0">Each bar is a 30-minute window. Late after <b>${esc(S.settings.late_time)}</b>.</p></div>
    </div>
    <div class="grid two" style="margin-top:16px">
      <div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px"><h2 style="margin:0">By person</h2><input id="r-q" placeholder="Search name, ID or ${esc(t.group.toLowerCase())}…" style="max-width:280px"></div><div id="r-people"></div></div>
      <div class="card"><h2>By ${esc(t.group.toLowerCase())}</h2>${d.groups.length ? d.groups.map((g) => `<div style="margin-bottom:14px"><div style="display:flex;justify-content:space-between;margin-bottom:6px"><b>${esc(g.group)}</b><span style="color:${rateColor(g.rate)};font-weight:750">${g.rate == null ? "—" : g.rate + "%"}</span></div><div class="meter"><i style="width:${g.rate || 0}%;background:${rateColor(g.rate)}"></i></div><div class="small muted" style="margin-top:4px">${g.people} people · ${g.late} late</div></div>`).join("") : `<div class="empty">No groups yet.</div>`}</div>
    </div>`;
    countUp($("#r-body"));
    $("#r-q").oninput = (e) => { st.q = e.target.value.toLowerCase(); peopleTable(); };
    peopleTable();
  }
  load();
}

boot();
