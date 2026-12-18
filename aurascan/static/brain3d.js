/* AuraScan 3.4: 3D views for the Organisation Brain.
   - "3D Brain"   = company-brain-3d (MIT, Kobi Mantzur), built into /static/brain3d/ and run in its own
                    frame, fed with this organisation's data. A problem inside it can never break AuraScan:
                    the page falls back to the classic brain.
   - "3D Network" = the real wiring of the database in true 3D with 3d-force-graph (MIT, Vasco Asturiano),
                    the library the Company-Brain-Hackathon project uses. Loaded only when chosen.
   Both work offline (no internet needed). Everything is inside one closure; exposes window.AuraBrain3D. */
(() => {
  "use strict";
  const VER = "3.4.0";
  const st = document.createElement("style");
  st.textContent = `
  .b3-bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
  .b3-bar .br-search{flex:0 1 300px}
  .b3-res{position:absolute;left:0;right:0;top:40px;z-index:30;background:var(--panel);border:1px solid var(--line);border-radius:12px;
    box-shadow:var(--shadow);max-height:320px;overflow:auto;padding:4px}
  .b3-res>div{display:flex;gap:8px;align-items:center;padding:8px 10px;border-radius:8px;cursor:pointer;font-size:13px}
  .b3-res>div:hover{background:var(--soft-indigo)}
  .b3-res small{margin-left:auto;color:var(--muted);font-size:11px;text-align:right}
  .b3-stage{position:relative;height:calc(100vh - 330px);min-height:520px;border-radius:var(--radius);overflow:hidden;border:1px solid var(--line);
    box-shadow:var(--shadow);background:radial-gradient(ellipse at 50% 40%,#0d1430 0%,#050812 70%)}
  [data-theme="light"] .b3-stage{background:radial-gradient(ellipse at 50% 40%,#ffffff 0%,#eef1fb 75%)}
  .b3-stage:fullscreen{height:100vh;border-radius:0}
  .b3-stage iframe,.b3-net{position:absolute;inset:0;width:100%;height:100%;border:0;display:block}
  .b3-load{position:absolute;inset:0;display:flex;flex-direction:column;gap:12px;align-items:center;justify-content:center;color:#94a3b8;z-index:3;text-align:center;padding:20px}
  .b3-feed{display:flex;min-width:0;flex:0 1 auto;overflow:hidden}
  .b3-sig{display:flex;gap:8px;align-items:center;height:34px;padding:0 12px;border-radius:10px;font-size:12.5px;background:var(--panel);
    border:1px solid var(--line);white-space:nowrap;overflow:hidden;max-width:100%;animation:b3In .35s ease-out}
  .b3-sig span{overflow:hidden;text-overflow:ellipsis} .b3-sig[data-ref]{cursor:pointer} .b3-sig[data-ref]:hover{border-color:#8b5cf6}
  .b3-sig i{width:8px;height:8px;border-radius:50%;flex-shrink:0}
  .b3-sig small{opacity:.65;margin-left:auto;padding-left:8px}
  @keyframes b3In{from{opacity:0;transform:translateY(6px)}}
  .b3-info{position:absolute;right:12px;top:12px;z-index:6;width:300px;max-width:calc(100% - 24px);max-height:calc(100% - 24px);overflow:auto;
    background:var(--panel);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow);padding:14px 16px}
  .b3-info h3{margin:6px 0 8px;font-size:17px}
  .b3-tag{font-size:10.5px;font-weight:800;text-transform:uppercase;letter-spacing:.07em;color:var(--muted)}
  .b3-pill{display:inline-flex;gap:6px;align-items:center}
  .b3-live{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:700;color:#5eead4;padding:0 10px;height:34px;border-radius:10px;
    background:rgba(20,184,166,.12)} .b3-live i{width:7px;height:7px;border-radius:50%;background:#2dd4bf;animation:b3P 1.6s infinite}
  [data-theme="light"] .b3-live{color:#0f766e}
  @keyframes b3P{50%{opacity:.25}}
  @media (max-width:760px){.b3-stage{height:76vh;min-height:460px}.b3-bar .br-search{flex:1 1 100%}.b3-feed{flex:1 1 100%;order:9}.b3-sig{width:100%}
    .b3-info{left:8px;right:8px;top:auto;bottom:8px;width:auto;max-height:55%}}`;
  document.head.appendChild(st);

  const COLOR = { people: "#a78bfa", access: "#fbbf24", vision: "#22d3ee", comms: "#f472b6", routine: "#34d399", system: "#60a5fa", core: "#ffffff" };
  const KCOL = { ok: "#2dd4bf", bad: "#f87171", msg: "#f472b6", info: "#a5b4fc" };
  const theme = () => (document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark");
  const hasGL = () => { try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; } };
  const alive = (host) => host.isConnected && onPage("brain");
  const ago = (t) => t || "";

  /* -------- shared: toolbar, live signals, fullscreen, "open page" */
  function frame(host, extraBtns = "") {
    host.innerHTML = `
      <div class="b3-bar">
        <div class="br-search" style="position:relative"><input id="b3-q" placeholder="Find a person, group, gate…" autocomplete="off" aria-label="Search the brain"><div class="b3-res hidden" id="b3-res"></div></div>
        ${extraBtns}
        <button class="br-btn" id="b3-fs" title="Full screen" aria-label="Full screen">⛶</button>
        <span class="b3-live"><i></i>LIVE</span><span class="b3-feed" id="b3-feed"></span>
        <button class="btn small primary hidden" id="b3-open" style="margin-left:auto"></button>
      </div>
      <div class="b3-stage" id="b3-stage"><div class="b3-load" id="b3-load"><div class="spinner"></div><div class="small">Building the 3D brain…</div></div></div>`;
    const stage = host.querySelector("#b3-stage");
    host.querySelector("#b3-fs").onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else stage.requestFullscreen?.().catch(() => {}); };
    return stage;
  }
  function setOpen(host, label, page, q) {
    const b = host.querySelector("#b3-open");
    if (!b) return;
    if (!page) { b.classList.add("hidden"); return; }
    b.textContent = label; b.classList.remove("hidden");
    b.onclick = () => { if (q) sessionStorage.setItem("as_people_q", q); location.hash = page; };
  }
  function live(host, cursor0, onPulse) {
    let cursor = cursor0 || {}, first = true, sig = +(document.getElementById("br-sigs")?.textContent || "0").replace(/\D/g, "") || 0;
    const feed = host.querySelector("#b3-feed");
    const add = (p) => {
      if (!feed) return;
      const what = p.k === "msg" ? `Message · ${p.place}` : `${p.name || "Someone"}${p.place ? " · " + p.place : ""}`;
      feed.insertAdjacentHTML("afterbegin", `<div class="b3-sig" ${p.ref ? `data-ref="${esc(p.ref)}" title="Tap to see exactly where and when"` : ""}><i style="background:${KCOL[p.k] || KCOL.info};box-shadow:0 0 8px ${KCOL[p.k] || KCOL.info}"></i><span>${esc(what)}</span><small>${esc(ago(p.ts))}</small></div>`);
      while (feed.children.length > 1) feed.lastElementChild.remove();
      const chip = feed.firstElementChild;
      if (chip && p.ref) chip.onclick = () => window.AuraPowers?.inspect(p.ref);
    };
    const tick = async () => {
      if (!alive(host)) return;
      try {
        const q = new URLSearchParams({ e: cursor.e || 0, p: cursor.p || 0, d: cursor.d || 0, m: cursor.m || 0 });
        if (first) q.set("replay", "14");
        const r = await api("/api/brain/pulse?" + q);
        cursor = r.cursor;
        r.pulses.forEach((p, i) => setTimeout(() => { if (!alive(host)) return; add(p); onPulse && onPulse(p); }, first ? i * 600 : i * 200));
        if (!first && r.pulses.length) { sig += r.pulses.length; const e = document.getElementById("br-sigs"); if (e) e.textContent = sig.toLocaleString(); }
        first = false;
      } catch {}
      setTimeout(tick, 3000);
    };
    setTimeout(tick, 800);
  }

  /* ================================================================ 3D BRAIN (company-brain-3d) */
  let current = null;                       // the one 3D-brain frame on screen
  window.addEventListener("message", (e) => {
    if (!current || e.origin !== location.origin || e.source !== current.win()) return;
    current.on(e.data || {});
  });

  async function showBrain(host, data, opts) {
    if (!hasGL()) throw new Error("This device or browser can't draw 3D graphics (WebGL is off).");
    const tree = await api("/api/brain/tree");
    if (!alive(host)) return;
    const stage = frame(host);
    const ifr = document.createElement("iframe");
    ifr.title = "3D brain"; ifr.setAttribute("loading", "eager");
    ifr.src = `/static/brain3d/index.html?theme=${theme()}&v=${VER}`;
    stage.prepend(ifr);
    // index every node: id -> {node, path}
    const index = new Map(), byRef = new Map();
    const walk = (n, path) => { const p = path.concat(n.id); index.set(n.id, { n, p }); if (n.ref && (!byRef.has(n.ref) || n.id.startsWith("o:"))) byRef.set(n.ref, p); (n.children || []).forEach((c) => walk(c, p)); };
    let T = tree; T.children.forEach((l) => walk(l, []));
    let drawn = false, dead = false, ready = false;
    const fail = (msg) => {
      if (dead) return; dead = true; current = null; clearTimeout(watch);
      opts.classic(msg === "nowebgl" ? "This device or browser can't draw 3D graphics." : `The 3D brain had a problem (${String(msg).slice(0, 120)}).`);
    };
    const watch = setTimeout(() => { if (!drawn) fail("it took too long to start"); }, 25000);
    ifr.addEventListener("load", () => {
      try { ifr.contentWindow.addEventListener("error", (e) => { if (!drawn) fail(e.message || "script error"); }); } catch {}
      setTimeout(() => { if (!ready) fail("its files did not start"); }, 6000);
    });
    const send = (m) => { try { ifr.contentWindow.postMessage(m, location.origin); } catch {} };
    current = {
      win: () => ifr.contentWindow,
      on: (m) => {
        if (m.type === "aura-brain:ready") ready = true, send({ type: "aura-brain:data", data: T, theme: theme() }), send({ type: "aura-brain:theme", theme: theme() });
        else if (m.type === "aura-brain:drawn") { drawn = true; clearTimeout(watch); host.querySelector("#b3-load")?.remove(); }
        else if (m.type === "aura-brain:error") fail(m.message || "error");
        else if (m.type === "aura-brain:select") {
          const hit = index.get(m.id), n = hit && hit.n;
          if (n && n.page) setOpen(host, n.q ? `Open ${n.title} →` : `Open ${pageName(n.page)} →`, n.page, n.q);
          else setOpen(host, "", null);
          if (n && n.ref && window.AuraPowers && /^(P|C|V|F|K|D|M|MSG|IG|AS):/.test(n.ref)) AuraPowers.inspect(n.ref, { noFocus: true });
        }
      },
    };
    window.AuraPowers?.attach({ view: "brain3d", focus: (ref) => { const p = byRef.get(ref); if (p) send({ type: "aura-brain:goto", path: p }); } });
    // theme follows AuraScan's switch
    const mo = new MutationObserver(() => send({ type: "aura-brain:theme", theme: theme() }));
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    // search: fly to any node
    search(host, () => [...index.values()].filter((x) => x.p.length > 1), (x) => {
      send({ type: "aura-brain:goto", path: x.p });
      if (x.n.page) setOpen(host, x.n.q ? `Open ${x.n.title} →` : `Open ${pageName(x.n.page)} →`, x.n.page, x.n.q);
    }, (x) => x.p.slice(0, -1).map((id) => index.get(id)?.n.title).filter(Boolean).slice(-2).join(" › "));
    live(host, data.cursor);
    // fresh numbers every 90 s, without losing the place you are looking at
    const refresh = async () => {
      if (!alive(host) || dead) { mo.disconnect(); if (current && !host.isConnected) current = null; return; }
      try {
        T = await api("/api/brain/tree"); index.clear(); byRef.clear(); T.children.forEach((l) => walk(l, []));
        send({ type: "aura-brain:data", data: T }); opts.stats && T.stats && opts.stats(T.stats);
      } catch {}
      setTimeout(refresh, 90000);
    };
    setTimeout(refresh, 90000);
    const gone = setInterval(() => { if (!alive(host)) { clearInterval(gone); mo.disconnect(); if (current && current.win() === ifr.contentWindow) current = null; } }, 1500);
  }
  const pageName = (p) => ({ people: "people", cameras: "cameras & check-points", doors: "doors", devices: "devices", messages: "messages",
    assistant: "assistant", hr: "shifts", school: "school", settings: "settings", developers: "connected systems", licence: "licence",
    system: "backups", attendance: "attendance", instagram: "Instagram" }[p] || p) + " page";

  function search(host, all, go, sub) {
    const q = host.querySelector("#b3-q"), res = host.querySelector("#b3-res");
    q.oninput = () => {
      const s = q.value.trim().toLowerCase();
      if (!s) { res.classList.add("hidden"); return; }
      const rank = (x) => {
        const t = (x.n.title || x.n.name || "").toLowerCase();
        if ((x.n.q || "").toLowerCase() === s || t === s) return 0;
        if (t.startsWith(s)) return 1;
        if (t.split(/[\s·–-]+/).some((w) => w.startsWith(s))) return 2;
        return t.includes(s) ? 3 : 9;
      };
      const hits = all().map((x) => [rank(x), x]).filter(([r]) => r < 9).sort((a, b) => a[0] - b[0]).slice(0, 12).map(([, x]) => x);
      res.innerHTML = hits.length ? hits.map((x, i) => `<div data-i="${i}">${esc(x.n.title || x.n.name)}<small>${esc(sub(x) || "")}</small></div>`).join("")
        : `<div class="muted">Nothing found (people not drawn are still in Students & Staff)</div>`;
      res.classList.remove("hidden");
      res.querySelectorAll("[data-i]").forEach((d) => (d.onclick = () => { res.classList.add("hidden"); q.value = ""; go(hits[+d.dataset.i]); }));
    };
    q.onkeydown = (e) => { if (e.key === "Enter") res.querySelector("[data-i]")?.click(); if (e.key === "Escape") { q.value = ""; res.classList.add("hidden"); } };
    const away = (e) => { if (!host.isConnected) { document.removeEventListener("pointerdown", away); return; } if (!e.target.closest(".br-search")) res.classList.add("hidden"); };
    document.addEventListener("pointerdown", away);
  }

  /* ================================================================ 3D NETWORK (3d-force-graph) */
  let fgLoad = null;
  function loadFG() {
    if (window.ForceGraph3D) return Promise.resolve();
    if (fgLoad) return fgLoad;
    fgLoad = new Promise((res, rej) => {
      const s = document.createElement("script");
      s.src = `/static/vendor/3d-force-graph.min.js?v=${VER}`; s.async = true;
      s.onload = () => (window.ForceGraph3D ? res() : rej(new Error("3D library missing")));
      s.onerror = () => rej(new Error("The 3D library file is missing (static/vendor/3d-force-graph.min.js)."));
      document.head.appendChild(s);
      setTimeout(() => rej(new Error("The 3D library took too long to load.")), 30000);
    });
    fgLoad.catch(() => { fgLoad = null; });
    return fgLoad;
  }
  // brain-shaped layout: each lobe pulls its neurons to where that part of a real brain is
  const ANCHOR = { core: [0, 0, 0], people: [0, 40, 150], access: [0, 120, -10], vision: [0, 40, -170], comms: [150, -40, 10],
    routine: [0, -110, -120], system: [0, -170, -20] };
  const KIND = { tree: "rgba(148,163,184,.35)", seen: "#2dd4bf", access: "#fbbf24", msg: "#f472b6", routine: "#34d399", family: "#fb923c", wire: "#22d3ee" };
  const META = () => window.AuraBrainClassic || { TYPE_NAME: {}, EDGE_NAME: {}, OPEN: {}, LOBES: {} };

  async function showNet(host, data, opts) {
    if (!hasGL()) throw new Error("This device or browser can't draw 3D graphics (WebGL is off).");
    const stage = frame(host, `<button class="br-btn on" id="b3-rot" title="Turn slowly">⟳ Turn</button><button class="br-btn" id="b3-home" title="Back to the whole brain">⌂</button>`);
    await loadFG();
    if (!alive(host)) return;
    const M = META();
    const nodes = data.nodes.map((n) => ({ ...n, name: n.n }));
    const ids = new Set(nodes.map((n) => n.id));
    let i2 = 0;
    nodes.forEach((n) => { if (n.l === "comms") n._side = (i2++ % 2 ? -1 : 1); });   // temporal lobes on both sides
    const links = data.edges.filter(([a, b]) => ids.has(a) && ids.has(b)).slice(0, 9000).map(([a, b, k]) => ({ source: a, target: b, kind: k }));
    // 3.5: the latest messages become neurons you can tap and read
    try {
      const mr = await api("/api/brain/messages?limit=40");
      for (const m of mr.messages) {
        const ch = "M:" + m.channel;
        if (!ids.has(ch) || ids.has(m.ref)) continue;
        nodes.push({ id: m.ref, t: "message", l: "comms", _side: (i2++ % 2 ? -1 : 1), name: (m.dir === "in" ? "← " : "→ ") + (m.about ? m.about.name : m.to || m.channel) + " · " + m.t, n: "", s: 1, i: { preview: m.preview } });
        ids.add(m.ref);
        links.push({ source: m.ref, target: ch, kind: "msg" });
        if (m.about && ids.has(m.about.node)) links.push({ source: m.ref, target: m.about.node, kind: "msg" });
      }
    } catch {}
    let hl = null;
    const byNode = new Map();
    links.forEach((l) => { [l.source, l.target].forEach((id) => { if (!byNode.has(id)) byNode.set(id, []); byNode.get(id).push(l); }); });
    const el = document.createElement("div"); el.className = "b3-net"; stage.prepend(el);
    const bg = () => (theme() === "light" ? "rgba(0,0,0,0)" : "rgba(0,0,0,0)");
    const label = (n) => `<div style="padding:6px 9px;border-radius:9px;background:rgba(15,23,42,.88);color:#f1f5f9;font:600 12px system-ui">${esc(n.name)}<div style="opacity:.7;font-weight:500">${esc(M.TYPE_NAME[n.t] || n.t)}${n.t === "person" ? (n.i?.present ? " · in " + esc(n.i.at || "") : " · not seen today") : ""}</div></div>`;
    const Graph = window.ForceGraph3D({ controlType: "orbit" })(el)
      .backgroundColor(bg())
      .showNavInfo(false)
      .graphData({ nodes, links })
      .nodeId("id")
      .nodeLabel(label)
      .nodeColor((n) => (hl && !hl.has(n.id) && n.t !== "core" && n.t !== "lobe" ? (theme() === "light" ? "rgba(148,163,184,.25)" : "rgba(71,85,105,.35)")
        : n.t === "message" ? "#f9a8d4" : n.t === "person" && !n.i?.present ? (theme() === "light" ? "#94a3b8" : "#475569") : COLOR[n.l] || "#a5b4fc"))
      .nodeVal((n) => (n.t === "core" ? 60 : n.t === "lobe" ? 28 : n.t === "person" ? (hl && hl.has(n.id) ? 2.2 : 0.6) : n.t === "message" ? 0.9 : Math.min(18, 1.5 + Math.sqrt(n.s || 1) * 1.4)))
      .nodeRelSize(2.6)
      .nodeOpacity(0.95)
      .nodeResolution(nodes.length > 1200 ? 6 : 10)
      .linkColor((l) => KIND[l.kind] || "rgba(148,163,184,.4)")
      .linkOpacity(theme() === "light" ? 0.35 : 0.22)
      .linkDirectionalParticleWidth(2.6)
      .linkDirectionalParticleSpeed(0.012)
      .linkDirectionalParticleColor((l) => l._pc || "#2dd4bf")
      .warmupTicks(60)
      .cooldownTicks(260)
      .onNodeClick((n) => select(n))
      .onEngineStop(() => { if (!fitted) { fitted = true; if (!host.querySelector("#b3-info")) Graph.zoomToFit(900, 30); } });
    let fitted = false;
    Graph.d3Force("charge").strength((n) => (n.t === "person" ? -6 : -60));
    Graph.d3Force("link").distance((l) => (l.kind === "tree" ? (l.target.t === "person" ? 10 : 34) : 60)).strength((l) => (l.kind === "tree" ? 0.7 : 0.015));
    Graph.d3Force("lobe", (alpha) => {
      for (const n of nodes) {
        const a = ANCHOR[n.l] || ANCHOR.core;
        const k = (n.t === "core" ? 0.5 : n.t === "lobe" ? 0.35 : 0.06) * alpha;
        const ax = n.l === "comms" ? a[0] * (n._side || 1) : a[0];
        n.vx += (ax - n.x) * k; n.vy += (a[1] - n.y) * k; n.vz += (a[2] - n.z) * k;
      }
    });
    const size = () => { Graph.width(stage.clientWidth).height(stage.clientHeight); };
    size();
    const ro = new ResizeObserver(size); ro.observe(stage);
    host.querySelector("#b3-load")?.remove();
    // slow turn
    let rot = true, ang = 0, dist = 620;
    Graph.cameraPosition({ x: dist, y: 80, z: 0 });
    const spin = setInterval(() => {
      if (!alive(host)) return;
      if (!rot) return;
      ang += 0.0035;
      const c = Graph.cameraPosition(); dist = Math.hypot(c.x, c.z) || dist;
      Graph.cameraPosition({ x: dist * Math.cos(ang), y: c.y, z: dist * Math.sin(ang) });
    }, 30);
    host.querySelector("#b3-rot").onclick = (e) => { rot = !rot; e.currentTarget.classList.toggle("on", rot); };
    host.querySelector("#b3-home").onclick = () => { host.querySelector("#b3-info")?.remove(); setOpen(host, "", null); Graph.cameraPosition({ x: 620, y: 80, z: 0 }, { x: 0, y: 0, z: 0 }, 1200); };
    // theme switch
    const mo = new MutationObserver(() => { Graph.backgroundColor(bg()).linkOpacity(theme() === "light" ? 0.35 : 0.22).nodeColor(Graph.nodeColor()); });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    window.AuraPowers?.attach({
      view: "net3d",
      focus: (ref) => { const n = nodes.find((x) => x.id === ref); if (n) select(n, true); },
      highlight: (set) => { hl = set && set.size ? set : null; Graph.nodeColor(Graph.nodeColor()).nodeVal(Graph.nodeVal()); },
      trail: (pid, steps) => {
        const seq = [];
        steps.forEach((st) => { const a = st.loc && (st.loc.checkpoint_node || st.loc.node); if (a && seq[seq.length - 1] !== a) seq.push(a); });
        hl = new Set([pid, ...seq]); Graph.nodeColor(Graph.nodeColor()).nodeVal(Graph.nodeVal());
        const ls = byNode.get(pid) || [];
        seq.forEach((a, i) => setTimeout(() => {
          const l = ls.find((x) => x.source.id === a || x.target.id === a);
          if (l) { l._pc = "#facc15"; for (let k = 0; k < 4; k++) setTimeout(() => { try { Graph.emitParticle(l); } catch {} }, k * 120); }
        }, i * 700));
      },
    });
    function select(n, quiet) {
      if (!quiet && window.AuraPowers && n.t !== "core" && n.t !== "lobe") AuraPowers.inspect(n.id, { noFocus: true });
      rot = false; host.querySelector("#b3-rot")?.classList.remove("on");
      const d = n.t === "person" ? 130 : n.t === "lobe" || n.t === "core" ? 320 : 190, r = Math.hypot(n.x, n.y, n.z) || 1;
      Graph.cameraPosition({ x: n.x * (1 + d / r), y: n.y * (1 + d / r), z: n.z * (1 + d / r) }, n, 1200);
      const ls = byNode.get(n.id) || [];
      ls.slice(0, 40).forEach((l, i) => setTimeout(() => { l._pc = COLOR[n.l]; try { Graph.emitParticle(l); } catch {} }, i * 40));
      const info = n.i || {};
      const rows = [];
      const kv = (k, v) => v !== undefined && v !== null && v !== "" && rows.push(`<span>${esc(k)}</span><b>${esc(String(v))}</b>`);
      if (n.t === "person") { kv("Status", info.present ? (info.late ? "Late " : "In ") + (info.at || "") : "Not seen today"); kv("Code", info.code); kv("Role", info.role); kv("Group", info.group || "—"); kv("Face enrolled", info.face ? "Yes" : "No"); }
      else Object.entries(info).slice(0, 8).forEach(([k, v]) => { if (k !== "pid") kv((k[0].toUpperCase() + k.slice(1)).replace(/_/g, " "), typeof v === "number" ? v.toLocaleString() : v); });
      kv("Brain region", M.LOBES[n.l]?.part || ""); kv("Links", ls.length.toLocaleString());
      const near = ls.slice(0, 30).map((l) => { const o = l.source.id === n.id ? l.target : l.source; return `<a data-go="${esc(o.id)}"><span class="br-dot" style="background:${COLOR[o.l] || "#a5b4fc"}"></span>${esc(o.name)}<span class="br-kind">${esc(M.EDGE_NAME[l.kind] || l.kind)}</span></a>`; }).join("");
      host.querySelector("#b3-info")?.remove();
      stage.insertAdjacentHTML("beforeend", `<div class="b3-info" id="b3-info"><div style="display:flex;align-items:center;gap:8px"><span class="br-dot" style="background:${COLOR[n.l]};box-shadow:0 0 10px ${COLOR[n.l]}"></span>
        <span class="b3-tag">${esc(M.TYPE_NAME[n.t] || n.t)}</span><button class="x" id="b3-x" style="margin-left:auto" aria-label="Close">✕</button></div>
        <h3>${esc(n.name)}</h3><div class="br-kv">${rows.join("")}</div>
        ${near ? `<div class="b3-tag" style="margin-top:12px">Connected to</div><div class="br-links">${near}</div>` : ""}</div>`);
      host.querySelector("#b3-x").onclick = () => { host.querySelector("#b3-info")?.remove(); setOpen(host, "", null); };
      host.querySelectorAll("#b3-info [data-go]").forEach((a) => (a.onclick = () => { const o = nodes.find((x) => x.id === a.dataset.go); if (o) select(o); }));
      const page = M.OPEN[n.t] ? M.OPEN[n.t](n) : null;
      setOpen(host, n.t === "person" ? `Open ${n.name} →` : `Open ${pageName(page)} →`, page, n.t === "person" ? info.code || n.name : null);
    }
    search(host, () => nodes.filter((n) => n.t !== "core").map((n) => ({ n: { title: n.name, q: n.i?.code }, node: n })), (x) => select(x.node),
      (x) => M.TYPE_NAME[x.node.t] || "");
    // live: fire particles along the real links
    live(host, data.cursor, (p) => {
      const at = p.at, ls = byNode.get(at) || [];
      let pick = p.person ? ls.filter((l) => l.source.id === "P:" + p.person || l.target.id === "P:" + p.person) : [];
      if (!pick.length) pick = ls.slice(0, 3);
      pick.forEach((l) => { l._pc = KCOL[p.k] || "#2dd4bf"; try { Graph.emitParticle(l); } catch {} });
    });
    const gone = setInterval(() => {
      if (alive(host)) return;
      clearInterval(gone); clearInterval(spin); ro.disconnect(); mo.disconnect();
      try { Graph.pauseAnimation(); Graph._destructor && Graph._destructor(); } catch {}
    }, 1500);
  }

  /* ================================================================ X-RAY (database + hardware wiring, 3d-force-graph) */
  const XK = { relation: "#a78bfa", wire: "#22d3ee", writes: "#34d399", net: "#f472b6", stored: "rgba(148,163,184,.55)" };
  async function showXray(host, data, opts) {
    if (!hasGL()) throw new Error("This device or browser can't draw 3D graphics (WebGL is off).");
    const stage = frame(host, `<button class="br-btn on" id="b3-rot" title="Turn slowly">⟳ Turn</button>`);
    const [x] = await Promise.all([api("/api/brain/xray"), loadFG()]);
    if (!alive(host)) return;
    const el = document.createElement("div"); el.className = "b3-net"; stage.prepend(el);
    const nodes = x.nodes.map((n) => ({ ...n, name: n.n })), links = x.links.map((l) => ({ ...l }));
    let hl = null;
    const lbl = (n) => `<div style="padding:6px 9px;border-radius:9px;background:rgba(15,23,42,.9);color:#f1f5f9;font:600 12px system-ui">${esc(n.name)}<div style="opacity:.7;font-weight:500">${esc(n.t === "table" ? `table ${n.i.table} · ${(n.i.rows || 0).toLocaleString()} records` : n.i.place || n.i.kind || n.i.note || n.t)}</div></div>`;
    const G = window.ForceGraph3D({ controlType: "orbit" })(el)
      .backgroundColor("rgba(0,0,0,0)").showNavInfo(false).graphData({ nodes, links }).nodeId("id").nodeLabel(lbl)
      .nodeRelSize(3)
      .nodeVal((n) => n.s || 2)
      .nodeColor((n) => (hl && !hl.has(n.id) ? "rgba(100,116,139,.3)" : n.t === "database" ? "#f8fafc" : n.t === "internet" ? "#f472b6" : COLOR[n.l] || "#94a3b8"))
      .nodeOpacity(0.92)
      .linkColor((l) => XK[l.kind] || "#94a3b8").linkOpacity(0.45).linkWidth((l) => (l.kind === "stored" ? 0 : 0.8))
      .linkDirectionalParticles((l) => (l.kind === "writes" || l.kind === "net" ? 2 : l.kind === "relation" ? 1 : 0))
      .linkDirectionalParticleWidth(2).linkDirectionalParticleSpeed(0.006).linkDirectionalParticleColor((l) => XK[l.kind] || "#fff")
      .linkLabel((l) => `<div style="padding:4px 8px;border-radius:7px;background:rgba(15,23,42,.9);color:#e2e8f0;font:12px system-ui">${esc(l.label || "")}</div>`)
      .cooldownTicks(200)
      .onNodeClick((n) => sel(n));
    G.d3Force("charge").strength((n) => (n.t === "database" ? -400 : -90));
    G.d3Force("link").distance((l) => (l.kind === "stored" ? 70 : 45));
    const size = () => G.width(stage.clientWidth).height(stage.clientHeight);
    size(); const ro = new ResizeObserver(size); ro.observe(stage);
    host.querySelector("#b3-load")?.remove();
    let fitted = false; G.onEngineStop(() => { if (!fitted) { fitted = true; G.zoomToFit(900, 40); } });
    let rot = true, ang = 0;
    const spin = setInterval(() => { if (!rot || !alive(host)) return; ang += 0.003; const c = G.cameraPosition(), d = Math.hypot(c.x, c.z) || 400; G.cameraPosition({ x: d * Math.cos(ang), y: c.y, z: d * Math.sin(ang) }); }, 30);
    host.querySelector("#b3-rot").onclick = (e) => { rot = !rot; e.currentTarget.classList.toggle("on", rot); };
    function fly(n) {
      rot = false; host.querySelector("#b3-rot")?.classList.remove("on");
      const r = Math.hypot(n.x, n.y, n.z) || 1, d = 140;
      G.cameraPosition({ x: n.x * (1 + d / r), y: n.y * (1 + d / r), z: n.z * (1 + d / r) }, n, 1000);
      hl = new Set([n.id]); links.forEach((l) => { if (l.source.id === n.id) hl.add(l.target.id); if (l.target.id === n.id) hl.add(l.source.id); });
      G.nodeColor(G.nodeColor());
    }
    function sel(n) { fly(n); window.AuraPowers?.xrayNode(n, links); }
    window.AuraPowers?.attach({ view: "xray", focus: (ref) => { const n = nodes.find((y) => y.id === ref); if (n) fly(n); },
      highlight: (set) => { hl = set && set.size ? set : null; G.nodeColor(G.nodeColor()); } });
    search(host, () => nodes.map((n) => ({ n: { title: n.name }, node: n })), (h) => sel(h.node), (h) => (h.node.t === "table" ? "table " + h.node.i.table : h.node.t));
    window.AuraPowers?.power && setTimeout(() => { if (alive(host)) { window.AuraPowers.xrayPanel(x); document.querySelector('[data-pw="xray"]')?.classList.add("on"); } }, 50);
    const gone = setInterval(() => { if (alive(host)) return; clearInterval(gone); clearInterval(spin); ro.disconnect(); try { G.pauseAnimation(); G._destructor && G._destructor(); } catch {} }, 1500);
  }

  window.AuraBrain3D = {
    show(view, host, data, opts) {
      if (view === "xray") return showXray(host, data, opts);
      if (view === "net3d") return showNet(host, data, opts);
      return showBrain(host, data, opts);
    },
  };
})();
