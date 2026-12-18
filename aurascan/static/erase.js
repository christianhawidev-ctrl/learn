/* AuraScan 3.8: 🗑️ Delete data (admins only).
   Delete one person / several / a group / people who left / visitors completely, or chosen kinds of data
   (for everyone or for those people) for all time / older than N days / between two dates, or the leftovers
   of people deleted earlier, or wipe everything. Every time: preview first, the admin's password + the word
   DELETE, and the admin chooses whether to keep an undo copy for 7 days. Registers pages.erase. */
(() => {
  "use strict";
  const E = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const STYLE = `
  .er-wrap{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;max-width:980px;min-width:0}
  .er-wrap>*{min-width:0}
  .er-steps{display:grid;grid-template-columns:minmax(0,1fr);gap:16px}
  .er-steps>div{min-width:0}
  .er-h{display:flex;align-items:center;gap:10px;margin:0 0 4px;font-size:16px;font-weight:800}
  .er-h b{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;background:var(--soft-red);color:var(--red-ink,var(--red));font-size:13px}
  .er-opts{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  .er-opt{border:1px solid var(--line-2,var(--line));background:var(--panel-2,transparent);color:var(--text);border-radius:12px;padding:9px 12px;font:inherit;font-size:13px;font-weight:650;cursor:pointer;text-align:left}
  .er-opt small{display:block;font-weight:500;color:var(--muted);font-size:11.5px}
  .er-opt.on{border-color:var(--red);background:var(--soft-red);box-shadow:0 0 0 2px color-mix(in srgb,var(--red) 25%,transparent)}
  .er-kinds{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:8px;margin-top:10px}
  .er-kind,.er-full,.er-undo{flex-direction:row!important;font-weight:500!important;color:var(--text)!important}
  .er-kind{display:flex;gap:10px;align-items:flex-start;border:1px solid var(--line);border-radius:12px;padding:10px 12px;cursor:pointer;background:var(--panel)}
  .er-kind input{margin-top:3px;accent-color:var(--red);width:17px;height:17px;flex:none}
  .er-kind .t{font-weight:700;font-size:13.5px}.er-kind .d{font-size:12px;color:var(--muted);line-height:1.35}
  .er-kind .n{font-size:11.5px;font-weight:700;color:var(--muted);margin-left:auto;white-space:nowrap}
  .er-kind.on{border-color:var(--red);background:var(--soft-red)}
  .er-kind.off{opacity:.45;cursor:not-allowed}
  .er-full{display:flex;gap:12px;align-items:flex-start;border:2px solid var(--red);border-radius:14px;padding:12px 14px;margin-top:10px;background:var(--soft-red);cursor:pointer}
  .er-full input{accent-color:var(--red);width:19px;height:19px;margin-top:2px;flex:none}
  .er-pick{position:relative;margin-top:10px}
  .er-pick input{width:100%}
  .er-res{position:absolute;z-index:30;left:0;right:0;top:100%;margin-top:4px;background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow-lg,var(--shadow));max-height:260px;overflow:auto}
  .er-res button{display:flex;width:100%;gap:8px;justify-content:space-between;border:0;background:transparent;color:var(--text);padding:9px 12px;font:inherit;font-size:13px;cursor:pointer;text-align:left}
  .er-res button:hover,.er-res button:focus{background:var(--panel-2,var(--soft-gray))}
  .er-chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
  .er-chip{display:inline-flex;align-items:center;gap:6px;background:var(--soft-red);color:var(--text);border-radius:999px;padding:4px 6px 4px 11px;font-size:12.5px;font-weight:650}
  .er-chip button{border:0;background:transparent;color:inherit;cursor:pointer;font-size:14px;line-height:1;padding:0 4px}
  .er-when{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:10px}
  .er-when input[type=number]{width:90px}.er-when input[type=date]{width:auto}
  .er-sum{border-radius:14px;padding:14px 16px;background:var(--soft-red);margin-top:12px;font-size:13.5px;line-height:1.5}
  .er-sum h3{margin:0 0 6px;font-size:15px}
  .er-sum ul{margin:6px 0 0;padding-left:18px}
  .er-go{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}
  .er-go .full{grid-column:1/-1}
  .er-go label:not(.er-undo){display:flex;flex-direction:column;gap:4px;font-size:12.5px;font-weight:650}
  .er-undo{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border:1px solid var(--line);border-radius:12px;cursor:pointer;font-size:13px}
  .er-undo input{width:18px;height:18px;margin-top:1px;accent-color:var(--primary);flex:none}
  .er-btn{background:var(--red)!important;color:#fff!important;border-color:var(--red)!important;font-weight:800}
  .er-btn:disabled{opacity:.45;cursor:not-allowed}
  .er-hist td{font-size:12.5px;vertical-align:top}
  .er-st{display:inline-block;font-size:11px;font-weight:800;border-radius:999px;padding:2px 8px;background:var(--soft-gray);white-space:nowrap}
  .er-st.u{background:var(--soft-green)}.er-st.p{background:var(--soft-red)}.er-st.b{background:var(--soft-blue)}
  .er-zone{border:2px dashed var(--red);border-radius:var(--radius);padding:18px;background:color-mix(in srgb,var(--soft-red) 45%,var(--panel))}
  .er-zone summary{cursor:pointer;font-weight:800;font-size:16px;color:var(--red)}
  @media (max-width:640px){.er-go{grid-template-columns:minmax(0,1fr)}.er-kinds{grid-template-columns:minmax(0,1fr)}.er-opt{flex:1 1 calc(50% - 8px);min-width:0}.er-when .seg{flex-wrap:wrap}.er-hist th:nth-child(3),.er-hist td:nth-child(3){display:none}}
  `;
  let INFO = null, PEOPLE = null;
  const st = { scope: "person", ids: [], names: {}, group: "", kinds: [], completely: true, mode: "all", days: 365, frm: "", to: "", undo: true };
  const PEOPLE_SCOPES = ["person", "group", "left", "visitors"];

  function css() { if (!document.getElementById("er-style")) { const s = document.createElement("style"); s.id = "er-style"; s.textContent = STYLE; document.head.appendChild(s); } }
  const n0 = (n) => Number(n || 0).toLocaleString();
  const say = (m, k) => (typeof toast === "function" ? toast(m, k) : alert(m));

  async function page(el) {
    css();
    if (!S.user || S.user.role !== "admin") {
      el.innerHTML = `<div class="page-head"><div><h1>🗑️ Delete data</h1></div></div><div class="callout warn">Only an administrator can delete data.</div>`;
      return;
    }
    INFO = await api("/api/erase/info");
    const q = new URLSearchParams((location.hash.split("?")[1] || ""));
    if (q.get("person")) { st.scope = "person"; st.ids = [+q.get("person")]; st.completely = true; }
    el.innerHTML = `<div class="page-head"><div><h1>🗑️ Delete data</h1><p class="muted">Delete what you choose: a person and everything about them, kinds of records by date, or everything. You see exactly what will go before anything happens.</p></div></div>
      <div class="er-wrap">
        <div class="card er-steps" id="er-main">
          <div><div class="er-h"><b>1</b> Whose data?</div><div class="er-opts" id="er-scope"></div><div id="er-who"></div></div>
          <div><div class="er-h"><b>2</b> What to delete?</div><div id="er-what"></div></div>
          <div id="er-whenbox"><div class="er-h"><b>3</b> From when?</div><div class="er-when" id="er-when"></div></div>
          <div><button class="btn" id="er-prev" style="font-weight:800">🔍 Show what will be deleted</button><div id="er-sum"></div></div>
        </div>
        <div class="card"><div class="er-h" style="margin-bottom:8px">🕘 Delete history and undo</div><div id="er-hist"><div class="spinner"></div></div></div>
        <div class="card" id="er-bk"></div>
        <details class="er-zone" id="er-zone"><summary>⚠️ Wipe everything (factory reset of the data)</summary><div id="er-wipe" style="margin-top:12px"></div></details>
      </div>`;
    drawScope(); drawWho(); drawWhat(); drawWhen();
    el.querySelector("#er-prev").onclick = preview;
    drawHistory(); drawBackups(); drawWipe();
    if (st.ids.length && !st.names[st.ids[0]]) { loadPeople().then(() => { st.ids.forEach((i) => { const p = PEOPLE.find((x) => x.id === i); if (p) st.names[i] = p.name; }); drawWho(); }); }
  }

  /* ---------- step 1: whose data */
  function drawScope() {
    const o = [["person", "👤 Chosen people", "one or more"], ["group", "👥 A group", "class / department"], ["left", "🚪 People who left", `${n0(INFO.left)} marked inactive`],
      ["visitors", "🪪 Visitors", `${n0(INFO.visitors)} visitors`], ["all", "🌍 Everyone", `${n0(INFO.people)} people · choose kinds`], ["orphans", "🧹 Leftovers", `${n0(INFO.orphans)} records of deleted people`]];
    const box = document.getElementById("er-scope");
    box.innerHTML = o.map(([k, l, s]) => `<button type="button" class="er-opt ${st.scope === k ? "on" : ""}" data-sc="${k}">${l}<small>${E(s)}</small></button>`).join("");
    box.querySelectorAll("[data-sc]").forEach((b) => (b.onclick = () => {
      st.scope = b.dataset.sc;
      if (!PEOPLE_SCOPES.includes(st.scope)) st.completely = false;
      clearSum(); drawScope(); drawWho(); drawWhat(); drawWhen();
    }));
  }
  async function loadPeople() { if (!PEOPLE) { const r = await api("/api/people"); PEOPLE = Array.isArray(r) ? r : (r.people || r.items || []); } return PEOPLE; }
  function drawWho() {
    const el = document.getElementById("er-who");
    if (st.scope === "person") {
      el.innerHTML = `<div class="er-pick"><input id="er-q" placeholder="Type a name, ID number or group…" autocomplete="off"><div class="er-res hidden" id="er-res"></div></div>
        <div class="er-chips" id="er-chips"></div>`;
      const inp = el.querySelector("#er-q"), res = el.querySelector("#er-res");
      const find = async () => {
        const v = inp.value.trim().toLowerCase();
        if (!v) { res.classList.add("hidden"); return; }
        const all = await loadPeople();
        const hit = all.filter((p) => !st.ids.includes(p.id) && [p.name, p.person_code, p.group_name].some((x) => String(x || "").toLowerCase().includes(v))).slice(0, 12);
        res.innerHTML = hit.length ? hit.map((p) => `<button type="button" data-pid="${p.id}"><span><b>${E(p.name)}</b></span><span class="muted small">${E([p.group_name, p.person_code, p.active === 0 ? "left" : ""].filter(Boolean).join(" · "))}</span></button>`).join("")
          : `<div class="muted small" style="padding:10px 12px">No one found.</div>`;
        res.classList.remove("hidden");
        res.querySelectorAll("[data-pid]").forEach((b) => (b.onclick = () => { const p = all.find((x) => x.id === +b.dataset.pid); st.ids.push(p.id); st.names[p.id] = p.name; inp.value = ""; res.classList.add("hidden"); chips(); clearSum(); inp.focus(); }));
      };
      let t; inp.oninput = () => { clearTimeout(t); t = setTimeout(find, 150); };
      inp.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); res.querySelector("[data-pid]")?.click(); } if (e.key === "Escape") res.classList.add("hidden"); };
      document.addEventListener("click", (e) => { if (!el.contains(e.target)) res.classList.add("hidden"); }, { once: true });
      chips();
    } else if (st.scope === "group") {
      el.innerHTML = `<div style="margin-top:10px"><select id="er-g"><option value="">— choose a group —</option>${INFO.groups.map((g) => `<option ${g === st.group ? "selected" : ""}>${E(g)}</option>`).join("")}</select></div>`;
      el.querySelector("#er-g").onchange = (e) => { st.group = e.target.value; clearSum(); };
    } else {
      const t = { left: "Everyone marked as left (inactive) in Students & Staff.", visitors: "Every visitor record.", all: "Everyone. Choose the kinds of data below (to delete all people use Wipe everything at the bottom).",
        orphans: "Records still pointing at people who were deleted earlier with the normal Delete button (sightings, gate passes, locations, messages…)." }[st.scope];
      el.innerHTML = `<div class="muted small" style="margin-top:8px">${E(t)}</div>`;
    }
  }
  function chips() {
    const c = document.getElementById("er-chips"); if (!c) return;
    c.innerHTML = st.ids.map((i) => `<span class="er-chip">${E(st.names[i] || "#" + i)}<button type="button" data-rm="${i}" aria-label="Remove">×</button></span>`).join("") || `<span class="muted small">No one chosen yet.</span>`;
    c.querySelectorAll("[data-rm]").forEach((b) => (b.onclick = () => { st.ids = st.ids.filter((x) => x !== +b.dataset.rm); chips(); clearSum(); }));
  }

  /* ---------- step 2: what */
  function drawWhat() {
    const el = document.getElementById("er-what");
    const forPeople = PEOPLE_SCOPES.includes(st.scope);
    const full = forPeople ? `<label class="er-full"><input type="checkbox" id="er-full" ${st.completely ? "checked" : ""}><span><b>Delete ${st.scope === "person" ? "these people" : st.scope === "group" ? "everyone in this group" : st.scope === "left" ? "everyone who left" : "all visitors"} completely</b><br>
      <span class="small">The person, their face scans and photos, attendance, sightings, gate passes, GPS / check-ins, messages, leave, visits, pick-ups and payments. Their name is also removed from logs and chats. External face devices remove them at the next sync.</span></span></label>` : "";
    el.innerHTML = full + `<div id="er-kinds-box" class="${forPeople && st.completely ? "hidden" : ""}">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-top:10px;gap:8px;flex-wrap:wrap"><span class="muted small">${forPeople ? "Or only some kinds of their data (they stay registered):" : "Choose the kinds of data:"}</span>
      <span><button type="button" class="btn small" id="er-all">Select all</button> <button type="button" class="btn small" id="er-none">None</button></span></div>
      <div class="er-kinds">${INFO.kinds.map((k) => { const off = st.scope !== "all" && !k.per_person; const on = st.kinds.includes(k.key) && !off;
        return `<label class="er-kind ${on ? "on" : ""} ${off ? "off" : ""}" title="${off ? "This kind is not tied to a person: choose Everyone to delete it" : ""}"><input type="checkbox" data-k="${k.key}" ${on ? "checked" : ""} ${off ? "disabled" : ""}>
          <span style="flex:1"><span style="display:flex;gap:6px"><span class="t">${k.icon} ${E(k.label)}</span><span class="n">${st.scope === "all" ? n0(k.count) : ""}</span></span><span class="d">${E(k.help)}</span></span></label>`; }).join("")}</div></div>`;
    const f = el.querySelector("#er-full");
    if (f) f.onchange = () => { st.completely = f.checked; clearSum(); drawWhat(); drawWhen(); };
    el.querySelectorAll("[data-k]").forEach((c) => (c.onchange = () => { st.kinds = c.checked ? [...new Set([...st.kinds, c.dataset.k])] : st.kinds.filter((x) => x !== c.dataset.k); c.closest(".er-kind").classList.toggle("on", c.checked); clearSum(); }));
    el.querySelector("#er-all").onclick = () => { st.kinds = INFO.kinds.filter((k) => st.scope === "all" || k.per_person).map((k) => k.key).filter((k) => k !== "audit"); clearSum(); drawWhat(); };
    el.querySelector("#er-none").onclick = () => { st.kinds = []; clearSum(); drawWhat(); };
  }

  /* ---------- step 3: when */
  function drawWhen() {
    const box = document.getElementById("er-whenbox");
    const hide = PEOPLE_SCOPES.includes(st.scope) && st.completely;
    box.classList.toggle("hidden", hide);
    const el = document.getElementById("er-when");
    el.innerHTML = `<div class="seg" id="er-mode"><button type="button" data-m="all" class="${st.mode === "all" ? "on" : ""}">All time</button><button type="button" data-m="older" class="${st.mode === "older" ? "on" : ""}">Older than…</button><button type="button" data-m="between" class="${st.mode === "between" ? "on" : ""}">Between dates</button></div>
      ${st.mode === "older" ? `<span>older than <input type="number" id="er-days" min="1" max="36500" value="${st.days}"> days</span>` : ""}
      ${st.mode === "between" ? `<span><input type="date" id="er-frm" value="${st.frm}"> to <input type="date" id="er-to" value="${st.to}"></span>` : ""}`;
    el.querySelectorAll("[data-m]").forEach((b) => (b.onclick = () => { st.mode = b.dataset.m; clearSum(); drawWhen(); }));
    const d = el.querySelector("#er-days"); if (d) d.oninput = () => { st.days = +d.value || 0; clearSum(); };
    const a = el.querySelector("#er-frm"), b = el.querySelector("#er-to");
    if (a) a.onchange = () => { st.frm = a.value; clearSum(); };
    if (b) b.onchange = () => { st.to = b.value; clearSum(); };
  }

  function body() {
    const forPeople = PEOPLE_SCOPES.includes(st.scope);
    return { scope: { type: st.scope, ids: st.ids, group: st.group }, kinds: forPeople && st.completely ? [] : st.kinds, completely: forPeople && st.completely,
      range: { mode: st.mode, days: st.days, frm: st.frm, to: st.to } };
  }
  const clearSum = () => { const s = document.getElementById("er-sum"); if (s) s.innerHTML = ""; };
  const LABEL = { events: "sightings", attendance: "attendance days", lesson_attendance: "lesson marks", rollcall_marks: "roll-call marks", exam_checks: "exam checks", passages: "gate passes",
    device_punches: "device scans", pickups: "pick-ups", geo_stamps: "saved places of records", geo_fixes: "GPS readings", shift_sessions: "live-location sessions", checkins: "phone check-ins",
    messages: "messages", ig_messages: "Instagram messages", assistant_log: "WhatsApp assistant questions", aide_chats: "Ask AuraScan questions", aide_actions: "prepared actions", visits: "visits",
    leave_requests: "leave requests", payments: "payments", faces: "face scans", audit: "audit lines", people: "people", checkin_links: "check-in links", exam_candidates: "exam seats",
    pickup_auth: "pick-up permissions", pickup_codes: "pick-up codes", device_users: "device user links", device_cmds: "device commands" };
  const lab = (t) => LABEL[t] || t.replace(/_/g, " ");

  async function preview() {
    const sum = document.getElementById("er-sum");
    if (st.scope === "person" && !st.ids.length) return say("Choose at least one person", "err");
    if (st.scope === "group" && !st.group) return say("Choose a group", "err");
    sum.innerHTML = `<div class="spinner"></div>`;
    let r;
    try { r = await api("/api/erase/preview", { method: "POST", body: body() }); } catch (e) { sum.innerHTML = `<div class="callout bad" style="margin-top:12px">${E(e.message)}</div>`; return; }
    const lines = [];
    Object.values(r.counts).forEach((m) => Object.entries(m).forEach(([t, n]) => { if (n) lines.push([lab(t), n]); }));
    const merged = {}; lines.forEach(([l, n]) => (merged[l] = (merged[l] || 0) + n));
    if (!r.rows && !r.files && !Object.keys(merged).length) { sum.innerHTML = `<div class="callout ok" style="margin-top:12px">Nothing matches. Nothing would be deleted.</div>`; return; }
    sum.innerHTML = `<div class="er-sum"><h3>This will delete ${n0(r.rows)} record${r.rows === 1 ? "" : "s"}${r.files ? ` and ${n0(r.files)} photo file${r.files === 1 ? "" : "s"}` : ""}</h3>
        <div class="small">${E(r.what)}</div>
        ${r.names && r.names.length ? `<div style="margin-top:6px"><b>People:</b> ${r.names.map(E).join(", ")}${r.people > r.names.length ? ` and ${n0(r.people - r.names.length)} more` : ""}</div>` : ""}
        <ul>${Object.entries(merged).sort((a, b) => b[1] - a[1]).map(([l, n]) => `<li>${n0(n)} ${E(l)}</li>`).join("")}</ul></div>
      <div class="er-go">
        <label class="er-undo full"><input type="checkbox" id="er-undo" ${st.undo ? "checked" : ""}><span><b>Keep an undo copy for ${INFO.undo_days} days</b><br><span class="muted small">If this was a mistake you can bring everything back from the history below. After ${INFO.undo_days} days the copy is destroyed for good. Untick to delete permanently right now.</span></span></label>
        <label><span>Your admin password</span><input type="password" id="er-pw" autocomplete="current-password"></label>
        <label><span>Type <b>DELETE</b> to confirm</span><input id="er-cf" autocomplete="off" placeholder="DELETE" autocapitalize="characters"></label>
        <button class="btn er-btn full" id="er-go" disabled>🗑️ Delete ${n0(r.rows)} record${r.rows === 1 ? "" : "s"} now</button></div>`;
    const pw = sum.querySelector("#er-pw"), cf = sum.querySelector("#er-cf"), go = sum.querySelector("#er-go"), un = sum.querySelector("#er-undo");
    const upd = () => { go.disabled = !(pw.value && cf.value.trim().toUpperCase() === "DELETE"); go.textContent = `🗑️ Delete ${n0(r.rows)} record${r.rows === 1 ? "" : "s"} ${un.checked ? "now (undo kept " + INFO.undo_days + " days)" : "PERMANENTLY"}`; };
    pw.oninput = upd; cf.oninput = upd; un.onchange = () => { st.undo = un.checked; upd(); }; upd();
    go.onclick = async () => {
      go.disabled = true; go.textContent = "Deleting…";
      try {
        const x = await api("/api/erase/run", { method: "POST", body: { ...body(), password: pw.value, confirm: cf.value, undo: un.checked } });
        say(`Deleted ${n0(x.rows)} records${x.files ? " and " + n0(x.files) + " files" : ""}${x.undo_id ? ". Undo is possible for " + INFO.undo_days + " days" : ""}`, "ok");
        PEOPLE = null; try { if (typeof PEOPLE_CACHE !== "undefined") PEOPLE_CACHE = null; } catch {}
        st.ids = []; st.names = {};
        page(document.getElementById("main"));
      } catch (e) { say(e.message, "err"); upd(); }
    };
    sum.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  /* ---------- history + undo */
  async function drawHistory() {
    const el = document.getElementById("er-hist"); if (!el) return;
    let h; try { h = await api("/api/erase/history"); } catch (e) { el.textContent = e.message; return; }
    if (!h.length) { el.innerHTML = `<div class="empty">Nothing deleted here yet.</div>`; return; }
    const stc = (s) => s === "undo kept" ? "u" : s === "undone" ? "b" : "p";
    el.innerHTML = `<div class="table-wrap"><table class="er-hist"><thead><tr><th>When</th><th>What</th><th>Records</th><th>Status</th><th></th></tr></thead><tbody>${h.map((r) => `<tr>
      <td style="white-space:nowrap">${E(r.ts.slice(0, 16))}<br><span class="muted">${E(r.username)}</span></td><td>${E(r.what)}</td><td>${n0(r.rows)}${r.files ? `<br><span class="muted">${n0(r.files)} files</span>` : ""}</td>
      <td><span class="er-st ${stc(r.status)}">${E(r.status === "undo kept" ? "undo until " + (r.undo_until || "").slice(0, 10) : r.status)}</span></td>
      <td style="text-align:right;white-space:nowrap">${r.can_undo ? `<button class="btn small" data-undo="${E(r.undo_id)}">↩️ Undo</button> <button class="btn small danger" data-kill="${E(r.undo_id)}" title="Destroy the undo copy now">Destroy copy</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`;
    el.querySelectorAll("[data-undo]").forEach((b) => (b.onclick = async () => {
      const pw = prompt("Bring this data back?\n\nType your admin password:"); if (!pw) return;
      b.disabled = true;
      try { const r = await api(`/api/erase/undo/${encodeURIComponent(b.dataset.undo)}/restore`, { method: "POST", body: { password: pw } }); say(`Brought back ${n0(r.rows)} records${r.files ? " and " + n0(r.files) + " files" : ""}`, "ok"); PEOPLE = null; try { PEOPLE_CACHE = null; } catch {} page(document.getElementById("main")); }
      catch (e) { say(e.message, "err"); b.disabled = false; }
    }));
    el.querySelectorAll("[data-kill]").forEach((b) => (b.onclick = async () => {
      const pw = prompt("Destroy the undo copy now? After this the data can never come back.\n\nType your admin password:"); if (!pw) return;
      try { await api(`/api/erase/undo/${encodeURIComponent(b.dataset.kill)}/destroy`, { method: "POST", body: { password: pw } }); say("Undo copy destroyed", "ok"); drawHistory(); }
      catch (e) { say(e.message, "err"); }
    }));
  }

  /* ---------- backups notice */
  function drawBackups() {
    const el = document.getElementById("er-bk"); if (!el) return;
    el.innerHTML = `<div class="er-h">💾 Old copies of the data</div>
      <div class="small" style="line-height:1.55">Deleting here removes the data from AuraScan itself. Copies made <b>before</b> a delete still hold the old data:
      <ul style="margin:6px 0;padding-left:18px"><li><b>${n0(INFO.backups)}</b> backup file${INFO.backups === 1 ? "" : "s"} in AuraScan's backups folder${INFO.backups ? ` (newest: ${E(INFO.backup_names[INFO.backup_names.length - 1] || "")})` : ""}.</li>
      <li>Backups you downloaded or copied to a USB stick, the cloud or GitHub. If you save AuraScan to GitHub with the <code>data</code> folder, old versions stay in GitHub's history.</li></ul></div>
      ${INFO.backups ? `<button class="btn danger" id="er-bkdel">Delete all ${n0(INFO.backups)} backup file${INFO.backups === 1 ? "" : "s"}</button>` : ""}`;
    const b = el.querySelector("#er-bkdel");
    if (b) b.onclick = async () => {
      const pw = prompt(`Delete all ${INFO.backups} backup files? You will not be able to restore from them.\n\nType your admin password:`); if (!pw) return;
      try { const r = await api("/api/erase/backups/delete", { method: "POST", body: { password: pw } }); say(`Deleted ${r.deleted} backup files`, "ok"); INFO = await api("/api/erase/info"); drawBackups(); }
      catch (e) { say(e.message, "err"); }
    };
  }

  /* ---------- wipe everything */
  function drawWipe() {
    const el = document.getElementById("er-wipe"); if (!el) return;
    el.innerHTML = `<div class="small" style="line-height:1.55">Deletes <b>all people, face scans, photos and records</b> (attendance, sightings, GPS, check-ins, messages, chats, the audit log…).
      <b>Kept:</b> the program, the licence, admin and staff logins, settings and branding.</div>
      <div style="display:grid;gap:8px;margin-top:10px">
        <label class="er-undo"><input type="checkbox" id="wp-setup"><span><b>Also delete the setup</b><br><span class="muted small">Cameras, check-points, doors, face devices, tablets, places, shifts, lessons, exams, holidays.</span></span></label>
        <label class="er-undo"><input type="checkbox" id="wp-bk"><span><b>Also delete the backup files</b> (${n0(INFO.backups)})<br><span class="muted small">Otherwise the old data can still be restored from them.</span></span></label>
      </div>
      <button class="btn" id="wp-prev" style="margin-top:12px;font-weight:800">🔍 Show what will be deleted</button><div id="wp-sum"></div>`;
    const prev = async () => {
      const sum = el.querySelector("#wp-sum"); sum.innerHTML = `<div class="spinner"></div>`;
      const opt = { include_setup: el.querySelector("#wp-setup").checked, include_backups: el.querySelector("#wp-bk").checked };
      let r; try { r = await api("/api/erase/wipe/preview", { method: "POST", body: opt }); } catch (e) { sum.innerHTML = `<div class="callout bad">${E(e.message)}</div>`; return; }
      const top = Object.entries(r.tables).filter(([, n]) => n).sort((a, b) => b[1] - a[1]).slice(0, 10);
      sum.innerHTML = `<div class="er-sum"><h3>Everything: ${n0(r.rows)} records and ${n0(r.files)} files</h3><ul>${top.map(([t, n]) => `<li>${n0(n)} ${E(lab(t))}</li>`).join("")}</ul><div class="small" style="margin-top:6px"><b>Kept:</b> ${r.kept.map(E).join(" · ")}</div></div>
        <div class="er-go">
          <label class="er-undo full"><input type="checkbox" id="wp-undo" checked><span><b>Keep an undo copy for ${INFO.undo_days} days</b><br><span class="muted small">Untick to destroy everything permanently right now.</span></span></label>
          <label><span>Your admin password</span><input type="password" id="wp-pw" autocomplete="current-password"></label>
          <label><span>Type <b>DELETE EVERYTHING</b></span><input id="wp-cf" autocomplete="off" placeholder="DELETE EVERYTHING" autocapitalize="characters"></label>
          <button class="btn er-btn full" id="wp-go" disabled>⚠️ Wipe everything</button></div>`;
      const pw = sum.querySelector("#wp-pw"), cf = sum.querySelector("#wp-cf"), go = sum.querySelector("#wp-go"), un = sum.querySelector("#wp-undo");
      const upd = () => { go.disabled = !(pw.value && cf.value.trim().toUpperCase() === "DELETE EVERYTHING"); go.textContent = un.checked ? `⚠️ Wipe everything (undo kept ${INFO.undo_days} days)` : "⚠️ Wipe everything PERMANENTLY"; };
      pw.oninput = upd; cf.oninput = upd; un.onchange = upd; upd();
      go.onclick = async () => {
        if (!confirm("Last check: wipe ALL people and records now?")) return;
        go.disabled = true; go.textContent = "Wiping…";
        try {
          const x = await api("/api/erase/wipe", { method: "POST", body: { ...opt, password: pw.value, confirm: cf.value, undo: un.checked } });
          say(`Wiped ${n0(x.rows)} records and ${n0(x.files)} files${x.undo_id ? ". Undo is possible for " + INFO.undo_days + " days" : ""}`, "ok");
          PEOPLE = null; try { PEOPLE_CACHE = null; } catch {}
          page(document.getElementById("main"));
        } catch (e) { say(e.message, "err"); upd(); }
      };
    };
    el.querySelector("#wp-prev").onclick = prev;
    el.querySelector("#wp-setup").onchange = () => { el.querySelector("#wp-sum").innerHTML = ""; };
    el.querySelector("#wp-bk").onchange = () => { el.querySelector("#wp-sum").innerHTML = ""; };
  }

  /* ---------- register the page; the menu item shows for admins only */
  function hook() {
    if (typeof pages === "undefined") return setTimeout(hook, 200);
    pages.erase = page;
    const tick = () => {
      const a = document.querySelector('#nav a[data-page="erase"]');
      if (a) a.style.display = (typeof S !== "undefined" && S.user && S.user.role === "admin") ? "" : "none";
    };
    tick(); setInterval(tick, 800);
    window.addEventListener("hashchange", tick);
  }
  hook();
  window.AuraErase = { open: (pid) => { location.hash = "erase" + (pid ? "?person=" + pid : ""); } };
})();
