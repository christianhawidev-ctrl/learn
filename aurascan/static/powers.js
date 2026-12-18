/* AuraScan 3.5: Organisation Brain powers.
   Tap any point -> a drawer with its PRECISE location (building › floor › room › check-point › camera,
   map pin, time to the second), how it is wired to everything else, and where its data is stored.
   Powers: Footsteps, Time travel, Omnipresence, Telepathy, X-ray, Sixth sense, Foresight, Oracle (+ Places).
   Map pictures come from OpenStreetMap when online; pins, paths and distances work offline too.
   Everything lives inside this closure; exposes window.AuraPowers. Read-only except "Places" (admins/operators). */
(() => {
  "use strict";
  const st = document.createElement("style");
  st.textContent = `
  .pw-bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:0 0 12px}
  .pw-ask{flex:1 1 260px;display:flex;gap:6px;align-items:center;min-width:220px;position:relative}
  .pw-ask input{flex:1;height:36px;border-radius:12px;padding:0 12px 0 34px;border:1px solid var(--line);background:var(--panel);color:var(--text);font:inherit;font-size:13.5px}
  .pw-ask .pw-orb{position:absolute;left:10px;top:9px;font-size:15px;pointer-events:none}
  .pw-chip{display:inline-flex;align-items:center;gap:6px;height:36px;padding:0 11px;border-radius:12px;border:1px solid var(--line);background:var(--panel);
    color:var(--text);font:600 12.5px/1 inherit;cursor:pointer;white-space:nowrap;position:relative;transition:transform .12s,border-color .12s}
  .pw-chip:hover{transform:translateY(-1px);border-color:#8b5cf6}
  .pw-chip.on{background:linear-gradient(135deg,rgba(139,92,246,.18),rgba(34,211,238,.14));border-color:#8b5cf6}
  .pw-chip .pw-n{position:absolute;top:-6px;right:-6px;min-width:18px;height:18px;border-radius:9px;background:#ef4444;color:#fff;font-size:10.5px;
    display:flex;align-items:center;justify-content:center;padding:0 5px;box-shadow:0 0 0 2px var(--bg)}
  .pw-drawer{position:fixed;right:14px;top:74px;bottom:14px;width:430px;max-width:calc(100vw - 28px);z-index:900;display:flex;flex-direction:column;
    background:var(--panel);border:1px solid var(--line);border-radius:18px;box-shadow:0 24px 70px rgba(2,6,23,.35);overflow:hidden;
    animation:pwIn .22s ease-out}
  @keyframes pwIn{from{opacity:0;transform:translateX(24px)}}
  .pw-head{display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid var(--line);
    background:linear-gradient(135deg,rgba(139,92,246,.10),rgba(34,211,238,.08))}
  .pw-head b{font-size:15px;flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pw-head button{width:32px;height:32px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;font-size:14px}
  .pw-body{overflow:auto;padding:14px;flex:1}
  .pw-sec{margin:14px 0 6px;font-size:10.5px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
  .pw-kv{display:grid;grid-template-columns:auto 1fr;gap:6px 14px;font-size:13px}
  .pw-kv span{color:var(--muted)} .pw-kv b{font-weight:650;word-break:break-word}
  .pw-loc{border:1px solid var(--line);border-radius:14px;padding:12px;background:linear-gradient(135deg,rgba(20,184,166,.08),rgba(139,92,246,.06))}
  .pw-crumb{display:flex;flex-wrap:wrap;gap:4px;align-items:center;font-size:13px;font-weight:650}
  .pw-crumb i{font-style:normal;color:var(--muted);font-weight:400}
  .pw-time{font-size:12.5px;color:var(--muted);margin-top:4px} .pw-time b{color:var(--text);font-variant-numeric:tabular-nums}
  .pw-map{position:relative;height:220px;border-radius:12px;overflow:hidden;margin-top:10px;touch-action:none;cursor:grab;
    background-color:#e8edf6;background-image:linear-gradient(rgba(100,116,139,.13) 1px,transparent 1px),linear-gradient(90deg,rgba(100,116,139,.13) 1px,transparent 1px);background-size:32px 32px}
  [data-theme="dark"] .pw-map{background-color:#0d1426}
  .pw-map.edit{cursor:crosshair}
  .pw-map .pw-tiles{position:absolute;inset:0} .pw-map .pw-tiles img{position:absolute;width:256px;height:256px;user-select:none;-webkit-user-drag:none;max-width:none}
  [data-theme="dark"] .pw-map .pw-tiles img{filter:brightness(.72) contrast(1.1) saturate(.8)}
  .pw-map svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
  .pw-map .pw-zm{position:absolute;right:8px;top:8px;display:flex;flex-direction:column;gap:4px;z-index:2}
  .pw-map .pw-zm button{width:28px;height:28px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;font-weight:800}
  .pw-map .pw-attr{position:absolute;right:4px;bottom:2px;font-size:9.5px;background:rgba(255,255,255,.75);color:#334155;padding:0 4px;border-radius:4px;z-index:2}
  .pw-map .pw-off{position:absolute;left:8px;bottom:6px;font-size:10.5px;background:rgba(15,23,42,.7);color:#e2e8f0;padding:2px 7px;border-radius:6px;z-index:2}
  .pw-list{display:flex;flex-direction:column;gap:2px}
  .pw-item{display:flex;gap:10px;align-items:center;padding:8px 9px;border-radius:10px;cursor:pointer;font-size:13px}
  .pw-item:hover{background:var(--soft-indigo)}
  .pw-item .pw-l{flex:1;min-width:0} .pw-item .pw-l div{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pw-item small{color:var(--muted);font-size:11.5px}
  .pw-item .pw-r{font-variant-numeric:tabular-nums;font-size:12px;color:var(--muted);white-space:nowrap}
  .pw-dot{width:9px;height:9px;border-radius:50%;flex-shrink:0}
  .pw-steps{position:relative;margin-left:6px;border-left:2px dashed rgba(139,92,246,.45);padding-left:14px}
  .pw-steps .pw-item{margin-left:-8px}
  .pw-steps .pw-item:before{content:"";position:absolute;left:-6px;width:10px;height:10px;border-radius:50%;background:#8b5cf6;box-shadow:0 0 0 3px rgba(139,92,246,.2)}
  .pw-steps .pw-item{position:relative}
  .pw-steps .pw-item.bad:before{background:#ef4444}
  .pw-bubble{border-radius:14px;padding:10px 12px;font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word;margin:6px 0}
  .pw-bubble.out{background:linear-gradient(135deg,#7c3aed,#2563eb);color:#fff;margin-left:30px}
  .pw-bubble.in{background:var(--soft-indigo);margin-right:30px}
  .pw-tags{display:flex;flex-wrap:wrap;gap:5px} .pw-tag{font-size:11.5px;padding:3px 8px;border-radius:8px;background:var(--soft-indigo);font-weight:600}
  .pw-alert{display:flex;gap:10px;padding:10px;border-radius:12px;border:1px solid var(--line);margin-bottom:8px;cursor:pointer}
  .pw-alert.s3{border-color:rgba(239,68,68,.55);background:rgba(239,68,68,.07)} .pw-alert.s2{border-color:rgba(245,158,11,.5);background:rgba(245,158,11,.06)}
  .pw-alert .pw-ai{font-size:20px;line-height:1}
  .pw-bar2{height:8px;border-radius:5px;background:var(--soft-indigo);overflow:hidden} .pw-bar2 i{display:block;height:100%;background:linear-gradient(90deg,#8b5cf6,#22d3ee)}
  .pw-slider{width:100%;accent-color:#8b5cf6}
  .pw-clock{font-size:28px;font-weight:800;font-variant-numeric:tabular-nums;letter-spacing:.02em}
  .pw-form{display:grid;grid-template-columns:1fr 1fr;gap:8px} .pw-form label{font-size:11.5px;color:var(--muted);display:flex;flex-direction:column;gap:3px}
  .pw-form input{height:34px;border-radius:9px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 9px;font:inherit;font-size:13px}
  .pw-form .full{grid-column:1/-1}
  .pw-snap{width:100%;border-radius:12px;margin-top:6px;display:block}
  .pw-ans{font-size:15px;line-height:1.5;padding:12px;border-radius:14px;background:linear-gradient(135deg,rgba(139,92,246,.12),rgba(34,211,238,.1))}
  .pw-ex{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px} .pw-ex button{font-size:12px;padding:6px 9px;border-radius:9px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer}
  .pw-how{font-size:12px;color:var(--muted);margin-top:4px} .pw-how b{color:var(--text)}
  .pw-frz{display:inline-block;font-size:10.5px;font-weight:700;padding:1px 7px;border-radius:7px;background:rgba(16,185,129,.14);color:#059669;margin-left:6px;vertical-align:1px}
  .pw-find{display:flex;gap:6px;align-items:center} .pw-find input{flex:1;height:40px;border-radius:12px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 12px;font:inherit;font-size:14px}
  .pw-fil{display:flex;flex-wrap:wrap;gap:5px;margin:8px 0} .pw-fil button{font-size:12px;padding:5px 9px;border-radius:9px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer}
  .pw-fil button.on{border-color:#8b5cf6;background:rgba(139,92,246,.14);font-weight:700} .pw-fil select{height:30px;border-radius:9px;border:1px solid var(--line);background:var(--panel);color:var(--text);font:inherit;font-size:12px;max-width:150px}
  .pw-av{width:38px;height:38px;border-radius:12px;flex:0 0 38px;display:grid;place-items:center;font-weight:800;font-size:13px;color:#fff;background:linear-gradient(135deg,#8b5cf6,#22d3ee);object-fit:cover}
  .pw-pill{display:inline-block;font-size:10.5px;font-weight:700;padding:1px 7px;border-radius:7px;margin-left:5px;vertical-align:1px;background:var(--soft-indigo)}
  .pw-pill.in{background:rgba(16,185,129,.16);color:#059669} .pw-pill.late{background:rgba(245,158,11,.18);color:#b45309} .pw-pill.leave{background:rgba(59,130,246,.15);color:#2563eb} .pw-pill.out{background:rgba(148,163,184,.2)}
  .pw-person .pw-l div{white-space:normal} .pw-person small{display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .pw-geo{border:1px dashed var(--line);border-radius:14px;padding:10px 12px;margin-top:4px;font-size:13px}
  .pw-sw{display:flex;align-items:center;gap:8px;font-size:13px;margin-top:8px;cursor:pointer} .pw-sw input{width:18px;height:18px;accent-color:#8b5cf6}
  .pw-xy{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;font-size:12px;color:var(--muted);margin-top:3px}
  .pw-xy code{font:600 12px ui-monospace,Menlo,Consolas,monospace;color:var(--text);background:rgba(139,92,246,.08);padding:1px 6px;border-radius:6px}
  .pw-xy button{font-size:11.5px;padding:2px 8px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer}
  .pw-tiles4{display:grid;grid-template-columns:repeat(auto-fit,minmax(78px,1fr));gap:6px;margin:8px 0}
  .pw-tiles4 div{border:1px solid var(--line);border-radius:12px;padding:8px;text-align:center} .pw-tiles4 b{display:block;font-size:20px} .pw-tiles4 small{color:var(--muted);font-size:11px}
  .pw-live{border:1px solid rgba(16,185,129,.5);background:rgba(16,185,129,.07);border-radius:14px;padding:10px;margin-top:4px}
  .pw-badge{display:inline-block;font-size:10.5px;font-weight:800;padding:2px 7px;border-radius:999px;margin-left:4px;vertical-align:middle}
  .pw-badge.live{background:#10b981;color:#fff} .pw-badge.lost{background:#f59e0b;color:#fff} .pw-badge.off{background:var(--line);color:var(--muted)} .pw-badge.bad{background:#ef4444;color:#fff}
  .pw-form{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px} .pw-form .full{grid-column:1/-1}
  .pw-form input,.pw-form select{height:34px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 9px;font:inherit;font-size:13px;min-width:0}
  .pw-lrow{display:flex;gap:6px;align-items:center;padding:7px 0;border-bottom:1px solid var(--line);font-size:13px} .pw-lrow .pw-l{flex:1;min-width:0}
  .pw-lrow button,.pw-lrow a{font-size:11.5px;padding:4px 8px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--text);cursor:pointer;text-decoration:none;white-space:nowrap}
  .pw-linkbox{margin-top:8px;padding:10px;border-radius:12px;background:var(--soft-indigo);font-size:12.5px;word-break:break-all}
  .pw-dbrow{border-top:1px solid var(--line);font-weight:600;color:#7c3aed !important}
  body.pw-open .br-panel,body.pw-open .b3-info{left:12px;right:auto}
  @media (min-width:1100px){body.pw-open main#main{padding-right:470px;transition:padding .2s}}
  @media (max-width:760px){
    .pw-drawer{left:6px;right:6px;top:auto;bottom:6px;width:auto;max-height:72vh;border-radius:18px 18px 14px 14px;animation:pwUp .22s ease-out}
    @keyframes pwUp{from{opacity:0;transform:translateY(30px)}}
    .pw-bar{flex-wrap:nowrap;overflow-x:auto;padding-bottom:4px} .pw-ask{flex:0 0 240px}
  }`;
  document.head.appendChild(st);

  const COL = { people: "#a78bfa", access: "#fbbf24", vision: "#22d3ee", comms: "#f472b6", routine: "#34d399", system: "#60a5fa", core: "#94a3b8" };
  const staff = () => S.user && ["admin", "operator"].includes(S.user.role);
  let ctx = null, data = null, stack = [], timers = [], drawerEl = null, current = null, lastX = null;
  const T = (fn, ms) => { const t = setTimeout(fn, ms); timers.push(t); return t; };
  const clearTimers = () => { timers.forEach(clearTimeout); timers = []; };
  const fmtDay = (ts) => { try { const d = new Date((ts || "").replace(" ", "T")); return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" }); } catch { return (ts || "").slice(0, 10); } };
  const ago = (ts) => { const d = new Date((ts || "").replace(" ", "T")); const s = (Date.now() - d) / 1000; if (!(s >= 0)) return ""; if (s < 60) return "just now"; if (s < 3600) return Math.round(s / 60) + " min ago"; if (s < 86400) return Math.round(s / 3600) + " h ago"; return Math.round(s / 86400) + " days ago"; };
  const todayStr = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };
  const dist = (a, b) => { const R = 6371000, p1 = a[0] * Math.PI / 180, p2 = b[0] * Math.PI / 180, dp = p2 - p1, dl = (b[1] - a[1]) * Math.PI / 180; const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2; return 2 * R * Math.asin(Math.min(1, Math.sqrt(h))); };

  /* ================================================================ MAP (OpenStreetMap tiles + offline pins) */
  function MapBox(el, opt = {}) {
    const box = document.createElement("div");
    box.className = "pw-map" + (opt.edit ? " edit" : "");
    if (opt.height) box.style.height = opt.height + "px";
    box.innerHTML = `<div class="pw-tiles"></div><svg></svg><div class="pw-zm"><button data-z="1" aria-label="Zoom in">+</button><button data-z="-1" aria-label="Zoom out">−</button></div>
      <div class="pw-attr">© OpenStreetMap</div>`;
    el.appendChild(box);
    const tiles = box.querySelector(".pw-tiles"), svg = box.querySelector("svg");
    let z = 18, cx = 0, cy = 0, fails = 0, okTiles = 0;
    let pins = opt.pins || [], path = opt.path || [];
    const W = () => box.clientWidth || 380, H = () => box.clientHeight || 220;
    const proj = (lat, lon, zz = z) => { const s = 256 * 2 ** zz, r = lat * Math.PI / 180; return [(lon + 180) / 360 * s, (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2 * s]; };
    const unproj = (x, y, zz = z) => { const s = 256 * 2 ** zz, lon = x / s * 360 - 180, n = Math.PI - 2 * Math.PI * y / s; return [180 / Math.PI * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n))), lon]; };
    function fit() {
      const pts = pins.concat(path.map((p) => ({ lat: p[0], lon: p[1] }))).filter((p) => p.lat != null);
      if (!pts.length) {      // nothing pinned yet: start over the country of this computer's time zone
        const tz = (Intl.DateTimeFormat().resolvedOptions().timeZone || "");
        const home = { "Africa/Nairobi": [-1.0, 37.5, 6], "Africa/Kampala": [1.3, 32.5, 7], "Africa/Dar_es_Salaam": [-6.3, 35, 6], "Africa/Lagos": [9, 8, 6],
          "Africa/Johannesburg": [-29, 25, 5], "Africa/Kigali": [-2, 30, 8], "Africa/Addis_Ababa": [9, 39, 6], "Africa/Accra": [7.9, -1, 7] }[tz];
        if (home) { z = home[2]; [cx, cy] = proj(home[0], home[1]); } else { z = 2; [cx, cy] = proj(10, 20); }
        return;
      }
      for (z = 19; z > 2; z--) {
        const xs = pts.map((p) => proj(p.lat, p.lon)), mnx = Math.min(...xs.map((a) => a[0])), mxx = Math.max(...xs.map((a) => a[0])), mny = Math.min(...xs.map((a) => a[1])), mxy = Math.max(...xs.map((a) => a[1]));
        if (mxx - mnx < W() - 70 && mxy - mny < H() - 70) { cx = (mnx + mxx) / 2; cy = (mny + mxy) / 2; break; }
      }
      if (pts.length === 1) z = Math.min(z, 18), [cx, cy] = proj(pts[0].lat, pts[0].lon);
    }
    function draw() {
      const w = W(), h = H(), x0 = cx - w / 2, y0 = cy - h / 2, n = 2 ** z;
      tiles.innerHTML = "";
      for (let tx = Math.floor(x0 / 256); tx <= Math.floor((x0 + w) / 256); tx++)
        for (let ty = Math.floor(y0 / 256); ty <= Math.floor((y0 + h) / 256); ty++) {
          if (ty < 0 || ty >= n) continue;
          const im = new Image();
          im.alt = ""; im.draggable = false; im.referrerPolicy = "strict-origin-when-cross-origin";
          im.style.left = Math.round(tx * 256 - x0) + "px"; im.style.top = Math.round(ty * 256 - y0) + "px";
          im.onerror = () => { im.remove(); if (++fails > 2 && !okTiles && !box.querySelector(".pw-off")) box.insertAdjacentHTML("beforeend", `<div class="pw-off">Map picture needs internet. The pins are still exact.</div>`); };
          im.onload = () => { okTiles++; box.querySelector(".pw-off")?.remove(); };
          im.src = `https://tile.openstreetmap.org/${z}/${((tx % n) + n) % n}/${ty}.png`;
          tiles.appendChild(im);
        }
      const P = (lat, lon) => { const [x, y] = proj(lat, lon); return [x - x0, y - y0]; };
      let s = "";
      const pp = path.filter((p) => p[0] != null).map((p) => P(p[0], p[1]));
      if (pp.length > 1) {
        s += `<polyline points="${pp.map((p) => p.join(",")).join(" ")}" fill="none" stroke="#8b5cf6" stroke-width="4" stroke-linejoin="round" stroke-linecap="round" opacity=".85"/>`;
        s += `<polyline points="${pp.map((p) => p.join(",")).join(" ")}" fill="none" stroke="#fff" stroke-width="1.5" stroke-dasharray="4 6" opacity=".9"><animate attributeName="stroke-dashoffset" from="20" to="0" dur="1s" repeatCount="indefinite"/></polyline>`;
      }
      pins.filter((p) => p.lat != null).forEach((p) => {
        const [x, y] = P(p.lat, p.lon), c = p.color || "#ef4444", r = p.r || 7;
        if (p.acc && p.acc > 3) { const m = proj(p.lat, p.lon); const m2 = proj(p.lat, p.lon + p.acc / (111320 * Math.cos(p.lat * Math.PI / 180))); s += `<circle cx="${x}" cy="${y}" r="${Math.max(r, m2[0] - m[0])}" fill="${c}" opacity=".12" stroke="${c}" stroke-opacity=".4"/>`; }
        if (p.pulse) s += `<circle cx="${x}" cy="${y}" r="${r}" fill="none" stroke="${c}" stroke-width="2"><animate attributeName="r" from="${r}" to="${r * 3.2}" dur="1.6s" repeatCount="indefinite"/><animate attributeName="opacity" from=".9" to="0" dur="1.6s" repeatCount="indefinite"/></circle>`;
        s += `<circle cx="${x}" cy="${y}" r="${r}" fill="${c}" stroke="#fff" stroke-width="2.2"/>`;
        if (p.n != null) s += `<text x="${x}" y="${y + 3.6}" text-anchor="middle" font-size="10" font-weight="800" fill="#fff">${esc(p.n)}</text>`;
        if (p.label) s += `<text x="${x + r + 5}" y="${y + 4}" font-size="11.5" font-weight="700" fill="#0f172a" stroke="#fff" stroke-width="3" paint-order="stroke">${esc(p.label)}</text>`;
      });
      svg.innerHTML = s;
      box.dataset.view = `${z},${Math.round(cx)},${Math.round(cy)},${w}x${h}`;
    }
    // interaction
    let drag = null, moved = false;
    box.addEventListener("pointerdown", (e) => { if (e.target.closest(".pw-zm")) return; drag = [e.clientX, e.clientY, cx, cy]; moved = false; box.setPointerCapture(e.pointerId); });
    box.addEventListener("pointermove", (e) => { if (!drag) return; const dx = e.clientX - drag[0], dy = e.clientY - drag[1]; if (Math.abs(dx) + Math.abs(dy) > 4) moved = true; cx = drag[2] - dx; cy = drag[3] - dy; if (moved) draw(); });
    box.addEventListener("pointerup", (e) => {
      if (drag && !moved && opt.edit && z >= 12) { const r = box.getBoundingClientRect(); const ll = unproj(cx - W() / 2 + (e.clientX - r.left), cy - H() / 2 + (e.clientY - r.top)); opt.onPick && opt.onPick(ll[0], ll[1]); }
      else if (drag && !moved && opt.edit) toast("Zoom in closer (+) before placing the pin.", "");
      drag = null;
    });
    const zoom = (d, mx, my) => { const nz = Math.max(2, Math.min(19, z + d)); if (nz === z) return; const w = W(), h = H(); mx = mx ?? w / 2; my = my ?? h / 2; const ll = unproj(cx - w / 2 + mx, cy - h / 2 + my); z = nz; const p = proj(ll[0], ll[1]); cx = p[0] - mx + w / 2; cy = p[1] - my + h / 2; draw(); };
    box.addEventListener("wheel", (e) => { e.preventDefault(); const r = box.getBoundingClientRect(); zoom(e.deltaY < 0 ? 1 : -1, e.clientX - r.left, e.clientY - r.top); }, { passive: false });
    box.querySelectorAll("[data-z]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); zoom(+b.dataset.z); }));
    fit(); draw();                                   // centre at once (a tap can come before the next frame)
    requestAnimationFrame(() => { if (!drag) { fit(); draw(); } });
    return { set(np, npath, refit = true) { pins = np || []; path = npath || []; if (refit) fit(); draw(); }, el: box };
  }

  /* ================================================================ DRAWER */
  function drawer(title, icon = "🧠") {
    if (!drawerEl || !drawerEl.isConnected) {
      drawerEl = document.createElement("div");
      drawerEl.className = "pw-drawer"; drawerEl.id = "pw-drawer";
      drawerEl.setAttribute("role", "dialog");
      drawerEl.innerHTML = `<div class="pw-head"><button id="pw-back" title="Back" aria-label="Back">‹</button><span id="pw-ico"></span><b id="pw-title"></b><button id="pw-x" title="Close" aria-label="Close">✕</button></div><div class="pw-body" id="pw-body"></div>`;
      (document.fullscreenElement || document.body).appendChild(drawerEl);
      drawerEl.querySelector("#pw-x").onclick = close;
      drawerEl.querySelector("#pw-back").onclick = back;
    }
    document.body.classList.add("pw-open");
    drawerEl.querySelector("#pw-title").textContent = title;
    drawerEl.querySelector("#pw-ico").textContent = icon;
    drawerEl.querySelector("#pw-back").style.visibility = stack.length > 1 ? "visible" : "hidden";
    const body = drawerEl.querySelector("#pw-body");
    body.scrollTop = 0;
    return body;
  }
  function push(fn) { stack.push(fn); if (stack.length > 25) stack.shift(); fn(); }
  function back() { clearTimers(); stack.pop(); const prev = stack[stack.length - 1]; if (prev) prev(); else close(); }
  function close() {
    clearTimers(); stack = []; current = null;
    drawerEl?.remove(); drawerEl = null;
    document.body.classList.remove("pw-open");
    document.querySelectorAll(".pw-chip.on").forEach((b) => b.classList.remove("on"));
    ctx?.highlight && ctx.highlight(null);
  }
  document.addEventListener("fullscreenchange", () => { if (drawerEl) (document.fullscreenElement || document.body).appendChild(drawerEl); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && drawerEl) close(); });
  window.addEventListener("hashchange", () => { if (!location.hash.startsWith("#brain")) close(); });

  const items = (arr, opts = {}) => `<div class="pw-list">${arr.map((x, i) => `<div class="pw-item" data-ref="${esc(x.ref || "")}" data-i="${i}">
      ${x.color ? `<span class="pw-dot" style="background:${x.color}"></span>` : ""}<div class="pw-l"><div>${esc(x.label)}</div>${x.sub ? `<small>${esc(x.sub)}</small>` : ""}</div>${x.right ? `<span class="pw-r">${esc(x.right)}</span>` : ""}</div>`).join("") || `<div class="muted small" style="padding:6px">${esc(opts.empty || "Nothing yet.")}</div>`}</div>`;
  const wireRefs = (root) => root.querySelectorAll(".pw-item[data-ref]").forEach((el) => { if (el.dataset.ref) el.onclick = () => inspect(el.dataset.ref); });

  /* exact coordinates: decimal, Plus Code (≈3 m, works offline), degrees-minutes-seconds */
  const OLC = "23456789CFGHJMPQRVWX";
  function plusCode(lat, lon) {
    lat = Math.min(Math.max(lat, -90), 90); if (lat === 90) lat -= 1e-9; lon = ((lon + 180) % 360 + 360) % 360 - 180;
    let la = Math.floor(Math.round((lat + 90) * 40000 * 1e6) / 1e6), lo = Math.floor(Math.round((lon + 180) * 32000 * 1e6) / 1e6);
    const grid = OLC[(la % 5) * 4 + (lo % 4)]; la = Math.floor(la / 5); lo = Math.floor(lo / 4);
    let p = ""; for (let i = 0; i < 5; i++) { p = OLC[la % 20] + OLC[lo % 20] + p; la = Math.floor(la / 20); lo = Math.floor(lo / 20); }
    return p.slice(0, 8) + "+" + p.slice(8) + grid;
  }
  function dms(lat, lon) {
    const one = (v, a, b) => { const h = v >= 0 ? a : b; v = Math.abs(v); const d = Math.floor(v), m = Math.floor((v - d) * 60), s = (v - d - m / 60) * 3600; return `${d}°${String(m).padStart(2, "0")}'${s.toFixed(1).padStart(4, "0")}"${h}`; };
    return one(lat, "N", "S") + " " + one(lon, "E", "W");
  }
  const fmtDist = (m) => m == null ? "" : m < 1000 ? Math.round(m) + " m" : (m / 1000).toFixed(1) + " km";
  // 3.7.1: Maps-ready coordinates (static/where.js); safe fallbacks if it is missing
  const AW = () => window.AuraWhere || { text: (a, o) => `${(+a).toFixed(6)}, ${(+o).toFixed(6)}`, url: (a, o) => `https://www.google.com/maps/search/?api=1&query=${(+a).toFixed(6)}%2C${(+o).toFixed(6)}`,
    xy: (a, o) => `${(+a).toFixed(6)}, ${(+o).toFixed(6)}`, buttons: () => "", roughNote: () => "", parse: () => null };
  const xyLine = (lat, lon) => lat == null ? "" : `<div class="pw-xy"><span>Plus Code <code>${plusCode(lat, lon)}</code></span><span><code>${dms(lat, lon)}</code></span>
      <button data-copy="${AW().text(lat, lon)}" title="Copies ${AW().text(lat, lon)}: paste it in the Google Maps search box">📋 Copy for Maps</button></div>`;
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("[data-copy]");
    if (!b) return;
    e.stopPropagation();
    const t = b.dataset.copy;
    if (window.AuraWhere && AuraWhere.parse(t) && !/^https?:/.test(t)) { AuraWhere.copy(t, b); return; }
    const done = () => { const o = b.textContent; b.textContent = "✓ Copied"; setTimeout(() => (b.textContent = o), 1500); };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t).then(done, () => prompt("Copy:", t));
    else { const ta = document.createElement("textarea"); ta.value = t; document.body.appendChild(ta); ta.select(); try { document.execCommand("copy"); done(); } catch { prompt("Copy:", t); } ta.remove(); }
  }, true);

  /* precise location card */
  function locCard(loc, when, opts = {}) {
    if (!loc) return `<div class="pw-loc"><div class="muted small">No place recorded yet.</div></div>`;
    const crumbs = (loc.text || "").split(" › ").filter(Boolean);
    const pin = loc.lat != null;
    const g = pin ? AW().url(loc.lat, loc.lon) : "";
    const rough = pin ? AW().roughNote(loc.acc) : "";
    return `<div class="pw-loc">
      <div class="pw-crumb">📍 ${crumbs.map((c, i) => `${i ? "<i>›</i>" : ""}<span>${esc(c)}</span>`).join("")}</div>
      ${when ? `<div class="pw-time">🕒 <b>${esc((when || "").slice(11, 19))}</b> · ${esc(fmtDay(when))} · ${esc(ago(when))}</div>` : ""}
      ${pin ? `<div class="pw-time">🌍 <b>${AW().xy(loc.lat, loc.lon)}</b>${loc.acc ? ` · ±${Math.round(loc.acc)} m` : ""}${loc.pin_from && loc.pin_from !== opts.self && !loc.how ? ` · pin of the ${esc(loc.pin_from)}` : ""}${loc.frozen ? `<span class="pw-frz" title="This place was saved together with the record at that moment">🔒 saved at capture</span>` : ""}</div>
        ${xyLine(loc.lat, loc.lon)}
        ${loc.how ? `<div class="pw-how">${String(loc.method || "").endsWith("gps") ? "📡" : "📌"} ${esc(loc.how)}</div>` : ""}
        ${rough ? `<div class="pw-how" style="color:#b45309">${esc(rough)}</div>` : ""}
        ${loc.gps && loc.method && !String(loc.method).endsWith("gps") ? `<div class="pw-how">GPS reading at that moment: ${AW().xy(loc.gps.lat, loc.gps.lon)} (±${Math.round(loc.gps.acc || 0)} m)</div>` : ""}
        <div class="pw-mapslot"></div>
        <div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"><a class="btn small" href="${g}" target="_blank" rel="noopener">Open in Google Maps ↗</a>
        <button class="btn small" data-aw-link="${AW().text(loc.lat, loc.lon)}" title="Copies a Google Maps link: paste it in WhatsApp, SMS or email; it opens the exact spot">🔗 Copy link</button>
        ${opts.edit && staff() ? `<button class="btn small" data-editplace>✏️ Change place</button>` : ""}</div>`
        : `<div class="muted small" style="margin-top:6px">${loc.exact ? "No map pin yet." : "Exact place not set yet."}</div>${loc.how ? `<div class="pw-how">📌 ${esc(loc.how)}</div>` : ""}
           ${opts.edit && staff() ? `<button class="btn small primary" data-editplace style="margin-top:8px">📍 Set the exact place (building, floor, room, map pin)</button>` : ""}`}
    </div>`;
  }
  function mountLoc(root, loc, opts = {}) {
    const slot = root.querySelector(".pw-mapslot");
    if (slot && loc && loc.lat != null) MapBox(slot, { pins: [{ lat: loc.lat, lon: loc.lon, acc: loc.acc, pulse: true, color: opts.color || "#ef4444", label: loc.checkpoint || "" }], height: opts.height });
    const b = root.querySelector("[data-editplace]");
    if (b && opts.edit) b.onclick = () => push(() => placeEditor(opts.edit, opts.title || "", loc));
  }

  /* ================================================================ INSPECT: tap any point */
  async function inspect(ref, opt = {}) {
    if (!ref) return;
    if (!opt.noFocus && ctx?.focus) { try { ctx.focus(ref); } catch {} }
    push(async () => {
      const body = drawer("Loading…", "🔎");
      body.innerHTML = `<div class="spinner"></div>`;
      let d;
      try { d = await api("/api/brain/node?id=" + encodeURIComponent(ref)); }
      catch (e) { body.innerHTML = `<div class="muted">${esc(e.message)}</div>`; return; }
      if (!drawerEl) return;
      const icon = { person: "👤", checkpoint: "🚪", camera: "📷", device: "🖐", kiosk: "📱", door: "🔐", sighting: "👁", message: "💬", channel: "📡" }[d.type] || "🧠";
      const b = drawer(d.title, icon);
      b.innerHTML = render(d);
      wireRefs(b);
      afterRender(b, d);
    });
  }
  const facts = (f) => `<div class="pw-kv">${Object.entries(f || {}).filter(([, v]) => v !== null && v !== undefined && v !== "").map(([k, v]) => `<span>${esc(k)}</span><b>${esc(typeof v === "number" ? v.toLocaleString() : v)}</b>`).join("")}</div>`;
  const stored = (s) => s && s.length ? `<div class="pw-sec">🩻 Where this data is stored</div><div class="pw-tags">${s.map((x) => `<span class="pw-tag">table <b>${esc(x.table)}</b>${x.ids ? " " + esc(x.ids) : ""}${x.rows != null ? ` · ${x.rows.toLocaleString()} rows` : ""}</span>`).join("")}</div>
      <div class="muted small" style="margin-top:6px">All in the database file on this computer (data/facerec.db). Faces never leave it.</div>` : "";
  const msgItem = (m) => ({ label: `${m.dir === "in" ? "← " : "→ "}${m.about ? m.about.name : m.to || m.channel}`, sub: m.preview, right: `${m.t}`, ref: m.ref, color: COL.comms });

  function render(d) {
    const open = d.page ? `<button class="btn small" data-open style="margin-top:12px;width:100%;justify-content:center">Open ${esc({ people: "the person's", cameras: "Cameras", devices: "Devices", doors: "Doors", messages: "Messages", instagram: "Instagram", live: "Live Recognition" }[d.page] || d.page)} page →</button>` : "";
    if (d.type === "person") {
      return `<div class="pw-sec">📍 Precise location now</div>${d.location ? locCard(d.location, d.when) + `<div class="muted small" style="margin-top:6px">${esc(d.what || "")} · from ${esc((d.last_ref || "").startsWith("EV") ? "a camera recognition" : (d.last_ref || "").startsWith("PS") ? "a gate pass" : (d.last_ref || "").startsWith("DP") ? "a face terminal" : "attendance")}</div>` : `<div class="pw-loc muted small">Not seen anywhere today.</div>`}
        ${!d.location && d.last_known ? `<div class="pw-sec">🕰 Last known precise location</div>${locCard(d.last_known.loc, d.last_known.when)}<div class="muted small" style="margin-top:6px">${esc(d.last_known.what || "")}</div>${d.last_known.ref ? `<button class="btn small" data-ref2="${esc(d.last_known.ref)}" style="margin-top:6px">👁 Open that moment</button>` : ""}` : ""}
        ${d.live_gps ? `<div class="pw-sec">📲 Live location from their phone <span class="pw-badge ${d.live_gps.status === "live" ? "live" : "lost"}">${d.live_gps.status === "live" ? "LIVE" : "SIGNAL LOST"}</span></div>
          <div class="pw-live">${locCard(d.live_gps.loc, d.live_gps.when).replace('<div class="pw-mapslot"></div>', '<div class="pw-livemap"></div>')}</div>` : ""}
        ${d.phone ? phoneBox(d) : ""}
        ${d.snap && d.last_ref ? `<img class="pw-snap" alt="Snapshot" src="${img("/api/events/" + d.last_ref.slice(3) + "/snapshot")}" onerror="this.remove()">` : ""}
        <div class="pw-sec">Who</div>${facts(d.facts)}
        ${d.steps && d.steps.length ? `<div class="pw-sec">👣 Footsteps today (${d.steps.length})</div><button class="btn small" data-trail style="margin-bottom:8px">👣 Show the path on the map</button><div class="pw-trailmap"></div>
          <div class="pw-steps">${d.steps.slice().reverse().map((s) => `<div class="pw-item ${s.k === "bad" ? "bad" : ""}" data-ref="${esc(s.ref || "")}"><div class="pw-l"><div>${esc(s.what)}</div><small>${esc(s.loc.text)}</small></div><span class="pw-r">${esc(s.t)}</span></div>`).join("")}</div>` : ""}
        ${d.saved_places && d.saved_places.length ? `<div class="pw-sec">🗂 Saved precise locations · last 30 days (${(d.saved_count || 0).toLocaleString()} stored)</div>
          <button class="btn small" data-savedmap style="margin-bottom:8px">🗺 Show them on the map</button><div class="pw-savedmap"></div>${items(d.saved_places.map((x) => ({ ...x, color: COL.access })))}` : ""}
        ${d.links && d.links.length ? `<div class="pw-sec">🔗 Connected people</div>${items(d.links)}` : ""}
        ${d.messages && d.messages.length ? `<div class="pw-sec">💬 Messages about this person</div>${items(d.messages.map(msgItem))}` : ""}
        ${stored(d.stored)}${open}`;
    }
    if (["checkpoint", "camera", "device", "kiosk", "door"].includes(d.type)) {
      return `<div class="pw-sec">📍 Precise location</div>${locCard(d.location, null, { edit: d.editable, self: d.type === "checkpoint" ? "check-point" : d.type })}
        ${d.geo ? geoBox(d) : ""}
        <div class="pw-sec">Details</div>${facts(d.facts)}
        ${d.things && d.things.length ? `<div class="pw-sec">🔌 How it is connected</div>${items(d.things.map((x) => ({ ...x, color: x.ref ? (x.ref[0] === "V" || x.ref[0] === "F" || x.ref[0] === "K" ? COL.vision : COL.access) : COL.core })))}` : ""}
        ${d.recent && d.recent.length ? `<div class="pw-sec">👁 Latest sightings here (tap for the exact moment)</div>${items(d.recent.map((x) => ({ ...x, color: COL.people })))}` : ""}
        ${stored(d.stored)}${open}`;
    }
    if (d.type === "sighting") {
      return `${d.snap_url ? `<img class="pw-snap" alt="Snapshot at that moment" src="${img(d.snap_url)}" onerror="this.remove()">` : ""}
        <div class="pw-sec">📍 Exactly where and when</div>${locCard(d.location, d.when)}
        <div class="pw-sec">What happened</div>${facts(d.facts)}
        ${d.person ? `<button class="btn small" data-ref2="${esc(d.person)}" style="margin-top:12px">👤 Open this person</button>` : ""}${stored(d.stored)}`;
    }
    if (d.type === "message") {
      const head = { "Channel": d.channel_name, "Direction": d.dir === "in" ? "received" : "sent", "To / from": d.to, "Exact time": d.ts, "Delivered at": d.sent_at, "Status": d.status, "Cost": d.cost, "Problem": d.error };
      return `<div class="pw-sec">💬 The message</div>
        ${d.body != null ? `<div class="pw-bubble ${d.dir === "in" ? "in" : "out"}">${esc(d.body || "(empty)")}</div>${d.answer ? `<div class="pw-bubble out">${esc(d.answer)}</div>` : ""}` : `<div class="pw-loc muted small">🔒 ${esc(d.locked || "")}</div>`}
        <div class="pw-time">🕒 <b>${esc(d.t)}</b> · ${esc(fmtDay(d.ts))} · ${esc(ago(d.ts))}</div>
        <div class="pw-sec">📍 Where it came from</div><div class="muted small" style="margin-bottom:8px">${esc(d.where_text || "")}</div>
        ${d.location ? locCard(d.location, d.trigger && d.trigger.ts) : ""}
        ${d.trigger && d.trigger.ref ? `<button class="btn small" data-ref2="${esc(d.trigger.ref)}" style="margin-top:8px">👁 Open the sighting that sent it</button>` : ""}
        ${d.about ? `<button class="btn small" data-ref2="${esc(d.about.node)}" style="margin-top:8px">👤 ${esc(d.about.name)}</button>` : ""}
        <div class="pw-sec">Details</div>${facts(head)}${stored([{ table: d.src.split(" ")[0], ids: d.src.split(" ")[1] }])}`;
    }
    if (d.type === "channel") {
      return `<div class="pw-sec">📡 Latest messages (tap to read)</div>${items(d.messages.map(msgItem), { empty: "No messages yet." })}${d.can_read ? "" : `<div class="muted small" style="margin-top:8px">🔒 Only admins and operators can read messages.</div>`}${open}`;
    }
    return `<div class="muted">No extra details for this point.</div>`;
  }
  function afterRender(b, d) {
    if (d.location) mountLoc(b, d.location, { edit: d.editable, title: d.title });
    b.querySelectorAll("[data-ref2]").forEach((x) => (x.onclick = () => inspect(x.dataset.ref2)));
    const o = b.querySelector("[data-open]");
    if (o) o.onclick = () => { if (d.q) sessionStorage.setItem("as_people_q", d.q); location.hash = d.page; };
    if (d.last_known && !d.location) {
      const lc = b.querySelectorAll(".pw-mapslot");
      if (lc[0] && d.last_known.loc.lat != null) MapBox(lc[0], { pins: [{ lat: d.last_known.loc.lat, lon: d.last_known.loc.lon, acc: d.last_known.loc.acc, pulse: true, color: "#f59e0b", label: d.last_known.loc.checkpoint || "" }] });
    }
    const sm = b.querySelector("[data-savedmap]");
    if (sm) sm.onclick = () => {
      sm.remove();
      const pts = d.saved_places.filter((x) => x.lat != null);
      const el = b.querySelector(".pw-savedmap");
      if (!pts.length) { el.innerHTML = `<div class="muted small">These saved places have no map pins.</div>`; return; }
      MapBox(el, { height: 250, pins: pts.slice().reverse().map((x, i) => ({ lat: x.lat, lon: x.lon, n: i + 1, r: 9, color: i === pts.length - 1 ? "#ef4444" : "#8b5cf6", label: (x.t || "").slice(5, 16), pulse: i === pts.length - 1 })) });
    };
    if (d.geo) wireGeo(b, d);
    if (d.live_gps) {
      const lm = b.querySelector(".pw-livemap"), L = d.live_gps.loc;
      if (lm && L.lat != null) MapBox(lm, { height: 230, path: ((d.phone && d.phone.path) || []).map((p) => [p.lat, p.lon]),
        pins: [{ lat: L.lat, lon: L.lon, acc: L.acc, pulse: true, color: "#10b981", label: (d.live_gps.when || "").slice(11, 16) }] });
    }
    if (d.phone) wirePhone(b, d);
    const tb = b.querySelector("[data-trail]");
    if (tb) tb.onclick = () => { tb.remove(); trailMap(b.querySelector(".pw-trailmap"), d.steps); ctx?.trail && ctx.trail(d.id, d.steps); };
  }
  function trailMap(el, steps) {
    const pts = [], pins = [];
    let last = null, n = 0;
    steps.forEach((s) => {
      if (s.loc.lat == null) return;
      const k = s.loc.lat + "," + s.loc.lon;
      if (k === last) return; last = k; n++;
      pts.push([s.loc.lat, s.loc.lon]);
      pins.push({ lat: s.loc.lat, lon: s.loc.lon, n, color: s.k === "bad" ? "#ef4444" : "#8b5cf6", r: 9, label: s.t.slice(0, 5) });
    });
    if (!pins.length) { el.innerHTML = `<div class="muted small" style="margin-bottom:8px">These places have no map pins yet. Set them in 📍 Places.</div>`; return; }
    pins[pins.length - 1].pulse = true; pins[pins.length - 1].color = "#ef4444";
    let m = 0; for (let i = 1; i < pts.length; i++) m += dist(pts[i - 1], pts[i]);
    el.insertAdjacentHTML("beforeend", `<div class="muted small">${pins.length} places · about ${Math.round(m)} m walked · last place pulses</div>`);
    MapBox(el, { pins, path: pts, height: 260 });
  }

  /* ================================================================ LIVE LOCATION of a device (3.6) */
  function geoBox(d) {
    const g = d.geo, L = g.last;
    const src = { scanner: "Live Recognition screen", tablet: "gate tablet", "locate link": "phone at the spot" };
    return `<div class="pw-sec">📡 Location capture</div><div class="pw-geo">
      ${L ? `<div>Last GPS reading: <b>${esc(L.ts.slice(11, 19))}</b> · ${esc(fmtDay(L.ts))} · ±${Math.round(L.acc || 0)} m ${L.good ? "✅" : "⚠️ rough"} · from ${esc(src[L.source] || L.source || "device")}</div>
        ${g.moved_m != null ? `<div class="muted small" style="margin-top:3px">${g.moved_m > 60 && !g.moving ? `⚠️ <b>${g.moved_m} m</b> from its pinned place` : `${g.moved_m} m from its pinned place`}</div>` : ""}
        <div class="muted small" style="margin-top:3px">${g.fixes_today} readings today${g.pinned_by ? ` · pin set by ${esc(g.pinned_by)}` : ""}</div>`
        : `<div class="muted small">No GPS reading from this ${esc(d.type === "checkpoint" ? "place" : "device")} yet. ${d.type === "checkpoint" ? "Live Recognition screens and gate tablets named after it send their GPS automatically." : "Use the link below on a phone standing at it."}</div>`}
      ${g.moving || (g.path && g.path.length > 1) ? `<div class="pw-sec" style="margin-top:8px">🛣 Route today</div><div class="pw-routemap"></div>` : ""}
      ${g.can_edit ? `<label class="pw-sw"><input type="checkbox" data-moving ${g.moving ? "checked" : ""}> Moving device (bus, trip): follow it instead of warning when it moves</label>
        <button class="btn small" data-mklink style="margin-top:8px">📲 Capture the exact location with a phone</button><div class="pw-linkres"></div>` : ""}
    </div>`;
  }
  function wireGeo(b, d) {
    const g = d.geo;
    const rm = b.querySelector(".pw-routemap");
    if (rm && g.path && g.path.length) MapBox(rm, { height: 230, path: g.path.map((p) => [p[0], p[1]]),
      pins: [{ lat: g.path[0][0], lon: g.path[0][1], color: "#8b5cf6", r: 7, label: g.path[0][2].slice(0, 5) }, { lat: g.path[g.path.length - 1][0], lon: g.path[g.path.length - 1][1], color: "#ef4444", pulse: true, label: g.path[g.path.length - 1][2].slice(0, 5) }] });
    const mv = b.querySelector("[data-moving]");
    if (mv) mv.onchange = async () => {
      try { await api("/api/geo/device", { method: "PUT", body: { ttype: g.dtype, tkey: g.dkey, moving: mv.checked } }); toast(mv.checked ? "Marked as a moving device. Its route will be followed." : "Marked as fixed. AuraScan will warn if it moves.", "ok"); }
      catch (e) { mv.checked = !mv.checked; toast(e.message, "err"); }
    };
    const mk = b.querySelector("[data-mklink]");
    if (mk) mk.onclick = async () => {
      mk.disabled = true;
      try {
        const r = await api("/api/geo/links", { method: "POST", body: { ttype: g.dtype, tkey: g.dkey, days: 7 } });
        const base = location.protocol === "https:" ? location.origin : `https://${location.hostname}:8443`;
        const url = base + r.path, url2 = location.origin + r.path;
        const msg = `AuraScan: open this on the phone at ${r.name} (${r.what}) and tap "Find my exact location", then "Save": ${url}`;
        b.querySelector(".pw-linkres").innerHTML = `<div class="pw-linkbox"><b>Open this link on a phone standing at ${esc(r.name)}</b> (valid ${r.days} days):<br>
          <span class="mono">${esc(url)}</span>${url2 !== url ? `<br><span class="muted">On this network without https: ${esc(url2)}</span>` : ""}
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px"><button class="btn small" data-copy>📋 Copy link</button>
          <a class="btn small" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(msg)}">💬 Send by WhatsApp</a></div>
          <div class="muted small" style="margin-top:6px">For a DroidCam phone: open the link in the phone's browser next to the DroidCam app. For a moving device, tick "Moving device" on that page and leave it open.</div></div>`;
        b.querySelector("[data-copy]").onclick = () => { navigator.clipboard?.writeText(url).then(() => toast("Link copied", "ok"), () => prompt("Copy this link:", url)); };
      } catch (e) { toast(e.message, "err"); }
      mk.disabled = false;
    };
  }

  /* ================================================================ PLACE EDITOR */
  function placeEditor(ed, title, loc) {
    const body = drawer("Exact place: " + title, "📍");
    const own = loc || {};
    let lat = own.pin_from && own.pin_from !== ed.ttype.replace("checkpoint", "check-point") ? null : own.lat, lon = lat == null ? null : own.lon, acc = lat == null ? null : own.acc;
    body.innerHTML = `<div class="muted small" style="margin-bottom:10px">Stand at the spot with your phone and tap <b>Use my location</b>, or tap the map. Building, floor and room make it exact even inside one building.</div>
      <div class="pw-form">
        <label>Building / block<input id="pe-b" maxlength="80" placeholder="e.g. Block B" value="${esc(own.building || "")}"></label>
        <label>Floor<input id="pe-f" maxlength="80" placeholder="e.g. Ground, 1, 2" value="${esc(own.floor || "")}"></label>
        <label class="full">Room / spot<input id="pe-r" maxlength="80" placeholder="e.g. Library entrance, left door" value="${esc(own.room || "")}"></label>
        <label class="full">Note<input id="pe-n" maxlength="200" placeholder="e.g. camera above the door, facing in" value="${esc(own.note || "")}"></label>
        <label class="full">Coordinates for Google Maps (paste anything: -4.0435, 39.6682 · a Google Maps link · 4°02'36.6"S 39°40'05.5"E)<input id="pe-ll" data-aw-pair placeholder="-4.043500, 39.668200" value="${lat != null ? AW().text(lat, lon) : ""}"></label>
        <label>Latitude<input id="pe-lat" data-aw-lat inputmode="decimal" placeholder="-4.043500" value="${lat != null ? lat : ""}"></label>
        <label>Longitude<input id="pe-lon" data-aw-lon inputmode="decimal" placeholder="39.668200" value="${lon != null ? lon : ""}"></label>
      </div>
      <div id="pe-maps" style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"></div>
      <div style="display:flex;gap:6px;margin-top:10px;flex-wrap:wrap"><button class="btn small" id="pe-gps">📍 Use my location</button><span class="muted small" id="pe-acc" style="align-self:center"></span></div>
      <div id="pe-map"></div>
      <div style="display:flex;gap:6px;margin-top:12px"><button class="btn primary" id="pe-save">Save place</button>${own.exact ? `<button class="btn danger" id="pe-del">Remove</button>` : ""}</div>`;
    const map = MapBox(body.querySelector("#pe-map"), { edit: true, height: 240, pins: lat != null ? [{ lat, lon, acc, pulse: true }] : [], onPick: (a, o) => setPin(a, o, null) });
    function setPin(a, o, ac) {
      lat = +a.toFixed(7); lon = +o.toFixed(7); acc = ac;
      body.querySelector("#pe-lat").value = lat; body.querySelector("#pe-lon").value = lon;
      body.querySelector("#pe-acc").textContent = ac ? `±${Math.round(ac)} m` + (ac > 100 ? " ⚠️ rough: use a phone outdoors for an exact spot" : "") : "pin placed";
      map.set([{ lat, lon, acc, pulse: true }], [], false);
      peSync();
    }
    function peSync(fromPair) {
      const ll = body.querySelector("#pe-ll"), la = body.querySelector("#pe-lat"), lo = body.querySelector("#pe-lon");
      if (fromPair) { const p = AW().parse(ll.value); if (p) { la.value = p.lat; lo.value = p.lon; } }
      const a = parseFloat(la.value), o = parseFloat(lo.value), ok = isFinite(a) && isFinite(o) && Math.abs(a) <= 90 && Math.abs(o) <= 180;
      if (!fromPair && ok && document.activeElement !== ll) ll.value = AW().text(a, o);
      body.querySelector("#pe-maps").innerHTML = ok ? AW().buttons(a, o) : "";
    }
    body.querySelector("#pe-ll").addEventListener("change", () => { peSync(true); const p = AW().parse(body.querySelector("#pe-ll").value); if (p) { setPin(p.lat, p.lon, null); map.set([{ lat: p.lat, lon: p.lon, pulse: true }], [], true); } });
    const typed = () => { const a = parseFloat(body.querySelector("#pe-lat").value.replace(",", ".")), o = parseFloat(body.querySelector("#pe-lon").value.replace(",", "."));
      if (isFinite(a) && isFinite(o) && Math.abs(a) <= 90 && Math.abs(o) <= 180) { setPin(a, o, null); map.set([{ lat: a, lon: o, pulse: true }], [], true); } else peSync(); };
    body.querySelector("#pe-lat").addEventListener("change", typed);
    body.querySelector("#pe-lon").addEventListener("change", typed);
    setTimeout(() => peSync(), 0);
    if (lat == null && data) {   // start the map where other pins are
      api("/api/places").then((r) => { const p = r.places.find((x) => x.loc.lat != null); if (p && lat == null) map.set([], [[p.loc.lat, p.loc.lon]]); }).catch(() => {});
    }
    body.querySelector("#pe-gps").onclick = () => {
      if (!navigator.geolocation) return toast("This browser cannot share its location.", "err");
      if (!window.isSecureContext) toast("Phones only share location on https or on this computer. Tap the map instead, or open AuraScan with https.", "err");
      body.querySelector("#pe-acc").textContent = "Finding you… (combining GPS readings for an exact spot)";
      if (window.AuraWhere) {
        AuraWhere.best({ seconds: 15, target: 8, onProgress: (c) => { if (c) body.querySelector("#pe-acc").textContent = `±${Math.round(c.acc)} m · ${c.samples} reading${c.samples === 1 ? "" : "s"}…`; } })
          .then((c) => setPin(c.lat, c.lon, c.acc), (e) => { body.querySelector("#pe-acc").textContent = ""; toast("Location not available: " + e.message, "err"); });
        return;
      }
      navigator.geolocation.getCurrentPosition((p) => setPin(p.coords.latitude, p.coords.longitude, p.coords.accuracy),
        (e) => { body.querySelector("#pe-acc").textContent = ""; toast("Location not available: " + e.message, "err"); }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 });
    };
    body.querySelector("#pe-save").onclick = async () => {
      { const p = AW().parse(body.querySelector("#pe-ll").value), a0 = body.querySelector("#pe-lat").value.trim();
        if (p && (!a0 || document.activeElement === body.querySelector("#pe-ll"))) { body.querySelector("#pe-lat").value = p.lat; body.querySelector("#pe-lon").value = p.lon; } }
      const la = body.querySelector("#pe-lat").value.trim().replace(",", "."), lo = body.querySelector("#pe-lon").value.trim().replace(",", ".");
      const pay = { ttype: ed.ttype, tkey: ed.tkey, building: body.querySelector("#pe-b").value, floor: body.querySelector("#pe-f").value,
        room: body.querySelector("#pe-r").value, note: body.querySelector("#pe-n").value, lat: la ? +la : null, lon: lo ? +lo : null, acc: acc || null };
      if ((pay.lat == null) !== (pay.lon == null) || (pay.lat != null && (isNaN(pay.lat) || isNaN(pay.lon)))) return toast("Give both latitude and longitude, or neither.", "err");
      try { await api("/api/places", { method: "PUT", body: pay }); toast("Place saved ✓", "ok"); back(); }
      catch (e) { toast(e.message, "err"); }
    };
    const del = body.querySelector("#pe-del");
    if (del) del.onclick = async () => { try { await api(`/api/places/${ed.ttype}/${encodeURIComponent(ed.tkey)}`, { method: "DELETE" }); toast("Place removed", "ok"); back(); } catch (e) { toast(e.message, "err"); } };
  }

  /* ================================================================ POWERS */
  const POWERS = [
    ["find", "🔎", "Find person", "Search the whole database: name, code, phone, guardian, group, or a photo. Shows the last precise location."],
    ["footsteps", "👣", "Footsteps", "Follow one person's exact path today"],
    ["time", "⏳", "Time travel", "Where everyone was at any minute"],
    ["omni", "👁", "Omnipresence", "Where everyone is right now"],
    ["telepathy", "💬", "Telepathy", "Read the messages"],
    ["xray", "🩻", "X-ray", "How the database, cameras and gates are wired"],
    ["sense", "⚡", "Sixth sense", "Strange things noticed today"],
    ["foresight", "🔮", "Foresight", "Who will likely be absent or late"],
    ["places", "📍", "Places", "Set exact places and map pins"],
    ["checkin", "📲", "Phone check-in", "Exact GPS of people: check-in links for their own phones, live location during a shift"],
  ];
  function bar(host) {
    host.innerHTML = `<div class="pw-bar"><div class="pw-ask"><span class="pw-orb">🗣</span><input id="pw-q" placeholder="Ask the brain… e.g. where is Amina?" aria-label="Ask the brain" maxlength="300">
        ${("webkitSpeechRecognition" in window || "SpeechRecognition" in window) ? `<button class="pw-chip" id="pw-mic" title="Speak your question" aria-label="Speak">🎙</button>` : ""}</div>
      ${POWERS.map(([k, ic, n, h]) => `<button class="pw-chip" data-pw="${k}" title="${esc(h)}">${ic} ${n}</button>`).join("")}</div>`;
    host.querySelectorAll("[data-pw]").forEach((b) => (b.onclick = () => power(b.dataset.pw)));
    const q = host.querySelector("#pw-q");
    q.onkeydown = (e) => { if (e.key === "Enter" && q.value.trim()) { oracle(q.value.trim()); q.value = ""; } };
    const mic = host.querySelector("#pw-mic");
    if (mic) mic.onclick = () => {
      const R = window.SpeechRecognition || window.webkitSpeechRecognition, r = new R();
      r.lang = (localStorage.getItem("as_lang") || "en") === "sw" ? "sw-KE" : "en-GB"; r.interimResults = false;
      mic.classList.add("on"); r.onend = () => mic.classList.remove("on");
      r.onresult = (e) => { const t = e.results[0][0].transcript; q.value = t; oracle(t, true); };
      r.onerror = () => toast("Could not hear you. Type the question instead.", "err");
      try { r.start(); } catch {}
    };
    // the sixth-sense badge
    api("/api/brain/sense").then((r) => { const n = r.alerts.filter((a) => a.sev >= 2).length; const b = host.querySelector('[data-pw="sense"]'); if (n && b) b.insertAdjacentHTML("beforeend", `<span class="pw-n">${n > 99 ? "99+" : n}</span>`); }).catch(() => {});
  }
  function power(k) {
    document.querySelectorAll(".pw-chip.on").forEach((b) => b.classList.remove("on"));
    document.querySelector(`[data-pw="${k}"]`)?.classList.add("on");
    clearTimers(); stack = []; ctx?.highlight && ctx.highlight(null);
    if (k === "xray") { if (ctx?.view !== "xray" && window.AuraBrainSetView) { window.AuraBrainSetView("xray"); return; } return push(() => xrayPanel(lastX)); }
    if (k === "find") return push(() => findPanel(findState.q));
    push({ footsteps: footstepsPanel, time: () => timePanel(false), omni: () => timePanel(true), telepathy: telepathyPanel, sense: sensePanel, foresight: foresightPanel, places: placesPanel, checkin: checkinPanel }[k]);
  }

  // ---- 1 footsteps
  function footstepsPanel(pid) {
    const body = drawer("Footsteps", "👣");
    const people = (data?.nodes || []).filter((n) => n.t === "person");
    body.innerHTML = `<div class="muted small">Pick a person to see every place they were today, in order, with exact times.</div>
      <input id="fs-q" class="input" placeholder="Type a name or code…" style="width:100%;margin:10px 0;height:36px;border-radius:10px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 10px">
      <div id="fs-res"></div><div id="fs-out"></div>`;
    const q = body.querySelector("#fs-q"), res = body.querySelector("#fs-res");
    const list = (s) => {
      s = s.toLowerCase();
      const hits = people.filter((n) => !s ? n.i?.present : (n.n.toLowerCase().includes(s) || (n.i?.code || "").toLowerCase().includes(s))).slice(0, 8);
      res.innerHTML = items(hits.map((n) => ({ label: n.n, sub: `${n.i?.group || n.i?.role || ""}${n.i?.present ? " · in at " + (n.i.at || "") : " · not seen today"}`, ref: n.id, color: n.i?.present ? "#34d399" : "#94a3b8" })), { empty: "No one found." });
      res.querySelectorAll(".pw-item").forEach((el) => (el.onclick = () => show(+el.dataset.ref.slice(2))));
    };
    q.oninput = () => list(q.value.trim()); list("");
    async function show(id) {
      res.innerHTML = ""; const out = body.querySelector("#fs-out"); out.innerHTML = `<div class="spinner"></div>`;
      const f = await api("/api/brain/footsteps?pid=" + id).catch((e) => ({ error: e.message }));
      if (f.error) { out.innerHTML = esc(f.error); return; }
      ctx?.focus && ctx.focus("P:" + id);
      out.innerHTML = `<div class="pw-ans"><b>${esc(f.person.name)}</b> · ${esc(f.person.group || f.person.role || "")}<br>${f.steps.length ? `${f.steps.length} traces at ${f.places.length} places${f.walked_m ? ` · about ${f.walked_m} m walked` : ""}` : "Not seen anywhere today."}</div>
        <div class="pw-trailmap" style="margin-top:10px"></div>
        <div class="pw-steps" style="margin-top:10px">${f.steps.slice().reverse().map((s) => `<div class="pw-item ${s.k === "bad" ? "bad" : ""}" data-ref="${esc(s.ref || "")}"><div class="pw-l"><div>${esc(s.what)}</div><small>${esc(s.loc.text)}</small></div><span class="pw-r">${esc(s.t)}</span></div>`).join("")}</div>
        <button class="btn small" data-ref2="P:${id}" style="margin-top:10px">👤 Open the person</button>`;
      if (f.steps.length) { trailMap(out.querySelector(".pw-trailmap"), f.steps); ctx?.trail && ctx.trail("P:" + id, f.steps); }
      wireRefs(out); out.querySelectorAll("[data-ref2]").forEach((x) => (x.onclick = () => inspect(x.dataset.ref2)));
    }
    if (pid) show(pid);
  }

  // ---- 2/3 time travel + omnipresence
  async function timePanel(live, day) {
    day = day || todayStr();
    const body = drawer(live ? "Omnipresence: where everyone is now" : "Time travel", live ? "👁" : "⏳");
    body.innerHTML = `<div class="spinner"></div>`;
    let tl;
    try { tl = await api("/api/brain/timeline?day=" + day); } catch (e) { body.innerHTML = esc(e.message); return; }
    if (!drawerEl) return;
    const first = tl.steps.length ? tl.steps[0][0] : 6 * 3600;
    let t = live ? tl.now : Math.min(tl.now, Math.max(first, 8 * 3600));
    body.innerHTML = `${live ? `<div class="muted small">Last place each person was seen today. Updates by itself every 15 seconds.</div>` :
      `<div style="display:flex;gap:8px;align-items:center"><input type="date" id="tt-day" value="${day}" max="${todayStr()}" style="height:34px;border-radius:9px;border:1px solid var(--line);background:var(--panel);color:var(--text);padding:0 8px">
        <button class="btn small" id="tt-play">▶ Play the day</button></div>`}
      <div style="display:flex;align-items:baseline;gap:10px;margin-top:10px"><span class="pw-clock" id="tt-clock"></span><span class="muted small" id="tt-sum"></span></div>
      ${live ? "" : `<input type="range" class="pw-slider" id="tt-s" min="${Math.max(0, first - 600)}" max="${tl.now}" step="60" value="${t}">`}
      <div id="tt-map"></div><div class="pw-sec">Places</div><div id="tt-list"></div>`;
    const map = MapBox(body.querySelector("#tt-map"), { height: 240, pins: [] });
    let fitted = false;
    function at(sec) {
      const where = new Map();
      for (const [s, pid, pi] of tl.steps) { if (s > sec) break; where.set(pid, [pi, s]); }
      const byPlace = new Map(); let gone = 0;
      for (const [pid, [pi, s]] of where) { if (pi < 0) { gone++; continue; } if (!byPlace.has(pi)) byPlace.set(pi, []); byPlace.get(pi).push([pid, s]); }
      return { byPlace, gone, seen: where.size };
    }
    function paint() {
      const r = at(t);
      const hh = String(Math.floor(t / 3600)).padStart(2, "0"), mm = String(Math.floor(t % 3600 / 60)).padStart(2, "0");
      body.querySelector("#tt-clock").textContent = `${hh}:${mm}`;
      const inside = r.seen - r.gone;
      body.querySelector("#tt-sum").textContent = `${inside} inside · ${r.gone} gone home · ${tl.total_people - r.seen} not seen yet`;
      const rows = [...r.byPlace.entries()].map(([pi, list]) => ({ p: tl.places[pi], list })).sort((a, b) => b.list.length - a.list.length);
      const max = Math.max(1, ...rows.map((x) => x.list.length));
      map.set(rows.filter((x) => x.p.lat != null).map((x) => ({ lat: x.p.lat, lon: x.p.lon, r: 7 + 16 * Math.sqrt(x.list.length / max), color: "#8b5cf6", n: x.list.length, label: x.p.checkpoint || "" })), [], !fitted);
      fitted = true;
      body.querySelector("#tt-list").innerHTML = rows.map((x) => `<details class="pw-loc" style="margin-bottom:6px;padding:8px 10px"><summary style="cursor:pointer;display:flex;gap:8px;align-items:center">
          <b style="flex:1">${esc(x.p.text)}</b><span class="pw-tag">${x.list.length}</span></summary>
          ${items(x.list.sort((a, b) => b[1] - a[1]).slice(0, 60).map(([pid, s]) => ({ label: (tl.people[pid] || ["?"])[0], sub: (tl.people[pid] || ["", ""])[1], right: "since " + String(Math.floor(s / 3600)).padStart(2, "0") + ":" + String(Math.floor(s % 3600 / 60)).padStart(2, "0"), ref: "P:" + pid })))}
          ${x.list.length > 60 ? `<div class="muted small">+ ${x.list.length - 60} more</div>` : ""}</details>`).join("") || `<div class="muted small">No one seen yet at this time.</div>`;
      wireRefs(body.querySelector("#tt-list"));
      if (ctx?.highlight) { const ids = new Set(); for (const x of rows) { if (x.p.node) ids.add(x.p.node); if (x.p.checkpoint_node) ids.add(x.p.checkpoint_node); x.list.forEach(([pid]) => ids.add("P:" + pid)); } ctx.highlight(ids); }
    }
    paint();
    if (live) { const again = async () => { if (!drawerEl || !body.isConnected) return; try { tl = await api("/api/brain/timeline?day=" + day); t = tl.now; paint(); } catch {} T(again, 15000); }; T(again, 15000); return; }
    const s = body.querySelector("#tt-s");
    s.oninput = () => { t = +s.value; paint(); };
    body.querySelector("#tt-day").onchange = (e) => { stack.pop(); push(() => timePanel(false, e.target.value)); };
    let playing = null;
    body.querySelector("#tt-play").onclick = (e) => {
      if (playing) { clearInterval(playing); playing = null; e.target.textContent = "▶ Play the day"; return; }
      e.target.textContent = "⏸ Pause"; if (t >= tl.now) t = +s.min;
      playing = setInterval(() => { if (!body.isConnected) return clearInterval(playing); t = Math.min(tl.now, t + 300); s.value = t; paint(); if (t >= tl.now) { clearInterval(playing); playing = null; e.target.textContent = "▶ Play the day"; } }, 180);
    };
  }

  // ---- 4 telepathy
  async function telepathyPanel(channel = "") {
    const body = drawer("Telepathy: read the messages", "💬");
    body.innerHTML = `<div class="pw-tags" id="tp-ch">${[["", "All"], ["sms", "SMS"], ["whatsapp", "WhatsApp"], ["email", "E-mail"], ["instagram", "Instagram"], ["assistant", "Assistant"]].map(([k, n]) =>
      `<button class="pw-chip${k === channel ? " on" : ""}" data-ch="${k}" style="height:30px">${n}</button>`).join("")}</div><div id="tp-list" style="margin-top:10px"><div class="spinner"></div></div>`;
    body.querySelectorAll("[data-ch]").forEach((b) => (b.onclick = () => { stack.pop(); push(() => telepathyPanel(b.dataset.ch)); }));
    try {
      const r = await api("/api/brain/messages?limit=80" + (channel ? "&channel=" + channel : ""));
      const L = body.querySelector("#tp-list"); if (!L) return;
      L.innerHTML = (r.can_read ? "" : `<div class="muted small" style="margin-bottom:8px">🔒 Only admins and operators can read messages. You can see when and where.</div>`) +
        items(r.messages.map((m) => ({ ...msgItem(m), right: `${m.day.slice(5)} ${m.t}`, sub: `${m.channel.toUpperCase()} · ${m.preview}` })), { empty: "No messages yet." });
      wireRefs(L);
    } catch (e) { body.querySelector("#tp-list").innerHTML = esc(e.message); }
  }

  // ---- 5 x-ray (drawer part; the 3D wiring is a view in brain3d.js)
  function xrayPanel(x) {
    const body = drawer("X-ray: how everything is wired", "🩻");
    const s = x?.storage;
    body.innerHTML = `<div class="muted small">Every glowing block is a database table (bigger = more records). Lines show which table points to which, which camera watches which check-point, which door opens where, and which services go out to the internet. Tap anything.</div>
      ${s ? `<div class="pw-sec">Where the data lives</div>${facts({ "Database file": "data/facerec.db (on this computer)", "Size": s.db_mb + " MB", "Tables": s.tables, "Records": s.rows, "Face photos": s.faces + " files in data/faces", "Snapshots": s.snapshots + " files in data/snapshots" })}` : ""}
      <div class="pw-sec">Colours</div><div class="pw-tags">${[["people", "People"], ["access", "Places & access"], ["vision", "Vision"], ["comms", "Messages"], ["routine", "Routines"], ["system", "System & internet"]].map(([k, n]) => `<span class="pw-tag"><span class="pw-dot" style="display:inline-block;background:${COL[k]};margin-right:5px"></span>${n}</span>`).join("")}</div>
      <div class="pw-sec">Lines</div><div class="pw-tags"><span class="pw-tag" style="color:#a78bfa">table → table</span><span class="pw-tag" style="color:#22d3ee">wired (camera / door → place)</span><span class="pw-tag" style="color:#34d399">writes records to</span><span class="pw-tag" style="color:#f472b6">over the internet</span><span class="pw-tag">stored in the database</span></div>`;
  }
  function xrayNode(n, links) {
    push(() => {
      if (["camera", "checkpoint", "door", "device", "kiosk"].includes(n.t) && n.id !== "V:browser") return inspect(n.id, { noFocus: true });
      const body = drawer(n.n, n.t === "table" ? "🗄" : n.t === "folder" ? "📁" : n.t === "database" ? "💾" : "🌐");
      const i = n.i || {};
      const rel = links.filter((l) => (l.source.id || l.source) === n.id || (l.target.id || l.target) === n.id);
      body.innerHTML = `${facts({ "Table name": i.table, "Records": i.rows, "File": i.file || i.folder, "Files": i.files, "Size": i.size_mb != null ? i.size_mb + " MB" : null, "Tables": i.tables, "Engine": i.engine, "Note": i.note })}
        ${i.columns ? `<div class="pw-sec">Columns</div><div class="pw-tags">${i.columns.split(", ").map((c) => `<span class="pw-tag">${esc(c)}</span>`).join("")}${i.hidden_columns ? `<span class="pw-tag">🔒 ${i.hidden_columns} secret column(s) hidden</span>` : ""}</div>` : ""}
        <div class="pw-sec">Connections (${rel.length})</div>${items(rel.map((l) => { const o = (l.source.id || l.source) === n.id ? l.target : l.source; return { label: o.n || o.id || o, sub: l.label, ref: "", color: COL[o.l] || COL.core, _o: o }; }))}`;
      body.querySelectorAll(".pw-item").forEach((el, k) => (el.onclick = () => { const l = rel[k]; const o = (l.source.id || l.source) === n.id ? l.target : l.source; if (typeof o === "object") { ctx?.focus && ctx.focus(o.id); xrayNode(o, links); } }));
    });
  }

  // ---- 6 sixth sense
  async function sensePanel() {
    const body = drawer("Sixth sense", "⚡");
    body.innerHTML = `<div class="spinner"></div>`;
    try {
      const r = await api("/api/brain/sense");
      if (!drawerEl) return;
      body.innerHTML = `<div class="muted small" style="margin-bottom:10px">Things that look wrong today: impossible journeys, strangers, spoof attempts, repeated denials, after-hours visits, people on leave who were seen, blind cameras.</div>` +
        (r.alerts.map((a, k) => `<div class="pw-alert s${a.sev}" data-k="${k}"><span class="pw-ai">${a.icon}</span><div style="flex:1;min-width:0"><b>${esc(a.title)}</b><div class="small" style="margin-top:2px">${esc(a.text)}</div>
          <div class="muted small" style="margin-top:4px">🕒 ${esc(a.t)}${a.loc && a.loc.lat != null ? " · 🌍 pinned" : ""}</div></div></div>`).join("") || `<div class="pw-ans">✨ All calm. Nothing strange noticed today.</div>`);
      body.querySelectorAll("[data-k]").forEach((el) => (el.onclick = () => { const a = r.alerts[+el.dataset.k]; ctx?.highlight && ctx.highlight(new Set(a.refs)); inspect(a.snap_ref || a.refs[0]); }));
    } catch (e) { body.innerHTML = esc(e.message); }
  }

  // ---- 7 foresight
  async function foresightPanel() {
    const body = drawer("Foresight", "🔮");
    body.innerHTML = `<div class="spinner"></div>`;
    try {
      const f = await api("/api/brain/foresight");
      if (!drawerEl) return;
      const pct = (v) => Math.round(v * 100) + "%";
      body.innerHTML = `<div class="pw-ans">Expected today: <b>${f.expected_present.toLocaleString()}</b> of ${f.people.toLocaleString()} · in now: <b>${f.present_now.toLocaleString()}</b>
          <div class="pw-bar2" style="margin-top:8px"><i style="width:${Math.min(100, f.expected_present ? f.present_now / f.expected_present * 100 : 0)}%"></i></div>
          <div class="muted small" style="margin-top:4px">Learned from ${f.history_days} school days. ${esc(f.note || "")}</div></div>
        ${f.overdue.length ? `<div class="pw-sec">⏰ Overdue now (usually here by this time)</div>${items(f.overdue.map((x) => ({ label: x.name, sub: `${x.group} · usually ${x.usual}`, right: `+${x.late_by_min} min`, ref: x.node, color: "#f59e0b" })))}` : ""}
        <div class="pw-sec">🙈 Likely absent today</div>${items(f.likely_absent.map((x) => ({ label: x.name, sub: `${x.group} · came ${x.days_seen} of ${x.days} days`, right: pct(x.p_absent), ref: x.node, color: "#ef4444" })), { empty: "No one stands out." })}
        <div class="pw-sec">🐢 Likely late today</div>${items(f.likely_late.map((x) => ({ label: x.name, sub: `${x.group} · usually ${x.usual || "—"}`, right: pct(x.p_late), ref: x.node, color: "#f59e0b" })), { empty: "No one stands out." })}
        <div class="muted small" style="margin-top:10px">A guess from past attendance (recent days and the same weekday count more). Use it to check in early, never to punish.</div>`;
      wireRefs(body);
    } catch (e) { body.innerHTML = esc(e.message); }
  }

  // ---- 8 oracle
  async function oracle(q, speak) {
    document.querySelectorAll(".pw-chip.on").forEach((b) => b.classList.remove("on"));
    clearTimers(); stack = [];
    push(async () => {
      const body = drawer("Oracle", "🗣");
      body.innerHTML = `<div class="muted small">You asked</div><div style="font-weight:700;margin:2px 0 10px">“${esc(q)}”</div><div class="spinner"></div>`;
      let a;
      try { a = await api("/api/brain/ask", { method: "POST", body: { q } }); } catch (e) { body.innerHTML += esc(e.message); return; }
      if (!drawerEl) return;
      body.querySelector(".spinner")?.remove();
      body.insertAdjacentHTML("beforeend", `<div class="pw-ans">${esc(a.answer)}</div>${a.loc ? `<div style="margin-top:10px">${locCard(a.loc)}</div>` : ""}
        ${a.items && a.items.length ? `<div class="pw-sec">Details</div>${items(a.items)}` : ""}
        ${a.power ? `<button class="btn small primary" id="or-go" style="margin-top:10px">${{ find: "🔎 Open the search results", footsteps: "👣 Follow the footsteps", omni: "👁 See everyone's place", sense: "⚡ Open Sixth sense", foresight: "🔮 Open Foresight", xray: "🩻 Open X-ray" }[a.power.name] || "Open"}</button>` : ""}
        <div class="pw-sec">Try</div><div class="pw-ex">${["Find Amina", "Who is late today?", "How many are in today?", "Who is at the Library?", "Are the cameras working?", "Any strangers today?", "Who is absent in Form 1?"].map((x) => `<button>${esc(x)}</button>`).join("")}</div>`);
      wireRefs(body);
      if (a.loc) mountLoc(body, a.loc);
      body.querySelectorAll(".pw-ex button").forEach((b) => (b.onclick = () => oracle(b.textContent)));
      const go = body.querySelector("#or-go");
      if (go) go.onclick = () => { const p = a.power; if (p.name === "find") { findState.q = p.q || ""; push(() => findPanel(findState.q)); return; } if (p.name === "footsteps") push(() => footstepsPanel(p.pid)); else power(p.name); };
      if (a.refs && a.refs.length) { ctx?.highlight && ctx.highlight(new Set(a.refs)); if (a.refs.length <= 2) ctx?.focus && ctx.focus(a.refs[0]); }
      if (speak && window.speechSynthesis) { try { const u = new SpeechSynthesisUtterance(a.answer.replace(/›/g, ",")); speechSynthesis.cancel(); speechSynthesis.speak(u); } catch {} }
    });
  }

  // ---- places
  async function placesPanel() {
    const body = drawer("Places: exact locations", "📍");
    body.innerHTML = `<div class="spinner"></div>`;
    let r;
    try { r = await api("/api/places"); } catch (e) { body.innerHTML = esc(e.message); return; }
    if (!drawerEl) return;
    const set = r.places.filter((p) => p.own && (p.own.lat != null || p.own.building || p.own.room)).length;
    body.innerHTML = `<div class="muted small">Give every gate, room, camera and device its exact place once. Cameras and devices without their own pin use their check-point's pin.</div>
      <div class="pw-ans" style="margin-top:10px">${set} of ${r.places.length} have their own place · ${r.places.filter((p) => p.loc.lat != null).length} show on the map</div>
      <div id="pl-cap"></div>
      <div id="pl-map"></div><div class="pw-sec">Everything with a place</div>
      ${items(r.places.map((p) => ({ label: p.name, sub: `${p.sub} · ${p.loc.exact ? p.loc.text : "not set"}`, right: p.own && p.own.lat != null ? "📍 own pin" : p.loc.lat != null ? "📍 inherited" : "— no pin", ref: p.node,
        color: { checkpoint: COL.access, camera: COL.vision, device: COL.vision, kiosk: COL.vision, door: COL.access }[p.ttype] })))}`;
    captureBox(body.querySelector("#pl-cap"));
    MapBox(body.querySelector("#pl-map"), { height: 250, pins: r.places.filter((p) => p.ttype === "checkpoint" && p.loc.lat != null).map((p) => ({ lat: p.loc.lat, lon: p.loc.lon, label: p.name, color: "#f59e0b" })) });
    wireRefs(body);
  }

  // ---- 📡 automatic capture status (inside Places)
  async function captureBox(el) {
    if (!el) return;
    let s;
    try { s = await api("/api/geo/status"); } catch { return; }
    const admin = S.user && S.user.role === "admin";
    const c = s.config, t = s.today;
    el.innerHTML = `<div class="pw-sec">📡 Automatic precise-location capture</div><div class="pw-geo">
      <div><b>${c.capture ? "On" : "Off"}</b> · every new sighting, arrival, gate pass, terminal punch and message is saved with its exact place.</div>
      <div class="muted small" style="margin-top:4px">Today: <b>${t.stamped.toLocaleString()}</b> records saved with a place · 📡 ${t.gps.toLocaleString()} by live GPS · 📌 ${t.pin.toLocaleString()} by pin${t.other ? ` · ${t.other} without a pin` : ""} · ${s.total_stamped.toLocaleString()} in total${s.auto_pins ? ` · ${s.auto_pins} places pinned automatically` : ""}</div>
      ${s.reporting.length ? `<div class="muted small" style="margin-top:6px">Sending GPS today: ${s.reporting.slice(0, 8).map((d) => `${esc(d.label || d.what)} (${esc(d.what)}, best ±${Math.round(d.best || 0)} m)`).join(" · ")}</div>`
        : `<div class="muted small" style="margin-top:6px">No device has sent GPS today. Live Recognition screens and gate tablets send it by themselves on https. For cameras / DroidCam phones / terminals: open the item below and tap "📲 Capture the exact location with a phone".</div>`}
      ${admin ? `<label class="pw-sw"><input type="checkbox" id="cap-on" ${c.capture ? "checked" : ""}> Capture GPS from scanning screens and tablets</label>
        <label class="pw-sw">Use GPS when better than <select id="cap-acc">${[10, 20, 30, 50, 100].map((v) => `<option value="${v}" ${Math.round(c.max_acc) === v ? "selected" : ""}>±${v} m</option>`).join("")}</select> (otherwise the pin)</label>` : ""}
    </div>`;
    const on = el.querySelector("#cap-on"), acc = el.querySelector("#cap-acc");
    const save = async () => { try { await api("/api/geo/settings", { method: "PUT", body: { capture: on.checked, max_acc: +acc.value } }); toast("Saved", "ok"); captureBox(el); } catch (e) { toast(e.message, "err"); } };
    if (on) on.onchange = save;
    if (acc) acc.onchange = save;
  }

  // ---- 📲 phone check-in: exact GPS of the person from their own phone
  let BASES = null, basesAt = 0;
  async function linkBases() {
    if (BASES && Date.now() - basesAt < 60000) return BASES;
    try { BASES = (await api("/api/checkin/overview")).bases; basesAt = Date.now(); } catch { BASES = [{ url: location.origin, label: "This address", https: location.protocol === "https:" }]; }
    return BASES;
  }
  const baseChoice = () => localStorage.getItem("as_ci_base") || "";
  async function linkUrl(path) {
    const b = await linkBases();
    const pick = b.find((x) => x.url === baseChoice()) || b.find((x) => x.https) || b[0];
    return pick.url + path;
  }
  const waPhone = (p) => { let d = String(p || "").replace(/\D/g, ""); if (d.startsWith("0") && d.length === 10) d = "254" + d.slice(1); else if (d.length === 9 && /^[71]/.test(d)) d = "254" + d; return d; };
  function shareRow(x, url, org) {
    const first = (x.name || "").split(" ")[0];
    const msg = `Hello ${first}, this is your personal ${org || "AuraScan"} check-in link. Open it on your phone to check in with your face and your exact location:\n${url}`;
    const ph = waPhone(x.phone);
    return `<div class="pw-lrow"><div class="pw-l"><b>${esc(x.name)}</b>${x.new === false ? ` <span class="pw-badge off">existing link</span>` : ""}<div class="muted small" style="word-break:break-all">${esc(url)}</div></div>
      <button data-copy="${esc(url)}">📋 Copy</button>
      <a href="https://wa.me/${ph}?text=${encodeURIComponent(msg)}" target="_blank" rel="noopener" title="${ph ? "Send by WhatsApp to " + esc(x.phone) : "Open WhatsApp and choose the person"}">WhatsApp</a>
      ${ph ? `<a href="sms:+${ph}?&body=${encodeURIComponent(msg)}">SMS</a>` : ""}</div>`;
  }
  const ciKind = { in: "✅ Checked in", out: "🏁 Checked out", visit: "📍 I am here", mismatch: "🎭 Refused: not this person", spoof: "🖼 Refused: photo / screen", blocked: "🚫 Refused: off-site" };
  const ciFlags = (f) => (f || []).map((x) => `<span class="pw-badge ${x === "off-site" ? "lost" : "bad"}">${esc({ "off-site": "OFF-SITE", "rough-gps": "ROUGH GPS", "impossible-jump": "IMPOSSIBLE JUMP" }[x] || x)}</span>`).join("");
  function ciRow(x, withName) {
    const c = x.coords;
    return `<div class="pw-item" data-ref="${esc(x.event_ref || x.ref || "")}"><div class="pw-l"><div>${withName ? esc(x.name || "?") + " · " : ""}${esc(ciKind[x.kind] || x.kind)}${ciFlags(x.flags)}</div>
      <small>${c ? `${esc(c.decimal)} · ±${Math.round(c.acc || 0)} m` : "no position"}${x.site ? ` · ${x.on_site ? "at" : fmtDist(x.dist_m) + " from"} ${esc(x.site)}` : ""}</small></div><span class="pw-r">${esc((x.ts || "").slice(11, 16))}${(x.ts || "").slice(0, 10) !== new Date().toISOString().slice(0, 10) ? "<br>" + esc((x.ts || "").slice(5, 10)) : ""}</span></div>`;
  }
  function phoneBox(d) {
    const ph = d.phone, sv = ph.sharing;
    return `<div class="pw-sec">📲 Phone check-in (their own phone)</div><div class="pw-geo">
      <div>${ph.has_link ? `Has a personal check-in link${ph.last_used ? ` · last used ${esc(ago(ph.last_used))}` : " · not used yet"}${ph.anywhere ? " · may check in anywhere" : ""}` : "No check-in link yet."}</div>
      ${sv ? `<div class="muted small" style="margin-top:4px">Live location: <span class="pw-badge ${sv.status === "live" ? "live" : sv.status === "ended" ? "off" : "lost"}">${esc(sv.status.toUpperCase())}</span>
        ${sv.status === "ended" ? ` ended ${esc((sv.ended || "").slice(11, 16))} (${esc(sv.end_reason || "")})` : ` since ${esc((sv.since || "").slice(11, 16))} · ${sv.fixes} updates${sv.battery ? " · battery " + esc(sv.battery) : ""}`}</div>` : ""}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px"><button class="btn small" data-ci-link>${ph.has_link ? "🔗 Send the link again" : "🔗 Make a check-in link"}</button>
        ${ph.path && ph.path.length ? `<button class="btn small" data-ci-route>🗺 Today's route (${ph.path.length} points)</button>` : ""}
        ${sv && sv.status !== "ended" ? `<button class="btn small" data-ci-stop>⏹ Stop their live location</button>` : ""}</div>
      <div class="pw-ci-out"></div><div class="pw-ci-route"></div>
      ${ph.checkins && ph.checkins.length ? `<div class="muted small" style="margin-top:8px">Latest phone check-ins</div>${`<div class="pw-list">${ph.checkins.map((x) => ciRow(x, false)).join("")}</div>`}` : ""}
    </div>`;
  }
  function wirePhone(b, d) {
    const pid = +d.id.split(":")[1];
    const lb = b.querySelector("[data-ci-link]");
    if (lb) lb.onclick = async () => {
      try {
        const r = await api("/api/checkin/links", { method: "POST", body: { person_ids: [pid] } });
        const x = r.links[0];
        b.querySelector(".pw-ci-out").innerHTML = shareRow({ ...x, new: x.new }, await linkUrl(x.path), r.org);
      } catch (e) { toast(e.message, "err"); }
    };
    const rb = b.querySelector("[data-ci-route]");
    if (rb) rb.onclick = async () => {
      rb.remove();
      let t; try { t = await api(`/api/checkin/track?pid=${pid}`); } catch (e) { return toast(e.message, "err"); }
      const el = b.querySelector(".pw-ci-route");
      el.innerHTML = `<div class="muted small" style="margin:6px 0">${t.points.length} positions · ${t.km} km today</div>`;
      const pins = t.checkins.filter((x) => x.coords).map((x) => ({ lat: x.coords.lat, lon: x.coords.lon, acc: x.coords.acc, color: x.kind === "out" ? "#64748b" : x.on_site === false ? "#f59e0b" : "#10b981", label: (x.ts || "").slice(11, 16) }));
      const last = t.points[t.points.length - 1];
      if (last) pins.push({ lat: last.lat, lon: last.lon, acc: last.acc, pulse: true, color: "#ef4444", label: "now" });
      MapBox(el, { height: 250, path: t.points.map((p) => [p.lat, p.lon]), pins });
    };
    const sb = b.querySelector("[data-ci-stop]");
    if (sb) sb.onclick = async () => {
      if (!confirm("Stop this person's live location sharing now?")) return;
      try { await api(`/api/checkin/sharing/${encodeURIComponent(d.phone.sharing.sid)}/stop`, { method: "POST" }); toast("Stopped", "ok"); inspect(d.id); } catch (e) { toast(e.message, "err"); }
    };
  }

  async function checkinPanel() {
    const body = drawer("Phone check-in · exact GPS", "📲");
    if (!staff()) { body.innerHTML = `<div class="muted">🔒 Only admins and operators can see people's exact locations.</div>`; return; }
    body.innerHTML = `<div class="spinner"></div>`;
    let o;
    try { o = await api("/api/checkin/overview"); } catch (e) { body.innerHTML = esc(e.message); return; }
    if (!drawerEl) return;
    BASES = o.bases; basesAt = Date.now();
    const t = o.today, cfg = o.config, admin = S.user && S.user.role === "admin";
    const live = o.sharing.filter((x) => x.status !== "ended");
    const okBase = o.bases.some((x) => x.https);
    body.innerHTML = `<div class="muted small">People check in on <b>their own phone</b>: exact GPS position (latitude, longitude, accuracy in metres) + a live face scan with the head-turn anti-photo check.
        Each check-in is saved with its coordinates, the nearest work place and the distance. After checking in they may share their live location until they check out.</div>
      ${cfg.enabled ? "" : `<div class="pw-ans" style="margin-top:8px">⏸ Phone check-in is switched off (Settings below).</div>`}
      <div class="pw-tiles4"><div><b>${t.in}</b><small>checked in</small></div><div><b>${t.out}</b><small>checked out</small></div><div><b>${t.visit}</b><small>"I am here"</small></div>
        <div><b style="color:${t.offsite ? "#f59e0b" : "inherit"}">${t.offsite}</b><small>off-site</small></div><div><b style="color:${t.refused ? "#ef4444" : "inherit"}">${t.refused}</b><small>refused</small></div><div><b>${live.length}</b><small>live now</small></div></div>

      <div class="pw-sec">🟢 Live location now (${live.length})</div>
      ${live.length ? `<div id="ci-livemap"></div>${live.map((x) => `<div class="pw-lrow"><div class="pw-l" data-ref2="${esc(x.ref)}" style="cursor:pointer"><b>${esc(x.name || "?")}</b> <span class="pw-badge ${x.status === "live" ? "live" : "lost"}">${esc(x.status.toUpperCase())}</span>
          <div class="muted small">${x.last ? `${esc(x.last.decimal)} · ±${Math.round(x.last.acc || 0)} m · ` : ""}${x.last_ts ? esc(ago(x.last_ts)) : ""}${x.battery ? " · 🔋 " + esc(x.battery) : ""} · until ${esc((x.ends_at || "").slice(11, 16))}</div></div>
          <button data-stop="${esc(x.sid)}">⏹ Stop</button></div>`).join("")}` : `<div class="muted small">Nobody is sharing their live location now.</div>`}

      <div class="pw-sec">🕒 Latest phone check-ins</div>
      ${o.recent.length ? `<button class="btn small" id="ci-map-btn" style="margin-bottom:6px">🗺 Show them on the map</button><div id="ci-map"></div><div class="pw-list">${o.recent.slice(0, 30).map((x) => ciRow(x, true)).join("")}</div>`
        : `<div class="muted small">No phone check-ins yet. Send someone their link below.</div>`}

      <div class="pw-sec">🔗 Send a check-in link</div>
      ${okBase ? "" : `<div class="pw-ans" style="font-size:12.5px">⚠️ Phones share their exact GPS only on a secure <b>https</b> address. Start AuraScan with <b>START-AURASCAN-HTTPS.bat</b> (same Wi-Fi) or <b>START-PUBLIC-LINK.bat</b> (anywhere), then send the links.</div>`}
      <div class="pw-form"><label class="full muted small">Links open at
        <select id="ci-base" style="width:100%">${o.bases.map((x) => `<option value="${esc(x.url)}" ${x.url === baseChoice() ? "selected" : ""}>${esc(x.label)} · ${esc(x.url)}</option>`).join("")}</select></label></div>
      <div class="pw-find" style="margin-top:6px"><input id="ci-q" placeholder="Find a person: name, code, phone…" maxlength="80" aria-label="Find a person"></div>
      <div id="ci-res"></div>
      <div class="pw-form"><select id="ci-grp" aria-label="Group"><option value="">…or a whole group</option></select><button class="btn small" id="ci-grp-go">Links for the group</button>
        <label class="pw-sw full"><input type="checkbox" id="ci-any"> May check in anywhere (field staff, drivers: no off-site warning)</label></div>
      <div id="ci-out"></div>
      <button class="btn small" id="ci-links-btn" style="margin-top:8px">📋 Show all links in use (${o.links})</button><div id="ci-links"></div>

      <div class="pw-sec">🏢 Where a check-in counts as "on site"</div>
      <div class="muted small">Every pinned check-point, camera, tablet, terminal and door (± ${Math.round(cfg.radius)} m), plus extra places (branch, client site, bus stop…).</div>
      <div class="pw-list">${o.sites.map((x) => `<div class="pw-item" ${x.node ? `data-ref="${esc(x.node)}"` : ""}><div class="pw-l"><div>${esc(x.name)}</div><small>${esc(x.what)} · ${AW().xy(x.lat, x.lon)} · ± ${Math.round(x.radius || cfg.radius)} m</small></div>
        ${x.id ? `<span class="pw-r"><button class="btn small" data-delsite="${x.id}">✕</button></span>` : ""}</div>`).join("") || `<div class="muted small" style="padding:6px">No pinned places yet: every check-in is saved with its coordinates, but on-site / off-site can't be told. Pin places in 📍 Places, or add one here.</div>`}</div>
      <div class="pw-form"><input id="si-name" placeholder="Place name (e.g. Nyali Branch)" class="full" maxlength="80"><input id="si-ll" data-aw-pair placeholder="lat, lon (paste from Google Maps: numbers or a link)" class="full">
        <input id="si-r" type="number" min="20" max="50000" placeholder="Radius m (default ${Math.round(cfg.radius)})"><button class="btn small" id="si-here">📍 Use my location</button>
        <button class="btn small primary full" id="si-add">Add place</button></div>

      ${admin ? `<div class="pw-sec">⚙️ Settings</div><div class="pw-geo">
        <label class="pw-sw"><input type="checkbox" id="cs-en" ${cfg.enabled ? "checked" : ""}> Phone check-in is on</label>
        <label class="pw-sw">GPS must be better than <select id="cs-acc">${[10, 20, 30, 50, 100, 200].map((v) => `<option value="${v}" ${Math.round(cfg.max_acc) === v ? "selected" : ""}>±${v} m</option>`).join("")}</select></label>
        <label class="pw-sw"><input type="checkbox" id="cs-rough" ${cfg.allow_rough ? "checked" : ""}> Allow a rough position after waiting (marked "rough")</label>
        <label class="pw-sw">On site within <select id="cs-rad">${[50, 100, 200, 300, 500, 1000, 2000].map((v) => `<option value="${v}" ${Math.round(cfg.radius) === v ? "selected" : ""}>${v} m</option>`).join("")}</select> of a place</label>
        <label class="pw-sw">Off-site check-in: <select id="cs-off"><option value="flag" ${cfg.offsite === "flag" ? "selected" : ""}>save and warn</option><option value="block" ${cfg.offsite === "block" ? "selected" : ""}>refuse</option><option value="allow" ${cfg.offsite === "allow" ? "selected" : ""}>allow quietly</option></select></label>
        <label class="pw-sw">Face check: <select id="cs-live"><option value="strict" ${cfg.liveness === "strict" ? "selected" : ""}>head turn always (safest)</option><option value="standard" ${cfg.liveness === "standard" ? "selected" : ""}>head turn only when unsure</option></select></label>
        <label class="pw-sw"><input type="checkbox" id="cs-req" ${cfg.require_live ? "checked" : ""}> Refuse check-ins when the anti-photo check is not ready</label>
        <label class="pw-sw"><input type="checkbox" id="cs-photo" ${cfg.photo ? "checked" : ""}> Keep a photo of each phone check-in (proof)</label>
        <label class="pw-sw"><input type="checkbox" id="cs-shift" ${cfg.shift ? "checked" : ""}> Let people share their live location until they check out</label>
        <label class="pw-sw">Live location every <select id="cs-int">${[30, 60, 120, 300, 600].map((v) => `<option value="${v}" ${cfg.interval === v ? "selected" : ""}>${v < 60 ? v + " s" : v / 60 + " min"}</option>`).join("")}</select>, at most
          <select id="cs-max">${[4, 8, 10, 12, 16, 24].map((v) => `<option value="${v}" ${Math.round(cfg.max_hours) === v ? "selected" : ""}>${v} h</option>`).join("")}</select></label>
      </div>` : ""}

      <div class="pw-sec">⬇️ Export (Excel / CSV)</div>
      <div class="pw-form"><input type="date" id="ex-f" value="${new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10)}"><input type="date" id="ex-t" value="${new Date().toISOString().slice(0, 10)}">
        <button class="btn small full" id="ex-go">Download check-ins with coordinates</button></div>`;
    wireRefs(body);
    body.querySelectorAll("[data-ref2]").forEach((x) => (x.onclick = () => inspect(x.dataset.ref2)));
    if (live.length) MapBox(body.querySelector("#ci-livemap"), { height: 230, pins: live.filter((x) => x.last).map((x) => ({ lat: x.last.lat, lon: x.last.lon, acc: x.last.acc, pulse: x.status === "live", color: x.status === "live" ? "#10b981" : "#f59e0b", label: (x.name || "").split(" ")[0] })) });
    body.querySelectorAll("[data-stop]").forEach((bt) => (bt.onclick = async () => { if (!confirm("Stop this person's live location sharing now?")) return; try { await api(`/api/checkin/sharing/${encodeURIComponent(bt.dataset.stop)}/stop`, { method: "POST" }); toast("Stopped", "ok"); checkinPanel(); } catch (e) { toast(e.message, "err"); } }));
    const mb = body.querySelector("#ci-map-btn");
    if (mb) mb.onclick = () => { mb.remove(); MapBox(body.querySelector("#ci-map"), { height: 250, pins: o.recent.filter((x) => x.coords).slice(0, 40).map((x) => ({ lat: x.coords.lat, lon: x.coords.lon, acc: x.coords.acc, color: x.flags.length || ["mismatch", "spoof", "blocked"].includes(x.kind) ? "#ef4444" : x.kind === "out" ? "#64748b" : "#10b981", label: (x.name || "").split(" ")[0] + " " + (x.ts || "").slice(11, 16) })) }); };
    body.querySelector("#ci-base").onchange = (e) => localStorage.setItem("as_ci_base", e.target.value);
    const out = body.querySelector("#ci-out");
    async function make(bodyReq) {
      try {
        const r = await api("/api/checkin/links", { method: "POST", body: { ...bodyReq, allow_offsite: body.querySelector("#ci-any").checked } });
        const rows = await Promise.all(r.links.map(async (x) => shareRow(x, await linkUrl(x.path), r.org)));
        out.innerHTML = `<div class="muted small" style="margin-top:8px">${r.links.length} link${r.links.length === 1 ? "" : "s"} · valid ${r.days} days · send each person their own link</div>${rows.join("")}`;
      } catch (e) { toast(e.message, "err"); }
    }
    // person search (uses the brain's database search)
    const q = body.querySelector("#ci-q"), res = body.querySelector("#ci-res");
    let tm = null;
    q.oninput = () => { clearTimeout(tm); tm = setTimeout(async () => {
      if (!q.value.trim()) { res.innerHTML = ""; return; }
      try {
        const r = await api("/api/brain/find?" + new URLSearchParams({ q: q.value.trim(), limit: "8" }));
        res.innerHTML = r.people.map((p) => `<div class="pw-lrow"><div class="pw-l"><b>${esc(p.name)}</b> <span class="muted small">${esc([p.code, p.group].filter(Boolean).join(" · "))}</span></div><button data-mk="${esc(p.ref.split(":")[1])}">🔗 Make link</button></div>`).join("") || `<div class="muted small">Nobody found.</div>`;
        res.querySelectorAll("[data-mk]").forEach((bt) => (bt.onclick = () => make({ person_ids: [+bt.dataset.mk] })));
      } catch {}
    }, 250); };
    api("/api/brain/find?limit=1").then((r) => { const sel = body.querySelector("#ci-grp"); (r.groups || []).forEach((g) => sel.insertAdjacentHTML("beforeend", `<option>${esc(g.name || g)}</option>`)); }).catch(() => {});
    body.querySelector("#ci-grp-go").onclick = () => { const g = body.querySelector("#ci-grp").value; if (!g) return toast("Choose a group", "err"); make({ group: g }); };
    body.querySelector("#ci-links-btn").onclick = async (e) => {
      e.target.remove();
      const el = body.querySelector("#ci-links");
      const draw = async () => {
        let r; try { r = await api("/api/checkin/links"); } catch (er) { el.innerHTML = esc(er.message); return; }
        const rows = await Promise.all(r.links.map(async (x) => ({ x, url: await linkUrl(x.path) })));
        el.innerHTML = rows.map(({ x, url }) => `<div class="pw-lrow"><div class="pw-l"><b>${esc(x.name)}</b> <span class="muted small">${esc(x.group || "")}</span>
            <div class="muted small">${x.last_used ? "used " + esc(ago(x.last_used)) + ` (${x.uses}×)` : "not used yet"}${x.consent ? " · notice accepted" : ""} · until ${esc(x.expires || "")}</div>
            <label class="pw-sw" style="margin-top:2px"><input type="checkbox" data-any="${esc(x.token)}" ${x.anywhere ? "checked" : ""}> anywhere</label></div>
          <button data-copy="${esc(url)}">📋</button><button data-off="${esc(x.token)}" title="Switch this link off">⛔ Off</button></div>`).join("") || `<div class="muted small">No links yet.</div>`;
        el.querySelectorAll("[data-off]").forEach((bt) => (bt.onclick = async () => { if (!confirm("Switch this link off? The person will need a new link.")) return; try { await api(`/api/checkin/links/${encodeURIComponent(bt.dataset.off)}`, { method: "DELETE" }); toast("Link switched off", "ok"); draw(); } catch (er) { toast(er.message, "err"); } }));
        el.querySelectorAll("[data-any]").forEach((cb) => (cb.onchange = async () => { try { await api(`/api/checkin/links/${encodeURIComponent(cb.dataset.any)}`, { method: "PUT", body: { allow_offsite: cb.checked } }); toast("Saved", "ok"); } catch (er) { toast(er.message, "err"); } }));
      };
      draw();
    };
    // places
    body.querySelectorAll("[data-delsite]").forEach((bt) => (bt.onclick = async (e) => { e.stopPropagation(); try { await api(`/api/checkin/sites/${bt.dataset.delsite}`, { method: "DELETE" }); checkinPanel(); } catch (er) { toast(er.message, "err"); } }));
    body.querySelector("#si-here").onclick = () => {
      if (!navigator.geolocation) return toast("This browser cannot share its location.", "err");
      if (window.AuraWhere) { toast("Finding you… combining GPS readings", "ok");
        AuraWhere.best({ seconds: 15, target: 8 }).then((c) => { body.querySelector("#si-ll").value = AuraWhere.text(c.lat, c.lon); toast(`±${Math.round(c.acc)} m` + (c.acc > 100 ? ": rough, use a phone outdoors" : ""), c.acc > 100 ? "err" : "ok"); },
          (e) => toast(e.message, "err")); return; }
      navigator.geolocation.getCurrentPosition((p) => { body.querySelector("#si-ll").value = `${p.coords.latitude.toFixed(7)}, ${p.coords.longitude.toFixed(7)}`; toast(`±${Math.round(p.coords.accuracy)} m`, "ok"); },
        () => toast("Location not available here (needs https and permission).", "err"), { enableHighAccuracy: true, timeout: 20000 });
    };
    body.querySelector("#si-add").onclick = async () => {
      const name = body.querySelector("#si-name").value.trim(), raw = body.querySelector("#si-ll").value, aw = AW().parse(raw), m = aw ? [raw, aw.lat, aw.lon] : raw.match(/(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)/);
      if (!name || !m) return toast("Type a name and the coordinates (lat, lon).", "err");
      try { await api("/api/checkin/sites", { method: "POST", body: { name, lat: +m[1], lon: +m[2], radius_m: +body.querySelector("#si-r").value || 0 } }); toast("Place added", "ok"); checkinPanel(); } catch (e) { toast(e.message, "err"); }
    };
    // settings
    if (admin) {
      const v = (id) => body.querySelector(id);
      const save = async () => {
        try {
          await api("/api/checkin/settings", { method: "PUT", body: { checkin_enabled: v("#cs-en").checked, checkin_max_acc: +v("#cs-acc").value, checkin_allow_rough: v("#cs-rough").checked,
            checkin_radius_m: +v("#cs-rad").value, checkin_offsite: v("#cs-off").value, checkin_liveness: v("#cs-live").value, checkin_require_live: v("#cs-req").checked,
            checkin_photo: v("#cs-photo").checked, shift_enabled: v("#cs-shift").checked, shift_interval_s: +v("#cs-int").value, shift_max_hours: +v("#cs-max").value } });
          toast("Saved", "ok");
        } catch (e) { toast(e.message, "err"); }
      };
      ["#cs-en", "#cs-acc", "#cs-rough", "#cs-rad", "#cs-off", "#cs-live", "#cs-req", "#cs-photo", "#cs-shift", "#cs-int", "#cs-max"].forEach((id) => (v(id).onchange = save));
    }
    body.querySelector("#ex-go").onclick = () => {
      const u = `/api/checkin/export.csv?frm=${body.querySelector("#ex-f").value}&to=${body.querySelector("#ex-t").value}&token=${encodeURIComponent(S.token)}`;
      const a = document.createElement("a"); a.href = u; a.download = ""; document.body.appendChild(a); a.click(); a.remove();
    };
  }

  // ---- 🔎 find a person in the database
  const findState = { q: "", status: "", group: "", photo: null };
  async function findPanel(q0) {
    if (q0 != null) findState.q = q0;
    const body = drawer("Find a person", "🔎");
    const st = [["", "All"], ["in", "In now"], ["out", "Not in today"], ["late", "Late"], ["left", "Gone home"], ["leave", "On leave"]];
    body.innerHTML = `<div class="pw-find"><input id="fd-q" placeholder="Name, member code, phone, guardian phone, group…" aria-label="Search the database" maxlength="100" value="${esc(findState.q)}">
        ${staff() ? `<button class="pw-chip" id="fd-photo" title="Search by a photo (photos are used only for searching)" aria-label="Search by photo">📷 Photo</button><input type="file" id="fd-file" accept="image/*" hidden>` : ""}</div>
      <div class="pw-fil">${st.map(([k, n]) => `<button data-st="${k}" class="${findState.status === k ? "on" : ""}">${n}</button>`).join("")}<select id="fd-g" aria-label="Group"><option value="">All groups</option></select></div>
      <div id="fd-sum" class="muted small"></div><div id="fd-map"></div><div id="fd-res"><div class="spinner"></div></div>`;
    const q = body.querySelector("#fd-q");
    setTimeout(() => { try { q.focus({ preventScroll: true }); } catch {} }, 50);
    let tm = null, seq = 0;
    const run = async () => {
      const my = ++seq;
      findState.photo = null;
      const p = new URLSearchParams({ q: findState.q, status: findState.status, group: findState.group, limit: "60" });
      let r;
      try { r = await api("/api/brain/find?" + p.toString()); } catch (e) { body.querySelector("#fd-res").innerHTML = `<div class="muted">${esc(e.message)}</div>`; return; }
      if (my !== seq || !drawerEl) return;
      const g = body.querySelector("#fd-g");
      if (g && g.options.length <= 1) { g.innerHTML = `<option value="">All groups</option>` + r.groups.map((x) => `<option ${x === findState.group ? "selected" : ""}>${esc(x)}</option>`).join(""); }
      paint(r, findState.q || findState.status || findState.group ? `${r.total.toLocaleString()} found${r.total > r.people.length ? ` · showing ${r.people.length}` : ""}` : `Type to search ${r.total.toLocaleString()} people. Tap a person for their precise location, footsteps and data.`);
    };
    const paint = (r, sum) => {
      body.querySelector("#fd-sum").textContent = sum;
      const res = body.querySelector("#fd-res");
      res.innerHTML = r.people.length ? `<div class="pw-list">${r.people.map((p) => {
        const L = p.last;
        const av = p.face && staff() ? `<img class="pw-av" alt="" src="${img("/api/faces/" + p.face + "/image")}" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'pw-av',textContent:'${esc((p.name || "?").split(/\s+/).map((w) => w[0] || "").join("").slice(0, 2).toUpperCase())}'}))">`
          : `<span class="pw-av">${esc((p.name || "?").replace(/\./g, " ").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase())}</span>`;
        return `<div class="pw-item pw-person" data-ref="${esc(p.ref)}">${av}<div class="pw-l">
          <div><b>${esc(p.name)}</b><span class="pw-pill ${esc(p.status)}">${esc(p.status_text)}</span>${p.confidence ? `<span class="pw-pill">face ${esc(p.confidence)} ${Math.round(p.score * 100)}%</span>` : ""}</div>
          <small>${esc([p.code, p.group, p.role].filter(Boolean).join(" · "))}${p.matched && p.matched.length && !p.confidence ? ` · matched ${esc(p.matched.join(", "))}` : ""}</small>
          <small>${L ? `📍 ${esc(L.loc.text || "?")} · 🕒 ${esc(L.when.slice(11, 19))} ${esc(L.when.slice(0, 10) === todayStr() ? "today" : fmtDay(L.when))}${L.loc.frozen ? " · 🔒" : ""}` : "📍 never seen yet"}</small></div></div>`;
      }).join("")}</div>` : `<div class="muted small" style="padding:8px">${esc(r.message || "Nobody found. Try part of the name, the member code or a phone number.")}</div>`;
      wireRefs(res);
      const refs = r.people.map((p) => p.ref);
      if (ctx?.highlight) ctx.highlight(refs.length && refs.length < 200 && (findState.q || findState.photo) ? new Set(refs) : null);
      if (refs.length === 1 && ctx?.focus) { try { ctx.focus(refs[0]); } catch {} }
      const pins = r.people.filter((p) => p.last && p.last.loc && p.last.loc.lat != null).slice(0, 40);
      const mapEl = body.querySelector("#fd-map");
      mapEl.innerHTML = pins.length && (findState.q || findState.photo || findState.status) ? `<button class="btn small" id="fd-showmap" style="margin:6px 0">🗺 Show where they were last seen (${pins.length})</button><div id="fd-mapbox"></div>` : "";
      const sb = mapEl.querySelector("#fd-showmap");
      if (sb) sb.onclick = () => { sb.remove(); MapBox(mapEl.querySelector("#fd-mapbox"), { height: 240, pins: pins.map((p) => ({ lat: p.last.loc.lat, lon: p.last.loc.lon, acc: p.last.loc.acc, label: p.name, color: p.status === "in" ? "#10b981" : "#8b5cf6", pulse: pins.length === 1 })) }); };
    };
    q.oninput = () => { findState.q = q.value.trim(); clearTimeout(tm); tm = setTimeout(run, 250); };
    q.onkeydown = (e) => { if (e.key === "Enter") { clearTimeout(tm); run(); } };
    body.querySelectorAll("[data-st]").forEach((b) => (b.onclick = () => { findState.status = b.dataset.st; body.querySelectorAll("[data-st]").forEach((x) => x.classList.toggle("on", x === b)); run(); }));
    body.querySelector("#fd-g").onchange = (e) => { findState.group = e.target.value; run(); };
    const ph = body.querySelector("#fd-photo"), fi = body.querySelector("#fd-file");
    if (ph) ph.onclick = () => fi.click();
    if (fi) fi.onchange = async () => {
      const f = fi.files && fi.files[0]; if (!f) return;
      body.querySelector("#fd-res").innerHTML = `<div class="spinner"></div>`; body.querySelector("#fd-sum").textContent = "Searching the database by face…";
      try {
        const data = await shrink(f);
        const r = await api("/api/brain/find/photo", { method: "POST", body: { image: data } });
        findState.photo = true;
        paint(r, r.total ? `${r.total} possible match${r.total > 1 ? "es" : ""} for the photo (best first)` : (r.message || "No match"));
      } catch (e) { body.querySelector("#fd-res").innerHTML = `<div class="muted">${esc(e.message)}</div>`; }
      fi.value = "";
    };
    if (findState.photo) findState.photo = null;
    run();
  }
  function shrink(file) {
    return new Promise((ok, bad) => {
      const fr = new FileReader();
      fr.onerror = () => bad(new Error("Could not read the photo."));
      fr.onload = () => { const im = new Image(); im.onerror = () => bad(new Error("That file is not a photo.")); im.onload = () => {
        const k = Math.min(1, 1280 / Math.max(im.width, im.height)), cv = document.createElement("canvas");
        cv.width = Math.round(im.width * k); cv.height = Math.round(im.height * k); cv.getContext("2d").drawImage(im, 0, 0, cv.width, cv.height);
        ok(cv.toDataURL("image/jpeg", 0.9)); }; im.src = fr.result; };
      fr.readAsDataURL(file);
    });
  }
  // the brain's own search box: when it has no match, offer the whole database
  document.addEventListener("input", (e) => {
    const t = e.target;
    if (!t || (t.id !== "b3-q" && t.id !== "br-q")) return;
    const res = t.parentElement && t.parentElement.querySelector(t.id === "b3-q" ? "#b3-res" : "#br-res");
    const v = t.value.trim();
    if (!res || !v) return;
    res.querySelector(".pw-dbrow")?.remove();
    const row = document.createElement("div");
    row.className = "pw-dbrow"; row.textContent = `🔎 Search the whole database for “${v}”`;
    row.onclick = (ev) => { ev.stopPropagation(); res.classList.add("hidden"); t.value = ""; document.querySelectorAll(".pw-chip.on").forEach((b) => b.classList.remove("on")); document.querySelector('[data-pw="find"]')?.classList.add("on"); clearTimers(); stack = []; findState.status = ""; findState.group = ""; push(() => findPanel(v)); };
    res.appendChild(row);
  });
  document.addEventListener("keydown", (e) => {
    const t = e.target;
    if (e.key !== "Enter" || !t || (t.id !== "b3-q" && t.id !== "br-q")) return;
    const res = t.parentElement && t.parentElement.querySelector(t.id === "b3-q" ? "#b3-res" : "#br-res");
    if (res && !res.querySelector("[data-i],[data-go]")) res.querySelector(".pw-dbrow")?.click();
  }, true);

  window.AuraPowers = {
    bar, inspect, power, oracle, close, xrayNode, MapBox,
    find(q) { document.querySelectorAll(".pw-chip.on").forEach((b) => b.classList.remove("on")); clearTimers(); stack = []; findState.status = ""; findState.group = ""; push(() => findPanel(q || "")); },
    xrayPanel(x) { lastX = x || lastX; clearTimers(); stack = []; push(() => xrayPanel(lastX)); },
    attach(c) { ctx = c; },
    setData(d) { data = d; },
    get open() { return !!drawerEl; },
  };
})();
