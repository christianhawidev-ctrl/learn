/* AuraScan 3.0 pages: Register & Import, Shifts & Leave, Visitors, School, Insights, Trust & Privacy,
   Assistant, Self-running & Cloud. Loaded after app.js and plus.js; reuses their helpers. */
"use strict";
Object.assign(BADGES, { watchlist: ["b-red", "Watchlist"] });
if (typeof ALERT_LABEL !== "undefined") Object.assign(ALERT_LABEL, { watchlist: "Watch-list person seen" });

let V3GEN = 0;
const v3tabs = (page, tabs, cur, render) => {
  const show = (k) => {
    $$("[data-ptab]").forEach((b) => b.classList.toggle("on", b.dataset.ptab === k));
    history.replaceState(null, "", `#${page}?tab=${k}`);
    S.timers.forEach(clearTimeout); S.timers = [];
    stopV3Cam();
    /* each tab draws into its own box; a slow tab that finishes after you moved on is ignored */
    const g = ++V3GEN, box = document.createElement("div");
    box.innerHTML = `<div class="spinner"></div>`;
    $("#ptab").replaceChildren(box);
    Promise.resolve().then(() => (render[k] || render[tabs[0][0]])(box)).catch((e) => {
      if (g === V3GEN && box.isConnected) box.innerHTML = `<div class="card empty">${esc(e.message)}</div>`;
    });
  };
  $$("[data-ptab]").forEach((b) => (b.onclick = () => show(b.dataset.ptab)));
  show(cur);
};
const curTab = (def) => (location.hash.split("?")[1] || "").replace("tab=", "") || def;
const head = (title, sub, right = "") => `<div class="page-head"><div><h1>${title}</h1><p class="muted">${sub}</p></div>${right}</div>`;
const saveSet = async (body, msg = "Saved") => { S.settings = await api("/api/settings", { method: "PUT", body }); toast(msg, "ok"); return S.settings; };
const formObj = (f) => Object.fromEntries(new FormData(f).entries());
const DOWS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
let PEOPLE_CACHE = null, META_CACHE = null;
async function peopleList(force) { if (!PEOPLE_CACHE || force) PEOPLE_CACHE = await api("/api/people"); return PEOPLE_CACHE; }
async function meta() { if (!META_CACHE) { try { META_CACHE = await api("/api/people/meta"); } catch { META_CACHE = { roles: [], groups: [] }; } } return META_CACHE; }
const groupOptions = (groups, sel = "", blank = "— choose —") => `<option value="">${blank}</option>` + groups.map((g) => `<option ${g === sel ? "selected" : ""}>${esc(g)}</option>`).join("");
const personPicker = (name, people, placeholder = "Type a name…") => `<input name="${name}_label" list="${name}_dl" placeholder="${placeholder}" autocomplete="off"><input type="hidden" name="${name}"><datalist id="${name}_dl">${people.map((p) => `<option value="${esc(p.name)}${p.group_name ? " · " + esc(p.group_name) : ""}${p.person_code ? " · " + esc(p.person_code) : ""}" data-id="${p.id}">`).join("")}</datalist>`;
function bindPicker(form, name, people) {
  const lab = form[name + "_label"], hid = form[name];
  const set = () => { const v = lab.value; const p = people.find((x) => v === `${x.name}${x.group_name ? " · " + x.group_name : ""}${x.person_code ? " · " + x.person_code : ""}`) || people.find((x) => x.name.toLowerCase() === v.toLowerCase()); hid.value = p ? p.id : ""; return p; };
  lab.addEventListener("change", set); lab.addEventListener("input", set);
  return set;
}
async function liveEnrol(person) {
  const fa = new FaceAuth({ authToken: S.token, appName: S.settings.org_name });
  const scan = await fa.scan({ title: `Live face scan · ${person.name}`, subtitle: "Ask the person to follow the on-screen instructions." });
  return api(`/api/v1/persons/${person.id}/faces`, { method: "POST", body: { challenge_id: scan.challenge_id } });
}
/* small camera used by exam check and pick-up: grabs a frame every second and sends it */
let V3CAM = null;
function stopV3Cam() { if (V3CAM) { clearInterval(V3CAM.t); V3CAM.stream && V3CAM.stream.getTracks().forEach((t) => t.stop()); V3CAM = null; } }
async function v3Camera(el, onFrame) {
  stopV3Cam();
  el.innerHTML = `<div style="position:relative;background:#000;border-radius:14px;overflow:hidden;aspect-ratio:4/3;max-height:52vh"><video id="v3v" autoplay playsinline muted style="width:100%;height:100%;object-fit:cover"></video></div><div id="v3res" style="margin-top:10px"></div>`;
  const v = $("#v3v", el);
  try { V3CAM = { stream: await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: 960 } }) }; }
  catch (e) { el.innerHTML = `<div class="empty">Camera not available: ${esc(e.message)}. Phones need the https:// address.</div>`; return; }
  v.srcObject = V3CAM.stream;
  const cv = document.createElement("canvas");
  let busy = false;
  V3CAM.t = setInterval(async () => {
    if (busy || !v.videoWidth) return;
    busy = true;
    cv.width = v.videoWidth; cv.height = v.videoHeight; cv.getContext("2d").drawImage(v, 0, 0);
    try { await onFrame(cv.toDataURL("image/jpeg", 0.85), $("#v3res", el)); } catch (e) { $("#v3res", el).innerHTML = `<div class="e">${esc(e.message)}</div>`; }
    busy = false;
  }, 1000);
}
const bigResult = (ok, title, sub = "", face = null) => `<div class="card" style="display:flex;gap:14px;align-items:center;border:2px solid var(--${ok === true ? "green" : ok === false ? "red" : "amber"})">
  ${face ? `<img src="${img(`/api/faces/${face}/image`)}" style="width:72px;height:72px;border-radius:12px;object-fit:cover">` : ""}
  <div><div style="font-size:20px;font-weight:800;color:var(--${ok === true ? "green" : ok === false ? "red" : "amber"})">${esc(title)}</div><div class="small muted">${esc(sub)}</div></div></div>`;

/* =====================================================================
   REGISTER & IMPORT
   ===================================================================== */
async function pageRegister(el) {
  el.innerHTML = head("Register & Import", "Register a whole class or department quickly, and bring in your lists from Excel, Google Sheets or NEMIS / KEMIS.") +
    tabsBar([["queue", "⚡ Fast registration"], ["import", "📥 Import a list"], ["learn", "🧠 Face re-learning"]], curTab("queue")) + `<div id="ptab"></div>`;
  v3tabs("register", [["queue"], ["import"], ["learn"]], curTab("queue"), { queue: regQueue, import: regImport, learn: regLearn });
}
async function regQueue(el) {
  const pr = await api("/api/reg/progress");
  el.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fill,minmax(210px,1fr));margin-bottom:16px">
    <div class="card stat"><span class="label">Registered faces</span><span class="value">${pr.enrolled} / ${pr.total}</span><span class="sub">${pr.total ? Math.round((100 * pr.enrolled) / pr.total) : 0}% of everyone</span></div></div>
    <div class="card"><h2 style="margin-top:0">Choose a class / department</h2><p class="small muted">AuraScan lines up everyone without a face and opens the live scan for each one in turn. About 10–15 seconds per person.</p>
    <div class="table-wrap"><table><thead><tr><th>Group</th><th>Registered</th><th></th></tr></thead><tbody>
    ${pr.groups.map((g) => `<tr><td><b>${esc(g.grp)}</b></td><td><div style="display:flex;gap:8px;align-items:center"><div style="flex:1;max-width:160px;height:8px;border-radius:9px;background:var(--soft-gray);overflow:hidden"><div style="height:100%;width:${g.total ? (100 * g.enrolled) / g.total : 0}%;background:var(--green)"></div></div>${g.enrolled}/${g.total}</div></td>
      <td style="text-align:right">${g.enrolled < g.total && isStaff() ? `<button class="btn primary small" data-q="${esc(g.grp)}">Start (${g.total - g.enrolled} left)</button>` : `<span class="badge b-green">Done</span>`}</td></tr>`).join("") || `<tr><td colspan="3" class="empty">Add or import people first.</td></tr>`}
    </tbody></table></div></div>`;
  $$("[data-q]", el).forEach((b) => (b.onclick = () => runQueue(el, b.dataset.q)));
}
async function runQueue(el, group) {
  const list = await api(`/api/reg/queue?group=${encodeURIComponent(group)}`);
  let i = 0, done = 0, skipped = 0;
  const step = () => {
    if (i >= list.length) { el.innerHTML = `<div class="card" style="text-align:center;padding:30px"><h2>✓ ${esc(group)} finished</h2><p>${done} registered · ${skipped} skipped</p><button class="btn primary" id="qback">Back to the list</button></div>`; $("#qback").onclick = () => regQueue(el); return; }
    const p = list[i];
    el.innerHTML = `<div class="card" style="max-width:560px;margin:auto;text-align:center;padding:26px">
      <div class="small muted">${esc(group)} · ${i + 1} of ${list.length} · ${done} done</div>
      <div style="height:6px;border-radius:9px;background:var(--soft-gray);margin:10px 0 18px;overflow:hidden"><div style="height:100%;width:${(100 * i) / list.length}%;background:var(--primary)"></div></div>
      <div class="avatar" style="width:84px;height:84px;font-size:30px;margin:0 auto 10px">${esc(initials(p.name))}</div>
      <h2 style="margin:0">${esc(p.name)}</h2><div class="muted">${esc(p.person_code || "")} ${esc(p.role || "")}</div>
      ${p.blocked ? `<p class="badge b-amber" style="margin-top:12px">Consent not recorded yet</p>` : ""}
      <div style="display:flex;gap:10px;justify-content:center;margin-top:20px;flex-wrap:wrap">
        ${p.blocked ? `<button class="btn" id="qcons">Record consent (given)</button>` : ""}
        <button class="btn primary" id="qscan" ${p.blocked ? "disabled" : ""}>📷 Scan face</button><button class="btn ghost" id="qskip">Skip</button><button class="btn ghost" id="qstop">Stop</button></div></div>`;
    $("#qskip").onclick = () => { skipped++; i++; step(); };
    $("#qstop").onclick = () => regQueue(el);
    if ($("#qcons")) $("#qcons").onclick = async () => { await api(`/api/people/${p.id}/consent`, { method: "PUT", body: { status: "given", method: "paper" } }); p.blocked = false; step(); };
    $("#qscan").onclick = async () => {
      try { await liveEnrol(p); done++; i++; toast(`${p.name} registered`, "ok"); step(); }
      catch (e) { if (e.code !== "cancelled") toast(e.message, "err"); }
    };
  };
  step();
}
async function regImport(el) {
  el.innerHTML = `<div class="card"><h2 style="margin-top:0">1. Choose your list</h2>
    <p class="small muted">Excel (.xlsx) or CSV from any system, a NEMIS / KEMIS learner export, or a Google Sheets link (Share → “Anyone with the link”). People already in AuraScan are <b>updated</b>, never duplicated; empty cells never erase anything.</p>
    <form id="impf" class="form-grid"><label>File<input type="file" name="file" accept=".xlsx,.xlsm,.csv,.txt"></label><label>…or Google Sheets / CSV link<input name="url" placeholder="https://docs.google.com/spreadsheets/d/…"></label>
    <div class="full" style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap"><a class="btn ghost small" href="${img("/api/import/template.csv")}">⤓ Example template</a><button class="btn primary">Preview</button></div></form></div><div id="impmap"></div>`;
  $("#impf").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    if (!e.target.file.files.length) fd.delete("file");
    try { showMapping(await api("/api/import/preview", { method: "POST", body: fd })); } catch (err) { toast(err.message, "err"); }
  };
  const LABELS = { name: "Full name", first_name: "First name", middle_name: "Middle name", last_name: "Surname", person_code: "ID / Adm No / UPI", group: "Class / department", stream: "Stream", role: "Role", phone: "Own phone", email: "Email", guardian_name: "Parent name", guardian_phone: "Parent phone", guardian2_phone: "Parent phone 2", external_id: "External ID", gender: "Gender", dob: "Date of birth", birth_cert: "Birth certificate", national_id: "National ID", notes: "Notes" };
  const showMapping = (r) => {
    const opt = (sel) => `<option value="">— not in file —</option>` + r.headers.map((h) => `<option ${h === sel ? "selected" : ""}>${esc(h)}</option>`).join("");
    $("#impmap").innerHTML = `<div class="card" style="margin-top:16px"><h2 style="margin-top:0">2. Check the columns <span class="badge b-blue">${esc(r.kind)} · ${r.total} rows</span></h2>
      <form id="mapf"><div class="form-grid">${r.fields.map((f) => `<label>${LABELS[f] || f}<select name="${f}">${opt(r.mapping[f])}</select></label>`).join("")}
      <label>Role for everyone without one<input name="__role" value="${esc(r.default_role || "")}" placeholder="e.g. Student / Staff"></label><label>Class for everyone without one<input name="__group"></label></div>
      <h3>Preview</h3><div class="table-wrap"><table><thead><tr>${r.headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${r.sample.map((row) => `<tr>${r.headers.map((h) => `<td>${esc(row[h] || "")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <div style="display:flex;justify-content:flex-end;margin-top:12px"><button class="btn primary">Import ${r.total} people</button></div></form></div>`;
    $("#mapf").onsubmit = async (e) => {
      e.preventDefault();
      const o = formObj(e.target), mapping = {};
      r.fields.forEach((f) => { if (o[f]) mapping[f] = o[f]; });
      if (!mapping.name && !mapping.first_name) return toast("Choose the name column", "err");
      try {
        const res = await api("/api/import/commit", { method: "POST", body: { token: r.token, mapping, default_role: o.__role, default_group: o.__group } });
        PEOPLE_CACHE = null; META_CACHE = null;
        $("#impmap").innerHTML = `<div class="card" style="margin-top:16px"><h2 style="margin-top:0">✓ Import finished</h2><p><b>${res.created}</b> new · <b>${res.updated}</b> updated · ${res.skipped} unchanged</p>${res.errors.length ? `<div class="msgs">${res.errors.map((x) => `<div class="e">${esc(x)}</div>`).join("")}</div>` : ""}<a class="btn primary" href="#register?tab=queue">Register their faces now →</a></div>`;
      } catch (err) { toast(err.message, "err"); }
    };
  };
}
async function regLearn(el) {
  const s = S.settings;
  el.innerHTML = `<div class="card" style="max-width:720px"><h2 style="margin-top:0">Face re-learning</h2>
    <p class="small" style="line-height:1.6">Children grow, people grow beards, change glasses or hairstyles. When someone is recognised with a <b>confirmed live face</b> (anti-spoofing passed), AuraScan sometimes keeps that capture as an extra sample, so recognition stays accurate for years without re-registering. The original registration scans are never replaced; photos are never used.</p>
    <form id="rlf" class="form-grid"><label class="switch full"><input type="checkbox" name="on" ${s.relearn_on === "1" ? "checked" : ""} ${isAdmin() ? "" : "disabled"}><i></i>Re-learn faces automatically</label>
    <label>At most one new sample every (days)<input type="number" name="days" min="1" max="365" value="${esc(s.relearn_days || "14")}"></label><label>Learned samples kept per person<input type="number" name="max" min="1" max="10" value="${esc(s.relearn_max || "4")}"></label>
    ${isAdmin() ? `<div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div>` : ""}</form></div>`;
  $("#rlf").onsubmit = (e) => { e.preventDefault(); const f = e.target; saveSet({ relearn_on: f.on.checked ? "1" : "0", relearn_days: String(f.days.value), relearn_max: String(f.max.value) }).catch((x) => toast(x.message, "err")); };
}

/* =====================================================================
   SHIFTS, LEAVE, HOLIDAYS, PAYROLL
   ===================================================================== */
async function pageHR(el) {
  el.innerHTML = head("Shifts & Leave", "Work shifts with grace minutes and night shifts, leave, public holidays, and payroll-ready timesheets.") +
    tabsBar([["shifts", "🕘 Shifts"], ["leave", "🌴 Leave"], ["holidays", "📅 Holidays"], ["payroll", "💰 Payroll / timesheets"]], curTab("shifts")) + `<div id="ptab"></div>`;
  v3tabs("hr", [["shifts"]], curTab("shifts"), { shifts: hrShifts, leave: hrLeave, holidays: hrHolidays, payroll: hrPayroll });
}
async function hrShifts(el) {
  const [sh, m, ppl] = await Promise.all([api("/api/shifts"), meta(), peopleList()]);
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><div><h2 style="margin:0">Shifts</h2><p class="small muted" style="margin:4px 0 0">People without a shift use the normal late time from Settings (${esc(S.settings.late_time || "08:00")}). Person beats group, group beats role.</p></div>${isAdmin() ? `<button class="btn primary" id="shadd">+ Add shift</button>` : ""}</div>
    <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Shift</th><th>Time</th><th>Days</th><th>Grace</th><th>Who</th><th></th></tr></thead><tbody>
    ${sh.map((s) => `<tr><td><b>${esc(s.name)}</b> ${s.overnight ? `<span class="badge b-indigo">Night</span>` : ""}</td><td>${esc(s.start)} – ${esc(s.end)}</td><td class="small">${s.days.split(",").filter(Boolean).map((d) => DOWS[+d]).join(" ")}</td><td>${s.grace_min} min</td>
      <td class="small">${s.assign.map((a) => `${a.target_type === "person" ? "👤 " + esc((ppl.find((p) => p.id == a.target) || {}).name || "#" + a.target) : a.target_type === "group" ? "👥 " + esc(a.target) : "🏷 " + esc(a.target)}`).join(", ") || "<span class='muted'>nobody yet</span>"}</td>
      <td style="text-align:right">${isAdmin() ? `<button class="btn ghost small" data-she="${s.id}">Edit</button><button class="btn ghost small" data-shd="${s.id}">Delete</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="6" class="empty">No shifts yet.</td></tr>`}</tbody></table></div></div>`;
  const modal = (s) => {
    const a = s ? s.assign : [];
    const close = openModal(`<div class="modal-head"><h2>${s ? "Edit shift" : "New shift"}</h2><button class="x" data-close>✕</button></div>
    <form id="shf" class="form-grid"><label class="full">Name<input name="name" required value="${esc(s?.name || "")}" placeholder="e.g. Day shift, Night guards, Teachers"></label>
    <label>Starts<input type="time" name="start" required value="${esc(s?.start || "08:00")}"></label><label>Ends<input type="time" name="end" required value="${esc(s?.end || "17:00")}"><span class="small muted">Earlier than start = night shift</span></label>
    <label>Grace minutes (not late)<input type="number" name="grace" value="${s?.grace_min ?? 10}" min="0" max="240"></label><label>Unpaid break (min)<input type="number" name="brk" value="${s?.break_min ?? 60}" min="0" max="240"></label>
    <label>Overtime counts after (min)<input type="number" name="ot" value="${s?.ot_after_min ?? 30}" min="0" max="600"></label>
    <div class="full"><div class="small muted" style="margin-bottom:4px">Days</div>${DOWS.map((d, i) => `<label style="display:inline-flex;gap:4px;margin-right:10px"><input type="checkbox" name="d${i}" ${(s?.days || "0,1,2,3,4").split(",").includes(String(i)) ? "checked" : ""}>${d}</label>`).join("")}</div>
    <label>Groups (comma separated)<input name="groups" list="sh-g" value="${esc(a.filter((x) => x.target_type === "group").map((x) => x.target).join(", "))}"><datalist id="sh-g">${m.groups.map((g) => `<option value="${esc(g)}">`).join("")}</datalist></label>
    <label>Roles (comma separated)<input name="roles" value="${esc(a.filter((x) => x.target_type === "role").map((x) => x.target).join(", "))}" placeholder="${esc(m.roles.slice(0, 3).join(", "))}"></label>
    <label class="full">Individual people (comma separated names)<input name="people" value="${esc(a.filter((x) => x.target_type === "person").map((x) => (ppl.find((p) => p.id == x.target) || {}).name || "").filter(Boolean).join(", "))}"></label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form>`);
    $("#shf").onsubmit = async (e) => {
      e.preventDefault(); const f = e.target;
      const assign = [...f.groups.value.split(",").map((x) => x.trim()).filter(Boolean).map((t) => ({ target_type: "group", target: t })),
        ...f.roles.value.split(",").map((x) => x.trim()).filter(Boolean).map((t) => ({ target_type: "role", target: t })),
        ...f.people.value.split(",").map((x) => x.trim().toLowerCase()).filter(Boolean).map((n) => ppl.find((p) => p.name.toLowerCase() === n)).filter(Boolean).map((p) => ({ target_type: "person", target: String(p.id) }))];
      const body = { name: f.name.value, start: f.start.value, end: f.end.value, grace_min: +f.grace.value, break_min: +f.brk.value, ot_after_min: +f.ot.value, days: DOWS.map((_, i) => (f["d" + i].checked ? i : null)).filter((x) => x !== null).join(","), assign };
      try { await api(s ? `/api/shifts/${s.id}` : "/api/shifts", { method: s ? "PUT" : "POST", body }); close(); hrShifts(el); } catch (err) { toast(err.message, "err"); }
    };
  };
  if ($("#shadd")) $("#shadd").onclick = () => modal(null);
  $$("[data-she]", el).forEach((b) => (b.onclick = () => modal(sh.find((s) => s.id == b.dataset.she))));
  $$("[data-shd]", el).forEach((b) => (b.onclick = async () => { if (confirm("Delete this shift?")) { await api(`/api/shifts/${b.dataset.shd}`, { method: "DELETE" }); hrShifts(el); } }));
}
const LEAVE_T = ["annual", "sick", "maternity", "paternity", "compassionate", "study", "school activity", "unpaid", "other"];
async function hrLeave(el) {
  const [rows, ppl] = await Promise.all([api("/api/leave"), peopleList()]);
  const ST = { approved: "b-green", pending: "b-amber", rejected: "b-red", cancelled: "b-gray" };
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><div><h2 style="margin:0">Leave & excused absence</h2><p class="small muted" style="margin:4px 0 0">Approved leave shows as “leave” (not absent) in attendance, reports, payroll, parent SMS and roll call.</p></div>${isStaff() ? `<button class="btn primary" id="lvadd">+ Add leave</button>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Person</th><th>From</th><th>To</th><th>Type</th><th>Status</th><th>Reason</th><th></th></tr></thead><tbody>
  ${rows.map((l) => `<tr><td><b>${esc(l.name || "#" + l.person_id)}</b><div class="small muted">${esc(l.group_name || "")}</div></td><td>${esc(l.start_day)}</td><td>${esc(l.end_day)}</td><td>${esc(l.type)}</td><td><span class="badge ${ST[l.status] || "b-gray"}">${esc(l.status)}</span></td><td class="small">${esc(l.reason || "")}</td>
  <td style="text-align:right;white-space:nowrap">${isStaff() ? (l.status === "pending" ? `<button class="btn small primary" data-lv="${l.id}" data-s="approved">Approve</button><button class="btn small ghost" data-lv="${l.id}" data-s="rejected">Reject</button>` : l.status === "approved" ? `<button class="btn small ghost" data-lv="${l.id}" data-s="cancelled">Cancel</button>` : "") : ""}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No leave recorded.</td></tr>`}</tbody></table></div></div>`;
  if ($("#lvadd")) $("#lvadd").onclick = () => {
    const close = openModal(`<div class="modal-head"><h2>Add leave</h2><button class="x" data-close>✕</button></div><form id="lvf" class="form-grid">
    <label class="full">Person${personPicker("person_id", ppl)}</label><label>From<input type="date" name="start_day" required value="${today()}"></label><label>To<input type="date" name="end_day" required value="${today()}"></label>
    <label>Type<select name="type">${LEAVE_T.map((t) => `<option>${t}</option>`).join("")}</select></label><label>Status<select name="status"><option value="approved">Approved</option><option value="pending">Pending approval</option></select></label>
    <label class="full">Reason<input name="reason"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form>`);
    const f = $("#lvf"); const pick = bindPicker(f, "person_id", ppl);
    f.onsubmit = async (e) => { e.preventDefault(); pick(); if (!f.person_id.value) return toast("Choose a person from the list", "err"); const o = formObj(f); try { await api("/api/leave", { method: "POST", body: { ...o, person_id: +o.person_id } }); close(); hrLeave(el); } catch (err) { toast(err.message, "err"); } };
  };
  $$("[data-lv]", el).forEach((b) => (b.onclick = async () => { await api(`/api/leave/${b.dataset.lv}`, { method: "PUT", body: { status: b.dataset.s } }); hrLeave(el); }));
}
async function hrHolidays(el) {
  const rows = await api("/api/holidays");
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Public & school holidays</h2><p class="small muted" style="margin:4px 0 0">Nobody is marked absent on these days.</p></div>
  ${isAdmin() ? `<div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn" id="hke">+ Kenya public holidays ${new Date().getFullYear()}</button><button class="btn" id="hke2">+ ${new Date().getFullYear() + 1}</button><button class="btn" id="hrange">+ School holiday (dates)</button><button class="btn primary" id="hadd">+ One day</button></div>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Date</th><th>Day</th><th>Name</th><th></th></tr></thead><tbody>${rows.map((h) => `<tr><td>${esc(h.day)}</td><td>${DOWS[(new Date(h.day + "T12:00").getDay() + 6) % 7]}</td><td>${esc(h.name)}</td><td style="text-align:right">${isAdmin() ? `<button class="btn ghost small" data-hd="${esc(h.day)}">Remove</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">No holidays yet.</td></tr>`}</tbody></table></div></div>`;
  if (!isAdmin()) return;
  const yr = new Date().getFullYear();
  $("#hke").onclick = async () => { const r = await api(`/api/holidays/kenya?year=${yr}`, { method: "POST" }); toast(r.note, "ok"); hrHolidays(el); };
  $("#hke2").onclick = async () => { const r = await api(`/api/holidays/kenya?year=${yr + 1}`, { method: "POST" }); toast(r.note, "ok"); hrHolidays(el); };
  $("#hadd").onclick = () => { const close = openModal(`<div class="modal-head"><h2>Add a holiday</h2><button class="x" data-close>✕</button></div><form id="hf" class="form-grid"><label>Date<input type="date" name="day" required></label><label>Name<input name="name" required placeholder="e.g. Good Friday"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Add</button></div></form>`); $("#hf").onsubmit = async (e) => { e.preventDefault(); await api("/api/holidays", { method: "POST", body: formObj(e.target) }); close(); hrHolidays(el); }; };
  $("#hrange").onclick = () => { const close = openModal(`<div class="modal-head"><h2>School holiday / closure</h2><button class="x" data-close>✕</button></div><form id="hf" class="form-grid"><label>From<input type="date" name="start" required></label><label>To<input type="date" name="end" required></label><label class="full">Name<input name="name" value="School holiday"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Add</button></div></form>`); $("#hf").onsubmit = async (e) => { e.preventDefault(); try { await api("/api/holidays/range", { method: "POST", body: formObj(e.target) }); close(); hrHolidays(el); } catch (err) { toast(err.message, "err"); } }; };
  $$("[data-hd]", el).forEach((b) => (b.onclick = async () => { await api(`/api/holidays/${b.dataset.hd}`, { method: "DELETE" }); hrHolidays(el); }));
}
async function hrPayroll(el) {
  const m = await meta();
  const t = today(), first = t.slice(0, 8) + "01";
  el.innerHTML = `<div class="card"><form id="pyf" class="form-grid" style="grid-template-columns:repeat(auto-fill,minmax(160px,1fr))"><label>From<input type="date" name="start" value="${first}"></label><label>To<input type="date" name="end" value="${t}"></label>
    <label>Role<select name="role">${groupOptions(m.roles, "", "Everyone")}</select></label><label>Department / group<select name="group">${groupOptions(m.groups, "", "All")}</select></label>
    <div style="display:flex;gap:8px;align-items:flex-end"><button class="btn primary">Show</button></div></form></div><div id="pyout"></div>`;
  const run = async () => {
    const o = formObj($("#pyf")); const q = new URLSearchParams(o).toString();
    const rows = await api(`/api/payroll?${q}`);
    $("#pyout").innerHTML = `<div class="card" style="margin-top:16px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><h2 style="margin:0">Timesheet summary</h2><div style="display:flex;gap:8px"><a class="btn" href="${img("/api/payroll/export")}&${q}&fmt=xlsx">⤓ Excel (summary + daily)</a><a class="btn" href="${img("/api/payroll/export")}&${q}&fmt=csv">⤓ CSV for payroll software</a></div></div>
    <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Name</th><th>ID</th><th>Days worked</th><th>Hours</th><th>Overtime h</th><th>Late days</th><th>Late min</th><th>Absent</th><th>Leave</th><th>Holidays</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td><b>${esc(r.person)}</b><div class="small muted">${esc(r.group)}</div></td><td>${esc(r.code)}</td><td>${r.days_worked}</td><td>${r.hours}</td><td>${r.overtime_h}</td><td>${r.late_days}</td><td>${r.late_min}</td><td>${r.absent ? `<span class="badge b-red">${r.absent}</span>` : 0}</td><td>${r.leave}</td><td>${r.holidays}</td></tr>`).join("") || `<tr><td colspan="10" class="empty">Nobody in this selection.</td></tr>`}</tbody></table></div>
    <p class="small muted">Hours need both a check-in and a check-out. Unpaid breaks are taken off days longer than 6 hours. Works with any payroll: open the CSV in your payroll software or Excel.</p></div>`;
  };
  $("#pyf").onsubmit = (e) => { e.preventDefault(); run().catch((x) => toast(x.message, "err")); };
  run().catch((x) => toast(x.message, "err"));
}

/* =====================================================================
   VISITORS
   ===================================================================== */
async function pageVisitors(el) {
  el.innerHTML = head("Visitors", "Pre-register guests, check them in with a live face scan or a badge, text the host on arrival, and keep a watchlist.") +
    tabsBar([["today", "🧾 Today"], ["watch", "🚩 Watchlist"]], curTab("today")) + `<div id="ptab"></div>`;
  v3tabs("visitors", [["today"]], curTab("today"), { today: visToday, watch: visWatch });
}
async function visToday(el) {
  const [rows, ppl] = await Promise.all([api("/api/visits"), peopleList()]);
  const staff = ppl.filter((p) => p.kind !== "visitor");
  const ST = { expected: ["b-blue", "Expected"], in: ["b-green", "On site"], out: ["b-gray", "Left"], cancelled: ["b-gray", "Cancelled"] };
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Today's visitors</h2><p class="small muted" style="margin:4px 0 0">Visitors are never counted in attendance. Their access ends automatically when the visit is over.</p></div>${isStaff() ? `<button class="btn primary" id="vadd">+ New visitor</button>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Visitor</th><th>To see</th><th>Purpose</th><th>Status</th><th>In</th><th>Out</th><th></th></tr></thead><tbody>
  ${rows.map((v) => `<tr><td><div style="display:flex;gap:8px;align-items:center">${v.face_id ? `<img class="avatar" src="${img(`/api/faces/${v.face_id}/image`)}">` : `<div class="avatar">${esc(initials(v.name))}</div>`}<div><b>${esc(v.name)}</b><div class="small muted">${esc(v.company || "")} ${esc(v.phone || "")}</div></div></div></td>
  <td>${esc(v.host || v.host_name || "-")}</td><td class="small">${esc(v.purpose || "")}</td><td><span class="badge ${(ST[v.status] || ["b-gray"])[0]}">${(ST[v.status] || ["", v.status])[1]}</span></td><td>${esc((v.checked_in_at || "").slice(11, 16))}</td><td>${esc((v.checked_out_at || "").slice(11, 16))}</td>
  <td style="text-align:right;white-space:nowrap">${isStaff() ? `${!v.face_id && v.status !== "out" ? `<button class="btn small" data-vscan="${v.person_id}" data-n="${esc(v.name)}">📷 Face</button>` : ""}${v.status === "expected" ? `<button class="btn small primary" data-vin="${v.id}">Check in</button>` : ""}${v.status === "in" ? `<button class="btn small" data-vout="${v.id}">Check out</button>` : ""}<a class="btn small ghost" target="_blank" href="${img(`/api/visits/${v.id}/badge`)}">Badge</a>` : ""}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No visitors today.</td></tr>`}</tbody></table></div></div>`;
  if ($("#vadd")) $("#vadd").onclick = () => {
    const close = openModal(`<div class="modal-head"><h2>New visitor</h2><button class="x" data-close>✕</button></div><form id="vf" class="form-grid">
    <label>Full name<input name="name" required></label><label>Phone<input name="phone"></label><label>ID number<input name="id_number"></label><label>Company<input name="company"></label>
    <label class="full">Host (who they came to see)${personPicker("host_id", staff)}</label><label>Purpose<input name="purpose"></label><label>Vehicle reg.<input name="vehicle"></label>
    <label>Visit date<input type="date" name="expected_day" value="${today()}"></label><label>Access for (hours)<input type="number" name="valid_hours" value="8" min="1" max="72"></label>
    <label class="switch full"><input type="checkbox" name="scan" checked><i></i>Live face scan now (so the gate recognises them)</label>
    <label class="switch full"><input type="checkbox" name="now" checked><i></i>Check in now (they are here)</label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form>`);
    const f = $("#vf"); const pick = bindPicker(f, "host_id", staff);
    f.onsubmit = async (e) => {
      e.preventDefault(); pick(); const o = formObj(f);
      try {
        const r = await api("/api/visits", { method: "POST", body: { name: o.name, phone: o.phone, id_number: o.id_number, company: o.company, purpose: o.purpose, vehicle: o.vehicle, expected_day: o.expected_day, valid_hours: +o.valid_hours || 8, host_id: o.host_id ? +o.host_id : null, host_name: o.host_id ? "" : o.host_id_label } });
        close();
        if (f.scan.checked) { try { await liveEnrol({ id: r.person_id, name: o.name }); } catch (x) { if (x.code !== "cancelled") toast(x.message, "err"); } }
        if (f.now.checked) await api(`/api/visits/${r.id}/check-in`, { method: "POST" });
        PEOPLE_CACHE = null; visToday(el);
      } catch (err) { toast(err.message, "err"); }
    };
  };
  $$("[data-vin]", el).forEach((b) => (b.onclick = async () => { await api(`/api/visits/${b.dataset.vin}/check-in`, { method: "POST" }); visToday(el); }));
  $$("[data-vout]", el).forEach((b) => (b.onclick = async () => { await api(`/api/visits/${b.dataset.vout}/check-out`, { method: "POST" }); visToday(el); }));
  $$("[data-vscan]", el).forEach((b) => (b.onclick = async () => { try { await liveEnrol({ id: +b.dataset.vscan, name: b.dataset.n }); visToday(el); } catch (x) { if (x.code !== "cancelled") toast(x.message, "err"); } }));
  if (onPage("visitors")) later(() => { if (onPage("visitors") && $("#modal").classList.contains("hidden") && $("[data-ptab=today].on")) visToday(el); }, 30000);
}
async function visWatch(el) {
  const [rows, ppl] = await Promise.all([api("/api/watchlist"), peopleList()]);
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Watchlist</h2><p class="small muted" style="margin:4px 0 0">When a registered person on this list is recognised, the alert numbers get an SMS and it shows in the Access Log. (Faces are added only by live scan, like everyone else.)</p></div>${isAdmin() ? `<button class="btn primary" id="wadd">+ Add person</button>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Person</th><th>Reason</th><th>Entry allowed</th><th></th></tr></thead><tbody>${rows.map((p) => `<tr><td><b>${esc(p.name)}</b><div class="small muted">${esc(p.group_name || "")}</div></td><td>${esc(p.watch_reason || "")}</td><td>${yes(p.access_allowed)}</td><td style="text-align:right">${isAdmin() ? `<button class="btn ghost small" data-wr="${p.id}">Remove</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">Nobody on the watchlist.</td></tr>`}</tbody></table></div></div>`;
  if ($("#wadd")) $("#wadd").onclick = () => { const close = openModal(`<div class="modal-head"><h2>Add to watchlist</h2><button class="x" data-close>✕</button></div><form id="wf" class="form-grid"><label class="full">Person${personPicker("pid", ppl)}</label><label class="full">Reason<input name="reason" placeholder="e.g. Not allowed to collect the child"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Add</button></div></form>`); const f = $("#wf"); const pick = bindPicker(f, "pid", ppl); f.onsubmit = async (e) => { e.preventDefault(); pick(); if (!f.pid.value) return toast("Choose a person", "err"); await api(`/api/people/${f.pid.value}/watchlist`, { method: "PUT", body: { on: true, reason: f.reason.value } }); close(); visWatch(el); }; };
  $$("[data-wr]", el).forEach((b) => (b.onclick = async () => { await api(`/api/people/${b.dataset.wr}/watchlist`, { method: "PUT", body: { on: false } }); visWatch(el); }));
}

/* =====================================================================
   SCHOOL
   ===================================================================== */
async function pageSchool(el) {
  el.innerHTML = head("School", "Lesson registers from classroom cameras, exam-room identity checks, safe pick-up and end-of-year promotion.") +
    tabsBar([["lessons", "📚 Lessons"], ["exams", "📝 Exams"], ["pickup", "🧒 Safe pick-up"], ["promote", "🎓 Promotion"]], curTab("lessons")) + `<div id="ptab"></div>`;
  v3tabs("school", [["lessons"]], curTab("lessons"), { lessons: schLessons, exams: schExams, pickup: schPickup, promote: schPromote });
}
async function schLessons(el) {
  const [all, td, m] = await Promise.all([api("/api/lessons"), api("/api/lessons/today"), meta()]);
  await loadCheckpoints();
  el.innerHTML = `<div class="card" style="margin-bottom:16px"><h2 style="margin-top:0">Today's lessons</h2><p class="small muted">A learner seen by the classroom's camera (or tablet) during the lesson is marked present. Teachers can tick anyone by hand. “Skipping?” = in school (passed the gate) but not seen in class.</p>
  <div class="table-wrap"><table><thead><tr><th>Time</th><th>Class</th><th>Subject</th><th>Room</th><th>Present</th><th></th></tr></thead><tbody>${td.map((l) => `<tr><td>${esc(l.start)}–${esc(l.end)}</td><td>${esc(l.group_name)}</td><td><b>${esc(l.subject)}</b><div class="small muted">${esc(l.teacher || "")}</div></td><td>${esc(l.checkpoint || "-")}</td><td>${l.present}/${l.total}</td><td style="text-align:right"><button class="btn small" data-reg="${l.id}">Register</button></td></tr>`).join("") || `<tr><td colspan="6" class="empty">No lessons today.</td></tr>`}</tbody></table></div></div>
  <div class="card"><div style="display:flex;justify-content:space-between;gap:10px;align-items:center;flex-wrap:wrap"><h2 style="margin:0">Timetable</h2>${isStaff() ? `<button class="btn primary" id="ladd">+ Add lesson</button>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Day</th><th>Time</th><th>Class</th><th>Subject</th><th>Teacher</th><th>Room (check-point)</th><th></th></tr></thead><tbody>${all.map((l) => `<tr><td>${DOWS[l.weekday]}</td><td>${esc(l.start)}–${esc(l.end)}</td><td>${esc(l.group_name)}</td><td>${esc(l.subject)}</td><td>${esc(l.teacher || "")}</td><td>${esc(l.checkpoint || "")}</td><td style="text-align:right">${isStaff() ? `<button class="btn ghost small" data-ldel="${l.id}">Delete</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">No lessons yet.</td></tr>`}</tbody></table></div></div>`;
  if ($("#ladd")) $("#ladd").onclick = () => { const close = openModal(`<div class="modal-head"><h2>Add lesson</h2><button class="x" data-close>✕</button></div><form id="lf" class="form-grid">
    <label>Class<select name="group_name" required>${groupOptions(m.groups)}</select></label><label>Subject<input name="subject" required></label><label>Teacher<input name="teacher"></label>
    <label>Room (check-point)<input name="checkpoint" list="l-cp"><datalist id="l-cp">${CP_CACHE.map((c) => `<option value="${esc(c.name)}">`).join("")}</datalist></label>
    <label>Day<select name="weekday">${DOWS.map((d, i) => `<option value="${i}">${d}</option>`).join("")}</select></label><label>Start<input type="time" name="start" value="08:00" required></label><label>End<input type="time" name="end" value="08:40" required></label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Add</button></div></form>`); $("#lf").onsubmit = async (e) => { e.preventDefault(); const o = formObj(e.target); try { await api("/api/lessons", { method: "POST", body: { ...o, weekday: +o.weekday } }); close(); schLessons(el); } catch (err) { toast(err.message, "err"); } }; };
  $$("[data-ldel]", el).forEach((b) => (b.onclick = async () => { if (confirm("Delete this lesson?")) { await api(`/api/lessons/${b.dataset.ldel}`, { method: "DELETE" }); schLessons(el); } }));
  $$("[data-reg]", el).forEach((b) => (b.onclick = async () => {
    const show = async () => {
      const r = await api(`/api/lessons/${b.dataset.reg}/register`);
      openModal(`<div class="modal-head"><h2>${esc(r.lesson.subject)} · ${esc(r.lesson.group_name)} (${r.present}/${r.total})</h2><button class="x" data-close>✕</button></div>
      <div class="table-wrap" style="max-height:60vh"><table><tbody>${r.people.map((p) => `<tr><td><b>${esc(p.name)}</b> ${p.flag ? `<span class="badge b-amber">Skipping?</span>` : ""}</td><td class="small muted">${esc(p.ts)} ${p.source && p.source !== "camera" ? esc(p.source.replace("teacher:", "by ")) : ""}</td><td style="text-align:right"><label class="switch"><input type="checkbox" data-mk="${p.id}" ${p.present ? "checked" : ""} ${isStaff() ? "" : "disabled"}><i></i></label></td></tr>`).join("")}</tbody></table></div>`);
      $$("[data-mk]").forEach((x) => (x.onchange = async () => { await api(`/api/lessons/${b.dataset.reg}/mark`, { method: "POST", body: { person_id: +x.dataset.mk, present: x.checked } }); }));
    };
    show();
  }));
}
async function schExams(el) {
  const [rows, m] = await Promise.all([api("/api/exams"), meta()]);
  await loadCheckpoints();
  el.innerHTML = `<div class="card"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Exams</h2><p class="small muted" style="margin:4px 0 0">At the exam-room door, the invigilator points a phone or laptop at each candidate: AuraScan confirms it is the registered learner (not a stand-in, not a photo) and shows their seat.</p></div>${isStaff() ? `<button class="btn primary" id="eadd">+ New exam</button>` : ""}</div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Exam</th><th>Date</th><th>Room</th><th>Verified</th><th></th></tr></thead><tbody>${rows.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="small muted">${esc(x.groups || "")}</div></td><td>${esc(x.day)} ${esc(x.start)}</td><td>${esc(x.checkpoint || "-")}</td><td>${x.verified}/${x.candidates}</td>
  <td style="text-align:right;white-space:nowrap"><button class="btn small primary" data-echk="${x.id}">📷 Check candidates</button><a class="btn small ghost" target="_blank" href="${img(`/api/exams/${x.id}/sheet.pdf`)}">Sheet</a>${isStaff() ? `<button class="btn small ghost" data-edel="${x.id}">Delete</button>` : ""}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">No exams yet.</td></tr>`}</tbody></table></div></div><div id="echk"></div>`;
  if ($("#eadd")) $("#eadd").onclick = () => { const close = openModal(`<div class="modal-head"><h2>New exam</h2><button class="x" data-close>✕</button></div><form id="ef" class="form-grid">
    <label class="full">Exam name<input name="name" required placeholder="e.g. Grade 9 KJSEA Mathematics"></label><label>Date<input type="date" name="day" value="${today()}" required></label><label>Room<input name="checkpoint" list="e-cp"><datalist id="e-cp">${CP_CACHE.map((c) => `<option value="${esc(c.name)}">`).join("")}</datalist></label>
    <label>Start<input type="time" name="start" value="08:00"></label><label>End<input type="time" name="end" value="10:00"></label>
    <label class="full">Candidates: classes (comma separated)<input name="groups" list="e-g" required><datalist id="e-g">${m.groups.map((g) => `<option value="${esc(g)}">`).join("")}</datalist></label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Create</button></div></form>`); $("#ef").onsubmit = async (e) => { e.preventDefault(); try { await api("/api/exams", { method: "POST", body: formObj(e.target) }); close(); schExams(el); } catch (err) { toast(err.message, "err"); } }; };
  $$("[data-edel]", el).forEach((b) => (b.onclick = async () => { if (confirm("Delete this exam and its checks?")) { await api(`/api/exams/${b.dataset.edel}`, { method: "DELETE" }); schExams(el); } }));
  $$("[data-echk]", el).forEach((b) => (b.onclick = async () => {
    const d = await api(`/api/exams/${b.dataset.echk}`);
    $("#echk").innerHTML = `<div class="card" style="margin-top:16px"><div style="display:flex;justify-content:space-between;align-items:center"><h2 style="margin:0">${esc(d.exam.name)}</h2><button class="btn ghost small" id="ecs">Stop camera</button></div><div class="grid" style="grid-template-columns:minmax(260px,1fr) minmax(260px,1fr);margin-top:12px"><div id="ecam"></div><div id="elist"></div></div></div>`;
    $("#ecs").onclick = () => { stopV3Cam(); $("#echk").innerHTML = ""; schExams(el); };
    const renderList = (x) => { $("#elist").innerHTML = `<div class="table-wrap" style="max-height:52vh"><table><tbody>${x.candidates.map((c) => `<tr><td>${esc(c.seat)}</td><td><b>${esc(c.name)}</b></td><td>${c.verified_at ? `<span class="badge b-green">${esc(c.verified_at.slice(11, 16))}</span>` : `<span class="badge b-gray">waiting</span>`}</td></tr>`).join("")}</tbody></table></div>`; };
    renderList(d);
    let lastOk = 0;
    v3Camera($("#ecam"), async (frame, out) => {
      const r = await api(`/api/exams/${b.dataset.echk}/scan`, { method: "POST", body: { image: frame } });
      const x = r.results[0];
      if (!x) { out.innerHTML = `<div class="small muted">Point the camera at the candidate's face…</div>`; return; }
      if (x.result === "wait") { out.innerHTML = bigResult(null, x.prompt || "Hold still…"); return; }
      if (x.result === "ok") { out.innerHTML = bigResult(true, `✓ ${x.name}`, `Seat ${x.seat} · ${x.group || ""} ${x.person_code || ""}`, x.face_id); if (Date.now() - lastOk > 3000) { lastOk = Date.now(); renderList(await api(`/api/exams/${b.dataset.echk}`)); } return; }
      if (x.result === "not_candidate") { out.innerHTML = bigResult(false, `✕ ${x.name} is NOT registered for this exam`, "Check the timetable / room", x.face_id); return; }
      if (x.result === "spoof") { out.innerHTML = bigResult(false, "✕ Fake face (photo / screen)", "Ask the candidate to show their real face"); return; }
      out.innerHTML = bigResult(false, "✕ Unknown person", "Not registered in AuraScan");
    });
  }));
}
async function schPickup(el) {
  const ppl = await peopleList();
  const kids = ppl.filter((p) => p.kind !== "visitor");
  el.innerHTML = `<div class="grid" style="grid-template-columns:minmax(280px,1fr) minmax(280px,1fr)"><div class="card"><h2 style="margin-top:0">Release a child</h2>
    <form id="pkf"><label>Child${personPicker("child", kids)}</label></form><div id="pkbox" style="margin-top:12px"></div></div>
    <div class="card"><h2 style="margin-top:0">Picked up today</h2><div id="pklog"></div></div></div>`;
  const log = async () => { const r = await api("/api/pickup/log"); $("#pklog").innerHTML = r.length ? `<div class="table-wrap"><table><tbody>${r.map((x) => `<tr><td>${esc(x.ts.slice(11, 16))}</td><td><b>${esc(x.child)}</b><div class="small muted">${esc(x.group_name || "")}</div></td><td>${esc(x.adult_name || "")}<div class="small muted">${esc(x.method)}</div></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nobody yet.</div>`; };
  log();
  const f = $("#pkf"); const pick = bindPicker(f, "child", kids);
  const showChild = async () => {
    const c = pick(); if (!c) return;
    const auth = await api(`/api/pickup/authorised/${c.id}`);
    $("#pkbox").innerHTML = `<h3 style="margin:0 0 6px">Allowed to collect ${esc(c.name)}</h3>${auth.map((a) => `<div style="display:flex;gap:8px;align-items:center;margin:6px 0">${a.face_id ? `<img class="avatar" src="${img(`/api/faces/${a.face_id}/image`)}">` : `<div class="avatar">${esc(initials(a.adult_name || a.name))}</div>`}<div style="flex:1"><b>${esc(a.adult_name || a.name)}</b> <span class="small muted">${esc(a.relation || "")} ${a.adult_id ? "· face verified" : "· name only"}</span></div>${isStaff() ? `<button class="btn ghost small" data-ad="${a.id}">✕</button>` : ""}</div>`).join("") || `<p class="small muted">Nobody added yet.</p>`}
      ${isStaff() ? `<button class="btn small" id="pkadd">+ Allowed adult</button>` : ""}
      <hr style="border:0;border-top:1px solid var(--line);margin:14px 0"><div style="display:flex;gap:8px;flex-wrap:wrap"><button class="btn primary" id="pkface">📷 Verify adult by face</button><button class="btn" id="pksend">✉ Text a code to the parent</button><button class="btn" id="pkcode">Enter code</button></div><div id="pkcam" style="margin-top:12px"></div>`;
    $$("[data-ad]").forEach((b) => (b.onclick = async () => { await api(`/api/pickup/authorised/${b.dataset.ad}`, { method: "DELETE" }); showChild(); }));
    if ($("#pkadd")) $("#pkadd").onclick = () => { const close = openModal(`<div class="modal-head"><h2>Allowed adult for ${esc(c.name)}</h2><button class="x" data-close>✕</button></div><form id="af" class="form-grid"><label class="full">Registered adult (face verified)${personPicker("adult", ppl)}<span class="small muted">Register the parent / driver in People with a live face scan first (role e.g. “Parent”).</span></label><label>…or name only<input name="name"></label><label>Phone<input name="phone"></label><label>Relationship<input name="relation" placeholder="Mother, driver…"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Add</button></div></form>`); const af = $("#af"); const p2 = bindPicker(af, "adult", ppl); af.onsubmit = async (e) => { e.preventDefault(); p2(); try { await api("/api/pickup/authorised", { method: "POST", body: { child_id: c.id, adult_id: af.adult.value ? +af.adult.value : null, name: af.name.value, phone: af.phone.value, relation: af.relation.value } }); close(); showChild(); } catch (err) { toast(err.message, "err"); } }; };
    $("#pkface").onclick = () => v3Camera($("#pkcam"), async (frame, out) => {
      const r = await api("/api/pickup/verify-face", { method: "POST", body: { child_id: c.id, image: frame } });
      if (r.result === "wait" || r.result === "none") { out.innerHTML = bigResult(null, r.prompt || r.message); return; }
      out.innerHTML = bigResult(r.result === "ok", r.message);
      if (r.result === "ok") { stopV3Cam(); log(); }
    });
    $("#pksend").onclick = async () => { try { const r = await api("/api/pickup/send-code", { method: "POST", body: { child_id: c.id } }); toast(`Code sent to ${r.sent_to} number(s)`, "ok"); } catch (e) { toast(e.message, "err"); } };
    $("#pkcode").onclick = async () => { const code = prompt("Code shown by the person collecting:"); if (!code) return; const who = prompt("Their name:") || ""; const r = await api(`/api/pickup/verify-code?adult_name=${encodeURIComponent(who)}`, { method: "POST", body: { child_id: c.id, code } }); $("#pkcam").innerHTML = bigResult(r.result === "ok", r.message); if (r.result === "ok") log(); };
  };
  f.child_label.addEventListener("change", showChild);
}
async function schPromote(el) {
  const m = await meta();
  const guess = (g) => g.replace(/(\d+)/, (n) => String(+n + 1));
  el.innerHTML = `<div class="card"><h2 style="margin-top:0">End-of-year promotion</h2><p class="small muted">Move every class up in one step (Grade 7 → Grade 8…). Choose “Leaves school” for the final class: they are kept (records stay) but marked inactive. Faces and attendance history are kept.</p>
    <form id="prf"><div class="table-wrap"><table><thead><tr><th>Now in</th><th>Moves to</th></tr></thead><tbody>${m.groups.map((g, i) => `<tr><td><b>${esc(g)}</b></td><td><input name="to${i}" data-from="${esc(g)}" value="${esc(guess(g) === g ? g : guess(g))}" list="pr-g" style="max-width:240px"> <label class="small"><input type="checkbox" data-leave="${i}"> Leaves school</label></td></tr>`).join("")}</tbody></table></div><datalist id="pr-g">${m.groups.map((g) => `<option value="${esc(g)}">`).join("")}</datalist>
    ${isAdmin() ? `<div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px"><button class="btn" type="button" id="prdry">Preview</button><button class="btn primary">Promote now</button></div>` : ""}</form><div id="prout"></div></div>`;
  const moves = () => { const o = {}; $$("[data-from]", el).forEach((x, i) => { const lv = $(`[data-leave="${i}"]`, el).checked; if (lv) o[x.dataset.from] = "__leave__"; else if (x.value.trim() && x.value.trim() !== x.dataset.from) o[x.dataset.from] = x.value.trim(); }); return o; };
  const run = async (dry) => { const r = await api("/api/school/promote", { method: "POST", body: { moves: moves(), dry_run: dry } }); $("#prout").innerHTML = `<div class="msgs" style="margin-top:12px">${r.plan.map((p) => `<div class="${r.done ? "ok" : ""}">${esc(p.from)} → ${p.to === "__leave__" ? "left school" : esc(p.to)}: ${p.people} people</div>`).join("")}${r.done ? `<div class="ok"><b>✓ Done.</b></div>` : ""}</div>`; if (r.done) { META_CACHE = null; PEOPLE_CACHE = null; } };
  if ($("#prdry")) $("#prdry").onclick = () => run(true).catch((e) => toast(e.message, "err"));
  $("#prf").onsubmit = async (e) => { e.preventDefault(); if (confirm("Promote all these classes now? (A backup is a good idea first: Settings → Backups.)")) run(false).catch((x) => toast(x.message, "err")); };
}

/* =====================================================================
   INSIGHTS
   ===================================================================== */
async function pageInsights(el) {
  const d = await api("/api/insights");
  const bar = (v, max = 100, col = "var(--primary)") => `<div style="height:8px;border-radius:9px;background:var(--soft-gray);overflow:hidden;min-width:80px"><div style="height:100%;width:${v == null ? 0 : (100 * v) / max}%;background:${col}"></div></div>`;
  const LV = { high: ["b-red", "High"], medium: ["b-amber", "Medium"] };
  el.innerHTML = head("Insights", "Trends, patterns and an early warning for learners or staff who may be drifting away: so you can act before it is too late.", `<a class="btn" href="#insights" id="insw">✉ Weekly summary</a>`) + `
  ${d.tips.length ? `<div class="card" style="margin-bottom:16px;border-left:4px solid var(--primary)"><h2 style="margin-top:0">What stands out</h2>${d.tips.map((t) => `<div style="margin:6px 0">💡 ${esc(t)}</div>`).join("")}</div>` : ""}
  <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))">
   <div class="card"><h2 style="margin-top:0">Weekly attendance</h2><div style="display:flex;align-items:flex-end;gap:6px;height:150px;padding-top:10px">${d.weeks.map((w) => `<div title="${esc(w.week)}: ${w.rate ?? "-"}%" style="flex:1;display:flex;flex-direction:column;align-items:center;gap:4px"><span class="small muted">${w.rate == null ? "" : Math.round(w.rate)}</span><div style="width:100%;border-radius:6px 6px 0 0;background:var(--primary);height:${w.rate == null ? 0 : Math.max(4, w.rate * 1.1)}px;opacity:${0.45 + 0.55 * ((w.rate || 0) / 100)}"></div><span class="small muted" style="font-size:10px">${esc(w.week.slice(5))}</span></div>`).join("") || `<div class="empty">Not enough data yet.</div>`}</div></div>
   <div class="card"><h2 style="margin-top:0">By weekday</h2>${d.weekdays.map((w) => `<div style="display:grid;grid-template-columns:44px 1fr 48px;gap:8px;align-items:center;margin:8px 0"><b>${w.day}</b>${bar(w.rate)}<span>${w.rate ?? "-"}%</span></div>`).join("") || `<div class="empty">No data.</div>`}</div>
   <div class="card"><h2 style="margin-top:0">Groups (last 4 weeks)</h2><div class="table-wrap" style="max-height:300px"><table><tbody>${d.groups.map((g) => `<tr><td><b>${esc(g.group)}</b></td><td style="width:45%">${bar(g.rate, 100, (g.rate || 0) < 85 ? "var(--red)" : (g.rate || 0) < 93 ? "var(--amber)" : "var(--green)")}</td><td>${g.rate ?? "-"}%</td><td class="small muted" style="white-space:nowrap">${g.late_pct == null ? "" : `late ${g.late_pct}%`}</td></tr>`).join("") || `<tr><td class="empty">No data.</td></tr>`}</tbody></table></div></div>
  </div>
  <div class="card" style="margin-top:16px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Early warning <span class="badge b-red">${d.risk_counts.high} high</span> <span class="badge b-amber">${d.risk_counts.medium} medium</span></h2><p class="small muted" style="margin:4px 0 0">Absent several days in a row, falling attendance, a pattern (e.g. always away on Fridays) or frequent lateness. Looks at: ${esc(S.settings.risk_roles || "everyone")}. Leave and holidays are not counted against anyone.</p></div></div>
  <div class="table-wrap" style="margin-top:12px"><table><thead><tr><th>Name</th><th>Group</th><th>Risk</th><th>Attendance</th><th>Why</th></tr></thead><tbody>${d.risk.map((r) => `<tr><td><b>${esc(r.name)}</b><div class="small muted">${esc(r.person_code || "")}</div></td><td>${esc(r.group_name || "")}</td><td><span class="badge ${LV[r.level][0]}">${LV[r.level][1]}</span></td><td>${r.rate}% ${r.trend < -10 ? `<span class="small" style="color:var(--red)">▼${-r.trend}</span>` : ""}</td><td class="small">${r.reasons.map(esc).join(" · ")}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">Nobody flagged. 🎉</td></tr>`}</tbody></table></div></div>`;
  $("#insw").onclick = async (e) => {
    e.preventDefault();
    const p = await api("/api/insights/weekly-preview"); const s = S.settings;
    const close = openModal(`<div class="modal-head"><h2>Weekly summary</h2><button class="x" data-close>✕</button></div><pre style="white-space:pre-wrap;background:var(--soft-gray);padding:12px;border-radius:10px;font-size:13px">${esc(p.text)}</pre>
    ${isAdmin() ? `<form id="wsf" class="form-grid"><label class="switch full"><input type="checkbox" name="on" ${s.weekly_report === "1" ? "checked" : ""}><i></i>Send every Monday morning</label><label>Time<input type="time" name="time" value="${esc(s.weekly_report_time || "07:00")}"></label><label>Email to (needs SMTP in Settings)<input name="email" value="${esc(s.weekly_report_email || "")}" placeholder="head@school.ac.ke"></label><label class="full">SMS / WhatsApp short version to<input name="phones" value="${esc(s.weekly_report_phones || "")}" placeholder="0712…, 0722…"></label><label class="full">Early warning looks at roles (blank = everyone)<input name="roles" value="${esc(s.risk_roles || "")}"></label>
    <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" type="button" id="wsnow">Send now</button><button class="btn primary">Save</button></div></form>` : ""}`);
    if (!isAdmin()) return;
    $("#wsf").onsubmit = async (ev) => { ev.preventDefault(); const f = ev.target; await saveSet({ weekly_report: f.on.checked ? "1" : "0", weekly_report_time: f.time.value, weekly_report_email: f.email.value, weekly_report_phones: f.phones.value, risk_roles: f.roles.value }); close(); };
    $("#wsnow").onclick = async () => { const r = await api("/api/insights/weekly-send", { method: "POST" }); toast(r.sent.length ? "Sent: " + r.sent.join(", ") : "Nothing sent: set an email (with SMTP) or phone numbers", r.sent.length ? "ok" : "err"); };
  };
}

/* =====================================================================
   TRUST & PRIVACY
   ===================================================================== */
async function pageTrust(el) {
  el.innerHTML = head("Trust & Privacy", "Encryption of face data, consent, automatic deletion and the Kenya Data Protection Act checklist.") +
    tabsBar([["enc", "🔒 Encryption"], ["consent", "✍ Consent"], ["retention", "🗑 Retention"], ["dpa", "✅ DPA checklist"]], curTab("enc")) + `<div id="ptab"></div>`;
  v3tabs("trust", [["enc"]], curTab("enc"), { enc: trEnc, consent: trConsent, retention: trRetention, dpa: trDpa });
}
async function trEnc(el) {
  if (!isAdmin()) { el.innerHTML = `<div class="card empty">Only administrators can manage encryption.</div>`; return; }
  const v = await api("/api/trust/vault");
  el.innerHTML = `<div class="card" style="max-width:820px">
    <div style="display:flex;gap:14px;align-items:center"><div style="font-size:40px">${v.on ? "🔒" : "🔓"}</div><div><h2 style="margin:0">Face data encryption is ${v.on ? "ON" : "OFF"}</h2><div class="muted small">${v.faces_encrypted}/${v.faces} face templates and ${v.files_encrypted}/${v.files} face photos / snapshots encrypted (AES-256-GCM)</div></div></div>
    ${v.unreadable ? `<div class="msgs" style="margin-top:12px"><div class="e"><b>${v.unreadable} face(s) cannot be read: the encryption key is missing on this computer.</b> Import your recovery key below.</div></div>` : ""}
    <p class="small" style="line-height:1.6;margin-top:14px">When it is on, the face templates in the database and every face photo are scrambled. The key is kept <b>outside</b> the AuraScan folder (${esc(v.key_file)}), so a copied data folder, a stolen backup or a GitHub copy is useless without it. Recognition works exactly the same.</p>
    <div style="display:flex;gap:8px;flex-wrap:wrap">${v.on ? `<button class="btn" id="vdis">Turn off (decrypt)</button>` : `<button class="btn primary" id="ven">🔒 Turn on encryption</button>`}${v.has_key ? `<a class="btn" href="${img("/api/trust/recovery-key")}">⤓ Download recovery key</a>` : ""}<button class="btn ghost" id="vimp">Import recovery key</button></div>
    ${v.has_key ? `<p class="small muted" style="margin-top:12px">⚠ Download the recovery key now and keep it somewhere safe (printed, or a password manager). You need it if you move AuraScan to another computer or re-install Windows.</p>` : ""}</div>`;
  if ($("#ven")) $("#ven").onclick = async () => { if (!confirm("Encrypt all face data now? Then download the recovery key.")) return; try { const r = await api("/api/trust/vault", { method: "POST", body: { action: "enable" } }); toast(`Encrypted ${r.converted} items`, "ok"); trEnc(el); } catch (e) { toast(e.message, "err"); } };
  if ($("#vdis")) $("#vdis").onclick = async () => { if (!confirm("Decrypt all face data and turn encryption off?")) return; try { await api("/api/trust/vault", { method: "POST", body: { action: "disable" } }); trEnc(el); } catch (e) { toast(e.message, "err"); } };
  $("#vimp").onclick = async () => { const k = prompt("Paste the recovery key (AURASCAN-KEY-…):"); if (!k) return; try { await api("/api/trust/vault", { method: "POST", body: { action: "import", key: k.trim() } }); toast("Key imported", "ok"); trEnc(el); } catch (e) { toast(e.message, "err"); } };
}
async function trConsent(el) {
  const m = await meta();
  const grp = new URLSearchParams(location.hash.split("?")[1] || "").get("g") || "";
  const d = await api(`/api/trust/consent${grp ? "?group=" + encodeURIComponent(grp) : ""}`);
  const CB = { given: ["b-green", "Given"], refused: ["b-red", "Refused"], withdrawn: ["b-gray", "Withdrawn"], "": ["b-amber", "Not recorded"] };
  el.innerHTML = `<div class="card" style="margin-bottom:16px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:center"><div><h2 style="margin:0">Consent</h2><p class="small muted" style="margin:4px 0 0">Print the bilingual consent form (English + Kiswahili; parents sign for learners), then record each answer here. Refused or withdrawn = face data deleted, attendance kept.</p></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap"><select id="cg">${groupOptions(m.groups, grp, "Everyone")}</select><a class="btn" target="_blank" id="cpdf" href="${img("/api/trust/consent-form.pdf")}${grp ? "&group=" + encodeURIComponent(grp) : ""}">🖨 ${grp ? "Forms for " + esc(grp) : "Blank form"}</a></div></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px">${Object.entries(d.summary).map(([k, n]) => `<span class="badge ${(CB[k === "none" ? "" : k] || CB[""])[0]}">${(CB[k === "none" ? "" : k] || CB[""])[1]}: ${n}</span>`).join("")}${d.faces_without_consent ? `<span class="badge b-red">${d.faces_without_consent} have a face but no consent</span>` : ""}</div>
    ${isAdmin() ? `<label class="switch" style="margin-top:12px"><input type="checkbox" id="rqc" ${S.settings.require_consent === "1" ? "checked" : ""}><i></i>Block face registration until consent is recorded</label>` : ""}</div>
    <div class="card"><div class="table-wrap"><table><thead><tr><th>Name</th><th>Group</th><th>Face</th><th>Consent</th><th>By / when</th><th></th></tr></thead><tbody>${d.people.map((p) => `<tr><td><b>${esc(p.name)}</b></td><td>${esc(p.group_name || "")}</td><td>${p.faces ? "✓" : ""}</td><td><span class="badge ${(CB[p.consent_status || ""] || CB[""])[0]}">${(CB[p.consent_status || ""] || CB[""])[1]}</span></td><td class="small muted">${esc(p.consent_by || "")} ${esc((p.consent_at || "").slice(0, 10))}</td>
    <td style="text-align:right;white-space:nowrap">${isStaff() ? `<button class="btn small" data-cs="${p.id}" data-v="given">Given</button><button class="btn small ghost" data-cs="${p.id}" data-v="refused">Refused</button>${p.consent_status === "given" ? `<button class="btn small ghost" data-cs="${p.id}" data-v="withdrawn">Withdraw</button>` : ""}<a class="btn small ghost" target="_blank" href="${img("/api/trust/consent-form.pdf")}&person_id=${p.id}">Form</a>` : ""}</td></tr>`).join("") || `<tr><td colspan="6" class="empty">Nobody here.</td></tr>`}</tbody></table></div></div>`;
  $("#cg").onchange = (e) => { history.replaceState(null, "", "#trust?tab=consent&g=" + encodeURIComponent(e.target.value)); trConsent(el); };
  if ($("#rqc")) $("#rqc").onchange = (e) => saveSet({ require_consent: e.target.checked ? "1" : "0" });
  $$("[data-cs]", el).forEach((b) => (b.onclick = async () => {
    const v = b.dataset.v; let by = "";
    if (v === "given") { by = prompt("Who gave consent? (parent / guardian name, or the person)") ?? null; if (by === null) return; }
    else if (!confirm(`Mark as ${v}? Their face data will be deleted (attendance records are kept).`)) return;
    const r = await api(`/api/people/${b.dataset.cs}/consent`, { method: "PUT", body: { status: v, by, method: "paper" } });
    if (r.faces_deleted) toast(`${r.faces_deleted} face(s) deleted`, "ok");
    trConsent(el);
  }));
}
async function trRetention(el) {
  const s = S.settings; const log = await api("/api/trust/retention/log");
  const f = (k, label, help) => `<label>${label}<input type="number" min="0" max="3650" name="${k}" value="${esc(s[k] || "0")}" ${isAdmin() ? "" : "disabled"}><span class="small muted">${help}</span></label>`;
  el.innerHTML = `<div class="card" style="max-width:820px"><h2 style="margin-top:0">Automatic deletion</h2><p class="small muted">Keep data only as long as you need it (Kenya DPA s.25). 0 = keep. Runs every 6 hours. Attendance records themselves are never deleted automatically. ${isAdmin() ? `<a href="#erase">🗑️ Delete data now →</a>` : ""}</p>
    <form id="rtf" class="form-grid">${f("retain_snapshots_days", "Delete snapshots of unknown / fake faces after (days)", "Suggested: 30")}${f("retain_events_days", "Delete the recognition log after (days)", "Suggested: 365")}${f("retain_leaver_faces_days", "Delete face data of people who left after (days)", "Applies to people marked inactive. Suggested: 30")}${f("retain_visitor_days", "Delete visitor face data after (days)", "Suggested: 7")}
    ${isAdmin() ? `<div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" type="button" id="rtnow">Run now</button><button class="btn primary">Save</button></div>` : ""}</form>
    <h3>Recent clean-ups</h3>${log.length ? `<div class="table-wrap"><table><tbody>${log.map((l) => `<tr><td>${esc(l.ts)}</td><td>${esc(l.what.replace(/_/g, " "))}</td><td>${l.count}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nothing deleted yet.</div>`}</div>`;
  if (!isAdmin()) return;
  $("#rtf").onsubmit = (e) => { e.preventDefault(); const o = formObj(e.target); Object.keys(o).forEach((k) => (o[k] = String(o[k] || "0"))); saveSet(o).catch((x) => toast(x.message, "err")); };
  $("#rtnow").onclick = async () => { const r = await api("/api/trust/retention/run", { method: "POST" }); toast(Object.keys(r).length ? Object.entries(r).map(([k, v]) => `${k}: ${v}`).join(", ") : "Nothing to delete (periods are 0)", "ok"); trRetention(el); };
}
async function trDpa(el) {
  const [cl, ppl] = await Promise.all([api("/api/trust/checklist"), peopleList()]); const s = S.settings;
  const done = cl.filter((x) => x.done).length;
  el.innerHTML = `<div class="grid" style="grid-template-columns:minmax(320px,2fr) minmax(260px,1fr)"><div class="card"><h2 style="margin-top:0">Kenya Data Protection Act checklist <span class="badge ${done === cl.length ? "b-green" : "b-amber"}">${done}/${cl.length}</span></h2>
    ${cl.map((x) => `<label style="display:flex;gap:10px;align-items:flex-start;margin:12px 0;cursor:pointer"><input type="checkbox" data-ck="${x.id}" ${x.done ? "checked" : ""} ${x.auto || !isAdmin() ? "disabled" : ""} style="margin-top:3px"><div><b>${esc(x.title)}</b>${x.auto ? ` <span class="badge b-blue">automatic</span>` : ""}<div class="small muted">${esc(x.help)}</div></div></label>`).join("")}
    <p class="small muted">This is a practical guide, not legal advice. ODPC: <b>www.odpc.go.ke</b>.</p></div>
    <div><div class="card"><h2 style="margin-top:0">Documents</h2><a class="btn primary" target="_blank" href="${img("/api/trust/dpia.pdf")}" style="width:100%;justify-content:center">📄 Pre-filled DPIA (PDF)</a><p class="small muted">Filled in from your real settings. Review, sign and keep it on file.</p><a class="btn" target="_blank" href="${img("/api/trust/consent-form.pdf")}" style="width:100%;justify-content:center">🖨 Consent form</a></div>
    <div class="card" style="margin-top:16px"><h2 style="margin-top:0">Contacts</h2><form id="dpf"><label>Data protection officer / contact<input name="dpo_name" value="${esc(s.dpo_name || "")}"></label><label>Phone / email<input name="dpo_contact" value="${esc(s.dpo_contact || "")}"></label><label>ODPC registration no.<input name="odpc_reg_no" value="${esc(s.odpc_reg_no || "")}"></label>${isAdmin() ? `<button class="btn primary" style="margin-top:8px">Save</button>` : ""}</form></div>
    ${isAdmin() ? `<div class="card" style="margin-top:16px"><h2 style="margin-top:0">A person asks for their data</h2><form id="sar"><label>Person${personPicker("pid", ppl)}</label><button class="btn" style="margin-top:8px">⤓ Download everything about them</button></form></div>` : ""}</div></div>`;
  $$("[data-ck]", el).forEach((b) => (b.onchange = () => api("/api/trust/checklist", { method: "PUT", body: { id: b.dataset.ck, done: b.checked } })));
  $("#dpf").onsubmit = (e) => { e.preventDefault(); saveSet(formObj(e.target)).then(() => trDpa(el)).catch((x) => toast(x.message, "err")); };
  if ($("#sar")) { const f = $("#sar"); const pick = bindPicker(f, "pid", ppl); f.onsubmit = (e) => { e.preventDefault(); pick(); if (!f.pid.value) return toast("Choose a person", "err"); location.href = img(`/api/trust/person/${f.pid.value}/export.zip`); }; }
}

/* =====================================================================
   ASSISTANT
   ===================================================================== */
async function pageAssistant(el) {
  if (!isAdmin()) { el.innerHTML = head("WhatsApp Assistant", "") + `<div class="card empty">Only administrators can set up the assistant.</div>`; return; }
  const info = await api("/api/assistant/info"); const s = S.settings;
  const L = info.links;
  const copy = (t) => `<div style="display:flex;gap:6px;align-items:center;margin:4px 0"><code style="flex:1;overflow:auto;white-space:nowrap;padding:6px 8px;border-radius:8px;background:var(--soft-gray);font-size:12px">${esc(t)}</code><button class="btn small ghost" data-copy="${esc(t)}">Copy</button></div>`;
  el.innerHTML = head("WhatsApp Assistant", "Parents ask “Is Achieng in school?”; the head teacher or manager asks “absent Grade 7” or “hatari”, in English or Kiswahili. Unknown numbers get nothing.") + `
  <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))">
  <div class="card"><h2 style="margin-top:0">Settings</h2><form id="asf" class="form-grid"><label class="switch full"><input type="checkbox" name="on" ${s.assistant_on === "1" ? "checked" : ""}><i></i>Answer incoming messages</label>
   <label class="full">Admin numbers (can ask about everyone)<input name="admins" value="${esc(s.assistant_admin_phones || "")}" placeholder="0712…, 0722…"><span class="small muted">The security alert numbers are admins too. Parents are recognised by the parent phone saved on each learner.</span></label>
   <label>Reply language<select name="lang"><option value="auto" ${s.assistant_lang === "auto" ? "selected" : ""}>Same as the question</option><option value="en" ${s.assistant_lang === "en" ? "selected" : ""}>Always English</option><option value="sw" ${s.assistant_lang === "sw" ? "selected" : ""}>Always Kiswahili</option></select></label>
   <label class="switch"><input type="checkbox" name="self" ${s.assistant_self === "1" ? "checked" : ""}><i></i>Staff may ask about themselves</label>
   <label class="full">This AuraScan's internet address (for the links below)<input name="pub" value="${esc(s.public_url || "")}" placeholder="https://xxxx.trycloudflare.com"></label>
   <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form>
   <h3>Message language for automatic SMS</h3><div style="display:flex;gap:8px"><button class="btn" data-tl="sw">🇰🇪 Kiswahili templates</button><button class="btn" data-tl="en">English templates</button></div></div>
  <div class="card"><h2 style="margin-top:0">Try it</h2><form id="atf" class="form-grid"><label class="full">From number<input name="phone" placeholder="admin or parent number"></label><label class="full">Message<input name="text" value="summary" required></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Ask</button></div></form><div id="atout"></div>
   <p class="small muted">Try: <i>summary · absent Grade 7 · late · where is Kamau · risk · muhtasari · hawajafika · Achieng yuko shule?</i></p></div></div>
  <div class="card" style="margin-top:16px"><h2 style="margin-top:0">Connect your provider</h2><p class="small muted">Paste ONE of these links in your provider's dashboard (AuraScan must be reachable from the internet: Cloudflare tunnel or a public server).</p>
   <b>Africa's Talking</b> (SMS → Callback URLs → Incoming messages)${copy(L.africastalking)}
   <b>WhatsApp Cloud API (Meta)</b> (Webhooks → Callback URL, Verify token)${copy(L.meta)}${copy(L.meta_verify_token)}
   <b>Twilio</b> (SMS or WhatsApp sender → “A message comes in”)${copy(L.twilio)}
   <b>Any other system</b> (POST JSON {"from","text"} → {"reply"})${copy(L.generic)}
   <button class="btn ghost small" id="anew" style="margin-top:8px">Make new secret links</button></div>
  <div class="card" style="margin-top:16px"><h2 style="margin-top:0">Recent conversations</h2>${info.log.length ? `<div class="table-wrap"><table><tbody>${info.log.map((l) => `<tr><td class="small">${esc(l.ts.slice(5, 16))}</td><td>${esc(l.phone)}<div class="small muted">${esc(l.who)}</div></td><td>${esc(l.question)}</td><td class="small">${esc(l.answer)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No messages yet.</div>`}</div>`;
  $$("[data-copy]", el).forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText(b.dataset.copy); toast("Copied", "ok"); }));
  $("#asf").onsubmit = (e) => { e.preventDefault(); const f = e.target; saveSet({ assistant_on: f.on.checked ? "1" : "0", assistant_admin_phones: f.admins.value, assistant_lang: f.lang.value, assistant_self: f.self.checked ? "1" : "0", public_url: f.pub.value.trim() }).then(() => pageAssistant(el)).catch((x) => toast(x.message, "err")); };
  $("#atf").onsubmit = async (e) => { e.preventDefault(); const r = await api("/api/assistant/test", { method: "POST", body: formObj(e.target) }); $("#atout").innerHTML = `<div class="card" style="background:var(--soft-green);margin-top:8px"><div class="small muted">Recognised as: ${esc(r.who)}</div>${esc(r.reply)}</div>`; };
  $$("[data-tl]", el).forEach((b) => (b.onclick = async () => { await api("/api/messages/templates/language", { method: "POST", body: { lang: b.dataset.tl } }); S.settings = await api("/api/settings"); toast(b.dataset.tl === "sw" ? "Ujumbe sasa ni kwa Kiswahili" : "Messages are now in English", "ok"); }));
  $("#anew").onclick = async () => { if (confirm("Make new links? You must paste them again in your provider.")) { await api("/api/assistant/new-token", { method: "POST" }); pageAssistant(el); } };
}

/* =====================================================================
   SELF-RUNNING & CLOUD
   ===================================================================== */
async function pageSystem(el) {
  if (!isAdmin()) { el.innerHTML = head("Self-running & Cloud", "") + `<div class="card empty">Only administrators can open this page.</div>`; return; }
  el.innerHTML = head("Self-running & Cloud", "Health, off-site backups, one-click updates, offline alerts and AuraScan Cloud.") +
    tabsBar([["health", "🩺 Health"], ["backup", "☁ Off-site backup"], ["update", "⬆ Updates"], ["cloud", "🌍 AuraScan Cloud"]], curTab("health")) + `<div id="ptab"></div>`;
  v3tabs("system", [["health"]], curTab("health"), { health: syHealth, backup: syBackup, update: syUpdate, cloud: syCloud });
}
async function syHealth(el) {
  const d = await api("/api/auto/status"); const s = S.settings;
  el.innerHTML = `<div class="card" style="margin-bottom:16px;border-left:4px solid var(--${d.ok ? "green" : "red"})"><h2 style="margin:0">${d.ok ? "✓ All systems OK" : `⚠ ${(d.issues || d.problems).length || ""} problem(s)`}</h2>${!d.ok && (d.issues || []).length ? `<ul style="margin:6px 0 4px 18px;padding:0">${d.issues.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}<div class="small muted">AuraScan ${esc(d.version)} · running ${d.uptime_h} h · disk free ${d.disk_free_gb} GB · last backup ${esc(d.last_local_backup || "never")} · off-site ${esc((d.last_offsite_backup || "never").slice(0, 16))}</div></div>
  <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"><div class="card"><h2 style="margin-top:0">Cameras, terminals, tablets</h2>${d.components.length ? `<div class="table-wrap"><table><tbody>${d.components.map((c) => `<tr><td>${esc(c.kind)}</td><td><b>${esc(c.name)}</b></td><td><span class="badge ${c.ok ? "b-green" : "b-red"}">${esc(c.status)}</span></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nothing connected.</div>`}</div>
  <div class="card"><h2 style="margin-top:0">Private health link</h2><p class="small muted">Open from any phone, anywhere (through your Cloudflare link). No names or faces are shown.</p><div style="display:flex;gap:6px"><code style="flex:1;overflow:auto;white-space:nowrap;padding:6px 8px;border-radius:8px;background:var(--soft-gray);font-size:12px">${esc(d.health_link)}</code><a class="btn small" target="_blank" href="${esc(d.health_link)}">Open</a></div><button class="btn ghost small" id="hnew" style="margin-top:8px">New link</button>
   <h3>Offline alerts (SMS)</h3><form id="ofa" class="form-grid"><label class="switch full"><input type="checkbox" name="on" ${s.offline_alerts === "1" ? "checked" : ""}><i></i>Text the alert numbers when something goes offline</label><label>After (minutes)<input type="number" name="min" min="2" max="240" value="${esc(s.offline_minutes || "10")}"></label><label>Only between<input name="hrs" value="${esc(s.offline_hours || "06:00-20:00")}"></label><div class="full small muted">Alert numbers: ${esc(s.alert_phones || "none set: SMS & WhatsApp → Set up")}</div><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form></div></div>
  <div class="card" style="margin-top:16px"><h2 style="margin-top:0">Recent automatic jobs</h2>${d.log.length ? `<div class="table-wrap"><table><tbody>${d.log.map((l) => `<tr><td class="small">${esc(l.ts)}</td><td>${esc(l.kind)}</td><td class="small" style="color:var(--${l.ok ? "green" : "red"})">${esc(l.detail)}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">Nothing yet.</div>`}</div>`;
  $("#hnew").onclick = async () => { await api("/api/auto/health-link/new", { method: "POST" }); syHealth(el); };
  $("#ofa").onsubmit = (e) => { e.preventDefault(); const f = e.target; saveSet({ offline_alerts: f.on.checked ? "1" : "0", offline_minutes: String(f.min.value), offline_hours: f.hrs.value }).catch((x) => toast(x.message, "err")); };
}
async function syBackup(el) {
  const s = S.settings; const st = await api("/api/auto/status"); const cl = await api("/api/cloud/status");
  el.innerHTML = `<div class="card" style="max-width:860px"><h2 style="margin-top:0">Automatic off-site backup</h2><p class="small muted">Every day AuraScan makes a backup, <b>encrypts it with your backup password</b>, and sends it away from this computer, so a theft, fire or dead hard disk loses nothing. Easiest: install the OneDrive / Google Drive / Dropbox app and choose a folder inside it.</p>
  <form id="obf" class="form-grid"><label class="switch full"><input type="checkbox" name="on" ${s.offsite_on === "1" ? "checked" : ""}><i></i>Daily off-site backup</label>
  <label class="full">Backup password (8+ characters, keep it safe)<input type="password" name="pw" placeholder="${st.offsite_password_set ? "•••••••• (set; type to change)" : "required"}" autocomplete="new-password"></label>
  <label class="full">Cloud-synced folder<input name="folder" value="${esc(s.offsite_folder || "")}" placeholder="C:\\Users\\you\\OneDrive\\AuraScan backups"></label>
  <label>WebDAV address (Nextcloud, Koofr, pCloud…)<input name="dav" value="${esc(s.offsite_webdav_url || "")}" placeholder="https://…/remote.php/dav/files/me/AuraScan"></label><label>WebDAV user<input name="davu" value="${esc(s.offsite_webdav_user || "")}"></label><label>WebDAV password<input type="password" name="davp" placeholder="${s.offsite_webdav_pass ? "•••• (set)" : ""}"></label>
  <label class="switch"><input type="checkbox" name="cloud" ${s.offsite_cloud === "1" ? "checked" : ""} ${cl.connected ? "" : "disabled"}><i></i>Also to AuraScan Cloud ${cl.connected ? "" : "(not connected)"}</label><label>Copies kept in the folder<input type="number" name="keep" min="1" max="365" value="${esc(s.offsite_keep || "14")}"></label>
  <div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" type="button" id="obnow">Back up now</button><button class="btn primary">Save</button></div></form>
  <h3>Restore an encrypted backup</h3><form id="dcf" class="form-grid"><label>Encrypted file (.aenc)<input type="file" name="file" accept=".aenc" required></label><label>Backup password<input type="password" name="password" required></label><div class="full small muted">You get the normal .zip back: restore it in Settings → Backups.</div><div class="full" style="display:flex;justify-content:flex-end"><button class="btn">Decrypt</button></div></form></div>`;
  $("#obf").onsubmit = (e) => { e.preventDefault(); const f = e.target; const b = { offsite_on: f.on.checked ? "1" : "0", offsite_folder: f.folder.value.trim(), offsite_webdav_url: f.dav.value.trim(), offsite_webdav_user: f.davu.value, offsite_cloud: f.cloud.checked ? "1" : "0", offsite_keep: String(f.keep.value) }; if (f.pw.value) { if (f.pw.value.length < 8) return toast("Password must be 8+ characters", "err"); b.offsite_password = f.pw.value; } if (f.davp.value) b.offsite_webdav_pass = f.davp.value; saveSet(b).then(() => syBackup(el)).catch((x) => toast(x.message, "err")); };
  $("#obnow").onclick = async (e) => { e.target.disabled = true; try { const r = await api("/api/auto/backup-now", { method: "POST" }); toast(`Backed up to: ${r.sent_to.join(", ")}${r.errors.length ? " (some failed: " + r.errors.join("; ") + ")" : ""}`, r.errors.length ? "err" : "ok"); } catch (x) { toast(x.message, "err"); } e.target.disabled = false; };
  $("#dcf").onsubmit = async (e) => { e.preventDefault(); const fd = new FormData(e.target); const r = await fetch(img("/api/auto/decrypt-backup"), { method: "POST", body: fd, headers: { "X-Auth-Token": S.token } }); if (!r.ok) return toast((await r.json()).detail || "Failed", "err"); const blob = await r.blob(); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = (fd.get("file").name || "backup").replace(".aenc", ".zip"); a.click(); };
}
async function syUpdate(el) {
  const [st, undo] = await Promise.all([api("/api/auto/status"), api("/api/auto/update/undo-list")]); const s = S.settings;
  el.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"><div class="card"><h2 style="margin-top:0">Install an update pack</h2><p class="small muted">You are on <b>AuraScan ${esc(st.version)}</b>. Choose the update .zip you downloaded (e.g. AuraScan-update-3.0.0.zip). AuraScan checks it, saves the old files (so you can undo), installs it and restarts by itself. Your data is never touched.</p>
   <form id="upf"><input type="file" name="file" accept=".zip" required><div style="display:flex;justify-content:flex-end;margin-top:10px"><button class="btn primary">⬆ Install & restart</button></div></form>
   ${st.supervised ? "" : `<p class="small muted">Tip: start AuraScan with START-AURASCAN.bat so it restarts cleanly after updates.</p>`}
   <h3>Online updates (optional)</h3><form id="uuf" class="form-grid"><label class="full">Update link<input name="url" value="${esc(s.update_url || "")}" placeholder="https://…/latest.json or …/AuraScan-update.zip"></label><label class="full">Access token (private repo)<input type="password" name="auth" placeholder="${s.update_auth ? "•••• (set)" : "optional"}"></label><div class="full" style="display:flex;gap:8px;justify-content:flex-end"><button class="btn" type="button" id="uchk">Check now</button><button class="btn primary">Save</button></div></form><div id="uout"></div></div>
   <div class="card"><h2 style="margin-top:0">Undo an update</h2>${undo.length ? `<div class="table-wrap"><table><tbody>${undo.map((u) => `<tr><td class="small">${esc(u.name.replace("code-before-update-", "before ").replace(".zip", ""))}</td><td>${esc(u.created)}</td><td style="text-align:right"><button class="btn small ghost" data-undo="${esc(u.name)}">Undo</button></td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No updates installed from here yet.</div>`}
   <h3>Restart</h3><button class="btn" id="urs">Restart AuraScan</button></div></div>`;
  const waitBack = () => { toast("Restarting… the page reloads in a few seconds", "ok"); setTimeout(function poll() { fetch("/api/public/branding").then((r) => (r.ok ? location.reload() : setTimeout(poll, 1500))).catch(() => setTimeout(poll, 1500)); }, 4000); };
  $("#upf").onsubmit = async (e) => { e.preventDefault(); const fd = new FormData(e.target); fd.append("restart", "true"); try { const r = await api("/api/auto/update", { method: "POST", body: fd }); toast(`Installed ${r.files} files: ${r.from} → ${r.to || "?"}`, "ok"); waitBack(); } catch (x) { toast(x.message, "err"); } };
  $("#uuf").onsubmit = (e) => { e.preventDefault(); const b = { update_url: e.target.url.value.trim() }; if (e.target.auth.value) b.update_auth = e.target.auth.value; saveSet(b).catch((x) => toast(x.message, "err")); };
  $("#uchk").onclick = async () => { try { const r = await api("/api/auto/update/check"); $("#uout").innerHTML = !r.configured ? `<p class="small muted">No update link set.</p>` : r.newer ? `<div class="card" style="background:var(--soft-green);margin-top:8px"><b>New version ${esc(r.latest)} available.</b><div class="small">${esc(r.notes || "")}</div><button class="btn primary small" id="ugo" style="margin-top:8px">Install & restart</button></div>` : `<p class="small">✓ You have the latest version (${esc(r.current)}).</p>`; if ($("#ugo")) $("#ugo").onclick = async () => { try { await api("/api/auto/update/online", { method: "POST" }); waitBack(); } catch (x) { toast(x.message, "err"); } }; } catch (x) { toast(x.message, "err"); } };
  $$("[data-undo]", el).forEach((b) => (b.onclick = async () => { if (confirm("Put back the files from before this update and restart?")) { await api("/api/auto/update/undo", { method: "POST", body: { name: b.dataset.undo } }); waitBack(); } }));
  $("#urs").onclick = async () => { if (confirm("Restart AuraScan now?")) { await api("/api/auto/restart", { method: "POST" }); waitBack(); } };
}
async function syCloud(el) {
  const c = await api("/api/cloud/status");
  el.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"><div class="card"><h2 style="margin-top:0">AuraScan Cloud</h2>
   <p class="small" style="line-height:1.6">See every branch / school from your phone, keep encrypted backups in the cloud, and pay the subscription by M-PESA. Works offline: when the internet comes back, everything missed is sent. <b>Faces never leave this computer.</b></p>
   ${c.connected ? `<div class="msgs"><div class="ok">✓ Connected to ${esc(c.url)}</div><div>Last sync: ${esc(c.last_sync || "not yet")}</div>${c.last_error ? `<div class="e">Last problem: ${esc(c.last_error)}</div>` : ""}</div>
     <p class="small">Owner code (connect your other branches with it): <b>${esc(c.owner_code)}</b></p><p><a class="btn" target="_blank" href="${esc(c.owner_page)}">🌍 Open my multi-site page</a></p>
     <label class="switch"><input type="checkbox" id="cshare" ${c.share_names ? "checked" : ""}><i></i>Share per-person attendance (names, no faces)</label>
     <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap"><button class="btn primary" id="csync">Sync now</button><a class="btn" href="#licence">Pay subscription (M-PESA)</a><button class="btn ghost" id="cdis">Disconnect</button></div>`
    : `<form id="ccf" class="form-grid"><label class="full">Cloud address<input name="url" required placeholder="https://cloud.your-provider.co.ke"></label><label>Contact phone / email<input name="contact"></label><label>Owner code (only for 2nd, 3rd… branch)<input name="owner_code" placeholder="OWN-…"></label><label>Join code (if your provider gave one)<input name="join_code"></label><div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Connect</button></div></form>`}</div>
   </div>`;
  if ($("#ccf")) $("#ccf").onsubmit = async (e) => { e.preventDefault(); try { const r = await api("/api/cloud/connect", { method: "POST", body: formObj(e.target) }); toast("Connected. Owner code: " + r.owner_code, "ok"); syCloud(el); } catch (x) { toast(x.message, "err"); } };
  if ($("#csync")) $("#csync").onclick = async () => { try { const r = await api("/api/cloud/sync-now", { method: "POST" }); toast(`Synced ${r.days} day(s)${r.licence_installed ? " · new licence installed" : ""}`, "ok"); syCloud(el); } catch (x) { toast(x.message, "err"); } };
  if ($("#cdis")) $("#cdis").onclick = async () => { if (confirm("Disconnect from AuraScan Cloud?")) { await api("/api/cloud/disconnect", { method: "POST" }); syCloud(el); } };
  if ($("#cshare")) $("#cshare").onchange = (e) => saveSet({ cloud_share_names: e.target.checked ? "1" : "0" });
}

Object.assign(pages, { register: pageRegister, hr: pageHR, visitors: pageVisitors, school: pageSchool, insights: pageInsights, trust: pageTrust, assistant: pageAssistant, system: pageSystem });
/* a stopped page must release the camera */
window.addEventListener("hashchange", stopV3Cam);
