/* AuraScan 3.3: background music.
   Plays music while AuraScan is open: by default the Souls to Sounds songs, streamed with YouTube's
   official embedded player (privacy-enhanced youtube-nocookie.com, the artist keeps every play),
   plus YouTube links or MP3 files the admin adds. Each user chooses "Play when AuraScan opens" on
   their own device. Browsers only allow sound after a tap/click, so if the browser blocks it the
   music starts on the first tap anywhere.
   Self-contained: one closure; exposes window.AuraMusic for other pages. */
(() => {
  "use strict";
  const st = document.createElement("style");
  st.textContent = `
  .mu-btn{position:relative;width:38px;height:38px;flex:0 0 38px;border-radius:12px;border:1px solid var(--line);background:var(--panel);color:var(--text);
    display:inline-flex;align-items:center;justify-content:center;cursor:pointer;padding:0}
  .mu-btn:hover{border-color:var(--ring)} .mu-btn svg{width:18px;height:18px}
  .mu-btn.playing{color:#fff;border-color:transparent;background:linear-gradient(135deg,#8b5cf6,#6366f1 55%,#06b6d4);box-shadow:0 6px 18px -6px rgba(99,102,241,.7)}
  .mu-eq{display:inline-flex;gap:2px;align-items:flex-end;height:14px}
  .mu-eq i{width:3px;border-radius:2px;background:currentColor;animation:mueq 1s ease-in-out infinite}
  .mu-eq i:nth-child(1){height:40%;animation-delay:-.2s}.mu-eq i:nth-child(2){height:100%;animation-delay:-.5s}.mu-eq i:nth-child(3){height:65%;animation-delay:-.8s}.mu-eq i:nth-child(4){height:85%;animation-delay:-.35s}
  .mu-eq.paused i{animation-play-state:paused}
  @keyframes mueq{0%,100%{transform:scaleY(.35)}50%{transform:scaleY(1)}}
  .mu-eq i{transform-origin:bottom}
  #mu{position:fixed;z-index:60;left:272px;bottom:16px;width:330px;max-width:calc(100vw - 24px);border-radius:18px;background:var(--panel);
    border:1px solid var(--line);box-shadow:0 24px 60px -18px rgba(15,23,42,.45);overflow:hidden;transition:width .25s,transform .25s,opacity .25s}
  [data-theme="dark"] #mu{box-shadow:0 24px 60px -18px rgba(0,0,0,.8)}
  #mu.hidden,body.kiosk #mu{display:none}
  #mu .mu-glow{position:absolute;inset:0;pointer-events:none;background:radial-gradient(120% 80% at 0% 0%,rgba(139,92,246,.16),transparent 60%),radial-gradient(90% 70% at 100% 100%,rgba(6,182,212,.12),transparent 60%)}
  .mu-row{position:relative;display:flex;align-items:center;gap:10px;padding:8px 10px 8px 8px}
  .mu-vid{position:relative;flex:0 0 auto;width:72px;height:40px;border-radius:10px;overflow:hidden;background:#000;transition:all .25s}
  .mu-vid iframe,.mu-vid>div{position:absolute;inset:0;width:100%;height:100%;border:0}
  .mu-vid.mu-tapme{outline:3px solid #a78bfa;outline-offset:2px;animation:muTap 1.4s ease-in-out infinite}
  @keyframes muTap{50%{outline-color:#22d3ee;box-shadow:0 0 0 8px rgba(34,211,238,.18)}}
  .mu-vid .mu-art{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;color:#fff;font-size:20px;
    background:linear-gradient(135deg,#8b5cf6,#6366f1 55%,#06b6d4)}
  .mu-ti{min-width:0;flex:1}
  .mu-ti b{display:block;font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .mu-ti span{display:block;font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .mu-ic{width:34px;height:34px;flex:0 0 34px;border-radius:50%;border:0;background:transparent;color:var(--text);display:inline-flex;align-items:center;justify-content:center;cursor:pointer;padding:0}
  .mu-ic:hover{background:var(--soft-indigo)} .mu-ic svg{width:18px;height:18px} .mu-ic.on{color:#8b5cf6}
  .mu-ic.big{width:46px;height:46px;flex-basis:46px;color:#fff;background:linear-gradient(135deg,#8b5cf6,#6366f1 55%,#06b6d4);box-shadow:0 8px 20px -8px rgba(99,102,241,.8)}
  .mu-ic.big svg{width:22px;height:22px}
  .mu-ic.pp{color:#fff;background:linear-gradient(135deg,#8b5cf6,#6366f1)}
  .mu-full{display:none;position:relative;padding:0 14px 14px}
  #mu.open{width:360px} #mu.open .mu-full{display:block}
  #mu.open .mu-row{flex-wrap:wrap;padding:12px 12px 6px}
  #mu.open .mu-vid{width:100%;height:auto;aspect-ratio:16/9;border-radius:12px;order:-1}
  #mu.open .mu-row .mu-mini{display:none}
  .mu-bar{height:6px;border-radius:6px;background:var(--soft-gray);cursor:pointer;position:relative;margin:6px 0 4px}
  .mu-bar i{position:absolute;left:0;top:0;bottom:0;border-radius:6px;background:linear-gradient(90deg,#8b5cf6,#06b6d4)}
  .mu-times{display:flex;justify-content:space-between;font-size:11px;color:var(--muted);font-variant-numeric:tabular-nums}
  .mu-ctl{display:flex;align-items:center;justify-content:center;gap:10px;margin:8px 0 6px}
  .mu-vol{display:flex;align-items:center;gap:8px;margin:4px 0 8px;color:var(--muted)} .mu-vol svg{width:18px;height:18px;flex:0 0 18px} .mu-vol input{flex:1;accent-color:#8b5cf6}
  #mu.open{max-height:calc(100vh - 32px);overflow-y:auto}
  .mu-list{max-height:210px;overflow:auto;margin:6px -6px 0;padding:0 2px;border-top:1px solid var(--line)}
  .mu-it{display:flex;align-items:center;gap:10px;padding:7px 8px;border-radius:10px;cursor:pointer;font-size:13px}
  .mu-it:hover{background:var(--soft-gray)} .mu-it.on{background:var(--soft-indigo)}
  .mu-it .n{width:18px;text-align:center;color:var(--muted);font-size:11.5px;font-variant-numeric:tabular-nums}
  .mu-it .t{flex:1;min-width:0} .mu-it .t b{display:block;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .mu-it .t span{font-size:11.5px;color:var(--muted)}
  .mu-it .bad{color:var(--red);font-size:11px}
  .mu-opts{display:flex;flex-direction:column;gap:6px;margin:8px 0 2px;font-size:13px}
  .mu-hint{position:relative;margin:0 10px 10px;padding:8px 10px;border-radius:10px;font-size:12.5px;font-weight:600;cursor:pointer;
    background:var(--soft-indigo);color:var(--text);display:flex;align-items:center;gap:8px;animation:muh 1.8s ease-in-out infinite}
  @keyframes muh{50%{box-shadow:0 0 0 4px rgba(139,92,246,.18)}}
  .mu-mg{display:flex;align-items:center;gap:8px;padding:7px 4px;border-bottom:1px solid var(--line);font-size:13px}
  .mu-mg .t{flex:1;min-width:0} .mu-mg .t b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .mu-mg button{padding:4px 8px}
  @media (max-width:760px){
    #mu{left:10px;right:10px;width:auto;max-width:none;bottom:calc(76px + env(safe-area-inset-bottom))}
    #mu.open{width:auto;max-height:calc(100vh - 150px - env(safe-area-inset-bottom))} .mu-list{max-height:26vh}
    .mobile-top .mu-btn{width:34px;height:34px;flex-basis:34px}
  }`;
  document.head.appendChild(st);

  const I = {
    note: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`,
    play: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5z"/></svg>`,
    pause: `<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4.5" width="4" height="15" rx="1.2"/><rect x="14" y="4.5" width="4" height="15" rx="1.2"/></svg>`,
    next: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M5 5.5v13a1 1 0 0 0 1.5.86L16 13.5V18a1 1 0 0 0 2 0V6a1 1 0 0 0-2 0v4.5L6.5 4.64A1 1 0 0 0 5 5.5z"/></svg>`,
    prev: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M19 5.5v13a1 1 0 0 1-1.5.86L8 13.5V18a1 1 0 0 1-2 0V6a1 1 0 0 1 2 0v4.5l9.5-5.86A1 1 0 0 1 19 5.5z"/></svg>`,
    shuffle: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 3h5v5M4 20 21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/></svg>`,
    up: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 15 6-6 6 6"/></svg>`,
    down: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>`,
    x: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M6 6l12 12M18 6 6 18"/></svg>`,
    vol: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 5 6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/></svg>`,
  };
  const eq = (paused) => `<span class="mu-eq ${paused ? "paused" : ""}"><i></i><i></i><i></i><i></i></span>`;
  const fmt = (s) => (!isFinite(s) || s <= 0 ? "0:00" : `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`);
  const E = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const M = {
    cfg: null, tracks: [], order: [], pos: 0, playing: false, want: false, started: false, open: false, closed: false,
    yt: null, ytState: "none", audio: new Audio(), src: null, bad: new Set(), errors: 0, tick: null, armed: false, duck: false,
  };
  M.audio.preload = "auto";
  const P = (() => { try { return JSON.parse(localStorage.getItem("as_music") || "{}"); } catch { return {}; } })();
  const save = () => localStorage.setItem("as_music", JSON.stringify(P));
  const cur = () => M.tracks[M.order[M.pos]];
  const vol = () => (P.vol ?? M.cfg?.volume ?? 35);
  const wantsAuto = () => (P.auto ?? M.cfg?.autoplay ?? true);
  const shuffleOn = () => (P.shuffle ?? M.cfg?.shuffle ?? false);

  /* ---------------------------------------------------------------- YouTube player */
  let ytPromise = null;
  const note = (m) => { (M.log = M.log || []).push(Math.round(performance.now() / 100) / 10 + 's ' + m); if (M.log.length > 40) M.log.shift(); };
  function loadYT() {
    if (ytPromise) return ytPromise;
    ytPromise = new Promise((res, rej) => {
      if (window.YT && window.YT.Player) return res(window.YT);
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => { prev && prev(); res(window.YT); };
      const s = document.createElement("script");
      s.src = "https://www.youtube.com/iframe_api"; s.async = true;
      s.onerror = () => rej(new Error("offline"));
      document.head.appendChild(s);
      setTimeout(() => rej(new Error("timeout")), 12000);
    });
    ytPromise.catch(() => { ytPromise = null; });
    return ytPromise;
  }
  function ensurePlayer() {
    if (!M.ytP) M.ytP = loadYT().then((YT) => makePlayer(YT)).catch((e) => { M.ytP = null; throw e; });
    return M.ytP;
  }
  function makePlayer(YT) {
    return new Promise((res) => {
      const box = document.getElementById("mu-yt");
      M.yt = new YT.Player(box, {
        host: "https://www.youtube-nocookie.com", width: "100%", height: "100%",
        playerVars: { autoplay: 0, controls: 0, disablekb: 1, fs: 0, iv_load_policy: 3, modestbranding: 1, rel: 0, playsinline: 1, origin: location.origin },
        events: {
          onReady: () => { note('ready'); M.yt.setVolume(effVol()); res(M.yt); },
          onStateChange: (e) => {
            const S_ = YT.PlayerState; note('state ' + e.data);
            if (e.data === S_.PLAYING) {
              M.playing = true; M.errors = 0;
              let muted = false; try { muted = M.yt.isMuted(); } catch {}
              if (muted && M.muted) showHint("🔇 Music is on silent. Tap anywhere for sound");
              else { M.muted = false; M.mutedTry = false; M.tapVideo = false; hideHint(); document.getElementById("mu-vid")?.classList.remove("mu-tapme"); }
            }
            else if (e.data === S_.PAUSED) M.playing = false;
            else if (e.data === S_.ENDED) { M.playing = false; const t = cur(); if (!(t && t.kind === "ytlist" && ytListHasNext())) next(true); }
            paint();
          },
          onError: (e) => { M.lastError = e && e.data; note('error ' + (e && e.data)); const t = cur(); if (t) M.bad.add(t.id); M.playing = false; skipBroken(); },
        },
      });
    });
  }
  const ytListHasNext = () => { try { const l = M.yt.getPlaylist(); return l && M.yt.getPlaylistIndex() < l.length - 1; } catch { return false; } };
  const effVol = () => Math.round(vol() * (M.duck ? 0.25 : 1));

  /* ---------------------------------------------------------------- playback */
  function buildOrder(keepCurrent) {
    const idx = M.tracks.map((_, i) => i);
    const now = keepCurrent ? M.order[M.pos] : undefined;
    if (shuffleOn()) for (let i = idx.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [idx[i], idx[j]] = [idx[j], idx[i]]; }
    M.order = idx;
    if (now !== undefined && idx.includes(now)) M.pos = idx.indexOf(now);
    else M.pos = Math.min(Math.max(0, P.pos || 0), Math.max(0, idx.length - 1));
  }
  async function load(play) {
    const t = cur();
    if (!t) return;
    P.pos = M.pos; save();
    M.want = play;
    M.src = t;
    media(t);
    paint();
    if (t.kind === "file") {
      try { M.yt && M.yt.stopVideo && M.yt.stopVideo(); } catch {}
      M.audio.src = img(`/api/music/file/${encodeURIComponent(t.id)}`);
      M.audio.volume = effVol() / 100;
      if (play) tryPlay();
      return;
    }
    M.audio.pause();
    try { await ensurePlayer(); }
    catch { offline(); return; }
    if (M.src !== t) return;
    note((play ? 'load ' : 'cue ') + t.id + ' ifr=' + !!(M.yt.getIframe && M.yt.getIframe() && M.yt.getIframe().isConnected));
    if (t.kind === "ytlist") play ? M.yt.loadPlaylist({ list: t.id, listType: "playlist" }) : M.yt.cuePlaylist({ list: t.id, listType: "playlist" });
    else play ? M.yt.loadVideoById(t.id) : M.yt.cueVideoById(t.id);
    if (play) checkBlocked();
  }
  function tryPlay() {
    const t = cur();
    M.want = true;
    if (!t) return;
    if (t.kind === "file") {
      M.audio.play().then(() => { M.playing = true; hideHint(); paint(); }).catch(() => blocked());
    } else if (M.yt && M.yt.playVideo && M.yt.getPlayerState && M.yt.getPlayerState() !== -1) { M.yt.playVideo(); checkBlocked(); }
    else load(true);
  }
  function checkBlocked() {
    setTimeout(() => { if (M.want && !M.playing) blocked(); }, 2600);
  }
  function blocked() {   // the browser wants a tap first
    if (!M.want || (M.playing && !M.muted)) return;
    const yt = cur()?.kind !== "file" && M.yt;
    // Step 1: browsers always allow SILENT playback, so start the song silently and add the sound at the first tap.
    if (yt && !M.mutedTry && !M.tapVideo) {
      M.mutedTry = true; M.muted = true; note("muted start");
      try { M.yt.mute(); M.yt.playVideo(); } catch {}
    }
    if (M.tapVideo) return askTapVideo();
    showHint(yt ? "🔇 Tap anywhere for sound" : "♪ Tap anywhere to start the music");
    if (M.armed) return;
    M.armed = true;
    const go = (ev) => {
      if (ev && ev.target && ev.target.closest && ev.target.closest("#mu-x")) return;   // the close button just closes
      M.armed = false;
      document.removeEventListener("pointerdown", go, true); document.removeEventListener("keydown", go, true);
      if (!M.want) return;
      if (M.muted && M.yt) {
        note("unmute on tap");
        try { M.yt.unMute(); M.yt.setVolume(effVol()); if (M.yt.getPlayerState() !== 1) M.yt.playVideo(); } catch {}
        // Step 2 (iPhone / strict browsers): if sound still isn't allowed, ask for one tap on the video itself.
        setTimeout(() => {
          let ok = false; try { ok = M.yt.getPlayerState() === 1 && !M.yt.isMuted(); } catch {}
          if (ok) { M.muted = false; M.mutedTry = false; hideHint(); paint(); }
          else { M.tapVideo = true; M.muted = false; try { M.yt.pauseVideo(); M.yt.unMute(); M.yt.setVolume(effVol()); } catch {} M.playing = false; askTapVideo(); }
        }, 1200);
        return;
      }
      if (!M.playing) tryPlay();
    };
    document.addEventListener("pointerdown", go, true); document.addEventListener("keydown", go, true);
    paint();
  }
  function pause() {
    M.want = false;
    try { M.yt && M.yt.pauseVideo && M.yt.pauseVideo(); } catch {}
    M.audio.pause(); M.playing = false; M.muted = false; hideHint(); document.getElementById("mu-vid")?.classList.remove("mu-tapme"); paint();
  }
  function toggle() {
    if (M.muted && M.playing) { blocked(); return; }
    let buffering = false; try { buffering = M.want && cur()?.kind !== "file" && M.yt.getPlayerState() === 3; } catch {}
    if (M.playing || buffering) pause(); else if (M.tapVideo && cur()?.kind !== "file") { M.want = true; askTapVideo(); } else if (M.src) tryPlay(); else load(true);
  }
  function next(auto) {
    const t = cur();
    if (!auto && t && t.kind === "ytlist" && ytListHasNext()) { M.yt.nextVideo(); return; }
    if (!M.order.length) return;
    M.pos = (M.pos + 1) % M.order.length;
    load(true);
  }
  function prev() {
    const time = cur()?.kind === "file" ? M.audio.currentTime : (M.yt && M.yt.getCurrentTime ? M.yt.getCurrentTime() : 0);
    if (time > 4) { seek(0); return; }
    M.pos = (M.pos - 1 + M.order.length) % M.order.length;
    load(true);
  }
  function seek(sec) {
    if (cur()?.kind === "file") M.audio.currentTime = sec; else try { M.yt.seekTo(sec, true); } catch {}
  }
  function skipBroken() {
    M.errors++;
    if (M.errors >= Math.min(M.order.length, 6)) { M.want = false; paint(); setStatus("These songs can't play here right now. Check the internet, or add your own songs."); return; }
    setTimeout(() => next(true), 700);
  }
  function offline() {
    const files = M.tracks.map((t, i) => [t, i]).filter(([t]) => t.kind === "file");
    if (files.length && cur()?.kind !== "file") {
      M.order = files.map(([, i]) => i); M.pos = 0; load(M.want);
      setStatus("No internet: playing your own songs.");
      return;
    }
    M.playing = false; paint();
    setStatus("Music needs the internet (YouTube). It starts by itself when you're back online.");
    setTimeout(() => { if (M.want && !M.playing) load(true); }, 30000);
  }
  M.audio.addEventListener("ended", () => next(true));
  M.audio.addEventListener("pause", () => { if (cur()?.kind === "file") { M.playing = false; paint(); } });
  M.audio.addEventListener("playing", () => { M.playing = true; hideHint(); paint(); });
  M.audio.addEventListener("error", () => { if (cur()?.kind === "file" && M.audio.src) { M.bad.add(cur().id); skipBroken(); } });

  function media(t) {
    if (!("mediaSession" in navigator) || !t) return;
    try {
      navigator.mediaSession.metadata = new MediaMetadata({
        title: t.title, artist: t.artist || "AuraScan", album: M.cfg?.is_default ? "Souls to Sounds" : (S.settings?.org_name || "AuraScan"),
        artwork: t.kind === "yt" ? [{ src: `https://i.ytimg.com/vi/${t.id}/hqdefault.jpg`, sizes: "480x360", type: "image/jpeg" }] : [{ src: "/static/icons/icon-192.png", sizes: "192x192", type: "image/png" }],
      });
      navigator.mediaSession.setActionHandler("play", tryPlay);
      navigator.mediaSession.setActionHandler("pause", pause);
      navigator.mediaSession.setActionHandler("nexttrack", () => next());
      navigator.mediaSession.setActionHandler("previoustrack", prev);
    } catch {}
  }

  /* ---------------------------------------------------------------- UI */
  function buildUI() {
    if (document.getElementById("mu")) return;
    document.body.insertAdjacentHTML("beforeend", `
      <div id="mu" class="hidden" role="region" aria-label="Music player"><div class="mu-glow"></div>
        <div class="mu-row">
          <div class="mu-vid" id="mu-vid"><div class="mu-art" id="mu-art">♪</div><div id="mu-yt"></div></div>
          <div class="mu-ti" id="mu-open-t" style="cursor:pointer" title="Open the player"><b id="mu-t">Music</b><span id="mu-a"></span></div>
          <button class="mu-ic pp mu-mini" id="mu-pp1" aria-label="Play or pause"></button>
          <button class="mu-ic mu-mini" id="mu-nx1" aria-label="Next song">${I.next}</button>
          <button class="mu-ic" id="mu-x" aria-label="Close the player" title="Stop and close">${I.x}</button>
        </div>
        <div id="mu-hint" class="mu-hint hidden">♪ Tap anywhere to start the music</div>
        <div class="mu-full">
          <div class="mu-bar" id="mu-bar"><i id="mu-fill" style="width:0"></i></div>
          <div class="mu-times"><span id="mu-c">0:00</span><span id="mu-d">0:00</span></div>
          <div class="mu-ctl">
            <button class="mu-ic" id="mu-sh" title="Shuffle" aria-label="Shuffle">${I.shuffle}</button>
            <button class="mu-ic" id="mu-pv" aria-label="Previous song">${I.prev}</button>
            <button class="mu-ic big" id="mu-pp2" aria-label="Play or pause"></button>
            <button class="mu-ic" id="mu-nx2" aria-label="Next song">${I.next}</button>
            <button class="mu-ic" id="mu-min" title="Make small" aria-label="Make the player small">${I.down}</button>
          </div>
          <div class="mu-vol">${I.vol}<input type="range" id="mu-v" min="0" max="100" aria-label="Volume"><span class="muted small" id="mu-vt" style="width:30px;text-align:right"></span></div>
          <div class="mu-opts">
            <label class="switch"><input type="checkbox" id="mu-auto"><i></i>Play when AuraScan opens</label>
          </div>
          <div class="muted small" id="mu-st" style="margin:4px 0"></div>
          <div class="mu-list" id="mu-list"></div>
          <div style="display:flex;gap:8px;margin-top:10px;align-items:center">
            <a class="muted small" id="mu-src" target="_blank" rel="noopener" style="flex:1"></a>
            <button class="btn ghost small hidden" id="mu-manage">Manage songs</button>
          </div>
        </div>
      </div>`);
    const btn = () => `<button class="mu-btn" data-mu-btn aria-label="Music" title="Music">${I.note}</button>`;
    const uc = document.querySelector(".side-foot .user-card");      // beside the user's name (the button row is already full)
    if (uc) { uc.style.display = "flex"; uc.style.alignItems = "center"; uc.insertAdjacentHTML("beforeend", btn().replace('class="mu-btn"', 'class="mu-btn" style="margin-left:auto"')); }
    else document.querySelector(".side-actions")?.insertAdjacentHTML("afterbegin", btn());
    const mt = document.querySelector(".mobile-top [data-bell]");
    mt && mt.insertAdjacentHTML("beforebegin", btn());
    document.querySelectorAll("[data-mu-btn]").forEach((b) => (b.onclick = () => openPlayer(!(M.open && !M.closed))));
    const $m = (id) => document.getElementById(id);
    $m("mu-pp1").onclick = toggle; $m("mu-pp2").onclick = toggle;
    $m("mu-nx1").onclick = () => next(); $m("mu-nx2").onclick = () => next(); $m("mu-pv").onclick = prev;
    $m("mu-x").onclick = () => { pause(); M.closed = true; M.open = false; paint(); };
    $m("mu-min").onclick = () => { M.open = false; paint(); };
    $m("mu-open-t").onclick = () => openPlayer(!M.open);
    $m("mu-hint").onclick = () => { if (M.tapVideo) askTapVideo(); else if (!M.muted) tryPlay(); };
    $m("mu-sh").onclick = () => { P.shuffle = !shuffleOn(); save(); buildOrder(true); paint(true); };
    $m("mu-v").oninput = (e) => { P.vol = +e.target.value; save(); applyVol(); $m("mu-vt").textContent = P.vol; };
    $m("mu-auto").onchange = (e) => { P.auto = e.target.checked; save(); toast(e.target.checked ? "Music will play when AuraScan opens on this device" : "Music won't start by itself on this device", "ok"); };
    $m("mu-bar").onclick = (e) => {
      const r = e.currentTarget.getBoundingClientRect(), f = (e.clientX - r.left) / r.width;
      const d = cur()?.kind === "file" ? M.audio.duration : (M.yt && M.yt.getDuration ? M.yt.getDuration() : 0);
      if (d) seek(f * d);
    };
    $m("mu-manage").onclick = manage;
  }
  function openPlayer(open) {
    M.closed = false; M.open = open; paint(true);
    if (open && !M.src) load(false);
  }
  function applyVol() {
    const v = effVol();
    try { M.yt && M.yt.setVolume && M.yt.setVolume(v); } catch {}
    M.audio.volume = v / 100;
  }
  function setStatus(t) { const e = document.getElementById("mu-st"); if (e) e.textContent = t || ""; }
  function showHint(text) {
    const h = document.getElementById("mu-hint"); if (!h) return;
    if (text) h.textContent = text;
    h.classList.remove("hidden"); if (!M.closed) document.getElementById("mu")?.classList.remove("hidden");
  }
  function askTapVideo() {   // this browser only lets YouTube make sound after a tap ON the video
    note("ask tap on video");
    M.open = true; M.closed = false; paint(true);
    document.getElementById("mu-vid")?.classList.add("mu-tapme");
    showHint("▶ Tap the video above once to start the music (your browser asks for this)");
  }
  function hideHint() { document.getElementById("mu-hint")?.classList.add("hidden"); setStatus(""); }

  let lastList = "";
  function paint(force) {
    const mu = document.getElementById("mu");
    if (!mu) return;
    const t = cur();
    const show = M.cfg && M.cfg.on && !M.closed && (M.open || M.src);
    mu.classList.toggle("hidden", !show);
    mu.classList.toggle("open", !!M.open);
    document.getElementById("mu-t").textContent = t ? t.title : "Music";
    document.getElementById("mu-a").textContent = t ? (t.artist || (t.kind === "file" ? "Your song" : "YouTube")) : "";
    const on = M.playing || (M.want && !M.armed);
    document.getElementById("mu-pp1").innerHTML = on ? I.pause : I.play;
    document.getElementById("mu-pp2").innerHTML = on ? I.pause : I.play;
    document.getElementById("mu-art").style.display = t && t.kind !== "file" && M.yt ? "none" : "flex";
    document.getElementById("mu-sh").classList.toggle("on", !!shuffleOn());
    document.querySelectorAll("[data-mu-btn]").forEach((b) => { b.classList.toggle("playing", M.playing); b.innerHTML = M.playing ? eq(false) : I.note; });
    const v = document.getElementById("mu-v"); if (document.activeElement !== v) v.value = vol();
    document.getElementById("mu-vt").textContent = vol();
    document.getElementById("mu-auto").checked = !!wantsAuto();
    const src = document.getElementById("mu-src");
    src.textContent = M.cfg?.is_default ? "Souls to Sounds on YouTube Music ↗" : "";
    src.href = M.cfg?.channel || "#";
    document.getElementById("mu-manage").classList.toggle("hidden", !(S.user && S.user.role === "admin"));
    // playlist (only rebuilt when something changed)
    const key = M.order.join(",") + "|" + M.pos + "|" + M.playing + "|" + [...M.bad].join(",");
    if (force || key !== lastList) {
      lastList = key;
      document.getElementById("mu-list").innerHTML = M.order.map((ti, i) => {
        const x = M.tracks[ti];
        return `<div class="mu-it ${i === M.pos ? "on" : ""}" data-i="${i}"><span class="n">${i === M.pos ? eq(!M.playing) : i + 1}</span>
          <span class="t"><b>${E(x.title)}</b><span>${E(x.artist || (x.kind === "file" ? "Your song" : x.kind === "ytlist" ? "YouTube playlist" : "YouTube"))}</span></span>
          ${M.bad.has(x.id) ? `<span class="bad">can't play</span>` : `<span class="muted small">${E(x.len || "")}</span>`}</div>`;
      }).join("") || `<div class="muted small" style="padding:10px">No songs yet.</div>`;
      document.querySelectorAll("#mu-list .mu-it").forEach((r) => (r.onclick = () => { M.pos = +r.dataset.i; load(true); }));
    }
  }
  function progress() {
    if (!M.open || !M.src) return;
    let c = 0, d = 0;
    if (cur()?.kind === "file") { c = M.audio.currentTime; d = M.audio.duration; }
    else if (M.yt && M.yt.getCurrentTime) { try { c = M.yt.getCurrentTime(); d = M.yt.getDuration(); } catch {} }
    document.getElementById("mu-fill").style.width = d ? `${Math.min(100, (100 * c) / d)}%` : "0";
    document.getElementById("mu-c").textContent = fmt(c); document.getElementById("mu-d").textContent = fmt(d);
  }

  /* ---------------------------------------------------------------- admin: manage songs */
  function manage() {
    const cfg = JSON.parse(JSON.stringify(M.cfg));
    let list = cfg.tracks.slice();
    const close = openModal(`<div class="modal-head"><h2>Music for ${E(S.settings?.org_name || "AuraScan")}</h2><button class="x" data-close>✕</button></div>
      <p class="muted small" style="margin-top:0">Songs stream from YouTube with the official player (the artist keeps every play), or play from MP3 files you upload. Each person can still switch music off on their own device.</p>
      <div class="form-grid" style="grid-template-columns:1fr 1fr;gap:10px">
        <label class="switch full"><input type="checkbox" id="mm-on" ${cfg.on ? "checked" : ""}><i></i>Music in AuraScan for everyone</label>
        <label class="switch full"><input type="checkbox" id="mm-auto" ${cfg.autoplay ? "checked" : ""}><i></i>Play when AuraScan opens (default for every device)</label>
        <label class="switch full"><input type="checkbox" id="mm-sh" ${cfg.shuffle ? "checked" : ""}><i></i>Shuffle by default</label>
        <label class="full">Default volume <input type="range" id="mm-vol" min="0" max="100" value="${cfg.volume}"></label>
      </div>
      <h3 style="margin:16px 0 6px">Songs <span class="muted small" id="mm-n"></span></h3>
      <div id="mm-list" style="max-height:38vh;overflow:auto"></div>
      <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap">
        <input id="mm-url" placeholder="Paste a YouTube or YouTube Music link (song, album or playlist)" style="flex:1;min-width:220px">
        <button class="btn small" id="mm-add">Add link</button>
      </div>
      <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:center">
        <label class="btn ghost small" style="cursor:pointer">⤒ Upload MP3 / audio<input type="file" id="mm-file" accept="audio/*,.mp3,.m4a,.aac,.ogg,.opus,.wav,.flac" multiple hidden></label>
        <button class="btn ghost small" id="mm-reset">Restore Souls to Sounds playlist</button>
        <span class="muted small" id="mm-busy"></span>
      </div>
      <div class="modal-foot" style="display:flex;gap:8px;justify-content:flex-end;margin-top:16px">
        <button class="btn ghost" data-close>Cancel</button><button class="btn" id="mm-save">Save</button></div>`);
    const draw = () => {
      document.getElementById("mm-n").textContent = `(${list.length})`;
      document.getElementById("mm-list").innerHTML = list.map((t, i) => `<div class="mu-mg">
        <span class="badge ${t.kind === "file" ? "b-green" : "b-red"}" style="min-width:56px;justify-content:center">${t.kind === "file" ? "MP3" : t.kind === "ytlist" ? "Playlist" : "YouTube"}</span>
        <span class="t"><b>${E(t.title)}</b><span class="muted small">${E(t.artist || "")}</span></span>
        <button class="btn ghost small" data-up="${i}" ${i ? "" : "disabled"} aria-label="Move up">${I.up.replace("<svg", '<svg width="14" height="14"')}</button>
        <button class="btn ghost small" data-dn="${i}" ${i < list.length - 1 ? "" : "disabled"} aria-label="Move down">${I.down.replace("<svg", '<svg width="14" height="14"')}</button>
        <button class="btn ghost small" data-rm="${i}" aria-label="Remove">✕</button></div>`).join("") || `<div class="muted small" style="padding:10px">No songs. Add a link or upload a song.</div>`;
      document.querySelectorAll("#mm-list [data-up]").forEach((b) => (b.onclick = () => { const i = +b.dataset.up; [list[i - 1], list[i]] = [list[i], list[i - 1]]; draw(); }));
      document.querySelectorAll("#mm-list [data-dn]").forEach((b) => (b.onclick = () => { const i = +b.dataset.dn; [list[i + 1], list[i]] = [list[i], list[i + 1]]; draw(); }));
      document.querySelectorAll("#mm-list [data-rm]").forEach((b) => (b.onclick = async () => {
        const t = list[+b.dataset.rm];
        if (t.kind === "file") {
          if (!confirm(`Delete the song file "${t.title}" from AuraScan?`)) return;
          try { await api(`/api/music/file/${encodeURIComponent(t.id)}`, { method: "DELETE" }); } catch (e) { toast(e.message, "err"); return; }
        }
        list.splice(+b.dataset.rm, 1); draw();
      }));
    };
    draw();
    const busy = (t) => (document.getElementById("mm-busy").textContent = t || "");
    document.getElementById("mm-add").onclick = async () => {
      const url = document.getElementById("mm-url").value.trim();
      if (!url) return;
      busy("Checking the link…");
      try {
        const t = await api("/api/music/resolve", { method: "POST", body: { url } });
        list.push({ kind: t.kind, id: t.id, title: t.title, artist: t.artist, len: t.len });
        document.getElementById("mm-url").value = ""; draw();
        busy(t.checked ? "Added. Press Save." : "Added (couldn't read the title offline). Press Save.");
      } catch (e) { busy(""); toast(e.message, "err"); }
    };
    document.getElementById("mm-file").onchange = async (e) => {
      for (const f of e.target.files) {
        if (f.size > 40 * 1024 * 1024) { toast(`${f.name}: too big (max 40 MB)`, "err"); continue; }
        busy(`Uploading ${f.name}…`);
        try {
          const r = await api("/api/music/upload", { method: "POST", body: { name: f.name, data: await fileToDataURL(f), title: f.name.replace(/\.[^.]+$/, "") } });
          list.push(r.track); draw();
        } catch (err) { toast(err.message, "err"); }
      }
      busy("Uploaded. Press Save."); e.target.value = "";
    };
    document.getElementById("mm-reset").onclick = async () => {
      try { const r = await api("/api/music/reset", { method: "POST" }); list = r.tracks; draw(); busy("Souls to Sounds playlist restored. Press Save."); }
      catch (e) { toast(e.message, "err"); }
    };
    document.getElementById("mm-save").onclick = async () => {
      try {
        const r = await api("/api/music", { method: "PUT", body: {
          on: document.getElementById("mm-on").checked, autoplay: document.getElementById("mm-auto").checked,
          shuffle: document.getElementById("mm-sh").checked, volume: +document.getElementById("mm-vol").value, tracks: list } });
        close(); toast("Music saved", "ok");
        apply(r, true);
      } catch (e) { toast(e.message, "err"); }
    };
  }

  /* ---------------------------------------------------------------- start / stop with the app */
  function apply(cfg, keep) {
    const was = cur();
    M.cfg = cfg; M.tracks = cfg.tracks || []; M.bad.clear(); M.errors = 0;
    buildOrder(false);
    if (keep && was) { const i = M.tracks.findIndex((t) => t.id === was.id); if (i >= 0) M.pos = M.order.indexOf(i); }
    if (!cfg.on) { pause(); M.src = null; }
    else if (keep && was && cur() && cur().id !== was.id && (M.playing || M.want)) load(true);
    paint(true);
  }
  async function start() {
    if (M.started) return;
    M.started = true;
    buildUI();
    let cfg;
    try { cfg = await api("/api/music"); } catch { M.started = false; return; }
    apply(cfg, false);
    document.querySelectorAll("[data-mu-btn]").forEach((b) => b.classList.toggle("hidden", !cfg.on));
    if (!cfg.on || !M.tracks.length) return;
    if (wantsAuto()) load(true);
    clearInterval(M.tick);
    M.tick = setInterval(() => {
      progress();
      const d = !!(window.speechSynthesis && speechSynthesis.speaking);   // quieter while AuraScan speaks a greeting
      if (d !== M.duck) { M.duck = d; applyVol(); }
    }, 500);
  }
  function stop() {
    if (!M.started) return;
    M.started = false; pause(); M.src = null; M.closed = false; M.open = false;
    clearInterval(M.tick);
    try { M.yt && M.yt.destroy && M.yt.destroy(); } catch {}
    M.yt = null; M.ytP = null;
    document.getElementById("mu")?.remove();
    document.querySelectorAll("[data-mu-btn]").forEach((b) => b.remove());
  }
  const appView = document.getElementById("app-view");
  const check = () => { if (appView && !appView.classList.contains("hidden") && S.user) start(); else if (appView && appView.classList.contains("hidden")) stop(); };
  if (appView) new MutationObserver(check).observe(appView, { attributes: true, attributeFilter: ["class"] });
  setTimeout(check, 0);

  window.AuraMusic = {
    play: tryPlay, pause, next: () => next(), prev, open: () => openPlayer(true),
    state: () => ({ muted: !!M.muted, tapVideo: !!M.tapVideo, started: M.started, playing: M.playing, want: M.want, track: cur() || null, pos: M.pos, count: M.order.length, open: M.open, hint: !document.getElementById("mu-hint")?.classList.contains("hidden"), yt: !!M.yt, auto: wantsAuto(), ytState: (() => { try { return M.yt.getPlayerState(); } catch { return null; } })(), time: (() => { try { return cur()?.kind === "file" ? M.audio.currentTime : M.yt.getCurrentTime(); } catch { return null; } })(), lastError: M.lastError || null, log: (M.log || []).slice() }),
  };
})();
