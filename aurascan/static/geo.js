/* AuraScan 3.6: precise location capture from Live Recognition.
   While the camera runs on the Live Recognition page, this sends the device's GPS (phone, tablet or
   laptop) to AuraScan, labelled with the "Location" name typed on that page — the same name every
   sighting from this screen gets. AuraScan saves the exact place next to each sighting.
   Nothing changes for the scanner itself; if location is refused or unavailable, it simply stops. */
(() => {
  "use strict";
  let watch = null, cfg = null, cfgAt = 0, last = null, lastSent = null, denied = false, chip = null, sending = false;

  const dist = (a, b) => { const R = 6371000, p1 = a.lat * Math.PI / 180, p2 = b.lat * Math.PI / 180, dp = p2 - p1, dl = (b.lon - a.lon) * Math.PI / 180;
    const h = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2; return 2 * R * Math.asin(Math.sqrt(h)); };
  const onLive = () => (location.hash || "").replace("#", "").split("?")[0] === "live";
  const camOn = () => { const v = document.getElementById("video"); return !!(v && v.srcObject && v.srcObject.active !== false && !v.paused); };
  const label = () => ((document.getElementById("cam-name") || {}).value || "Camera").trim().slice(0, 120);

  function setChip(text, title, tone) {
    const inp = document.getElementById("cam-name");
    if (!inp) return;
    if (!chip || !chip.isConnected) {
      chip = document.createElement("span");
      chip.id = "geo-chip";
      chip.style.cssText = "display:inline-flex;align-items:center;gap:4px;margin-left:8px;font-size:12px;font-weight:600;padding:3px 9px;border-radius:999px;border:1px solid var(--line);white-space:nowrap;vertical-align:middle";
      (inp.closest("label") || inp).insertAdjacentElement("afterend", chip);
    }
    chip.textContent = text;
    chip.title = title || "";
    chip.style.color = tone === "ok" ? "#059669" : tone === "warn" ? "#b45309" : "var(--muted)";
    chip.style.background = tone === "ok" ? "rgba(16,185,129,.1)" : tone === "warn" ? "rgba(245,158,11,.1)" : "transparent";
  }

  async function config() {
    if (cfg && Date.now() - cfgAt < 10 * 60 * 1000) return cfg;
    try { cfg = await api("/api/geo/config"); cfgAt = Date.now(); } catch { cfg = { capture: false }; cfgAt = Date.now() - 9 * 60 * 1000; }
    return cfg;
  }

  async function send(fix) {
    if (sending) return;
    sending = true;
    try {
      await api("/api/geo/fix", { method: "POST", body: { label: fix.label, lat: fix.lat, lon: fix.lon, acc: fix.acc, alt: fix.alt, speed: fix.speed, heading: fix.heading } });
      lastSent = fix;
    } catch {}
    sending = false;
  }

  function onPos(p) {
    const fix = { lat: p.coords.latitude, lon: p.coords.longitude, acc: p.coords.accuracy, alt: p.coords.altitude, speed: p.coords.speed, heading: p.coords.heading, at: Date.now(), label: label() };
    last = fix;
    const good = fix.acc <= ((cfg && cfg.max_acc) || 30);
    if (fix.acc > 300) setChip(`📍 ±${fix.acc >= 1000 ? (fix.acc / 1000).toFixed(1) + " km" : Math.round(fix.acc) + " m"} · rough`, "This device has no GPS (a computer guesses from Wi-Fi / internet, often far off). The place pin is used instead. For exact positions use a phone.", "warn");
    else setChip(`📍 ±${Math.round(fix.acc)} m`, good ? "This screen's exact position is saved with every sighting." : "Rough position. The place pin is used until GPS gets better (near a window helps).", good ? "ok" : "warn");
    const need = !lastSent || fix.label !== lastSent.label || Date.now() - lastSent.at > 30000 || dist(fix, lastSent) > 10 || fix.acc < lastSent.acc * 0.6;
    if (need) send(fix);
  }
  function onErr(e) {
    if (e && e.code === 1) { denied = true; setChip("📍 location off", "Location was not allowed for this page. Sightings use the place pin instead.", ""); stop(); }
  }
  function start() {
    if (watch != null || denied) return;
    watch = navigator.geolocation.watchPosition(onPos, onErr, { enableHighAccuracy: true, maximumAge: 5000, timeout: 30000 });
    setChip("📍 locating…", "Getting this screen's exact position", "");
  }
  function stop() {
    if (watch != null) { try { navigator.geolocation.clearWatch(watch); } catch {} }
    watch = null;
  }

  async function tick() {
    try {
      if (!onLive() || !camOn() || typeof api !== "function" || !(typeof S !== "undefined" && S.token)) { stop(); return; }
      if (!window.isSecureContext || !navigator.geolocation) {
        setChip("📍 needs https", "Phones and tablets share their exact position only on the https address. Sightings use the place pin instead.", "");
        return;
      }
      const c = await config();
      if (!c.capture) { stop(); if (chip) chip.remove(); return; }
      start();
      // label changed while running: send the newest reading under the new name
      if (last && lastSent && label() !== lastSent.label) send({ ...last, label: label(), at: Date.now() });
    } catch {}
  }
  setInterval(tick, 4000);
  window.addEventListener("hashchange", () => setTimeout(tick, 300));
  window.AuraGeo = { tick, get last() { return last; }, get running() { return watch != null; } };
})();
