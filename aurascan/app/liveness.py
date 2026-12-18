"""
AuraScan anti-spoofing ("is this a real, live person?") for entrance cameras and face sign-in.

Three independent layers:

1. Passive check (no action from the person)
   Two MiniFASNet models (Silent-Face-Anti-Spoofing, Apache-2.0) look at the face and its
   surroundings at 2.7x and 4x scale and score real vs. printed photo / phone or tablet screen.
   This runs on every frame and takes a few milliseconds.

2. Multi-frame confirmation
   Attendance is only recorded after several frames in a row agree that the face is real and is
   the same person. A single lucky frame cannot check someone in.

3. 3D head-turn check (only when needed)
   If the passive check is unsure (or in Strict mode for everyone) the gate screen asks the
   person to turn their head. Two geometric tests then have to pass:
     * roll-proof yaw: the nose has to move sideways relative to the eye line; tilting or
       rotating a flat photo does not do that;
     * 3D parallax: on a flat picture the 5 face points always move together (one plane);
       on a real head the nose moves differently from the eyes and mouth.
"""
import threading
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from app import main as core

MODEL_FILES = {
    "2.7_80x80_MiniFASNetV2.onnx": (2.7, "https://github.com/serengil/deepface_models/releases/download/v1.0/2.7_80x80_MiniFASNetV2.onnx",
                                    "2e0b0bdcdaf2ed0e8ceae7a8588a8b029c0f1bf2b15876eee942b68ce51bbb29"),
    "4_0_0_80x80_MiniFASNetV1SE.onnx": (4.0, "https://github.com/serengil/deepface_models/releases/download/v1.0/4_0_0_80x80_MiniFASNetV1SE.onnx",
                                        "1e2645be6e42759714f19ee23641366cf3d86cba5f169964880894a1fc188275"),
}

core.DEFAULT_SETTINGS.update({
    "gate_liveness": "standard",      # off | standard | strict
    "liveness_threshold": "0.55",     # passive real-score needed (0-1)
    "liveness_min_face": "80",        # px; smaller faces are asked to come closer
    "liveness_frames": "2",           # frames that must agree before attendance is recorded
    "api_liveness": "1",              # also run the passive check during face sign-up / sign-in scans
    "alert_spoof": "1",
})

TURN_DELTA = 0.15                     # head turn needed, relative to the person's own straight pose
BACK_DELTA = 0.10                     # "look straight again" tolerance
PARALLAX_MIN = 0.11                   # nose deviation from the planar prediction, in eye-distances
                                      # (tested: real head turns 0.14-0.28, tilted/skewed photos <= 0.075)
MAX_ROLL = 20.0                       # degrees; frames with the eye line tipped more than this are ignored
                                      # for the head-turn test (a rotated photo fools landmark detectors)
WINDOW = 6.0                          # seconds of history per person per camera
VERIFIED_FOR = 30.0                   # once confirmed, stay confirmed this long (no re-checks)
CHALLENGE_TIMEOUT = 15.0


# ----------------------------------------------------------------------------- passive model
class PassiveLiveness:
    def __init__(self):
        self.nets, self.error, self._lock = [], None, threading.Lock()
        self._loaded = False

    def load(self):
        if self._loaded:
            return bool(self.nets)
        with self._lock:
            if self._loaded:
                return bool(self.nets)
            try:
                for fname, (scale, _, _) in MODEL_FILES.items():
                    path = core.MODELS / fname
                    if not path.exists():
                        raise FileNotFoundError(f"{fname} is missing from the models folder")
                    net = cv2.dnn.readNetFromONNX(str(path))
                    self.nets.append((net, scale, threading.Lock()))
                self.error = None
            except Exception as e:  # never break recognition because of the extra layer
                self.nets, self.error = [], str(e)
            self._loaded = True
        return bool(self.nets)

    @property
    def available(self):
        return self.load()

    @staticmethod
    def _box(W, H, face, scale):
        x, y, w, h = [float(v) for v in face[:4]]
        scale = min((H - 1) / max(h, 1), (W - 1) / max(w, 1), scale)
        nw, nh = w * scale, h * scale
        cx, cy = x + w / 2, y + h / 2
        l, t, r, b = cx - nw / 2, cy - nh / 2, cx + nw / 2, cy + nh / 2
        if l < 0: r -= l; l = 0
        if t < 0: b -= t; t = 0
        if r > W - 1: l -= r - W + 1; r = W - 1
        if b > H - 1: t -= b - H + 1; b = H - 1
        return int(max(l, 0)), int(max(t, 0)), int(r), int(b)

    def score(self, img, face):
        """Probability (0-1) that the face is a real, live person. None if the models are unavailable."""
        if not self.load():
            return None
        H, W = img.shape[:2]
        p = np.zeros(3, dtype=np.float64)
        for net, scale, lock in self.nets:
            l, t, r, b = self._box(W, H, face, scale)
            crop = img[t:b + 1, l:r + 1]
            if crop.size == 0:
                return None
            crop = cv2.resize(crop, (80, 80))
            with lock:   # cv2.dnn.Net objects are not thread-safe
                net.setInput(crop[None].astype(np.float32))      # NHWC, raw BGR 0-255
                out = net.forward()[0].astype(np.float64)
            if out.min() < 0 or abs(out.sum() - 1) > 1e-3:   # logits -> softmax (other exports)
                e = np.exp(out - out.max()); out = e / e.sum()
            p += out
        return float(p[1] / len(self.nets))


passive = PassiveLiveness()


# ----------------------------------------------------------------------------- geometry
def landmarks(face):
    """5 points: right eye, left eye, nose, right mouth corner, left mouth corner."""
    return np.array(face[4:14], dtype=np.float64).reshape(5, 2)


def yaw_rp(face) -> float:
    """Roll-proof yaw: sideways nose offset measured ALONG the eye line, in eye-distances.
    Rotating a photo in its own plane (roll) or tilting it does not change this."""
    pts = landmarks(face)
    re, le, nose = pts[0], pts[1], pts[2]
    axis = le - re
    d = float(np.linalg.norm(axis)) + 1e-6
    return float(np.dot(nose - (re + le) / 2, axis / d) / d)


def roll_deg(face) -> float:
    pts = landmarks(face)
    dx, dy = pts[1] - pts[0]
    return float(np.degrees(np.arctan2(dy, dx)))


def parallax(face_a, face_b) -> float:
    """How far the nose moved away from where a FLAT picture would put it.
    Fit the plane (homography) that maps eyes+mouth of frame A onto frame B, predict the nose,
    and return the miss distance in eye-distances. ~0 for photos/screens, large for real heads."""
    a, b = landmarks(face_a), landmarks(face_b)
    idx = [0, 1, 3, 4]
    Hm = cv2.getPerspectiveTransform(a[idx].astype(np.float32), b[idx].astype(np.float32))
    pred = cv2.perspectiveTransform(a[2].reshape(1, 1, 2).astype(np.float32), Hm)[0, 0]
    d = float(np.linalg.norm(b[1] - b[0])) + 1e-6
    return float(np.linalg.norm(pred - b[2]) / d)


def rotated_flat_face(img, face) -> bool:
    """True if this 'turned head' is really a flat face rotated in the picture plane.
    Landmark detectors misread strongly rotated photos as head turns; straightening the crop
    reveals a clean, frontal face in that case, which never happens for a real turned head."""
    x, y, w, h = [float(v) for v in face[:4]]
    cx, cy, r = x + w / 2, y + h / 2, max(w, h) * 1.2
    l, t = int(max(cx - r, 0)), int(max(cy - r, 0))
    crop = img[t:int(cy + r), l:int(cx + r)]
    if crop.size == 0:
        return False
    base = float(face[14])
    for ang in (-45, -25, 25, 45):
        M = cv2.getRotationMatrix2D((crop.shape[1] / 2, crop.shape[0] / 2), ang, 1.0)
        rc = cv2.warpAffine(crop, M, (crop.shape[1], crop.shape[0]), borderMode=cv2.BORDER_REPLICATE)
        fs = core.engine.detect(rc)
        if fs is None or len(fs) == 0:
            continue
        g = max(fs, key=lambda z: z[14])
        if float(g[14]) >= base + 0.02 and abs(yaw_rp(g)) < 0.08:
            return True
    return False


# ----------------------------------------------------------------------------- gate decisions
class _Track:
    __slots__ = ("hist", "verified_until", "challenge_since", "frontal", "best_parallax", "turned", "spoof_until")

    def __init__(self):
        self.hist = []             # (t, score, yaw, face)
        self.verified_until = 0.0
        self.challenge_since = 0.0
        self.frontal = None
        self.best_parallax = 0.0
        self.turned = set()
        self.spoof_until = 0.0


_tracks = defaultdict(_Track)
_tlock = threading.Lock()


def _num(s, key, lo, hi):
    try:
        v = float(s.get(key, core.DEFAULT_SETTINGS[key]))
    except (TypeError, ValueError):
        v = float(core.DEFAULT_SETTINGS[key])
    return min(max(v, lo), hi)


def settings(s=None):
    s = s if s is not None else core.get_settings()
    mode = s.get("gate_liveness", "standard")
    return {
        "mode": mode if mode in ("off", "standard", "strict") else "standard",
        "thr": _num(s, "liveness_threshold", 0.2, 0.95),
        "min_face": int(_num(s, "liveness_min_face", 40, 400)),
        "frames": int(_num(s, "liveness_frames", 1, 10)),
    }


def gate_check(camera: str, pid: int, img, face, cfg=None) -> dict:
    """Decide whether a recognised face at an entrance camera is live.

    Returns {"state": pass|verifying|challenge|spoof|too_far|off, "score": float|None,
             "prompt": str, "reason": str}
    """
    cfg = cfg or settings()
    if cfg["mode"] == "off":
        return {"state": "off", "score": None}
    if not passive.available:
        return {"state": "off", "score": None, "reason": passive.error or "models unavailable"}
    now = time.time()
    key = (camera or "Camera", int(pid))
    with _tlock:
        tr = _tracks[key]
        if len(_tracks) > 5000:   # keep memory bounded on very busy sites
            for k in [k for k, v in _tracks.items() if v.hist and now - v.hist[-1][0] > 120][:2500]:
                _tracks.pop(k, None)
    if tr.verified_until > now:
        return {"state": "pass", "score": None, "reason": "recently verified"}
    if tr.spoof_until > now:
        return {"state": "spoof", "score": None, "reason": "fake face detected moments ago"}
    if min(face[2], face[3]) < cfg["min_face"]:
        return {"state": "too_far", "score": None, "prompt": "Step closer to the camera"}

    sc = passive.score(img, face)
    if sc is None:
        return {"state": "off", "score": None}
    yaw = yaw_rp(face)
    thr = cfg["thr"]
    spoof_thr = min(0.3, thr * 0.5)

    with _tlock:
        tr.hist = [h for h in tr.hist if now - h[0] <= WINDOW] + [(now, sc, yaw, face.copy())]
        hist = tr.hist[-8:]
    scores = [h[1] for h in hist]
    recent = scores[-cfg["frames"]:]
    mean = float(np.mean(scores[-5:]))

    def done(state, **kw):
        with _tlock:
            if state == "pass":
                tr.verified_until = now + VERIFIED_FOR
            if state in ("pass", "spoof"):
                tr.hist, tr.challenge_since, tr.frontal, tr.best_parallax, tr.turned = [], 0.0, None, 0.0, set()
            if state == "spoof":
                tr.spoof_until = now + 8
        return {"state": state, "score": round(sc, 3), "mean": round(mean, 3), **kw}

    # 1) clearly fake: several frames agree
    if len(scores) >= cfg["frames"] and max(recent) < spoof_thr:
        return done("spoof", reason="photo or screen detected")

    # 2) standard mode: clearly real on N frames in a row -> pass
    if cfg["mode"] != "strict" and len(recent) >= cfg["frames"] and min(recent) >= thr:
        return done("pass", reason="live face")

    # 3) head-turn challenge (strict mode always; standard mode when unsure for a while)
    unsure_long = len(scores) >= cfg["frames"] + 3 and mean < thr
    if cfg["mode"] == "strict" or unsure_long or tr.challenge_since:
        with _tlock:
            if not tr.challenge_since:
                tr.challenge_since = now
            level = abs(roll_deg(face)) <= MAX_ROLL
            # reference = the most straight-on frame seen (people's "straight" differs a little)
            if level and (tr.frontal is None or abs(yaw) < abs(yaw_rp(tr.frontal))):
                tr.frontal = face.copy()
            fy = yaw_rp(tr.frontal) if tr.frontal is not None else 0.0
            candidate = level and tr.frontal is not None and abs(yaw - fy) >= TURN_DELTA
        if candidate and not rotated_flat_face(img, face):
            with _tlock:
                tr.turned.add(1 if yaw > fy else -1)
                tr.best_parallax = max(tr.best_parallax, parallax(tr.frontal, face))
        with _tlock:
            turned, par, since = set(tr.turned), tr.best_parallax, tr.challenge_since
        live_ok = mean >= spoof_thr * 1.2 if cfg["mode"] != "strict" else mean >= thr
        back = tr.frontal is not None and abs(yaw - yaw_rp(tr.frontal)) < BACK_DELTA
        if turned and par >= PARALLAX_MIN and live_ok and back:
            return done("pass", reason="head turn confirmed", parallax=round(par, 3))
        if now - since > CHALLENGE_TIMEOUT:
            return done("spoof", reason="did not pass the head-turn check")
        if not turned:
            prompt = "Please turn your head slightly to one side"
        elif par < PARALLAX_MIN:
            prompt = "Turn your head a little more"
        else:
            prompt = "Now look straight at the camera"
        return {"state": "challenge", "score": round(sc, 3), "mean": round(mean, 3), "prompt": prompt,
                "parallax": round(par, 3), "seconds_left": int(CHALLENGE_TIMEOUT - (now - since))}

    return {"state": "verifying", "score": round(sc, 3), "mean": round(mean, 3), "prompt": "Hold still for a moment"}


def reset(camera=None, pid=None):
    with _tlock:
        if camera is None:
            _tracks.clear()
        else:
            _tracks.pop((camera, int(pid)), None)


def status():
    ok = passive.available
    return {"available": ok, "error": passive.error, "models": [f for f in MODEL_FILES if (core.MODELS / f).exists()]}
