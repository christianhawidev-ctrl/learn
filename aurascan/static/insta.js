/* AuraScan 3.2: Instagram Assistant page (Inbox, Public answers, Set-up, Try it).
   Loaded after app.js, plus.js and plus3.js; reuses their helpers. All top-level names start with "ig". */
"use strict";
(() => {
  const st = document.createElement("style");
  st.textContent = `
  .ig-wrap{display:grid;grid-template-columns:minmax(260px,340px) 1fr;gap:16px;align-items:start}
  .ig-wrap>*{min-width:0}
  @media (max-width:860px){.ig-wrap{grid-template-columns:minmax(0,1fr)}}
  .ig-list{max-height:68vh;overflow:auto;padding:6px}
  .ig-item{display:flex;gap:10px;align-items:center;padding:10px;border-radius:12px;cursor:pointer;border:1px solid transparent}
  .ig-item:hover{background:var(--soft-gray)} .ig-item.on{background:var(--soft-indigo);border-color:var(--ring)}
  .ig-av{width:38px;height:38px;border-radius:50%;flex-shrink:0;display:flex;align-items:center;justify-content:center;color:#fff;font-weight:750;
    background:linear-gradient(45deg,#f9ce34,#ee2a7b 55%,#6228d7)}
  .ig-thread{display:flex;flex-direction:column;gap:8px;max-height:52vh;overflow:auto;padding:4px 2px 10px}
  .ig-b{max-width:78%;padding:9px 12px;border-radius:16px;line-height:1.4;white-space:pre-wrap;word-break:break-word;font-size:14px}
  .ig-in{align-self:flex-start;background:var(--soft-gray);border-bottom-left-radius:5px}
  .ig-out{align-self:flex-end;background:var(--soft-indigo);border-bottom-right-radius:5px}
  .ig-out.fail{background:var(--soft-red)}
  .ig-meta{font-size:11px;color:var(--muted);margin-top:3px}
  .ig-dot{width:9px;height:9px;border-radius:50%;background:#ee2a7b;flex-shrink:0}
  .ig-faq{display:grid;grid-template-columns:1fr 1.4fr 1.4fr auto;gap:8px;align-items:start;margin-bottom:8px}
  @media (max-width:860px){.ig-faq{grid-template-columns:1fr}}
  .ig-faq textarea{min-height:64px}
  .ig-steps li{margin-bottom:8px;line-height:1.55}`;
  document.head.appendChild(st);
})();

const IG_ICON = `<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r=".6" fill="currentColor"/></svg>`;
const igWho = { parent: ["b-green", "Parent"], self: ["b-blue", "Staff / learner"], admin: ["b-indigo", "Admin"], "": ["b-gray", "Public"] };
const igName = (c) => (c.username ? "@" + c.username : c.name || "Instagram user");
const igCopy = (t) => `<div style="display:flex;gap:6px;align-items:center;margin:4px 0"><code style="flex:1;overflow:auto;white-space:nowrap;padding:6px 8px;border-radius:8px;background:var(--soft-gray);font-size:12px">${esc(t)}</code><button class="btn small ghost" data-igcopy="${esc(t)}">Copy</button></div>`;
const igBindCopy = (el) => $$("[data-igcopy]", el).forEach((b) => (b.onclick = () => { navigator.clipboard?.writeText(b.dataset.igcopy); toast("Copied", "ok"); }));

async function pageInstagram(el) {
  if (!isStaff()) { el.innerHTML = head("Instagram Assistant", "") + `<div class="card empty">Only staff can open the Instagram inbox.</div>`; return; }
  const tabs = [["inbox", "💬 Inbox"], ["answers", "📝 Public answers"]].concat(isAdmin() ? [["setup", "⚙ Set-up"], ["try", "🧪 Try it"]] : []);
  el.innerHTML = head("Instagram Assistant", "Answers your Instagram DMs: linked parents and staff get the same answers as on WhatsApp, the public gets your own answers (fees, admission, hours). Nobody who is not linked ever gets personal information.") +
    tabsBar(tabs, curTab("inbox")) + `<div id="ptab"></div>`;
  v3tabs("instagram", [["inbox"]], curTab("inbox"), { inbox: igInbox, answers: igAnswers, setup: isAdmin() ? igSetup : igInbox, try: isAdmin() ? igTry : igInbox });
}

/* ------------------------------------------------------------------ Inbox */
async function igInbox(el) {
  let info = null;
  if (isAdmin()) { try { info = await api("/api/instagram/info"); } catch { info = null; } }
  const st = { q: "", show: "", cur: null };
  el.innerHTML = (info && (!info.connected || !info.on) ? `<div class="callout warn" style="margin-bottom:14px">${!info.connected ? "Instagram is not connected yet." : "The assistant is switched off."} Open <b>Set-up</b> to ${!info.connected ? "connect your Instagram account" : "switch it on"}.</div>` : "") + `
  <div class="ig-wrap">
    <div class="card" style="padding:12px"><div style="display:flex;gap:8px;margin-bottom:8px"><input id="ig-q" placeholder="Search name, @username or phone" style="flex:1">
      <select id="ig-show" style="width:auto"><option value="">All</option><option value="unread">Unread</option><option value="linked">Linked</option><option value="public">Public</option></select></div>
      <div id="ig-list" class="ig-list"><div class="spinner"></div></div></div>
    <div class="card" id="ig-chat"><div class="empty">${IG_ICON}<div style="margin-top:8px">Choose a conversation.</div><div class="small muted" style="margin-top:6px">People appear here after they send your Instagram account a message.</div></div></div>
  </div>`;
  const list = async () => {
    const box = $("#ig-list", el); if (!box) return;
    const rows = await api(`/api/instagram/contacts?q=${encodeURIComponent(st.q)}&show=${st.show}`);
    if (!box.isConnected) return;
    box.innerHTML = rows.length ? rows.map((c) => { const w = igWho[c.linked_as || ""] || igWho[""]; return `<div class="ig-item ${st.cur === c.id ? "on" : ""}" data-igc="${c.id}">
      <div class="ig-av">${esc((c.username || c.name || "?").slice(0, 1).toUpperCase())}</div>
      <div style="flex:1;min-width:0"><div style="display:flex;gap:6px;align-items:center"><b style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(igName(c))}</b>${c.blocked ? `<span class="badge b-red">Blocked</span>` : ""}</div>
        <div class="small muted" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.last_text || "")}</div>
        <div style="margin-top:3px"><span class="badge ${w[0]}">${w[1]}</span> ${c.window_open ? `<span class="small muted">· open ${c.window_left_h} h</span>` : ""}</div></div>
      ${c.unread ? `<span class="ig-dot" title="unread"></span>` : ""}</div>`; }).join("") : `<div class="empty">No conversations${st.q || st.show ? " match" : " yet"}.</div>`;
    $$("[data-igc]", box).forEach((d) => (d.onclick = () => { st.cur = +d.dataset.igc; $$(".ig-item", box).forEach((x) => x.classList.toggle("on", x === d)); d.querySelector(".ig-dot")?.remove(); igOpen(el, st.cur, list); }));
  };
  let t = null;
  $("#ig-q", el).oninput = (e) => { clearTimeout(t); t = setTimeout(() => { st.q = e.target.value.trim(); list(); }, 250); };
  $("#ig-show", el).onchange = (e) => { st.show = e.target.value; list(); };
  await list();
  const tick = () => later(async () => { if (!onPage("instagram") || !$("#ig-list", el)) return; try { await list(); if (st.cur && !$("#ig-reply-text", el)?.value) await igOpen(el, st.cur, list, true); } catch {} tick(); }, 15000);
  tick();
}

async function igOpen(el, cid, relist, quiet) {
  const box = $("#ig-chat", el); if (!box) return;
  if (!quiet) box.innerHTML = `<div class="spinner"></div>`;
  const d = await api(`/api/instagram/contacts/${cid}`);
  if (!box.isConnected) return;
  const c = d.contact, w = igWho[c.linked_as || ""] || igWho[""];
  box.innerHTML = `<div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:10px">
      <div class="ig-av" style="width:46px;height:46px">${esc((c.username || c.name || "?").slice(0, 1).toUpperCase())}</div>
      <div style="flex:1;min-width:180px"><h2 style="margin:0">${esc(igName(c))}</h2><div class="small muted">${esc(c.name || "")}${c.phone ? ` · linked to ${esc(c.phone)}${(c.linked_people || []).length ? " (" + esc(c.linked_people.join(", ")) + ")" : ""} · ${esc(c.link_method === "code" ? "by code" : "by " + (c.linked_by || "admin"))}` : ""}</div>
        <div style="margin-top:4px"><span class="badge ${w[0]}">${w[1]}</span> ${c.window_open ? `<span class="badge b-green">Can reply: ${c.window_left_h} h left</span>` : `<span class="badge b-gray">24-hour window closed</span>`}</div></div>
      ${isAdmin() ? `<div style="display:flex;gap:6px;flex-wrap:wrap">${c.phone ? `<button class="btn small" id="ig-unlink">Unlink</button>` : `<button class="btn small primary" id="ig-link">Link to a person</button>`}
        <button class="btn small ghost" id="ig-block">${c.blocked ? "Unblock" : "Block"}</button><button class="btn small danger" id="ig-erase" title="Erase this conversation from AuraScan">Erase</button></div>` : ""}</div>
    <div class="ig-thread" id="ig-thread">${d.messages.length ? d.messages.map((m) => `<div class="ig-b ${m.dir === "in" ? "ig-in" : "ig-out"} ${m.status === "failed" ? "fail" : ""}">${esc(m.text)}
      <div class="ig-meta">${esc(m.ts.slice(5, 16).replace("T", " "))}${m.dir === "out" ? " · " + esc(m.by === "assistant" ? "🤖 assistant" : m.by === "alert" ? "🔔 alert" : "👤 " + m.by) : ""}${m.status === "failed" ? " · not sent: " + esc(m.error) : ""}</div></div>`).join("") : `<div class="empty">No messages kept.</div>`}</div>
    ${isStaff() ? `<form id="ig-reply" style="display:flex;gap:8px;margin-top:8px"><input id="ig-reply-text" placeholder="${c.window_open ? "Write a reply…" : "Instagram only allows replies within 24 hours of their last message"}" ${c.window_open ? "" : "disabled"} style="flex:1" maxlength="2000"><button class="btn primary" ${c.window_open ? "" : "disabled"}>Send</button></form>` : ""}`;
  const th = $("#ig-thread", box); th.scrollTop = th.scrollHeight;
  if ($("#ig-reply", box)) $("#ig-reply", box).onsubmit = async (e) => { e.preventDefault(); const t = $("#ig-reply-text", box).value.trim(); if (!t) return; try { await api(`/api/instagram/contacts/${cid}/reply`, { method: "POST", body: { text: t } }); toast("Sent", "ok"); igOpen(el, cid, relist); } catch (x) { toast(x.message, "err"); } };
  const act = async (fn, msg) => { try { await fn(); toast(msg, "ok"); relist(); igOpen(el, cid, relist); } catch (x) { toast(x.message, "err"); } };
  if ($("#ig-unlink", box)) $("#ig-unlink", box).onclick = () => confirm("Unlink? This account will no longer get personal information.") && act(() => api(`/api/instagram/contacts/${cid}/link`, { method: "DELETE" }), "Unlinked");
  if ($("#ig-block", box)) $("#ig-block", box).onclick = () => act(() => api(`/api/instagram/contacts/${cid}/block`, { method: "POST", body: { blocked: !c.blocked } }), c.blocked ? "Unblocked" : "Blocked: the assistant will not answer this account");
  if ($("#ig-erase", box)) $("#ig-erase", box).onclick = async () => { if (!confirm("Erase this conversation and contact from AuraScan? (It stays on Instagram.)")) return; try { await api(`/api/instagram/contacts/${cid}`, { method: "DELETE" }); toast("Erased", "ok"); box.innerHTML = `<div class="empty">Erased.</div>`; relist(); } catch (x) { toast(x.message, "err"); } };
  if ($("#ig-link", box)) $("#ig-link", box).onclick = () => igLinkModal(c, () => { relist(); igOpen(el, cid, relist); });
}

async function igLinkModal(c, done) {
  const ppl = await peopleList();
  const close = openModal(`<div class="modal-head"><h2>Link ${esc(igName(c))}</h2><button class="x" data-close>✕</button></div>
    <p class="small muted">Only link an account after you are sure who it belongs to (for example they told you at the office, or called from their saved number). The account then gets the same answers as that phone gets on WhatsApp.</p>
    <form id="igl" class="form-grid"><label class="full">Person${personPicker("pid", ppl)}</label>
      <label class="full">This Instagram account belongs to<select name="as"><option value="guardian">their parent / guardian (parent phone)</option><option value="guardian2">their second parent / guardian</option><option value="self">the person themselves (their own phone)</option></select></label>
      <div class="full small muted" style="text-align:center">or</div>
      <label class="full">An admin number (from WhatsApp Assistant → Admin numbers)<input name="phone" placeholder="07…"></label>
      <div class="full" style="display:flex;justify-content:flex-end;gap:8px"><button type="button" class="btn ghost" data-close>Cancel</button><button class="btn primary">Link</button></div></form>`);
  const f = $("#igl"); const pick = bindPicker(f, "pid", ppl);
  f.onsubmit = async (e) => { e.preventDefault(); pick(); const body = f.phone.value.trim() ? { phone: f.phone.value.trim() } : { person_id: +f.pid.value || 0, as: f.as.value };
    if (!body.phone && !body.person_id) return toast("Choose a person or type an admin number", "err");
    try { const r = await api(`/api/instagram/contacts/${c.id}/link`, { method: "POST", body }); toast(`Linked as ${r.linked_as}${r.people.length ? ": " + r.people.join(", ") : ""}`, "ok"); close(); done(); } catch (x) { toast(x.message, "err"); } };
}

/* ------------------------------------------------------------------ Public answers */
async function igAnswers(el) {
  const d = await api("/api/instagram/faq");
  const ro = !isAdmin();
  const row = (r = {}) => `<div class="ig-faq" data-igrow><label>Words people use<input name="keys" value="${esc(r.keys || "")}" placeholder="fees, karo, school fees" ${ro ? "disabled" : ""}></label>
    <label>Answer (English)<textarea name="en" ${ro ? "disabled" : ""}>${esc(r.en || "")}</textarea></label><label>Jibu (Kiswahili)<textarea name="sw" ${ro ? "disabled" : ""}>${esc(r.sw || "")}</textarea></label>
    ${ro ? "" : `<button type="button" class="btn small danger" data-igdel style="margin-top:22px">✕</button>`}</div>`;
  el.innerHTML = `<div class="card"><h2 style="margin-top:0">Answers for the public</h2>
    <p class="small muted">Anyone who sends a DM gets these answers, so <b>never put personal information here</b>. When a message contains one of the words, AuraScan replies with your answer (in Kiswahili when they write in Kiswahili and you filled it). Rows with no answer are not used.</p>
    <form id="igfaq"><div id="igrows">${(d.faq.length ? d.faq : [{}]).map(row).join("")}</div>
      ${ro ? "" : `<button type="button" class="btn ghost small" id="igadd">+ Add answer</button>`}
      <h3>Welcome message</h3><p class="small muted">Sent once (at most every 12 hours) to new people whose message has no matching answer. Leave blank to use:</p>
      <div class="callout" style="margin-bottom:8px;font-size:13px">${esc(d.default_welcome)}</div>
      <textarea name="welcome" placeholder="(optional) your own welcome" ${ro ? "disabled" : ""}>${esc(d.welcome)}</textarea>
      ${ro ? "" : `<div style="display:flex;justify-content:flex-end;margin-top:10px"><button class="btn primary">Save answers</button></div>`}</form></div>`;
  if (ro) return;
  const bindDel = () => $$("[data-igdel]", el).forEach((b) => (b.onclick = () => b.closest("[data-igrow]").remove()));
  bindDel();
  $("#igadd", el).onclick = () => { $("#igrows", el).insertAdjacentHTML("beforeend", row()); bindDel(); };
  $("#igfaq", el).onsubmit = async (e) => { e.preventDefault();
    const faq = $$("[data-igrow]", el).map((r) => ({ keys: r.querySelector("[name=keys]").value, en: r.querySelector("[name=en]").value, sw: r.querySelector("[name=sw]").value }));
    try { const r = await api("/api/instagram/faq", { method: "PUT", body: { faq, welcome: e.target.welcome.value } }); toast(`Saved ${r.count} answer(s)`, "ok"); igAnswers(el); } catch (x) { toast(x.message, "err"); } };
}

/* ------------------------------------------------------------------ Set-up */
async function igSetup(el) {
  const i = await api("/api/instagram/info"); const s = S.settings;
  const sw = (name, on, label, hint = "") => `<div class="full"><label class="switch"><input type="checkbox" name="${name}" ${on ? "checked" : ""}><i></i>${label}</label>${hint ? `<div class="small muted" style="margin:2px 0 0 52px;line-height:1.45">${hint}</div>` : ""}</div>`;
  el.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(340px,1fr))">
  <div class="card"><h2 style="margin-top:0">${IG_ICON} Connection</h2>
    <div class="kv-list"><span>Status</span><b>${i.connected ? `<span class="badge b-green">Connected${i.username ? " · @" + esc(i.username) : ""}</span>` : `<span class="badge b-gray">Not connected</span>`} ${i.on ? `<span class="badge b-green">Answering</span>` : `<span class="badge b-amber">Switched off</span>`}</b>
      <span>Webhook security</span><b>${i.has_secret ? "✓ App secret saved: only Meta can send messages here" : `<span style="color:var(--amber-ink)">Add your app secret below</span>`}</b>
      <span>Token</span><b>${i.token_age_days == null ? "-" : `saved ${i.token_age_days} day(s) ago · AuraScan renews it every week`}</b>
      <span>Link codes go by</span><b>${i.code_channel ? esc(i.code_channel.toUpperCase()) : `<span style="color:var(--amber-ink)">no SMS/WhatsApp set up (SMS & WhatsApp page): only admins can link</span>`}</b>
      <span>People</span><b>${i.contacts} conversations · ${i.linked} linked · ${i.alerts_sent} alerts sent by DM</b></div>
    <form id="igc" class="form-grid" style="margin-top:12px"><label class="full">Instagram access token<input name="token" type="password" autocomplete="off" placeholder="${i.connected ? "(saved: paste a new one to replace it)" : "IGAA…"}"></label>
      <label class="full">Meta app secret<input name="app_secret" type="password" autocomplete="off" placeholder="${i.has_secret ? "(saved)" : "from App settings → Basic"}"></label>
      <div class="full" style="display:flex;gap:8px;justify-content:flex-end">${i.connected ? `<button type="button" class="btn ghost" id="igdis">Disconnect</button>` : ""}<button class="btn primary">${i.connected ? "Save & check again" : "Connect"}</button></div></form>
    <h3>Paste these in Meta (Instagram → Webhooks)</h3>
    <div class="small muted">Callback URL</div>${igCopy(i.webhook)}<div class="small muted">Verify token</div>${igCopy(i.verify_token)}
    ${i.public_url_set ? "" : `<div class="callout warn small" style="margin-top:8px">Set <b>This AuraScan's internet address</b> on the WhatsApp Assistant page first (your Cloudflare link), so Instagram can reach AuraScan.</div>`}</div>
  <div class="card"><h2 style="margin-top:0">What the assistant does</h2><form id="igo" class="form-grid">
    ${sw("on", s.ig_on === "1", "Answer Instagram DMs")}
    ${sw("pub", s.ig_public === "1", "Answer the public with my Public answers", "Fees, admission, hours… never personal information.")}
    ${sw("self", s.ig_self_link === "1", "Parents & staff may link themselves", "They DM “LINK 0712…”, a 6-digit code goes by SMS/WhatsApp to the phone already saved in AuraScan, they DM it back.")}
    ${sw("alerts", s.ig_alerts === "1", "Also send alerts by Instagram DM", "Arrival, late, absent, pick-up… to linked parents who messaged in the last 24 hours (Instagram's rule). SMS/WhatsApp still go as usual.")}
    ${sw("admins", s.ig_admins === "1", "Linked admin numbers may ask about everyone", "summary · absent Grade 7 · late · hatari, like on WhatsApp.")}
    <label>Delete DMs from AuraScan after (days)<input type="number" name="keep" min="7" max="3650" value="${esc(s.ig_keep_days || "90")}"></label>
    <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Save</button></div></form></div></div>
  <div class="card" style="margin-top:16px"><h2 style="margin-top:0">Step-by-step: connect Instagram (about 20 minutes, once)</h2><ol class="ig-steps">
    <li>In the Instagram app: <b>Settings → Account type and tools → Switch to professional account</b> (Business). Then <b>Settings → Messages and story replies → Message controls → Connected tools → Allow access to messages</b>: ON.</li>
    <li>On a computer open <b>developers.facebook.com</b> → <b>My Apps → Create app</b> → type <b>Business</b> → add the product <b>Instagram</b> → choose <b>API setup with Instagram login</b>.</li>
    <li>Under <b>Generate access tokens</b> press <b>Add account</b> and sign in with your school's / firm's Instagram. Press <b>Generate token</b>, copy it and paste it above in <b>Instagram access token</b>.</li>
    <li>In <b>App settings → Basic</b> press <b>Show</b> next to <b>App secret</b>, copy it into <b>Meta app secret</b> above, then press <b>Connect</b>. You should see “Connected · @youraccount”.</li>
    <li>Back in the Instagram product: <b>Configure webhooks</b> → paste the <b>Callback URL</b> and <b>Verify token</b> from this page → <b>Verify and save</b>. Then subscribe to the field <b>messages</b>.</li>
    <li>Switch on <b>Answer Instagram DMs</b> above, fill <b>Public answers</b>, and send your account a DM from another Instagram account to test.</li>
    <li>Works at once for accounts with a role on your Meta app (you, your staff). For <b>all parents and the public</b>, ask Meta for <b>Advanced access</b> to <i>instagram_business_manage_messages</i> (App Review: show this page and a short screen video). Until then, use <b>Try it</b>.</li></ol>
    <p class="small muted">AuraScan never posts on your Instagram and never uses pictures sent by DM. It only reads DMs sent to your account and answers them.</p></div>`;
  igBindCopy(el);
  $("#igc", el).onsubmit = async (e) => { e.preventDefault(); const b = formObj(e.target); if (!i.connected && !b.token) return toast("Paste the access token", "err");
    try { const r = await api("/api/instagram/connect", { method: "POST", body: b }); toast(`Connected: @${r.username}${r.subscribed ? "" : " (turn on webhooks in Meta: " + (r.subscribe_error || "not subscribed") + ")"}`, "ok"); S.settings = await api("/api/settings"); igSetup(el); } catch (x) { toast(x.message, "err"); } };
  if ($("#igdis", el)) $("#igdis", el).onclick = async () => { if (!confirm("Disconnect Instagram? The assistant stops answering.")) return; await api("/api/instagram/disconnect", { method: "POST" }); S.settings = await api("/api/settings"); igSetup(el); };
  $("#igo", el).onsubmit = (e) => { e.preventDefault(); const f = e.target;
    saveSet({ ig_on: f.on.checked ? "1" : "0", ig_public: f.pub.checked ? "1" : "0", ig_self_link: f.self.checked ? "1" : "0", ig_alerts: f.alerts.checked ? "1" : "0", ig_admins: f.admins.checked ? "1" : "0", ig_keep_days: String(f.keep.value || 90) })
      .then(() => igSetup(el)).catch((x) => toast(x.message, "err")); };
}

/* ------------------------------------------------------------------ Try it */
async function igTry(el) {
  el.innerHTML = `<div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(320px,1fr))"><div class="card"><h2 style="margin-top:0">Try it (nothing is sent)</h2>
    <form id="igt" class="form-grid"><label class="full">Pretend to be<select name="who"><option value="">a member of the public (not linked)</option><option value="phone">a linked account with this phone…</option></select></label>
      <label class="full" id="igt-ph" style="display:none">Phone (parent, staff or admin number)<input name="phone" placeholder="0712…"></label>
      <label class="full">Message<input name="text" value="How much are the fees?" required></label>
      <div class="full" style="display:flex;justify-content:flex-end"><button class="btn primary">Ask</button></div></form><div id="igt-out"></div></div>
    <div class="card"><h2 style="margin-top:0">Things to try</h2><div class="msgs small">
      <div><b>Public:</b> hello · fees · karo ni ngapi? · admission · Is Achieng in school? (refused: not linked) · LINK 0712345678</div>
      <div><b>Parent:</b> Is Achieng in school? · attendance this week · Achieng yuko shule?</div>
      <div><b>Admin:</b> summary · absent Grade 7 · late · where is Kamau · hatari · muhtasari</div>
      <div><b>Anyone linked:</b> STOP (unlinks)</div></div></div></div>`;
  const f = $("#igt", el);
  f.who.onchange = () => ($("#igt-ph", el).style.display = f.who.value ? "" : "none");
  f.onsubmit = async (e) => { e.preventDefault();
    try { const r = await api("/api/instagram/test", { method: "POST", body: { text: f.text.value, phone: f.who.value ? f.phone.value : "" } });
      $("#igt-out", el).innerHTML = `<div class="card" style="background:var(--soft-indigo);margin-top:10px"><div class="small muted">Treated as: ${esc(r.who)}</div><div style="white-space:pre-wrap">${esc(r.reply)}</div></div>`; } catch (x) { toast(x.message, "err"); } };
}

Object.assign(pages, { instagram: pageInstagram });
