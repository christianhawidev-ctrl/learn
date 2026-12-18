/* Ask AuraScan: the staff assistant (3.7). Works offline; an AI service is optional (Settings in the ⚙ tab).
   Every action (messages, links, stopping live location) is only prepared: the user presses Approve. */
(() => {
  const STYLE = `
  #aide-fab{position:fixed;right:20px;bottom:20px;z-index:880;height:52px;padding:0 18px 0 14px;border-radius:999px;border:none;cursor:pointer;
    display:flex;align-items:center;gap:8px;font:700 14px/1 inherit;color:#fff;background:linear-gradient(135deg,#7c3aed,#06b6d4);
    box-shadow:0 10px 28px rgba(124,58,237,.38);transition:transform .15s}
  body.aide-on #toasts{bottom:88px} @media (max-width:760px){body.aide-on #toasts{bottom:calc(140px + env(safe-area-inset-bottom))}}
  #aide-fab:hover{transform:translateY(-2px)} #aide-fab .ai-spark{font-size:20px} #aide-fab kbd{font:600 10.5px ui-monospace,Consolas,monospace;opacity:.8;border:1px solid rgba(255,255,255,.5);border-radius:5px;padding:1px 4px}
  #aide{position:fixed;right:16px;bottom:16px;top:76px;width:440px;max-width:calc(100vw - 24px);z-index:885;display:flex;flex-direction:column;
    background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:20px;box-shadow:0 24px 70px rgba(15,10,40,.28);overflow:hidden;animation:aiUp .2s ease-out}
  @keyframes aiUp{from{transform:translateY(14px);opacity:0}to{transform:none;opacity:1}}
  @media (min-width:1180px){body.pw-open #aide{right:458px}}
  .ai-head{display:flex;align-items:center;gap:8px;padding:12px 12px 10px 16px;border-bottom:1px solid var(--line);background:linear-gradient(135deg,rgba(124,58,237,.10),rgba(6,182,212,.08))}
  .ai-head b{font-size:15.5px;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .ai-head button{width:34px;height:34px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;font-size:15px}
  .ai-eng{font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;background:rgba(16,185,129,.14);color:#059669;white-space:nowrap}
  .ai-eng.cloud{background:rgba(124,58,237,.14);color:#7c3aed}
  .ai-log{flex:1;overflow:auto;padding:14px 14px 6px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth}
  .ai-m{max-width:92%;font-size:14px;line-height:1.5}
  .ai-m.me{align-self:flex-end;background:linear-gradient(135deg,#7c3aed,#6366f1);color:#fff;padding:9px 13px;border-radius:16px 16px 4px 16px;white-space:pre-wrap;word-wrap:break-word}
  .ai-m.bot{align-self:flex-start;width:92%}
  .ai-txt{background:var(--bg,rgba(127,127,127,.06));border:1px solid var(--line);padding:10px 13px;border-radius:16px 16px 16px 4px;word-wrap:break-word}
  .ai-txt ul{margin:6px 0 0 18px;padding:0} .ai-note{font-size:11.5px;color:var(--muted);margin-top:4px}
  .ai-blk{margin-top:8px;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--panel)}
  .ai-blk>.ai-bt{font-size:11.5px;font-weight:800;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);padding:8px 12px 4px}
  .ai-ppl{max-height:260px;overflow:auto} .ai-p{display:flex;gap:9px;align-items:center;padding:7px 12px;border-top:1px solid var(--line);cursor:pointer}
  .ai-p:first-child{border-top:none} .ai-p:hover{background:rgba(124,58,237,.06)}
  .ai-av{width:28px;height:28px;border-radius:50%;flex:none;display:grid;place-items:center;font:800 11px/1 inherit;color:#fff;background:linear-gradient(135deg,#8b5cf6,#06b6d4)}
  .ai-p .ai-pl{flex:1;min-width:0} .ai-p b{display:block;font-size:13.5px;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ai-p small{display:block;color:var(--muted);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ai-more{font-size:12px;color:var(--muted);padding:6px 12px;border-top:1px solid var(--line)}
  .ai-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:1px;background:var(--line)} .ai-stats div{background:var(--panel);padding:9px 6px;text-align:center}
  .ai-stats b{display:block;font-size:18px} .ai-stats small{font-size:11px;color:var(--muted)}
  .ai-tbl{max-height:260px;overflow:auto} .ai-tbl table{width:100%;border-collapse:collapse;font-size:12.5px}
  .ai-tbl th{position:sticky;top:0;background:var(--panel);text-align:left;font-size:11px;color:var(--muted);padding:6px 10px;border-bottom:1px solid var(--line)}
  .ai-tbl td{padding:6px 10px;border-top:1px solid var(--line)}
  .ai-link{display:flex;align-items:center;gap:8px;padding:11px 12px;font-weight:700;font-size:13.5px;color:inherit;text-decoration:none} .ai-link:hover{background:rgba(124,58,237,.06)}
  .ai-place{padding:10px 12px;font-size:13px} .ai-place .ai-xy{font:600 12px ui-monospace,Consolas,monospace;color:var(--muted);margin-top:4px}
  .ai-place .ai-row{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
  .ai-btn{font:600 12.5px inherit;padding:7px 12px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;text-decoration:none}
  .ai-btn.go{border:none;color:#fff;background:linear-gradient(135deg,#10b981,#059669)} .ai-btn.danger{border:none;color:#fff;background:linear-gradient(135deg,#f59e0b,#ef4444)}
  .ai-prop{border:2px solid #f59e0b;background:rgba(245,158,11,.06)} .ai-prop .ai-pt{font-weight:800;padding:10px 12px 2px;font-size:14px}
  .ai-prop ul{margin:4px 0 0;padding:0 12px 0 28px;font-size:13px} .ai-prop li{margin:3px 0;word-wrap:break-word}
  .ai-prop .ai-row{display:flex;gap:8px;padding:10px 12px} .ai-prop .ai-st{padding:10px 12px;font-weight:700;font-size:13px}
  .ai-sug{display:flex;flex-wrap:wrap;gap:6px;padding:10px} .ai-sug button{font:inherit;font-size:12.5px;padding:6px 10px;border-radius:999px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer}
  .ai-sug button:hover{border-color:#8b5cf6}
  .ai-in{display:flex;gap:6px;align-items:flex-end;padding:10px;border-top:1px solid var(--line)}
  .ai-in textarea{flex:1;resize:none;min-height:42px;max-height:120px;border-radius:14px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:10px 12px;font:inherit;font-size:14px;line-height:1.35}
  .ai-in button{width:42px;height:42px;border-radius:12px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;font-size:17px;flex:none}
  .ai-in button.send{border:none;color:#fff;background:linear-gradient(135deg,#7c3aed,#06b6d4)} .ai-in button.on{background:#ef4444;color:#fff;border:none}
  .ai-dots{display:inline-flex;gap:4px;padding:12px 14px} .ai-dots i{width:7px;height:7px;border-radius:50%;background:#8b5cf6;animation:aiB 1s infinite}
  .ai-dots i:nth-child(2){animation-delay:.15s} .ai-dots i:nth-child(3){animation-delay:.3s} @keyframes aiB{0%,80%,100%{opacity:.25;transform:scale(.8)}40%{opacity:1;transform:none}}
  .ai-foot{font-size:11px;color:var(--muted);text-align:center;padding:0 10px 8px}
  .ai-set{flex:1;overflow:auto;padding:14px 16px;font-size:13.5px} .ai-set h4{margin:16px 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
  .ai-set label.sw{display:flex;gap:9px;align-items:flex-start;margin:8px 0;cursor:pointer} .ai-set label.sw input{width:18px;height:18px;margin-top:1px;accent-color:#7c3aed;flex:none}
  .ai-set .fl{display:flex;flex-direction:column;gap:4px;margin:8px 0} .ai-set .fl span{font-size:12px;color:var(--muted)}
  .ai-set input[type=text],.ai-set input[type=password],.ai-set input[type=number],.ai-set select{height:38px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 10px;font:inherit;font-size:13.5px}
  .ai-set .hint{font-size:12px;color:var(--muted);background:rgba(124,58,237,.06);border-radius:10px;padding:8px 10px;margin:6px 0}
  .ai-set .ok{color:#059669;font-weight:700} .ai-set .bad{color:#ef4444;font-weight:700}
  .ai-hist{font-size:12px;border-top:1px solid var(--line);padding:6px 0} .ai-hist b{font-weight:650}
  @media (max-width:760px){
    #aide-fab{bottom:calc(78px + env(safe-area-inset-bottom));right:12px;height:48px;padding:0 14px 0 12px} #aide-fab kbd{display:none}
    #aide{left:6px;right:6px;top:auto;bottom:6px;height:min(82vh,calc(100vh - 20px));width:auto;max-width:none;border-radius:20px 20px 16px 16px}
  }`;
  const st = document.createElement("style"); st.textContent = STYLE; document.head.appendChild(st);

  const E = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const KEY = "aura_aide_chat";
  const sw = () => (localStorage.getItem("as_lang") || "en") === "sw";
  let INFO = null, el = null, fab = null, busy = false, LAST = null, view = "chat";
  let LOG = []; try { LOG = JSON.parse(sessionStorage.getItem(KEY) || "[]"); } catch { LOG = []; }
  const save = () => { try { sessionStorage.setItem(KEY, JSON.stringify(LOG.slice(-40))); } catch {} };
  const T = (en, sw_) => (sw() && sw_ ? sw_ : en);

  function md(t) {   // tiny, safe markdown: **bold**, lists, line breaks
    const lines = E(t).split(/\n/);
    let out = "", inList = false;
    for (const l of lines) {
      const m = l.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)/);
      if (m) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${m[1]}</li>`; continue; }
      if (inList) { out += "</ul>"; inList = false; }
      out += (out && !out.endsWith("</ul>") ? "<br>" : "") + l;
    }
    if (inList) out += "</ul>";
    return out.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  }
  const initials = (n) => String(n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();

  function block(b, i) {
    if (b.type === "people") {
      if (!b.items || !b.items.length) return "";
      return `<div class="ai-blk">${b.title ? `<div class="ai-bt">${E(b.title)} · ${b.items.length + (b.more || 0)}</div>` : ""}<div class="ai-ppl">${b.items.map((x) =>
        `<div class="ai-p" ${x.ref ? `data-ref="${E(x.ref)}"` : ""}><span class="ai-av">${E(initials(x.label.replace(/^[^\w]+/, "")))}</span><span class="ai-pl"><b>${E(x.label)}</b>${x.sub ? `<small>${E(x.sub)}</small>` : ""}</span>${x.ref ? "<span>›</span>" : ""}</div>`).join("")}</div>
        ${b.more ? `<div class="ai-more">+ ${b.more} more (see Reports for the full list)</div>` : ""}</div>`;
    }
    if (b.type === "stats") return `<div class="ai-blk"><div class="ai-stats">${b.items.map(([k, v]) => `<div><b>${E(v)}</b><small>${E(k)}</small></div>`).join("")}</div></div>`;
    if (b.type === "table") return `<div class="ai-blk">${b.title ? `<div class="ai-bt">${E(b.title)}</div>` : ""}<div class="ai-tbl"><table><tr>${b.cols.map((c) => `<th>${E(c)}</th>`).join("")}</tr>${b.rows.map((r) => `<tr>${r.map((c) => `<td>${E(c)}</td>`).join("")}</tr>`).join("")}</table></div></div>`;
    if (b.type === "link") return `<div class="ai-blk"><a class="ai-link" href="#" data-dl="${E(b.url)}">${E(b.label)}</a></div>`;
    if (b.type === "place") {
      const has = b.lat != null && b.lon != null;
      return `<div class="ai-blk"><div class="ai-bt">📍 ${E(b.title)}</div><div class="ai-place"><b>${E(b.text || "")}</b>${b.when ? `<div class="ai-note">🕒 ${E(String(b.when).slice(0, 16))}</div>` : ""}
        ${has ? `<div class="ai-xy"><span style="user-select:all;-webkit-user-select:all">${(+b.lat).toFixed(6)}, ${(+b.lon).toFixed(6)}</span>${b.acc ? ` · ±${Math.round(b.acc)} m` : ""}</div>${b.acc > 100 && window.AuraWhere ? `<div class="ai-note" style="color:#b45309">${E(AuraWhere.roughNote(b.acc))}</div>` : ""}` : ""}${b.how ? `<div class="ai-note">${E(b.how)}</div>` : ""}
        <div class="ai-row">${has ? `<a class="ai-btn" target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query=${(+b.lat).toFixed(6)}%2C${(+b.lon).toFixed(6)}">Open in Google Maps ↗</a>
          <button class="ai-btn" data-copyxy="${(+b.lat).toFixed(6)}, ${(+b.lon).toFixed(6)}" title="Paste it in the Google Maps search box">📋 Copy for Maps</button>
          <button class="ai-btn" data-copyxy="https://www.google.com/maps/search/?api=1&query=${(+b.lat).toFixed(6)}%2C${(+b.lon).toFixed(6)}" title="Paste it in WhatsApp, SMS or email: it opens the exact spot">🔗 Copy link</button>` : ""}${b.ref ? `<button class="ai-btn" data-ref="${E(b.ref)}">👤 Open in the Brain</button>` : ""}</div></div></div>`;
    }
    if (b.type === "proposal") {
      return `<div class="ai-blk ai-prop" data-prop="${E(b.id)}"><div class="ai-pt">✋ ${E(b.title)}: ${T("please check", "tafadhali hakiki")}</div><ul>${b.lines.map((l) => `<li>${E(l)}</li>`).join("")}</ul>
        ${b.state ? `<div class="ai-st">${E(b.state)}</div>` : `<div class="ai-row"><button class="ai-btn ${b.danger ? "danger" : "go"}" data-approve="${E(b.id)}">✅ ${T("Approve", "Kubali")}</button><button class="ai-btn" data-cancel="${E(b.id)}">${T("Cancel", "Ghairi")}</button></div>
        <div class="ai-note" style="padding:0 12px 10px">${T("Nothing happens until you press Approve. Valid for 15 minutes.", "Hakuna kitakachofanyika hadi ubonyeze Kubali.")}</div>`}</div>`;
    }
    if (b.type === "suggest") return `<div class="ai-sug">${b.items.map((s) => `<button data-sug="${E(s)}">${E(s)}</button>`).join("")}</div>`;
    return "";
  }

  function render() {
    if (!el) return;
    const log = el.querySelector(".ai-log");
    if (!LOG.length) {
      const sug = sw() ? INFO?.suggest_sw : INFO?.suggest;
      log.innerHTML = `<div class="ai-m bot"><div class="ai-txt">👋 ${T("Hi! I'm <b>Ask AuraScan</b>. Ask me about attendance, people, where someone is, reports or messages, in English or Kiswahili.",
        "Habari! Mimi ni <b>Ask AuraScan</b>. Niulize kuhusu mahudhurio, watu, mahali walipo, ripoti au ujumbe.")}
        <div class="ai-note">🔒 ${T("I only use AuraScan's own data. Anything that sends or changes something waits for your Approve.", "Ninatumia data ya AuraScan pekee. Chochote kinachotuma kitasubiri ukubali.")}</div></div>
        <div class="ai-blk">${block({ type: "suggest", items: sug || [] })}</div></div>`;
    } else {
      log.innerHTML = LOG.map((m, i) => m.role === "user" ? `<div class="ai-m me">${E(m.text)}</div>`
        : `<div class="ai-m bot" data-i="${i}"><div class="ai-txt">${md(m.text || "")}${m.note ? `<div class="ai-note">ℹ️ ${E(m.note)}</div>` : ""}</div>${(m.blocks || []).map(block).join("")}
           ${m.engine ? `<div class="ai-note" title="How this was answered">${m.engine === "offline" ? "⚡ built-in" : "✨ " + E(m.engine.replace("ai:", "AI · "))}${m.ms ? ` · ${(m.ms / 1000).toFixed(1)} s` : ""}</div>` : ""}</div>`).join("");
    }
    if (busy) log.insertAdjacentHTML("beforeend", `<div class="ai-m bot"><div class="ai-txt ai-dots"><i></i><i></i><i></i></div></div>`);
    log.scrollTop = log.scrollHeight;
  }

  async function ask(q) {
    q = (q || "").trim();
    if (!q || busy) return;
    LOG.push({ role: "user", text: q }); busy = true; render(); save();
    const history = LOG.slice(-9, -1).map((m) => ({ role: m.role, text: m.text || "" }));
    try {
      const r = await api("/api/aide/ask", { method: "POST", body: { q, history, last: LAST } });
      LAST = r.last || LAST;
      LOG.push({ role: "assistant", text: r.answer, blocks: r.blocks, engine: r.engine, note: r.note, ms: r.ms });
    } catch (e) {
      LOG.push({ role: "assistant", text: "⚠️ " + e.message });
    }
    busy = false; save(); render();
    el?.querySelector("textarea")?.focus();
  }

  async function decide(id, ok) {
    const card = el.querySelector(`[data-prop="${CSS.escape(id)}"]`);
    card?.querySelectorAll("button").forEach((b) => (b.disabled = true));
    let state = "";
    try {
      if (ok) { const r = await api(`/api/aide/actions/${encodeURIComponent(id)}/approve`, { method: "POST" }); state = r.text || "✅ Done"; }
      else { await api(`/api/aide/actions/${encodeURIComponent(id)}/cancel`, { method: "POST" }); state = "✖ " + T("Cancelled. Nothing was done.", "Imeghairiwa."); }
    } catch (e) { state = "⚠️ " + e.message; }
    for (const m of LOG) for (const b of m.blocks || []) if (b.type === "proposal" && b.id === id) b.state = state;
    save(); render();
  }

  function wire() {
    el.addEventListener("click", (e) => {
      const t = e.target.closest("[data-sug],[data-ref],[data-approve],[data-cancel],[data-dl],[data-copyxy]");
      if (!t) return;
      if (t.dataset.sug) { const q = t.dataset.sug; if (/…|\.\.\.$/.test(q)) { const ta = el.querySelector("textarea"); ta.value = q.replace(/…$/, ""); ta.focus(); } else ask(q); return; }
      if (t.dataset.approve) return decide(t.dataset.approve, true);
      if (t.dataset.cancel) return decide(t.dataset.cancel, false);
      if (t.dataset.copyxy) {
        if (window.AuraWhere) { AuraWhere.copy(t.dataset.copyxy, t); return; }
        if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t.dataset.copyxy).then(() => { t.textContent = "✓ Copied"; }, () => prompt("Copy:", t.dataset.copyxy));
        else prompt("Copy:", t.dataset.copyxy);
        return;
      }
      if (t.dataset.dl) {
        e.preventDefault();
        const a = document.createElement("a"); a.href = t.dataset.dl + "&token=" + encodeURIComponent(S.token); a.download = ""; document.body.appendChild(a); a.click(); a.remove();
        return;
      }
      if (t.dataset.ref) {
        const ref = t.dataset.ref;
        if (window.AuraPowers && /^(P|C|D|K|F|V|EV|AT|PS|M|G|T):/.test(ref)) { window.AuraPowers.inspect(ref); return; }
      }
    });
    el.querySelector(".ai-x").onclick = close;
    el.querySelector(".ai-new").onclick = () => { LOG = []; LAST = null; save(); view = "chat"; show(); };
    const gear = el.querySelector(".ai-gear");
    if (gear) gear.onclick = () => { view = view === "set" ? "chat" : "set"; show(); };
  }

  function shell() {
    el = document.createElement("div"); el.id = "aide"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Ask AuraScan");
    el.innerHTML = `<div class="ai-head"><span style="font-size:20px">✨</span><b>Ask AuraScan</b><span class="ai-eng"></span>
        <button class="ai-new" title="${T("New chat", "Mazungumzo mapya")}" aria-label="New chat">🗒</button>${INFO.admin ? `<button class="ai-gear" title="Settings" aria-label="Assistant settings">⚙</button>` : ""}<button class="ai-x" title="Close" aria-label="Close">✕</button></div>
      <div class="ai-body" style="flex:1;display:flex;flex-direction:column;min-height:0"></div>`;
    document.body.appendChild(el);
    wire();
  }

  function show() {
    const body = el.querySelector(".ai-body"), eng = el.querySelector(".ai-eng");
    eng.textContent = INFO.engine === "offline" ? "⚡ Built-in" : "✨ " + INFO.engine_label.split(" (")[0];
    eng.className = "ai-eng" + (INFO.engine === "offline" ? "" : " cloud");
    eng.title = INFO.engine === "offline" ? "Answers with AuraScan's built-in understanding (no internet needed)" : (INFO.private ? "AI service · privacy mode on: names are sent as codes" : "AI service");
    if (view === "set") return settings(body);
    const mic = ("webkitSpeechRecognition" in window || "SpeechRecognition" in window);
    body.innerHTML = `<div class="ai-log" aria-live="polite"></div>
      <div class="ai-in"><textarea rows="1" placeholder="${innerWidth < 560 ? T("Ask anything…", "Uliza chochote…") : T("Ask anything… e.g. who is absent in Form 2?", "Uliza… mfano: nani hayupo Form 2?")}" aria-label="Your question" maxlength="600"></textarea>
        ${mic ? `<button class="mic" title="Speak" aria-label="Speak">🎙</button>` : ""}<button class="send" title="Send" aria-label="Send">➤</button></div>
      <div class="ai-foot">${T("Uses only AuraScan data · actions need your Approve", "Data ya AuraScan pekee · vitendo vinahitaji ukubali")}</div>`;
    const ta = body.querySelector("textarea");
    ta.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); const v = ta.value; ta.value = ""; ta.style.height = ""; ask(v); } });
    ta.addEventListener("input", () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 120) + "px"; });
    body.querySelector(".send").onclick = () => { const v = ta.value; ta.value = ""; ask(v); };
    const m = body.querySelector(".mic");
    if (m) m.onclick = () => {
      const R = window.SpeechRecognition || window.webkitSpeechRecognition, r = new R();
      r.lang = sw() ? "sw-KE" : "en-GB"; r.interimResults = false;
      m.classList.add("on"); r.onend = () => m.classList.remove("on");
      r.onresult = (ev) => ask(ev.results[0][0].transcript);
      r.onerror = () => toast(T("Could not hear you. Type the question instead.", "Sikusikia. Andika swali."), "err");
      try { r.start(); } catch {}
    };
    render();
    setTimeout(() => ta.focus(), 50);
  }

  async function settings(body) {
    body.innerHTML = `<div class="ai-set"><div class="spinner"></div></div>`;
    let s; try { s = await api("/api/aide/settings"); } catch (e) { body.innerHTML = `<div class="ai-set">${E(e.message)}</div>`; return; }
    const P = s.providers, cur = s.aide_ai;
    const roles = s.aide_roles.split(",");
    body.innerHTML = `<div class="ai-set">
      <div class="hint">✨ The assistant works <b>without internet</b> using AuraScan's built-in understanding. Add an AI service only if you want it to understand freer questions.
        It can still only use AuraScan's own functions, and every action waits for your Approve.</div>
      <h4>Who can use it</h4>
      <label class="sw"><input type="checkbox" id="as-on" ${s.aide_on ? "checked" : ""}> Assistant is on</label>
      <label class="sw"><input type="checkbox" checked disabled> Admins</label>
      <label class="sw"><input type="checkbox" id="as-op" ${roles.includes("operator") ? "checked" : ""}> Operators</label>
      <label class="sw"><input type="checkbox" id="as-vw" ${roles.includes("viewer") ? "checked" : ""}> Viewers <span class="muted">(they see initials only, never exact places)</span></label>
      <label class="sw"><input type="checkbox" id="as-act" ${s.aide_actions ? "checked" : ""}> May prepare actions (messages: admins only; check-in links; stop live location). Always need Approve.</label>
      <h4>AI service (optional)</h4>
      <div class="fl"><span>Service</span><select id="as-ai"><option value="off" ${cur === "off" ? "selected" : ""}>None: built-in only (offline, free)</option>
        ${Object.entries(P).map(([k, v]) => `<option value="${k}" ${cur === k ? "selected" : ""}>${E(v.label)}</option>`).join("")}</select></div>
      <div id="as-ai-box"></div>
      <h4>Privacy (Kenya Data Protection Act)</h4>
      <label class="sw"><input type="checkbox" id="as-priv" ${s.aide_private ? "checked" : ""}> <span><b>Privacy mode</b> (recommended): names are sent to the AI as codes like [P12] and turned back into names only on this screen. Phone numbers and e-mails are removed.</span></label>
      <label class="sw"><input type="checkbox" id="as-gps" ${s.aide_share_gps ? "checked" : ""}> <span>Also send exact GPS coordinates to the AI <span class="muted">(off = the AI only sees place names; you still see the coordinates)</span></span></label>
      <div class="hint">Faces, photos and face prints are <b>never</b> sent. With "Ollama on this computer" nothing leaves the computer at all.</div>
      <div class="fl"><span>AI questions per day (cost limit)</span><input type="number" id="as-lim" min="0" max="100000" value="${s.aide_daily_limit}"></div>
      <div style="display:flex;gap:8px;margin-top:12px"><button class="ai-btn go" id="as-save">💾 Save</button><button class="ai-btn" id="as-test">🔌 Test the AI</button><span id="as-res" style="align-self:center"></span></div>
      <div class="ai-note" style="margin-top:8px">Today: ${s.today.questions} questions (${s.today.ai} with AI). Now answering with: <b>${E(s.engine_label)}</b></div>
      <h4>Recent questions (everyone)</h4><div id="as-hist" class="muted">…</div>
    </div>`;
    const box = body.querySelector("#as-ai-box"), sel = body.querySelector("#as-ai");
    const drawAI = () => {
      const k = sel.value, p = P[k];
      if (k === "off") { box.innerHTML = ""; return; }
      box.innerHTML = `<div class="hint">🔑 Where to get it: ${E(p.where)}</div>
        ${p.key ? `<div class="fl"><span>API key ${s.key_set && k === cur ? `(saved ${E(s.key_hint)}; leave empty to keep)` : ""}</span><input type="password" id="as-key" autocomplete="off" placeholder="${s.key_set && k === cur ? "••••••••" : "paste the key"}"></div>` : ""}
        <div class="fl"><span>Model (empty = ${E(p.model || "required")})</span><input type="text" id="as-model" value="${E(k === cur ? s.aide_ai_model : "")}" placeholder="${E(p.model)}"></div>
        <div class="fl"><span>Address (empty = ${E(p.url || "required")})</span><input type="text" id="as-url" value="${E(k === cur ? s.aide_ai_url : "")}" placeholder="${E(p.url)}"></div>`;
    };
    sel.onchange = drawAI; drawAI();
    const v = (id) => body.querySelector(id);
    v("#as-save").onclick = async () => {
      const b = { aide_on: v("#as-on").checked, aide_roles: ["admin", v("#as-op").checked && "operator", v("#as-vw").checked && "viewer"].filter(Boolean).join(","),
        aide_actions: v("#as-act").checked, aide_ai: sel.value, aide_private: v("#as-priv").checked, aide_share_gps: v("#as-gps").checked, aide_daily_limit: +v("#as-lim").value || 0 };
      if (sel.value !== "off") {
        if (v("#as-key") && v("#as-key").value.trim()) b.aide_ai_key = v("#as-key").value.trim();
        b.aide_ai_model = v("#as-model").value.trim(); b.aide_ai_url = v("#as-url").value.trim();
      }
      try { await api("/api/aide/settings", { method: "PUT", body: b }); const u = INFO.user; INFO = await api("/api/aide/info"); INFO.user = u; toast("Saved", "ok"); view = "chat"; show(); }
      catch (e) { v("#as-res").innerHTML = `<span class="bad">${E(e.message)}</span>`; }
    };
    v("#as-test").onclick = async () => {
      v("#as-res").textContent = "Testing…";
      try { const r = await api("/api/aide/test", { method: "POST" }); v("#as-res").innerHTML = r.ok ? `<span class="ok">✓ Works (${E(r.model)}, ${(r.ms / 1000).toFixed(1)} s)</span>` : `<span class="bad">✗ ${E(r.error)}</span>`; }
      catch (e) { v("#as-res").innerHTML = `<span class="bad">✗ ${E(e.message)}</span>`; }
    };
    api("/api/aide/log?limit=30").then((r) => {
      v("#as-hist").innerHTML = r.chats.map((c) => `<div class="ai-hist"><b>${E(c.username)}</b> · ${E(c.ts.slice(5, 16))} · ${c.engine === "offline" ? "built-in" : E(c.engine)}<br>${E(c.question)}</div>`).join("") || "No questions yet.";
      if (r.actions.length) v("#as-hist").insertAdjacentHTML("afterbegin", `<div class="ai-note" style="margin-bottom:6px">Actions: ${r.actions.slice(0, 8).map((a) => `${E(a.title)} (${E(a.status)}${a.done_by ? " by " + E(a.done_by) : ""})`).join(" · ")}</div>`);
    }).catch(() => {});
  }

  function open() {
    if (!INFO || !INFO.allowed) return;
    if (!el || !el.isConnected) shell();
    el.style.display = "flex"; if (fab) fab.style.display = "none";
    show();
  }
  function close() { if (el) el.style.display = "none"; if (fab) fab.style.display = "flex"; }

  async function boot() {
    if (!S.user || !S.token) { if (fab) fab.style.display = "none"; if (el) el.style.display = "none"; INFO = null; document.body.classList.remove("aide-on"); return; }
    if (INFO && INFO.user === S.user.username) return;
    try { INFO = await api("/api/aide/info"); INFO.user = S.user.username; } catch { INFO = null; return; }
    if (!INFO.allowed) { if (fab) fab.remove(); fab = null; document.body.classList.remove("aide-on"); return; }
    if (!fab) {
      fab = document.createElement("button"); fab.id = "aide-fab"; fab.type = "button";
      fab.setAttribute("aria-label", "Ask AuraScan assistant");
      fab.innerHTML = `<span class="ai-spark">✨</span><span>Ask AuraScan</span><kbd>Ctrl K</kbd>`;
      fab.onclick = open;
      document.body.appendChild(fab);
    }
    fab.style.display = el && el.style.display === "flex" ? "none" : "flex";
    document.body.classList.add("aide-on");
  }
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && INFO && INFO.allowed) { e.preventDefault(); el && el.style.display === "flex" ? close() : open(); }
    if (e.key === "Escape" && el && el.style.display === "flex" && !document.querySelector(".pw-drawer")) close();
  });
  setInterval(boot, 1500); boot();
  window.AuraAide = { open, close, ask: (q) => { open(); ask(q); } };
})();
