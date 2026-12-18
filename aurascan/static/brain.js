/* AuraScan 3.3: Organisation Brain.
   The whole organisation drawn as one living brain: people, groups, gates, doors, cameras, devices,
   message channels, routines and system accounts are neurons; every link in the database is a synapse.
   Live signals (recognitions, passages, terminal punches, messages) fire through it as they happen.
   Pure canvas, no libraries, works offline. Loaded after app.js / plus.js / plus3.js.
   Everything is inside one closure; the only global it touches is pages.brain. */
(() => {
  "use strict";

  /* ------------------------------------------------------------------ look */
  const st = document.createElement("style");
  st.textContent = `
  .br-stage{position:relative;height:calc(100vh - 300px);min-height:500px;border-radius:var(--radius);overflow:hidden;
    border:1px solid var(--line);box-shadow:var(--shadow);background:#050812;user-select:none;-webkit-user-select:none;touch-action:none}
  [data-theme="light"] .br-stage{background:#f4f6fd}
  .br-stage canvas{position:absolute;inset:0;width:100%;height:100%;cursor:grab;display:block}
  .br-stage canvas.drag{cursor:grabbing}
  .br-stage:fullscreen{height:100vh;border-radius:0}
  .br-ui{position:absolute;z-index:2;display:flex;gap:6px;flex-wrap:wrap;align-items:center}
  .br-tl{left:12px;top:12px;right:12px;pointer-events:none;z-index:5}
  .br-tl>*{pointer-events:auto}
  .br-btn{height:34px;min-width:34px;padding:0 11px;border-radius:10px;border:1px solid rgba(148,163,184,.28);background:rgba(15,23,42,.55);
    color:#e2e8f0;font:600 12.5px/1 inherit;display:inline-flex;align-items:center;gap:6px;cursor:pointer;backdrop-filter:blur(10px)}
  .br-btn:hover{border-color:rgba(167,139,250,.7)} .br-btn.on{background:rgba(124,58,237,.55);border-color:rgba(167,139,250,.9)}
  [data-theme="light"] .br-btn{background:rgba(255,255,255,.8);color:#1e293b;border-color:rgba(100,116,139,.3)}
  [data-theme="light"] .br-btn.on{background:#ede9fe;border-color:#8b5cf6;color:#5b21b6}
  .br-search{position:relative;flex:0 1 260px}
  .br-search input{width:100%;height:34px;border-radius:10px;padding:0 12px;border:1px solid rgba(148,163,184,.28);background:rgba(15,23,42,.55);
    color:#e2e8f0;backdrop-filter:blur(10px);font-size:13px}
  [data-theme="light"] .br-search input{background:rgba(255,255,255,.85);color:#1e293b}
  .br-res{position:absolute;left:0;right:0;top:38px;background:var(--panel);border:1px solid var(--line);border-radius:12px;box-shadow:var(--shadow);
    max-height:280px;overflow:auto;padding:4px}
  .br-res div{padding:7px 10px;border-radius:8px;cursor:pointer;font-size:13px;display:flex;gap:8px;align-items:center}
  .br-res div:hover{background:var(--soft-indigo)}
  .br-live{margin-left:auto;font:700 11px/1 inherit;letter-spacing:.1em;color:#5eead4;display:flex;align-items:center;gap:6px;padding:0 10px;height:34px;
    border-radius:10px;background:rgba(15,23,42,.55);backdrop-filter:blur(10px)}
  [data-theme="light"] .br-live{background:rgba(255,255,255,.8);color:#0f766e}
  .br-live i{width:8px;height:8px;border-radius:50%;background:currentColor;animation:brp 1.6s infinite}
  .br-live.off{color:#94a3b8} .br-live.off i{animation:none}
  @keyframes brp{0%{box-shadow:0 0 0 0 rgba(94,234,212,.7)}70%{box-shadow:0 0 0 8px rgba(94,234,212,0)}100%{box-shadow:0 0 0 0 rgba(94,234,212,0)}}
  .br-legend{left:12px;top:54px;max-width:calc(100% - 350px)}
  .br-chip{display:inline-flex;align-items:center;gap:7px;height:30px;padding:0 10px;border-radius:999px;font:600 12px/1 inherit;cursor:pointer;
    background:rgba(15,23,42,.55);color:#e2e8f0;border:1px solid rgba(148,163,184,.22);backdrop-filter:blur(10px)}
  [data-theme="light"] .br-chip{background:rgba(255,255,255,.85);color:#1e293b}
  .br-chip i{width:10px;height:10px;border-radius:50%;box-shadow:0 0 10px currentColor}
  .br-chip.off{opacity:.38} .br-chip small{opacity:.65;font-weight:600}
  .br-feed{position:absolute;right:12px;bottom:12px;z-index:2;width:270px;display:flex;flex-direction:column;gap:5px;pointer-events:none}
  .br-sig{font-size:12px;padding:7px 10px;border-radius:10px;background:rgba(15,23,42,.62);color:#e2e8f0;backdrop-filter:blur(10px);
    border-left:3px solid var(--k,#818cf8);animation:brin .35s ease-out;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  [data-theme="light"] .br-sig{background:rgba(255,255,255,.88);color:#1e293b}
  @keyframes brin{from{opacity:0;transform:translateX(16px)}to{opacity:1;transform:none}}
  .br-tip{position:absolute;z-index:3;pointer-events:none;padding:7px 10px;border-radius:10px;font-size:12.5px;max-width:260px;
    background:rgba(2,6,23,.88);color:#f1f5f9;border:1px solid rgba(148,163,184,.25);transform:translate(12px,12px)}
  [data-theme="light"] .br-tip{background:rgba(255,255,255,.96);color:#0f172a}
  .br-tip b{display:block;margin-bottom:2px}
  .br-panel{position:absolute;z-index:4;right:12px;top:56px;width:310px;max-height:calc(100% - 120px);overflow:auto;padding:16px;border-radius:16px;
    background:var(--panel);border:1px solid var(--line);box-shadow:var(--shadow);animation:brin .25s ease-out}
  .br-panel h3{margin:6px 0 2px;font-size:17px;word-break:break-word}
  .br-kv{display:grid;grid-template-columns:auto 1fr;gap:5px 12px;font-size:13px;margin:12px 0}
  .br-kv span:nth-child(odd){color:var(--muted)}
  .br-links{display:flex;flex-direction:column;gap:2px;margin-top:6px}
  .br-links a{display:flex;gap:8px;align-items:center;padding:6px 8px;border-radius:8px;cursor:pointer;font-size:13px;color:inherit;text-decoration:none}
  .br-links a:hover{background:var(--soft-indigo)}
  .br-dot{width:9px;height:9px;border-radius:50%;flex-shrink:0}
  .br-kind{font-size:10.5px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin-left:auto}
  .br-empty{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;z-index:2;color:#94a3b8;text-align:center;padding:30px}
  @media (max-width:760px){
    .br-page{display:flex;flex-direction:column} .br-page #br-stats{order:3;margin:14px 0 0}
    .br-stage{height:72vh;min-height:420px}
    .br-feed{display:none}
    .br-legend{top:auto;bottom:12px;max-width:calc(100% - 24px)}
    .br-panel{left:8px;right:8px;width:auto;top:auto;bottom:8px;max-height:55%}
    .br-search{flex:1 1 100%}
    .br-live{margin-left:0}
  }`;
  document.head.appendChild(st);

  /* ------------------------------------------------------------------ data model */
  const LOBES = {
    people:  { part: "Frontal lobe",   d: [167, 139, 250], l: [109, 40, 217] },
    access:  { part: "Parietal lobe",  d: [251, 191, 36],  l: [180, 83, 9] },
    vision:  { part: "Occipital lobe", d: [34, 211, 238],  l: [8, 145, 178] },
    comms:   { part: "Temporal lobe",  d: [244, 114, 182], l: [190, 24, 93] },
    routine: { part: "Cerebellum",     d: [52, 211, 153],  l: [4, 120, 87] },
    system:  { part: "Brainstem",      d: [96, 165, 250],  l: [29, 78, 216] },
    core:    { part: "Thalamus",       d: [255, 255, 255], l: [30, 41, 59] },
  };
  const KIND = { ok: [94, 234, 212], bad: [248, 113, 113], msg: [244, 114, 182], info: [165, 180, 252] };
  const TYPE_NAME = { core: "Organisation", lobe: "Brain region", role: "Role", group: "Group", person: "Person", checkpoint: "Check-point",
    door: "Door / gate", camera: "Camera", device: "Face terminal", kiosk: "Gate tablet", channel: "Message channel", assistant: "Assistant",
    shift: "Shift", lesson: "Lesson", exam: "Exam", account: "User account", integration: "Connected system", licence: "Licence", backup: "Backups" };
  const EDGE_NAME = { tree: "part of", seen: "seen today at", access: "may open", msg: "messaged (24 h)", routine: "routine", family: "family / host", wire: "wired to" };
  const EDGE_A = { tree: 0.16, seen: 0.42, access: 0.30, msg: 0.38, routine: 0.26, family: 0.34, wire: 0.30 };
  const OPEN = { person: (n) => `people`, group: () => "people", role: () => "people", checkpoint: () => "cameras", camera: () => "cameras",
    door: () => "doors", device: () => "devices", kiosk: () => "devices", channel: (n) => (n.id === "M:instagram" ? "instagram" : "messages"),
    assistant: () => "assistant", shift: () => "hr", lesson: () => "school", exam: () => "school", account: () => "settings",
    integration: () => "developers", licence: () => "licence", backup: () => "system" };

  /* ------------------------------------------------------------------ brain geometry
     x = right, y = up, z = front (nose).  Units ~ half a head. */
  const inCerebrum = (x, y, z) => {
    const ax = Math.abs(x);
    if (ax < 0.03) return false;                                    // the gap between the two hemispheres
    let floor = -0.33;
    if (z > 0.3) floor += (z - 0.3) * 0.55;                         // the frontal lobe sits higher at the front
    if (ax > 0.2 && z > -0.42 && z < 0.36) floor = -0.45;           // temporal lobes hang lower on the sides
    if (y < floor) return false;
    const rx = 0.37 * (1 - 0.1 * z), dx = (ax - 0.36) / rx, dy = (y - 0.05) / 0.56, dz = z / 0.88;
    return dx * dx + dy * dy + dz * dz < 1;
  };
  const inCerebellum = (x, y, z) => { const dx = x / 0.44, dy = (y + 0.44) / 0.19, dz = (z + 0.56) / 0.27; return dx * dx + dy * dy + dz * dz < 1; };
  const inStem = (x, y, z) => y < -0.3 && y > -0.95 && Math.hypot(x, (z + 0.24) * 1.15) < 0.115 + (y + 0.3) * 0.03;
  const REGION = {
    people: (x, y, z) => z > 0.2 && inCerebrum(x, y, z),
    access: (x, y, z) => z <= 0.2 && z > -0.46 && y > 0.1 && inCerebrum(x, y, z),
    comms: (x, y, z) => z <= 0.32 && z > -0.5 && y <= 0.02 && Math.abs(x) > 0.24 && inCerebrum(x, y, z),
    vision: (x, y, z) => z <= -0.46 && y > -0.28 && inCerebrum(x, y, z),
    routine: inCerebellum,
    system: inStem,
    core: (x, y, z) => Math.hypot(x, y + 0.06, z + 0.08) < 0.1,
  };
  const BOX = [[-0.78, 0.78], [-0.97, 0.66], [-0.9, 0.93]];

  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; };
  const rng = (seed) => () => { seed |= 0; seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const gauss = (r) => { let u = 0, v = 0; while (!u) u = r(); while (!v) v = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v); };
  const uni = (r, a) => a[0] + r() * (a[1] - a[0]);

  let CENTROID = null;
  function centroids() {
    if (CENTROID) return CENTROID;
    const r = rng(7), acc = {};
    for (const k in REGION) acc[k] = [0, 0, 0, 0];
    for (let i = 0; i < 60000; i++) {
      const x = uni(r, BOX[0]), y = uni(r, BOX[1]), z = uni(r, BOX[2]);
      for (const k in REGION) if (REGION[k](x, y, z)) { const a = acc[k]; a[0] += x; a[1] += y; a[2] += z; a[3]++; }
    }
    CENTROID = {};
    for (const k in acc) { const a = acc[k]; CENTROID[k] = a[3] ? [a[0] / a[3], a[1] / a[3], a[2] / a[3]] : [0, 0, 0]; }
    // hubs of the paired lobes sit nearer the surface, on the left hemisphere side, so labels don't collide
    CENTROID.comms = [-0.5, -0.2, -0.05];
    CENTROID.people[1] += 0.08;
    CENTROID.core = [0, -0.06, -0.08];
    return CENTROID;
  }
  function placeNear(seedStr, center, sigma, inside) {
    const r = rng(hash(seedStr));
    let s = sigma;
    for (let k = 0; k < 80; k++) {
      const x = center[0] + gauss(r) * s, y = center[1] + gauss(r) * s, z = center[2] + gauss(r) * s;
      if (inside(x, y, z)) return [x, y, z];
      if (k > 25) s *= 1.12;
    }
    for (let k = 0; k < 6000; k++) {
      const x = uni(r, BOX[0]), y = uni(r, BOX[1]), z = uni(r, BOX[2]);
      if (inside(x, y, z)) return [x, y, z];
    }
    return center.slice();
  }

  let CORTEX = null;
  function cortex() {
    if (CORTEX) return CORTEX;
    const P = [], E = [];
    const link = (from, to, k) => {
      for (let i = from; i < to; i++) {
        const d = [];
        for (let j = from; j < to; j++) if (j !== i) d.push([(P[i][0] - P[j][0]) ** 2 + (P[i][1] - P[j][1]) ** 2 + (P[i][2] - P[j][2]) ** 2, j]);
        d.sort((a, b) => a[0] - b[0]);
        for (let q = 0; q < k; q++) if (d[q] && i < d[q][1]) E.push([i, d[q][1]]); else if (d[q]) E.push([d[q][1], i]);
      }
    };
    for (const h of [-1, 1]) {                                        // two hemispheres with folded (gyri) surface
      const N = 460, from = P.length, c = [h * 0.34, 0.02, 0];
      for (let i = 0; i < N; i++) {
        const t = (i + 0.5) / N, inc = Math.acos(1 - 2 * t), az = Math.PI * (1 + Math.sqrt(5)) * i;
        const dx = Math.sin(inc) * Math.cos(az), dy = Math.cos(inc), dz = Math.sin(inc) * Math.sin(az);
        let lo = 0, hi = 1.5;
        for (let k = 0; k < 24; k++) { const m = (lo + hi) / 2; if (inCerebrum(c[0] + dx * m, c[1] + dy * m, c[2] + dz * m)) lo = m; else hi = m; }
        const fold = Math.sin(dx * 11 + dz * 6.5 + h) * Math.sin(dy * 12.5 - dz * 4.5) + 0.5 * Math.sin(dz * 17 + dy * 3);
        const r = lo * (1 - 0.03 * (fold * 0.5 + 0.5));
        P.push([c[0] + dx * r, c[1] + dy * r, c[2] + dz * r]);
      }
      link(from, P.length, 3);
    }
    { // cerebellum: stacked folia rings
      const from = P.length;
      for (let ring = 0; ring < 8; ring++) {
        const yy = -0.44 + (ring - 3.5) * 0.042, k = Math.sqrt(Math.max(0, 1 - ((yy + 0.44) / 0.19) ** 2));
        const start = P.length, n = 30;
        for (let i = 0; i < n; i++) { const a = (i / n) * Math.PI * 2; P.push([Math.cos(a) * 0.44 * k, yy, -0.56 + Math.sin(a) * 0.27 * k]); }
        for (let i = 0; i < n; i++) E.push([start + i, start + ((i + 1) % n)]);
        if (ring) for (let i = 0; i < n; i += 3) E.push([start + i, start - n + i]);
      }
      void from;
    }
    { // brainstem
      let prev = -1;
      for (let s = 0; s < 6; s++) {
        const yy = -0.32 - s * 0.12, start = P.length, n = 10, rr = 0.11 + (yy + 0.3) * 0.03;
        for (let i = 0; i < n; i++) { const a = (i / n) * Math.PI * 2; P.push([Math.cos(a) * rr, yy, -0.24 + Math.sin(a) * rr / 1.15]); }
        for (let i = 0; i < n; i++) E.push([start + i, start + ((i + 1) % n)]);
        if (prev >= 0) for (let i = 0; i < n; i += 2) E.push([start + i, prev + i]);
        prev = start;
      }
    }
    CORTEX = { P, E };
    return CORTEX;
  }

  /* ------------------------------------------------------------------ page */
  const VIEWS = [["brain3d", "🧠 3D Brain"], ["net3d", "🌐 3D Network"], ["xray", "🩻 X-ray"], ["classic", "✳ Classic"]];
  const HELP = {
    brain3d: "Click a region or a card to fly into it, then keep going down to a single person. Switch <b>Whole organisation / Today</b> at the top. Drag to turn the brain.",
    net3d: "Every dot is a person, group, gate, camera, channel or account; every line is a real link in your records. Drag to turn, scroll or pinch to zoom, click a dot to fly to it.",
    classic: "Drag to turn the brain · scroll or pinch to zoom · click any neuron to see its connections.",
    xray: "X-ray: every database table, camera, check-point, door, device and outside service, and the real wires between them. Moving sparks show data being written. Tap anything.",
  };
  async function pageBrain(el) {
    let view = localStorage.getItem("as_brain_view") || "brain3d";
    if (!VIEWS.some(([k]) => k === view) || (view !== "classic" && !window.AuraBrain3D)) view = "classic";
    window.AuraPowers?.attach(null); window.AuraPowers?.close();
    window.AuraBrainSetView = (v) => { localStorage.setItem("as_brain_view", v); S.timers.forEach(clearTimeout); S.timers = []; pageBrain(el); };
    el.innerHTML = head("Organisation Brain",
      "Your whole organisation as one living brain. Every person, group, gate, camera, message channel and routine is a neuron; " +
      "every link in the database is a synapse. Signals fire live as people are recognised, pass gates or get messages.") +
      `<div class="br-page"><div class="grid stats" id="br-stats" style="margin-bottom:16px"></div>
      <div class="tabs br-views" role="tablist" style="margin-bottom:12px">${VIEWS.map(([k, v]) => `<button data-brv="${k}" class="${k === view ? "on" : ""}">${v}</button>`).join("")}</div>
      <div id="pw-host"></div>
      <div id="br-host"><div class="br-stage" id="br-stage"><div class="br-empty" id="br-load"><div class="spinner"></div></div></div></div>
      <p class="muted small" style="margin-top:10px"><span id="br-help">${HELP[view]}</span>
      Read-only: the brain never changes anything. People shown: everyone present today, then a sample of the rest (up to 1,500).</p></div>`;
    $$("[data-brv]").forEach((b) => (b.onclick = () => {
      localStorage.setItem("as_brain_view", b.dataset.brv);
      S.timers.forEach(clearTimeout); S.timers = [];
      pageBrain(el);
    }));
    let data;
    try { data = await api("/api/brain"); }
    catch (e) {
      const limited = /limited|licen/i.test(e.message || "");
      $("#br-host").innerHTML = `<div class="br-stage"><div class="br-empty">${limited ? "The Organisation Brain is paused while AuraScan is in Limited mode. Open <a href='#licence'>Licence</a> to fix it." : esc(e.message)}</div></div>`;
      return;
    }
    if (!$("#br-host")) return;
    renderStats(data.stats);
    if (window.AuraPowers) { AuraPowers.setData(data); AuraPowers.bar($("#pw-host")); }
    const classic = (why) => {
      if (!$("#br-host")) return;
      $("#br-host").innerHTML = `${why ? `<div class="callout warn" style="margin-bottom:10px"><span>ℹ️</span><div>${esc(/[.!?)]$/.test(why) ? why : why + ".")} Showing the classic brain instead.</div></div>` : ""}
        <div class="br-stage" id="br-stage"><canvas id="br-cv"></canvas></div>`;
      $$("[data-brv]").forEach((b) => b.classList.toggle("on", b.dataset.brv === "classic"));
      if ($("#br-help")) $("#br-help").innerHTML = HELP.classic;
      window.AuraPowers?.attach(null);
      Brain(data);
    };
    if (view !== "classic") {
      try { await window.AuraBrain3D.show(view, $("#br-host"), data, { classic, stats: renderStats }); return; }
      catch (e) { classic(e && e.message ? e.message : "The 3D view could not start."); return; }
    }
    classic("");
  }
  window.AuraBrainClassic = { LOBES, TYPE_NAME, EDGE_NAME, OPEN };
  const DETAIL = new Set(["person", "checkpoint", "camera", "device", "kiosk", "door", "channel", "assistant"]);

  function renderStats(s) {
    const st = (c, ico, label, val, sub) => `<div class="card stat" style="--c:${c}"><span class="ico">${ICON[ico] || ""}</span><span class="label">${label}</span><span class="value">${val}</span><span class="sub">${sub}</span></div>`;
    const pct = s.people ? Math.round((100 * s.present) / s.people) : 0;
    $("#br-stats").innerHTML =
      st("#8b5cf6", "people", "Neurons", (s.neurons || 0).toLocaleString(), `${(s.people || 0).toLocaleString()} people · ${(s.faces || 0).toLocaleString()} with a face`) +
      st("#06b6d4", "shield", "Synapses", (s.synapses || 0).toLocaleString(), `${(s.seen_links || 0).toLocaleString()} live "seen today" links`) +
      st("var(--green)", "check", "Present today", (s.present || 0).toLocaleString(), `${pct}% · ${(s.late || 0).toLocaleString()} late`) +
      st("#ec4899", "clock", "Signals today", `<span id="br-sigs">${(s.signals_today || 0).toLocaleString()}</span>`, `${(s.messages_7d || 0).toLocaleString()} messages in 7 days`);
  }

  /* ------------------------------------------------------------------ the living brain */
  function Brain(data) {
    const stage = $("#br-stage"), cv = $("#br-cv"), ctx = cv.getContext("2d");
    $("#br-load")?.remove();
    const V = { yaw: 1.05, pitch: 0.22, scale: 1, zoom: 1, dist: 3.2, auto: true, names: !data.hide_names, hide: {}, sel: null, hover: null, panX: 0, panY: 0 };
    const peopleLabel = (typeof T === "function" ? T().people : "People");
    let N = [], byId = new Map(), adj = new Map(), E = [], cvW = 0, cvH = 0, dpr = 1;
    let pulses = [], sparks = [], feed = [], cursor = data.cursor || {}, alive = true, lastT = performance.now(), sigCount = data.stats.signals_today || 0;
    let PX, PY, PZ, PF;                    // projected node positions (typed arrays)
    const C = cortex(), CP = new Float32Array(C.P.length * 3);

    stage.insertAdjacentHTML("beforeend", `
      <div class="br-ui br-tl">
        <div class="br-search"><input id="br-q" placeholder="Find a person, group, gate…" autocomplete="off"><div class="br-res hidden" id="br-res"></div></div>
        <button class="br-btn on" id="br-rot" title="Turn slowly">⟳ Turn</button>
        <button class="br-btn" id="br-reset" title="Reset view">⌂</button>
        <button class="br-btn ${V.names ? "on" : ""}" id="br-names" title="Show or hide people's names (privacy on a projector)">Aa Names</button>
        <button class="br-btn" id="br-fs" title="Full screen">⛶</button>
        <span class="br-live" id="br-live"><i></i>LIVE</span>
      </div>
      <div class="br-ui br-legend" id="br-legend"></div>
      <div class="br-feed" id="br-feed"></div>
      <div class="br-tip hidden" id="br-tip"></div>`);

    function load(d) {
      const keep = new Map(N.map((n) => [n.id, n]));
      const cen = centroids();
      N = d.nodes.map((n) => Object.assign(keep.get(n.id) || {}, n, { fl: keep.get(n.id)?.fl || 0 }));
      byId = new Map(N.map((n, i) => ((n.k = i), [n.id, n])));
      // positions: hubs at lobe centres, children scattered around their parent inside the right lobe
      const SIG = { lobe: 0, role: 0.26, group: 0.15, person: 0.075 };
      for (const n of N) {
        if (n.pos) continue;
        const inside = REGION[n.l] || REGION.core;
        if (n.t === "core") n.pos = cen.core.slice();
        else if (n.t === "lobe") n.pos = cen[n.l].slice();
        else {
          const par = byId.get(n.p);
          const c = par && par.pos ? par.pos : cen[n.l];
          n.pos = placeNear(n.id, c, SIG[n.t] ?? (par && par.t !== "lobe" ? 0.07 : 0.2), inside);
        }
      }
      E = d.edges.map(([a, b, k]) => [byId.get(a), byId.get(b), k]).filter((e) => e[0] && e[1]);
      adj = new Map();
      for (const e of E) {
        if (!adj.has(e[0].id)) adj.set(e[0].id, []); if (!adj.has(e[1].id)) adj.set(e[1].id, []);
        adj.get(e[0].id).push([e[1], e[2]]); adj.get(e[1].id).push([e[0], e[2]]);
      }
      for (const n of N) {
        n.r = n.t === "core" ? 9 : n.t === "lobe" ? 7 : n.t === "person" ? (n.i?.present ? 2.3 : 1.6)
          : n.t === "role" ? 5 : n.t === "group" ? 2.6 + Math.min(4, Math.log2(1 + (n.s || 1)) * 0.6) : 2.6 + Math.min(3, (n.s || 1) * 0.35);
      }
      PX = new Float32Array(N.length); PY = new Float32Array(N.length); PZ = new Float32Array(N.length); PF = new Float32Array(N.length);
      legend();
      if (!N.some((n) => n.t === "person")) stage.insertAdjacentHTML("beforeend", `<div class="br-empty" id="br-none" style="pointer-events:none;align-items:flex-end;padding-bottom:70px">No people yet: register people and the frontal lobe fills with neurons.</div>`);
      else $("#br-none")?.remove();
    }

    function legend() {
      const cnt = {};
      for (const n of N) if (n.t !== "lobe" && n.t !== "core") cnt[n.l] = (cnt[n.l] || 0) + 1;
      const name = { people: peopleLabel, access: "Places & Access", vision: "Vision", comms: "Messages", routine: "Routines", system: "System" };
      $("#br-legend").innerHTML = Object.keys(name).map((l) =>
        `<span class="br-chip ${V.hide[l] ? "off" : ""}" data-l="${l}" title="${LOBES[l].part}: click to show / hide"><i style="color:${rgb(l)};background:${rgb(l)}"></i>${esc(name[l])} <small>${cnt[l] || 0}</small></span>`).join("");
      $$("#br-legend .br-chip").forEach((c) => (c.onclick = () => { V.hide[c.dataset.l] = !V.hide[c.dataset.l]; legend(); }));
    }

    const dark = () => document.documentElement.getAttribute("data-theme") !== "light";
    const col = (l) => (dark() ? LOBES[l] || LOBES.core : LOBES[l] || LOBES.core)[dark() ? "d" : "l"];
    const rgb = (l, a = 1) => { const c = col(l); return `rgba(${c[0]},${c[1]},${c[2]},${a})`; };
    const rgbk = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
    const visible = (n) => !V.hide[n.l] || n.t === "core" || n.t === "lobe";

    function resize() {
      const r = stage.getBoundingClientRect();
      dpr = Math.min(2, window.devicePixelRatio || 1);
      cvW = r.width; cvH = r.height;
      cv.width = Math.round(cvW * dpr); cv.height = Math.round(cvH * dpr);
      V.scale = Math.min(cvW, cvH * 1.25) * 0.52;
    }

    /* projection */
    let cyaw, syaw, cpit, spit;
    function proj(x, y, z, out, i) {
      y += 0.14;
      const x1 = x * cyaw + z * syaw, z1 = -x * syaw + z * cyaw;
      const y2 = y * cpit - z1 * spit, z2 = y * spit + z1 * cpit;
      const f = V.dist / (V.dist - z2), s = V.scale * V.zoom * f;
      out[0][i] = cvW / 2 + V.panX + x1 * s; out[1][i] = cvH / 2 + V.panY - y2 * s + 10; out[2][i] = z2; out[3][i] = f;
    }

    /* ---------------------------------------------------------------- drawing */
    function frame(now) {
      if (!alive) return;
      if (!document.body.contains(cv) || !onPage("brain")) { alive = false; return; }
      const dt = Math.min(0.05, (now - lastT) / 1000); lastT = now;
      if (document.hidden) { requestAnimationFrame(frame); return; }
      if (V.auto && !drag) V.yaw += dt * 0.11;
      cyaw = Math.cos(V.yaw); syaw = Math.sin(V.yaw); cpit = Math.cos(V.pitch); spit = Math.sin(V.pitch);
      const D = dark();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      // background
      const bg = ctx.createRadialGradient(cvW / 2, cvH / 2, 10, cvW / 2, cvH / 2, Math.max(cvW, cvH) * 0.75);
      if (D) { bg.addColorStop(0, "#111a3a"); bg.addColorStop(0.55, "#070c1f"); bg.addColorStop(1, "#03050d"); }
      else { bg.addColorStop(0, "#ffffff"); bg.addColorStop(0.6, "#f1f3fc"); bg.addColorStop(1, "#e4e8f7"); }
      ctx.fillStyle = bg; ctx.fillRect(0, 0, cvW, cvH);

      // cortex wire-mesh
      const cp = [new Float32Array(C.P.length), new Float32Array(C.P.length), new Float32Array(C.P.length), new Float32Array(C.P.length)];
      for (let i = 0; i < C.P.length; i++) proj(C.P[i][0], C.P[i][1], C.P[i][2], cp, i);
      const bucket = [new Path2D(), new Path2D(), new Path2D()];
      for (const [a, b] of C.E) {
        const z = (cp[2][a] + cp[2][b]) / 2, k = z < -0.25 ? 0 : z < 0.25 ? 1 : 2;
        bucket[k].moveTo(cp[0][a], cp[1][a]); bucket[k].lineTo(cp[0][b], cp[1][b]);
      }
      const mesh = D ? [[148, 163, 255], [0.05, 0.1, 0.19]] : [[71, 85, 160], [0.06, 0.11, 0.2]];
      ctx.lineWidth = 0.8;
      for (let k = 0; k < 3; k++) { ctx.strokeStyle = rgbk(mesh[0], mesh[1][k] * (V.sel ? 0.6 : 1)); ctx.stroke(bucket[k]); }
      // cortex nodes (tiny glints)
      ctx.fillStyle = rgbk(mesh[0], D ? 0.35 : 0.3);
      for (let i = 0; i < C.P.length; i += 2) if (cp[2][i] > 0) ctx.fillRect(cp[0][i] - 0.6, cp[1][i] - 0.6, 1.2, 1.2);

      // nodes
      const P = [PX, PY, PZ, PF];
      for (let i = 0; i < N.length; i++) { const p = N[i].pos; proj(p[0], p[1], p[2], P, i); }
      const sel = V.sel, near = new Set();
      if (sel) { near.add(sel.id); for (const [m] of adj.get(sel.id) || []) near.add(m.id); }

      ctx.globalCompositeOperation = D ? "lighter" : "source-over";
      // synapses
      const paths = new Map();
      for (const [a, b, k] of E) {
        if (!visible(a) || !visible(b)) continue;
        const hot = sel && (a === sel || b === sel);
        const z = (PZ[a.k] + PZ[b.k]) / 2, depth = z < 0 ? 0 : 1;
        const lobe = k === "tree" ? b.l : k === "seen" ? "vision" : k === "access" ? "access" : k === "msg" ? "comms" : k === "routine" ? "routine" : k === "family" ? "people" : "core";
        const key = `${lobe}|${k}|${depth}|${hot ? 1 : 0}`;
        let p = paths.get(key); if (!p) paths.set(key, (p = new Path2D()));
        p.moveTo(PX[a.k], PY[a.k]); p.lineTo(PX[b.k], PY[b.k]);
      }
      for (const [key, p] of paths) {
        const [lobe, k, depth, hot] = key.split("|");
        let a = EDGE_A[k] * (depth === "1" ? 1 : 0.5) * (D ? 1 : 1.25);
        if (sel) a = hot === "1" ? 0.9 : a * 0.18;
        ctx.strokeStyle = rgb(lobe, Math.min(1, a)); ctx.lineWidth = hot === "1" ? 1.6 : k === "tree" ? 0.7 : 1;
        ctx.stroke(p);
      }
      // neurons
      for (let i = 0; i < N.length; i++) {
        const n = N[i];
        if (!visible(n)) continue;
        const f = PF[i], z = PZ[i], depthA = 0.45 + 0.55 * Math.min(1, Math.max(0, (z + 0.9) / 1.6));
        let a = depthA;
        if (n.t === "person" && !n.i?.present) a *= 0.55;
        if (sel && !near.has(n.id)) a *= 0.16;
        const r = n.r * f * Math.max(0.75, Math.min(2.2, V.zoom)) * (cvW < 600 ? 0.85 : 1);
        const c = n.t === "person" && n.i?.late ? (D ? [251, 191, 36] : [180, 83, 9]) : n.t === "person" && n.i?.blocked ? KIND.bad : col(n.l);
        if (n.t === "core" || n.t === "lobe" || n.t === "role" || n.fl > 0.02 || n === sel || n === V.hover) {
          const g = r * (n.t === "core" ? 5 : 3.2) * (1 + n.fl * 1.5);
          const grd = ctx.createRadialGradient(PX[i], PY[i], 0, PX[i], PY[i], g);
          grd.addColorStop(0, rgbk(c, (D ? 0.55 : 0.35) * a + n.fl * 0.5)); grd.addColorStop(1, rgbk(c, 0));
          ctx.fillStyle = grd; ctx.beginPath(); ctx.arc(PX[i], PY[i], g, 0, 6.2832); ctx.fill();
        }
        ctx.fillStyle = rgbk(n.t === "core" && !D ? [79, 70, 229] : c, Math.min(1, a + n.fl));
        ctx.beginPath(); ctx.arc(PX[i], PY[i], Math.max(0.9, r), 0, 6.2832); ctx.fill();
        if (n.fl > 0.02) {   // a ring expands where a signal lands
          ctx.strokeStyle = rgbk(n.flc || c, n.fl); ctx.lineWidth = 1.5;
          ctx.beginPath(); ctx.arc(PX[i], PY[i], r + (1 - n.fl) * 22, 0, 6.2832); ctx.stroke();
          n.fl = Math.max(0, n.fl - dt * 1.1);
        }
      }
      // signals travelling along synapses
      drawPulses(dt, D);
      ctx.globalCompositeOperation = "source-over";
      labels(D, near);
      requestAnimationFrame(frame);
    }

    function labels(D, near) {
      ctx.textAlign = "center"; ctx.textBaseline = "bottom";
      const items = [];
      for (let i = 0; i < N.length; i++) {
        const n = N[i];
        if (!visible(n)) continue;
        let show = n.t === "core" || n.t === "lobe" || n === V.hover || n === V.sel ||
          (V.sel && near.has(n.id) && (near.size <= 14 || n.t !== "person"));
        if (!show && n.t === "role" && V.zoom > 0.9) show = true;
        if (!show && n.t === "group" && V.zoom > 1.6 && PZ[i] > 0) show = true;
        if (!show && n.t !== "person" && n.t !== "group" && V.zoom > 2.2 && PZ[i] > 0) show = true;
        if (show) items.push(n);
      }
      for (const n of items) {
        const i = n.k;
        let txt = n.t === "person" && !V.names ? initials(n.n) : n.n;
        if (n.t === "lobe") txt = (n.l === "people" ? peopleLabel : n.n);
        const big = n.t === "core" || n.t === "lobe";
        ctx.font = `${big ? 700 : 600} ${n.t === "core" ? 14 : big ? 12.5 : 11.5}px system-ui, -apple-system, Segoe UI, sans-serif`;
        const y = PY[i] - n.r * PF[i] * Math.max(1, V.zoom) - 5;
        ctx.lineWidth = 3.5; ctx.strokeStyle = D ? "rgba(3,6,18,.85)" : "rgba(255,255,255,.92)"; ctx.strokeText(txt, PX[i], y);
        ctx.fillStyle = n.t === "core" ? (D ? "#fff" : "#1e1b4b") : big ? rgb(n.l, 1) : D ? "#e2e8f0" : "#1e293b";
        ctx.fillText(txt, PX[i], y);
        if (n.t === "lobe") {
          ctx.font = "600 10px system-ui, sans-serif"; ctx.fillStyle = D ? "rgba(203,213,225,.7)" : "rgba(51,65,85,.7)";
          ctx.strokeText(LOBES[n.l].part, PX[i], y + 13); ctx.fillText(LOBES[n.l].part, PX[i], y + 13);
        }
      }
    }

    /* ---------------------------------------------------------------- signals */
    function pathFor(p) {
      const at = byId.get(p.at) || byId.get("L:vision");
      const person = p.person != null ? byId.get("P:" + p.person) : null;
      const out = [];
      if (p.k === "msg") {      // a message leaves the core, goes out through the channel to the person
        out.push(byId.get("core"), byId.get("L:comms"), at);
        if (person) out.push(person);
      } else {                  // a face is seen: device -> check-point -> person -> group -> role -> core
        out.push(at);
        const cpLink = (adj.get(at.id) || []).find(([m, k]) => k === "wire" && m.t === "checkpoint");
        if (cpLink) out.push(cpLink[0]);
        if (person) { out.push(person); let g = byId.get(person.p); if (g) { out.push(g); const r = byId.get(g.p); if (r) out.push(r); } }
        else out.push(byId.get("L:people"));
        out.push(byId.get("core"));
      }
      return out.filter(Boolean).filter((n, i, a) => i === 0 || n !== a[i - 1]);
    }
    function fire(p) {
      const path = pathFor(p);
      if (path.length < 2) return;
      pulses.push({ path, t: 0, dur: 0.55 + path.length * 0.32, c: KIND[p.k] || KIND.info });
      if (p.person != null) { const pn = byId.get("P:" + p.person); if (pn && p.k !== "msg" && pn.i) { pn.i.present = 1; pn.r = 2.3; } }
    }
    function drawPulses(dt, D) {
      for (const P of pulses) {
        P.t += dt / P.dur;
        const path = P.path, segs = path.length - 1, pos = Math.min(0.9999, P.t) * segs, si = Math.floor(pos), f = pos - si;
        for (let j = 0; j <= Math.min(si, segs - 1); j++) {                    // the lit trail
          const a = path[j], b = path[j + 1], end = j < si ? 1 : f;
          ctx.strokeStyle = rgbk(P.c, j < si ? 0.35 : 0.85); ctx.lineWidth = j < si ? 1.2 : 2;
          ctx.beginPath(); ctx.moveTo(PX[a.k], PY[a.k]); ctx.lineTo(PX[a.k] + (PX[b.k] - PX[a.k]) * end, PY[a.k] + (PY[b.k] - PY[a.k]) * end); ctx.stroke();
          if (j < si && !a._hit) { a._hit = 1; }
        }
        const a = path[si], b = path[Math.min(segs, si + 1)];
        const x = PX[a.k] + (PX[b.k] - PX[a.k]) * f, y = PY[a.k] + (PY[b.k] - PY[a.k]) * f;
        const g = ctx.createRadialGradient(x, y, 0, x, y, 14);
        g.addColorStop(0, rgbk(P.c, 1)); g.addColorStop(0.3, rgbk(P.c, 0.5)); g.addColorStop(1, rgbk(P.c, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 14, 0, 6.2832); ctx.fill();
        ctx.fillStyle = D ? "#fff" : rgbk(P.c, 1); ctx.beginPath(); ctx.arc(x, y, 2.2, 0, 6.2832); ctx.fill();
        const reached = Math.floor(Math.min(1, P.t) * segs + 1e-6);
        for (let j = P.lit || 0; j <= reached && j < path.length; j++) { path[j].fl = 1; path[j].flc = P.c; }
        P.lit = reached + 1;
      }
      pulses = pulses.filter((P) => P.t < 1);
      // ambient activity: faint sparks along random synapses so the brain breathes (not real signals)
      if (!V.sel && E.length && Math.random() < dt * 9) {
        const e = E[(Math.random() * E.length) | 0];
        if (visible(e[0]) && visible(e[1])) sparks.push({ a: e[0], b: e[1], t: 0, c: col(e[1].l) });
      }
      for (const s of sparks) {
        s.t += dt * 1.4;
        const x = PX[s.a.k] + (PX[s.b.k] - PX[s.a.k]) * s.t, y = PY[s.a.k] + (PY[s.b.k] - PY[s.a.k]) * s.t;
        ctx.fillStyle = rgbk(s.c, (D ? 0.8 : 0.6) * Math.sin(Math.PI * Math.min(1, s.t)));
        ctx.beginPath(); ctx.arc(x, y, 1.6, 0, 6.2832); ctx.fill();
      }
      sparks = sparks.filter((s) => s.t < 1);
    }
    function addFeed(p) {
      const what = p.k === "msg" ? `✉ ${p.type} · ${p.place}` : `${p.name || "Unknown face"} · ${p.place || "scanner"}`;
      const label = p.k === "bad" ? (p.type || "denied") : p.k === "msg" ? "" : (p.type || "seen");
      feed.unshift(`<div class="br-sig" style="--k:${rgbk(KIND[p.k] || KIND.info, 1)}"><b>${esc(p.ts || "")}</b> ${esc(what)} ${label ? `<span style="opacity:.7">· ${esc(label)}</span>` : ""}</div>`);
      feed = feed.slice(0, 5);
      $("#br-feed") && ($("#br-feed").innerHTML = feed.join(""));
    }
    async function poll(first) {
      if (!alive) return;
      try {
        const q = first ? "replay=14" : `e=${cursor.e || 0}&p=${cursor.p || 0}&d=${cursor.d || 0}&m=${cursor.m || 0}`;
        const r = await api("/api/brain/pulse?" + q);
        cursor = r.cursor;
        r.pulses.forEach((p, i) => setTimeout(() => { if (!alive) return; fire(p); addFeed(p); }, first ? i * 650 : i * 220));
        if (!first && r.pulses.length) { sigCount += r.pulses.filter((p) => p.k !== "msg").length; $("#br-sigs") && ($("#br-sigs").textContent = sigCount.toLocaleString()); }
        $("#br-live")?.classList.remove("off");
      } catch { $("#br-live")?.classList.add("off"); }
      later(() => poll(false), 3000);
    }
    async function refresh() {
      if (!alive) return;
      try { const d = await api("/api/brain"); load(d); renderStats(d.stats); sigCount = d.stats.signals_today || sigCount; } catch {}
      later(refresh, 90000);
    }

    /* ---------------------------------------------------------------- interaction */
    let drag = null, pinch = null;
    const ptrs = new Map();
    const pick = (mx, my) => {
      let best = null, bd = 1e9;
      for (let i = 0; i < N.length; i++) {
        const n = N[i];
        if (!visible(n)) continue;
        const d = (PX[i] - mx) ** 2 + (PY[i] - my) ** 2, lim = Math.max(9, n.r * PF[i] * V.zoom + 5) ** 2;
        if (d < lim && d - PZ[i] * 40 < bd) { bd = d - PZ[i] * 40; best = n; }
      }
      return best;
    };
    const local = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
    cv.addEventListener("pointerdown", (e) => {
      cv.setPointerCapture(e.pointerId); ptrs.set(e.pointerId, local(e));
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), z: V.zoom }; drag = null; }
      else drag = { x: e.clientX, y: e.clientY, moved: 0 };
    });
    cv.addEventListener("pointermove", (e) => {
      const [mx, my] = local(e);
      if (ptrs.has(e.pointerId)) ptrs.set(e.pointerId, [mx, my]);
      if (pinch && ptrs.size === 2) {
        const [a, b] = [...ptrs.values()];
        V.zoom = Math.max(0.6, Math.min(5, pinch.z * Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.d)); return;
      }
      if (drag) {
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
        if (e.shiftKey || e.buttons === 4) { V.panX += dx; V.panY += dy; }
        else { V.yaw += dx * 0.008; V.pitch = Math.max(-1.2, Math.min(1.2, V.pitch + dy * 0.006)); }
        cv.classList.add("drag"); return;
      }
      const n = pick(mx, my);
      V.hover = n;
      const tip = $("#br-tip");
      if (n) {
        tip.classList.remove("hidden"); tip.style.left = mx + "px"; tip.style.top = my + "px";
        tip.innerHTML = `<b>${esc(n.t === "person" && !V.names ? initials(n.n) : n.t === "lobe" && n.l === "people" ? peopleLabel : n.n)}</b>${esc(TYPE_NAME[n.t] || n.t)} · ${esc(LOBES[n.l]?.part || "")}${n.t === "person" ? (n.i?.present ? ` · <span style="color:#5eead4">in today ${esc(n.i.at || "")}</span>` : " · not seen today") : n.i?.count ? ` · ${n.i.count.toLocaleString()} people` : ""}`;
        cv.style.cursor = "pointer";
      } else { tip.classList.add("hidden"); cv.style.cursor = ""; }
    });
    const up = (e) => {
      ptrs.delete(e.pointerId);
      if (ptrs.size < 2) pinch = null;
      if (drag && drag.moved < 6) { const [mx, my] = local(e); select(pick(mx, my)); }
      drag = null; cv.classList.remove("drag");
    };
    cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
    cv.addEventListener("pointerleave", () => { V.hover = null; $("#br-tip")?.classList.add("hidden"); });
    cv.addEventListener("wheel", (e) => { e.preventDefault(); V.zoom = Math.max(0.6, Math.min(5, V.zoom * Math.exp(-e.deltaY * 0.0012))); }, { passive: false });
    cv.addEventListener("dblclick", () => { V.zoom = Math.min(5, V.zoom * 1.6); });

    function select(n, quiet) {
      V.sel = n || null;
      $("#br-panel")?.remove();
      if (!n) return;
      const links = (adj.get(n.id) || []).filter(([m]) => visible(m));
      const info = n.i || {};
      const rows = [];
      const kv = (k, v) => v !== undefined && v !== null && v !== "" && rows.push(`<span>${esc(k)}</span><b>${v}</b>`);
      if (n.t === "person") {
        kv("Status", info.present ? `<span class="badge ${info.late ? "b-amber" : "b-green"}">${info.late ? "Late" : "Present"} ${esc(info.at || "")}</span>` : `<span class="badge b-gray">Not seen today</span>`);
        kv("Code", esc(info.code || "")); kv("Role", esc(info.role || "")); kv("Group", esc(info.group || "—"));
        kv("Face enrolled", info.face ? "Yes" : "No"); if (info.blocked) kv("Access", `<span class="badge b-red">Blocked</span>`);
      } else {
        for (const [k, v] of Object.entries(info)) {
          if (["pid", "role"].includes(k) && n.t !== "group") continue;
          const label = { count: "People", sent_7d: "Sent (7 days)", questions_7d: "Questions (7 days)", conversations: "Conversations", linked: "Linked accounts",
            connected: "Connected", enabled: "Enabled", status: "Status", brand: "Brand", last_seen: "Last seen", kind: "Type", hours: "Hours", last: "Last result",
            attendance: "Counts attendance", time: "Time", teacher: "Teacher", room: "Room", day: "Day", active: "Active keys", plan: "Plan", cloud: "Cloud",
            on: "On", checkpoint: "Check-point", note: "Note", role: "Role", org_type: "Type", brandname: "Brand" }[k] || k;
          let val = v;
          if (["connected", "enabled", "attendance", "cloud"].includes(k)) val = v ? "Yes" : "No";
          if (k === "on") val = v === "1" ? "Yes" : "No";
          kv(label, esc(typeof val === "number" ? val.toLocaleString() : String(val)));
        }
      }
      kv("Brain region", esc(LOBES[n.l]?.part || "")); kv("Synapses", links.length.toLocaleString());
      const page = OPEN[n.t] ? OPEN[n.t](n) : null;
      const title = n.t === "person" && !V.names ? initials(n.n) : n.t === "lobe" && n.l === "people" ? peopleLabel : n.n;
      stage.insertAdjacentHTML("beforeend", `<div class="br-panel" id="br-panel">
        <div style="display:flex;align-items:center;gap:8px"><span class="br-dot" style="background:${rgb(n.l)};box-shadow:0 0 10px ${rgb(n.l)}"></span>
          <span class="muted small" style="font-weight:700;text-transform:uppercase;letter-spacing:.06em">${esc(TYPE_NAME[n.t] || n.t)}</span>
          <button class="x" id="br-x" style="margin-left:auto" aria-label="Close">✕</button></div>
        <h3>${esc(title)}</h3>
        <div class="br-kv">${rows.join("")}</div>
        ${page ? `<button class="btn small" id="br-open" style="width:100%;justify-content:center">Open ${esc(TYPE_NAME[n.t] || "")} page →</button>` : ""}
        ${links.length ? `<div class="muted small" style="margin-top:14px;font-weight:700">CONNECTED TO</div><div class="br-links">${links.slice(0, 60).map(([m, k]) =>
          `<a data-go="${esc(m.id)}"><span class="br-dot" style="background:${rgb(m.l)}"></span>${esc(m.t === "person" && !V.names ? initials(m.n) : m.t === "lobe" && m.l === "people" ? peopleLabel : m.n)}<span class="br-kind">${esc(EDGE_NAME[k] || k)}</span></a>`).join("")}
          ${links.length > 60 ? `<div class="muted small" style="padding:6px 8px">+ ${(links.length - 60).toLocaleString()} more</div>` : ""}</div>` : ""}
      </div>`);
      $("#br-x").onclick = () => select(null);
      if (!quiet && window.AuraPowers && DETAIL.has(n.t)) AuraPowers.inspect(n.id, { noFocus: true });
      $$("#br-panel [data-go]").forEach((a) => (a.onclick = () => select(byId.get(a.dataset.go))));
      if (page) $("#br-open").onclick = () => {
        if (n.t === "person" && info.pid) sessionStorage.setItem("as_people_q", info.code || n.n);
        location.hash = page;
      };
    }

    window.AuraPowers?.attach({ view: "classic", focus: (ref) => { const n = byId.get(ref); if (n) select(n, true); } });

    // search
    const q = $("#br-q"), res = $("#br-res");
    q.oninput = () => {
      const s = q.value.trim().toLowerCase();
      if (!s) { res.classList.add("hidden"); return; }
      const hits = N.filter((n) => n.t !== "core" && ((n.n || "").toLowerCase().includes(s) || (n.i?.code || "").toLowerCase().includes(s))).slice(0, 10);
      res.innerHTML = hits.length ? hits.map((n) => `<div data-go="${esc(n.id)}"><span class="br-dot" style="background:${rgb(n.l)}"></span>${esc(n.t === "person" && !V.names ? initials(n.n) : n.n)}<span class="br-kind">${esc(TYPE_NAME[n.t] || "")}</span></div>`).join("")
        : `<div class="muted">Nothing found${N.some((n) => n.t === "person") ? " (only people present today and a sample are drawn)" : ""}</div>`;
      res.classList.remove("hidden");
      $$("[data-go]", res).forEach((d) => (d.onclick = () => { const n = byId.get(d.dataset.go); res.classList.add("hidden"); q.value = ""; if (n) { V.hide[n.l] = false; legend(); select(n); V.zoom = Math.max(V.zoom, 1.3); } }));
    };
    q.onkeydown = (e) => { if (e.key === "Enter") $("[data-go]", res)?.click(); if (e.key === "Escape") { q.value = ""; res.classList.add("hidden"); } };

    $("#br-rot").onclick = (e) => { V.auto = !V.auto; e.currentTarget.classList.toggle("on", V.auto); };
    $("#br-reset").onclick = () => { V.yaw = 1.05; V.pitch = 0.22; V.zoom = 1; V.panX = V.panY = 0; select(null); };
    $("#br-names").onclick = (e) => { V.names = !V.names; e.currentTarget.classList.toggle("on", V.names); if (V.sel) select(V.sel); };
    $("#br-fs").onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else stage.requestFullscreen?.().catch(() => {}); };
    if (data.hide_names) $("#br-names").disabled = true;

    const ro = new ResizeObserver(() => resize());
    ro.observe(stage);
    resize();
    load(data);
    requestAnimationFrame((t) => { lastT = t; frame(t); });
    later(() => poll(true), 900);
    later(refresh, 90000);
  }

  Object.assign(pages, { brain: pageBrain });
})();
