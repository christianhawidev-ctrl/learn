/* AuraScan 3.7.1: Maps-ready coordinates.
   One place that decides how a position is written, copied and opened, so that whatever you copy
   from AuraScan pastes straight into Google Maps (phone app or website) and lands on the exact spot.
     • text(lat, lon)  -> "-4.140747, 39.318237"   (the plain form Google Maps understands)
     • url(lat, lon)   -> official Google Maps link that drops a pin on that exact point
     • parse(anything) -> {lat, lon} from "latitude -4.14 longitude 39.31", "-4.14 39.31",
                          4°08'26.7"S 39°19'05.7"E, Google Maps links (@…, ?q=…, !3d…!4d…) and more
     • copy(text, btn) -> copies, also on plain http (where phones block the clipboard API)
     • best(opts)      -> several GPS readings combined by accuracy (more exact than one reading)
   It also cleans normal copying: if you select a position on any AuraScan page (for example
   "🌍 -4.140747, 39.318237 · ±6 m" or a form showing "Latitude … Longitude …") and press Copy,
   the clipboard gets only "-4.140747, 39.318237".  Nothing else on the page changes. */
(() => {
  "use strict";
  if (window.AuraWhere) return;
  const num = (v) => (typeof v === "number" ? v : parseFloat(String(v).replace(",", ".")));
  const valid = (lat, lon) => Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && !(lat === 0 && lon === 0);
  const f6 = (v) => (+v).toFixed(6);
  const text = (lat, lon) => `${f6(lat)}, ${f6(lon)}`;
  const url = (lat, lon) => `https://www.google.com/maps/search/?api=1&query=${f6(lat)}%2C${f6(lon)}`;
  const N = "(-?\\d{1,3}(?:[.,]\\d+)?)";
  const out = (a, o, how) => { a = num(a); o = num(o); return valid(a, o) ? { lat: +a.toFixed(7), lon: +o.toFixed(7), how } : null; };

  function dmsPart(s) {   // 4°08'26.7"S  |  4° 8.445' S  |  4.1407° S
    const m = s.match(/(\d{1,3}(?:\.\d+)?)\s*[°º˚d]\s*(?:(\d{1,2}(?:\.\d+)?)\s*['′’m]\s*)?(?:(\d{1,2}(?:\.\d+)?)\s*(?:["″”]|''|s)?\s*)?([NSEW])/i);
    if (!m) return null;
    let v = +m[1] + (m[2] ? +m[2] / 60 : 0) + (m[3] ? +m[3] / 3600 : 0);
    const h = m[4].toUpperCase();
    if (h === "S" || h === "W") v = -v;
    return { v, axis: h === "N" || h === "S" ? "lat" : "lon", end: m.index + m[0].length };
  }

  function parse(raw) {
    if (raw == null) return null;
    let s = String(raw).trim();
    if (!s || s.length > 2000) return null;
    try { s = decodeURIComponent(s); } catch {}
    let m;
    // Google Maps links
    if ((m = s.match(/!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/))) return out(m[1], m[2], "link");
    if ((m = s.match(/[?&](?:q|query|ll|center|daddr|destination|sll)=(?:loc:)?\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)/i))) return out(m[1], m[2], "link");
    if ((m = s.match(/@(-?\d+\.\d+),(-?\d+\.\d+)/))) return out(m[1], m[2], "link");
    if ((m = s.match(/[?&]mlat=(-?\d+\.\d+).*?[?&]mlon=(-?\d+\.\d+)/i))) return out(m[1], m[2], "link");
    if ((m = s.match(/geo:(-?\d+\.\d+),(-?\d+\.\d+)/i))) return out(m[1], m[2], "link");
    // words: "latitude -4.14 longitude 39.31", "Lat: -4.14 Lng: 39.31", "Latitudo / Longitudo" …
    const la = s.match(new RegExp("\\b(?:lat(?:itude|itudo)?)\\b\\s*[:=]?\\s*" + N, "i"));
    const lo = s.match(new RegExp("\\b(?:lon(?:g(?:itude|itudo)?)?|lng)\\b\\s*[:=]?\\s*" + N, "i"));
    if (la && lo) return out(la[1], lo[1], "words");
    // degrees with N/S/E/W
    const d1 = dmsPart(s);
    if (d1) {
      const d2 = dmsPart(s.slice(d1.end));
      if (d2 && d1.axis !== d2.axis) return d1.axis === "lat" ? out(d1.v, d2.v, "degrees") : out(d2.v, d1.v, "degrees");
    }
    // two plain numbers: "-4.140747, 39.318237"  "-4.140747 39.318237"  "-4.140747<TAB>39.318237"
    if ((m = s.match(/(^|[^\d.\-])(-?\d{1,2}\.\d{3,})\s*[,;\s]\s*(-?\d{1,3}\.\d{3,})(?![\d.])/))) return out(m[2], m[3], "numbers");
    return null;
  }

  function copy(t, btn, doneText) {
    t = String(t);
    const ok = () => {
      if (btn) { const o = btn.dataset.awLabel || btn.textContent; btn.dataset.awLabel = o; btn.textContent = doneText || "✓ Copied"; setTimeout(() => { btn.textContent = o; }, 1600); }
      if (typeof window.toast === "function") { try { window.toast(/^https?:/.test(t) ? "Link copied: paste it anywhere, it opens the exact spot" : "Copied " + t + ": paste it in Google Maps", "ok"); } catch {} }
    };
    const old = () => {
      const ta = document.createElement("textarea");
      ta.value = t; ta.setAttribute("readonly", ""); ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;font-size:16px";
      document.body.appendChild(ta); ta.focus(); ta.select(); try { ta.setSelectionRange(0, t.length); } catch {}
      let good = false; try { good = document.execCommand("copy"); } catch {}
      ta.remove();
      if (good) ok(); else window.prompt("Copy this:", t);
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(t).then(ok, old);
    else old();
  }

  // several GPS readings combined by accuracy (the same method the phone check-in uses)
  function best(opts = {}) {
    const secs = opts.seconds || 15, target = opts.target || 8, onFix = opts.onProgress || (() => {});
    return new Promise((resolve, reject) => {
      if (!navigator.geolocation) return reject(new Error("This browser cannot share its location."));
      const fixes = []; let w = null, timer = null, settled = false;
      const t0 = Date.now();
      const combine = () => {
        if (!fixes.length) return null;
        const b = fixes.reduce((a, f) => (f.acc < a.acc ? f : a));
        const use = fixes.filter((f) => f.acc <= b.acc * 1.5);
        let k = 0, a = 0, o = 0;
        use.forEach((f) => { const q = 1 / Math.max(f.acc, 1) ** 2; k += q; a += f.lat * q; o += f.lon * q; });
        return { lat: a / k, lon: o / k, acc: b.acc, samples: use.length };
      };
      const finish = (err) => {
        if (settled) return; settled = true;
        try { if (w != null) navigator.geolocation.clearWatch(w); } catch {}
        clearTimeout(timer);
        const c = combine();
        if (c) resolve(c); else reject(err || new Error("No GPS reading. Turn on Location and go near a window or outside."));
      };
      w = navigator.geolocation.watchPosition((p) => {
        fixes.push({ lat: p.coords.latitude, lon: p.coords.longitude, acc: p.coords.accuracy || 9999 });
        const c = combine(); onFix(c);
        if (c && c.acc <= target && (c.samples >= 3 || Date.now() - t0 > 5000)) finish();
      }, (e) => { if (e && e.code === 1) finish(new Error("Location is blocked for this page. Allow it in the browser (lock icon next to the address).")); },
      { enableHighAccuracy: true, maximumAge: 0, timeout: secs * 1000 });
      timer = setTimeout(() => finish(), secs * 1000);
    });
  }

  // what a reading's accuracy means, in plain words
  function quality(acc) {
    if (acc == null) return { level: "pin", word: "map pin", exact: true };
    if (acc <= 10) return { level: "exact", word: "exact (±" + Math.round(acc) + " m)", exact: true };
    if (acc <= 30) return { level: "good", word: "good (±" + Math.round(acc) + " m)", exact: true };
    if (acc <= 100) return { level: "fair", word: "fair (±" + Math.round(acc) + " m)", exact: false };
    return { level: "rough", word: "rough (±" + (acc >= 1000 ? (acc / 1000).toFixed(1) + " km" : Math.round(acc) + " m") + ")", exact: false };
  }
  const roughNote = (acc) => (acc != null && acc > 100)
    ? `⚠️ Rough position (±${acc >= 1000 ? (acc / 1000).toFixed(1) + " km" : Math.round(acc) + " m"}): it came from a computer or Wi-Fi, not GPS, so the real spot can be far from this pin. For an exact spot use a phone (phone check-in link, or 📍 Use my location on a phone over https).`
    : "";

  // clean ordinary copying of a position from any AuraScan page
  document.addEventListener("copy", (e) => {
    try {
      const a = document.activeElement;
      let sel = "";
      if (a && (a.tagName === "TEXTAREA" || (a.tagName === "INPUT" && /text|search|url/.test(a.type))) && a.selectionEnd > a.selectionStart) sel = a.value.slice(a.selectionStart, a.selectionEnd);
      else sel = String(window.getSelection ? window.getSelection() : "");
      if (!sel || sel.length > 200 || /https?:\/\//i.test(sel)) return;   // links already work as they are
      const p = parse(sel);
      if (!p) return;
      const clean = text(p.lat, p.lon);
      if (sel.trim() === clean) return;
      // only when the selection really is one position (not a paragraph that happens to hold numbers)
      const rest = sel.replace(/-?\d+(?:[.,]\d+)?/g, "").replace(/\b(lat(itude)?|lon(g(itude)?)?|lng|coordinates?|position|gps|accuracy|m|km|exact|rough|saved at capture|pin of the [\w -]+)\b/gi, "").replace(/[\s,;:·•±°'"′″NSEW()\[\]🌍📍📡🔒|\-–—]/g, "");
      if (rest.length > 24) return;
      e.clipboardData.setData("text/plain", clean);
      e.preventDefault();
    } catch {}
  });

  // paste anything into a coordinate box: "lat, lon" fields fill themselves
  document.addEventListener("paste", (e) => {
    try {
      const t = e.target;
      if (!t || t.tagName !== "INPUT" || !t.matches("[data-aw-pair], [data-aw-lat], [data-aw-lon]")) return;
      const s = (e.clipboardData || window.clipboardData).getData("text");
      const p = parse(s);
      if (!p) return;
      e.preventDefault();
      if (t.matches("[data-aw-pair]")) t.value = text(p.lat, p.lon);
      else {
        const box = t.closest("form, .pw-form, [data-aw-box]") || document;
        const la = box.querySelector("[data-aw-lat]"), lo = box.querySelector("[data-aw-lon]");
        if (la) la.value = p.lat; if (lo) lo.value = p.lon;
      }
      t.dispatchEvent(new Event("input", { bubbles: true })); t.dispatchEvent(new Event("change", { bubbles: true }));
    } catch {}
  });

  // buttons anywhere: <button data-aw-copy="-4.1,39.3">  /  <button data-aw-link="-4.1,39.3">
  document.addEventListener("click", (e) => {
    const b = e.target.closest && e.target.closest("[data-aw-copy], [data-aw-link]");
    if (!b) return;
    e.preventDefault(); e.stopPropagation();
    const p = parse(b.dataset.awCopy || b.dataset.awLink);
    if (!p) return;
    copy(b.dataset.awLink ? url(p.lat, p.lon) : text(p.lat, p.lon), b);
  }, true);

  // ready-made HTML: coordinates (tap selects just them) + Copy for Maps + Copy link + Open in Maps
  function buttons(lat, lon, opt = {}) {
    if (!valid(+lat, +lon)) return "";
    const cls = opt.cls || "btn small", t = text(lat, lon);
    return `<a class="${cls}" href="${url(lat, lon)}" target="_blank" rel="noopener">🗺️ Open in Google Maps ↗</a>`
      + `<button type="button" class="${cls}" data-aw-copy="${t}" title="Copies ${t} — paste it in the Google Maps search box">📋 Copy for Maps</button>`
      + (opt.link === false ? "" : `<button type="button" class="${cls}" data-aw-link="${t}" title="Copies a Google Maps link — paste it in WhatsApp, SMS or email; it opens the exact spot">🔗 Copy link</button>`);
  }
  const xy = (lat, lon) => valid(+lat, +lon) ? `<span class="aw-xy" style="user-select:all;-webkit-user-select:all;font-family:ui-monospace,Menlo,Consolas,monospace" title="Tap to select, then copy: pastes straight into Google Maps">${text(lat, lon)}</span>` : "";

  window.AuraWhere = { text, url, parse, copy, best, quality, roughNote, buttons, xy, valid };
})();
