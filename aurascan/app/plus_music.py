"""AuraScan 3.3: background music.

AuraScan can play music while it is open: by default the "Souls to Sounds" songs (streamed from
YouTube with the official embedded player, so the artist keeps the plays and nothing is copied),
plus any YouTube links or your own MP3 files the admin adds.  Every user can switch "play when
AuraScan opens" on or off on their own device; the admin sets the organisation's defaults.

Nothing here touches attendance, access or recognition.
"""
from __future__ import annotations

import base64
import json
import re
import urllib.parse
import urllib.request

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app import main as core

router = APIRouter()
MUSIC_DIR = core.DATA / "music"
MAX_FILE = 40 * 1024 * 1024
AUDIO_EXT = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg",
             ".wav": "audio/wav", ".flac": "audio/flac", ".webm": "audio/webm"}
YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_LIST = re.compile(r"^[A-Za-z0-9_-]{10,64}$")

SOULS = "Souls to Sounds"
CHANNEL_URL = "https://music.youtube.com/@soulstosound"
DEFAULT_TRACKS = [
    {"kind": "yt", "id": "LTSBQqz4T5k", "title": "AM OFF THE CLOCK", "artist": SOULS, "len": "3:30"},
    {"kind": "yt", "id": "UB3p9oni12I", "title": "I'm Grateful Today", "artist": "Affirm with Music", "len": "2:41"},
    {"kind": "yt", "id": "NtfXcr-bIsc", "title": "WRONG ROOM", "artist": SOULS, "len": "3:45"},
    {"kind": "yt", "id": "2PCfXi66CHc", "title": "YOUR TIMELINE", "artist": SOULS, "len": "3:42"},
    {"kind": "yt", "id": "Jv0rzBTVRB8", "title": "BUILT DIFFERENT", "artist": SOULS, "len": "3:06"},
    {"kind": "yt", "id": "YrPVMbZb-Kc", "title": "I CLAIM THIS DAY", "artist": SOULS, "len": "3:32"},
    {"kind": "yt", "id": "GnHPjsbHuJw", "title": "BLOOD KNOWS BLOOD", "artist": SOULS, "len": "3:12"},
    {"kind": "yt", "id": "rPyZI1iKEmU", "title": "WANTS YOUR LIFE", "artist": SOULS, "len": "3:38"},
    {"kind": "yt", "id": "cv2UCaJ_TZ4", "title": "FRONT ROW", "artist": SOULS, "len": "2:59"},
    {"kind": "yt", "id": "GzNrD_NwKJU", "title": "I COMMAND", "artist": SOULS, "len": "3:41"},
    {"kind": "yt", "id": "KCTBLJfo-cA", "title": "I AM ABLE", "artist": SOULS, "len": "3:22"},
    {"kind": "yt", "id": "KgQweI8_v4Y", "title": "ABOUT YOU", "artist": SOULS, "len": "3:13"},
    {"kind": "yt", "id": "iXSqDK2Fp0w", "title": "NOT HERE TO FIT", "artist": SOULS, "len": "3:37"},
]

core.DEFAULT_SETTINGS.update({
    "music_on": "1",          # music available in AuraScan at all
    "music_autoplay": "1",    # default for "play when AuraScan opens" (each user can change it on their device)
    "music_volume": "35",
    "music_shuffle": "0",
    "music_tracks": "",       # JSON list; empty = the Souls to Sounds default playlist
})
core.PROTECTED_SETTING_KEYS |= {"music_tracks"}


def _get():
    s = core.get_settings()
    tracks = None
    try:
        tracks = json.loads(s.get("music_tracks") or "null")
    except Exception:
        tracks = None
    if not isinstance(tracks, list):
        tracks = [dict(t) for t in DEFAULT_TRACKS]
    if MUSIC_DIR.exists():   # drop uploaded songs whose file was deleted by hand
        tracks = [t for t in tracks if t.get("kind") != "file" or (MUSIC_DIR / t.get("id", "")).is_file()]
    return {
        "on": s.get("music_on", "1") == "1",
        "autoplay": s.get("music_autoplay", "1") == "1",
        "volume": max(0, min(100, int(s.get("music_volume") or 35))),
        "shuffle": s.get("music_shuffle", "0") == "1",
        "tracks": tracks,
        "is_default": not (s.get("music_tracks") or ""),
        "channel": CHANNEL_URL,
    }


def _set(**kv):
    with core.db() as c:
        for k, v in kv.items():
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, str(v)))


def _clean_track(t: dict) -> dict:
    kind = t.get("kind")
    tid = str(t.get("id") or "")
    if kind == "yt" and not YT_ID.match(tid):
        raise HTTPException(400, f"Not a YouTube video id: {tid}")
    if kind == "ytlist" and not YT_LIST.match(tid):
        raise HTTPException(400, f"Not a YouTube playlist id: {tid}")
    if kind == "file":
        if not _safe_name(tid) or not (MUSIC_DIR / tid).is_file():
            raise HTTPException(400, f"Music file not found: {tid}")
    if kind not in ("yt", "ytlist", "file"):
        raise HTTPException(400, "Unknown track type")
    return {"kind": kind, "id": tid, "title": str(t.get("title") or tid)[:120], "artist": str(t.get("artist") or "")[:80],
            "len": str(t.get("len") or "")[:8]}


def _safe_name(name: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,120}", name or "")) and ".." not in name and \
        any(name.lower().endswith(e) for e in AUDIO_EXT)


def parse_youtube(url: str):
    """Any YouTube / YouTube Music link (or a bare id) -> ("yt", video_id) or ("ytlist", playlist_id)."""
    u = (url or "").strip()
    if YT_ID.match(u):
        return "yt", u
    try:
        p = urllib.parse.urlparse(u if "://" in u else "https://" + u)
    except Exception:
        return None
    host = (p.hostname or "").lower()
    if not (host.endswith("youtube.com") or host.endswith("youtu.be") or host.endswith("youtube-nocookie.com")):
        return None
    q = urllib.parse.parse_qs(p.query)
    vid = (q.get("v") or [""])[0]
    if host.endswith("youtu.be"):
        vid = p.path.strip("/").split("/")[0]
    m = re.match(r"^/(?:embed|shorts|live|v)/([A-Za-z0-9_-]{11})", p.path)
    if m:
        vid = m.group(1)
    lst = (q.get("list") or [""])[0]
    if vid and YT_ID.match(vid):
        return "yt", vid            # a song inside a mix / radio: play that song
    if lst and YT_LIST.match(lst):
        if lst.startswith("RDAMPL"):
            lst = lst[6:]           # YouTube Music "radio of album" (RDAMPL + album id) -> the album itself
        return "ytlist", lst
    return None


def _oembed(kind, tid):
    target = f"https://www.youtube.com/watch?v={tid}" if kind == "yt" else f"https://www.youtube.com/playlist?list={tid}"
    try:
        req = urllib.request.Request("https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(target, safe=""),
                                     headers={"User-Agent": "AuraScan"})
        with urllib.request.urlopen(req, timeout=6) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        author = (d.get("author_name") or "").replace(" - Topic", "")
        return {"title": (d.get("title") or "").replace("Album - ", "")[:120], "artist": author[:80], "ok": True}
    except Exception:
        return {"title": "", "artist": "", "ok": False}


# ---------------------------------------------------------------- API
class MusicCfg(BaseModel):
    on: bool | None = None
    autoplay: bool | None = None
    volume: int | None = None
    shuffle: bool | None = None
    tracks: list[dict] | None = None


class LinkIn(BaseModel):
    url: str


class UploadIn(BaseModel):
    name: str
    data: str          # data URL or base64
    title: str = ""
    artist: str = ""


@router.get("/api/music")
def music_get(user=Depends(core.current_user)):
    return _get()


@router.put("/api/music")
def music_put(b: MusicCfg, user=Depends(core.admin_only)):
    kv = {}
    if b.on is not None:
        kv["music_on"] = "1" if b.on else "0"
    if b.autoplay is not None:
        kv["music_autoplay"] = "1" if b.autoplay else "0"
    if b.volume is not None:
        kv["music_volume"] = str(max(0, min(100, int(b.volume))))
    if b.shuffle is not None:
        kv["music_shuffle"] = "1" if b.shuffle else "0"
    if b.tracks is not None:
        if len(b.tracks) > 300:
            raise HTTPException(400, "At most 300 songs")
        kv["music_tracks"] = json.dumps([_clean_track(t) for t in b.tracks])
    _set(**kv)
    return _get()


@router.post("/api/music/reset")
def music_reset(user=Depends(core.admin_only)):
    _set(music_tracks="")
    return _get()


@router.post("/api/music/resolve")
def music_resolve(b: LinkIn, user=Depends(core.admin_only)):
    r = parse_youtube(b.url)
    if not r:
        raise HTTPException(400, "Paste a YouTube or YouTube Music link (a song, an album or a playlist).")
    kind, tid = r
    meta = _oembed(kind, tid)
    title = meta["title"] or ("YouTube playlist" if kind == "ytlist" else f"YouTube song {tid}")
    return {"kind": kind, "id": tid, "title": title, "artist": meta["artist"], "len": "", "checked": meta["ok"]}


@router.post("/api/music/upload")
def music_upload(b: UploadIn, user=Depends(core.admin_only)):
    raw = b.data.split(",", 1)[1] if b.data.startswith("data:") else b.data
    try:
        blob = base64.b64decode(raw, validate=False)
    except Exception:
        raise HTTPException(400, "Could not read the file")
    if len(blob) > MAX_FILE:
        raise HTTPException(413, "Song too big (max 40 MB)")
    if len(blob) < 1000:
        raise HTTPException(400, "That file is empty")
    base = re.sub(r"[^A-Za-z0-9 ._()-]", "_", (b.name or "song.mp3").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]).strip(" ._") or "song.mp3"
    if not any(base.lower().endswith(e) for e in AUDIO_EXT):
        raise HTTPException(400, "Only audio files: mp3, m4a, aac, ogg, opus, wav, flac")
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    stem, ext = base.rsplit(".", 1)
    name, n = base[:120], 1
    while (MUSIC_DIR / name).exists():
        n += 1
        name = f"{stem[:110]} ({n}).{ext}"
    (MUSIC_DIR / name).write_bytes(blob)
    cfg = _get()
    track = {"kind": "file", "id": name, "title": (b.title or stem)[:120], "artist": b.artist[:80], "len": ""}
    tracks = cfg["tracks"] + [track]
    _set(music_tracks=json.dumps([_clean_track(t) for t in tracks]))
    return {"track": track, **_get()}


@router.get("/api/music/file/{name}")
def music_file(name: str, user=Depends(core.current_user)):
    if not _safe_name(name) or not (MUSIC_DIR / name).is_file():
        raise HTTPException(404, "Not found")
    ext = "." + name.rsplit(".", 1)[-1].lower()
    return FileResponse(MUSIC_DIR / name, media_type=AUDIO_EXT.get(ext, "application/octet-stream"),
                        headers={"Cache-Control": "private, max-age=86400"})


@router.delete("/api/music/file/{name}")
def music_file_delete(name: str, user=Depends(core.admin_only)):
    if not _safe_name(name):
        raise HTTPException(400, "Bad name")
    f = MUSIC_DIR / name
    if f.is_file():
        f.unlink()
    cfg = _get()
    _set(music_tracks=json.dumps([t for t in cfg["tracks"] if not (t.get("kind") == "file" and t.get("id") == name)]))
    return _get()


@core.app.on_event("startup")
def _music_startup():
    with core.db() as c:
        for k in ("music_on", "music_autoplay", "music_volume", "music_shuffle", "music_tracks"):
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, core.DEFAULT_SETTINGS[k]))


core.app.include_router(router)
