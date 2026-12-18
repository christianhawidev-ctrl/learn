"""
AuraScan 3.1: licence check-in, revocation and Limited mode (customer side).

There is no seller mode in AuraScan. Licence keys come from the separate AuraScan Seller Console.

Check-in
  * A licence key issued with check-in ("chk" days, e.g. 14) makes this AuraScan contact the seller's console
    every 6 hours while online. The console answers with a CHECK-IN PASS signed with the seller's key, tied to
    THIS install (install_id) and THIS key, with the time. A pass cannot be edited, forged or copied to another install.
  * Offline: after 7 days a reminder shows. When the pass runs out (chk days), Limited mode starts by itself.
  * Revoked by the seller: the next pass says so, and Limited mode starts with the seller's reason on every page.
    Removing the key, re-pasting it or reinstalling on the same computer does not undo it; only the seller can
    (reinstate, or issue a new key).
  * Clock tricks: the highest time ever seen is remembered (in the database AND outside the data folder).
    If the clock goes backwards, or is far from the seller's clock at check-in, AuraScan asks for the clock to be fixed.

Limited mode (revoked / pass ran out / clock wrong / expired for more than 7 days / trial over / key for another install)
  KEEPS WORKING: recognition, attendance, doors, roll call, pick-up checks, alerts to guardians, visitors check-in/out,
  kiosks and devices, sign-in, backups, viewing records and exporting your own data, deleting data (privacy rights).
  PAUSED: adding / registering people, imports, reports and insights, payroll, bulk / test SMS, settings changes,
  new cameras / devices / users / integrations, and other new set-up.
"""
import base64
import hashlib
import json
import os
import platform
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app import main as core
from app import plus_msg
from app import plus_pay
from app import pro

router = APIRouter()

CHECK_EVERY = 6 * 3600          # online check-in rhythm
RETRY_EVERY = 30 * 60           # after a failed check-in
TICK = 600                      # remember the clock every 10 minutes
CLOCK_TOLERANCE = 3600          # 1 hour
EXPIRED_GRACE_DAYS = 7
REMIND_OFFLINE_DAYS = 7
SELLER_FILE = plus_pay.APP_DIR / "seller.json"

core.DEFAULT_SETTINGS.update({
    "lic_lease": "", "lic_hw": "0", "lic_revoked": "{}", "lic_key_first": "{}", "lic_v31": "",
    "lic_ci_error": "", "lic_ci_try": "0", "lic_clock_skew": "0", "lic_supplier_url": "",
})
core.ADMIN_ONLY_SETTING_KEYS |= {"lic_lease", "lic_hw", "lic_revoked", "lic_key_first", "lic_v31", "lic_ci_error", "lic_ci_try",
                                 "lic_clock_skew", "vendor_url", "lic_supplier_url"}

core.PROTECTED_SETTING_KEYS |= {"license_key", "install_id", "first_run", "vendor_mode", "lic_lease", "lic_hw", "lic_revoked",
                                 "lic_key_first", "lic_v31", "lic_ci_error", "lic_ci_try", "lic_clock_skew", "lic_supplier_url"}

_lock = threading.RLock()
_cache = {"at": 0.0, "v": None}


# =============================================================================
# small helpers
# =============================================================================
def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def clean_key(k):
    return (k or "").strip().replace("\n", "").replace("\r", "").replace(" ", "")


def kid_of(key):
    return hashlib.sha256(clean_key(key).encode()).hexdigest()[:24]


def verify_token(token, tag):
    pub = plus_pay.public_key()
    if pub is None or not token:
        return None
    try:
        t, body, sig = clean_key(token).split(".")
        if t != tag:
            return None
        pub.verify(_unb64(sig), body.encode())
        return json.loads(_unb64(body))
    except Exception:
        return None


def _set(c, k, v):
    c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, str(v)))


def _jload(v, default):
    try:
        x = json.loads(v or "")
        return x if isinstance(x, type(default)) else default
    except Exception:
        return default


def machine_id():
    raw = f"{uuid.getnode()}|{platform.node()}|{platform.system()}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def fingerprint():
    if not plus_pay.PUB_FILE.exists():
        return ""
    try:
        from cryptography.hazmat.primitives import serialization
        raw = plus_pay.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        h = hashlib.sha256(raw).hexdigest()[:20].upper()
        return " ".join(h[i:i + 4] for i in range(0, 20, 4))
    except Exception:
        return ""


def seller_file():
    try:
        return json.loads(SELLER_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


# =============================================================================
# state kept OUTSIDE the data folder too (so deleting the database / reinstalling does not reset it)
# =============================================================================
def _marker_path():
    try:
        from app import plus_trust
        return plus_trust.key_dir() / "licence-state.json"
    except Exception:
        return None


def _marker_read():
    p = _marker_path()
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() else {}
    except Exception:
        return {}


def _marker_write(m):
    p = _marker_path()
    if not p:
        return
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(m), encoding="utf-8")
        os.replace(tmp, p)
    except Exception:
        pass


def _state():
    """Merge the database copy and the outside copy (the stricter value wins)."""
    s = core.get_settings()
    m = _marker_read()
    revoked = _jload(s.get("lic_revoked"), {})
    for k, v in (m.get("revoked") or {}).items():
        revoked.setdefault(k, v)
    first = _jload(s.get("lic_key_first"), {})
    for k, v in (m.get("key_first") or {}).items():
        first[k] = min(float(v), float(first.get(k, v)))
    firsts = [d for d in (s.get("first_run"), m.get("first_run")) if d]
    v31s = [d for d in (s.get("lic_v31"), m.get("v31")) if d]
    return {
        "s": s, "m": m,
        "hw": max(float(s.get("lic_hw") or 0), float(m.get("hw") or 0)),
        "revoked": revoked, "key_first": first,
        "first_run": min(firsts) if firsts else core.now_iso()[:10],
        "v31": min(v31s) if v31s else core.now_iso()[:10],
    }


def _save(hw=None, revoked=None, key_first=None, extra=None, hw_exact=False):
    with _lock:
        st = _state()
        m = st["m"]
        with core.db() as c:
            if hw is not None:
                new = float(hw) if hw_exact else max(st["hw"], float(hw))
                _set(c, "lic_hw", f"{new:.0f}")
                m["hw"] = new
            if revoked is not None:
                _set(c, "lic_revoked", json.dumps(revoked))
                m["revoked"] = revoked
            if key_first is not None:
                _set(c, "lic_key_first", json.dumps(key_first))
                m["key_first"] = key_first
            for k, v in (extra or {}).items():
                _set(c, k, v)
        m.setdefault("first_run", st["first_run"])
        m["first_run"] = min(m["first_run"], st["first_run"])
        m.setdefault("v31", st["v31"])
        _marker_write(m)
        _cache["v"] = None


def touch_clock():
    st = _state()
    now = time.time()
    if now > st["hw"] + 60:
        _save(hw=now)


# =============================================================================
# where the seller is
# =============================================================================
def _lease_payload(s=None):
    s = s or core.get_settings()
    return verify_token(s.get("lic_lease"), "AURALEASE1") or {}


def seller_address():
    s = core.get_settings()
    if (s.get("lic_supplier_url") or "").startswith(("http://", "https://")):   # typed in by the admin (safe: answers must be signed)
        return s["lic_supplier_url"].rstrip("/")
    lp = _lease_payload(s)
    if (lp.get("url") or "").startswith(("http://", "https://")):
        return lp["url"].rstrip("/")
    lic, _ = plus_pay.verify_key(s.get("license_key") or "") if s.get("license_key") else (None, None)
    if lic and (lic.get("url") or "").startswith(("http://", "https://")):
        return lic["url"].rstrip("/")
    f = seller_file()
    if (f.get("url") or "").startswith(("http://", "https://")):
        return f["url"].rstrip("/")
    return (s.get("vendor_url") or "").rstrip("/")


def seller_info(lease=None, lic=None):
    f = seller_file()
    lease, lic = lease or {}, lic or {}
    name = lease.get("sel") or (lic or {}).get("sel") or f.get("name") or "your AuraScan supplier"
    contact = lease.get("contact") or " · ".join(x for x in (f.get("phone"), f.get("email")) if x)
    return {"name": name, "contact": contact, "url": seller_address()}


# =============================================================================
# the full licence status
# =============================================================================
def full_status(use_cache=True):
    if use_cache and _cache["v"] is not None and time.time() - _cache["at"] < 20:
        return dict(_cache["v"])
    with _lock:
        out = _compute()
        _cache.update(at=time.time(), v=out)
        return dict(out)


def _compute():
    out = plus_pay.key_status()
    st = _state()
    s = st["s"]
    now = time.time()
    today = date.fromtimestamp(max(now, st["hw"]))
    key = clean_key(s.get("license_key"))
    lic, _ = plus_pay.verify_key(key) if key else (None, None)
    kid = kid_of(key) if lic else ""
    lease = _lease_payload(s)
    if lease and (lease.get("kid") != kid or (lease.get("iid") and lease.get("iid") != s.get("install_id"))):
        lease = {}
    seller = seller_info(lease, lic)
    out.update(seller=seller, fingerprint=fingerprint(), machine=machine_id(), limited=False, limited_kind="", limited_reason="")
    skew = float(s.get("lic_clock_skew") or 0)
    rolled_back = now < st["hw"] - CLOCK_TOLERANCE
    contact = f" Contact {seller['name']}" + (f" ({seller['contact']})" if seller["contact"] else "") + "."

    def limit(kind, reason, state=None):
        out.update(limited=True, limited_kind=kind, limited_reason=reason)
        if state:
            out["state"] = state

    chk = int((lic or {}).get("chk") or 0)
    ci = {"required": bool(lic and chk), "every_days": chk, "last": None, "until": None, "error": s.get("lic_ci_error") or "",
          "last_try": float(s.get("lic_ci_try") or 0) or None, "url": seller["url"]}
    if lease:
        ci.update(last=datetime.fromtimestamp(lease["at"]).strftime("%Y-%m-%d %H:%M"),
                  until=datetime.fromtimestamp(lease["until"]).strftime("%Y-%m-%d %H:%M"))
    out["checkin"] = ci

    # 1. revoked (this key, or, with no valid key, any key ever revoked on this computer)
    rv = None
    if lic:
        if lease.get("st") == "revoked":
            rv = {"why": lease.get("why"), "cat": lease.get("cat"), "at": lease.get("rat")}
        elif kid in st["revoked"]:
            rv = st["revoked"][kid]
    elif st["revoked"]:
        rv = sorted(st["revoked"].values(), key=lambda x: str(x.get("at") or ""))[-1]
    if rv:
        out["revoked"] = rv
        limit("revoked", f"The licence was revoked by {seller['name']}. Reason: {rv.get('why') or 'not given'}." + contact, "revoked")
    # 2. clock
    elif rolled_back or abs(skew) > CLOCK_TOLERANCE:
        out["clock"] = {"rolled_back": rolled_back, "skew_minutes": round(skew / 60)}
        limit("clock", "This computer's date or time is wrong" + (" (it went backwards)" if rolled_back else
              f" (about {abs(round(skew / 3600))} hour(s) {'ahead' if skew > 0 else 'behind'})") +
              ". Set the correct date and time in Windows (Settings → Time → Set time automatically), then press “Check now”.", "clock")
    elif lic and out["state"] == "wrong_install":
        limit("wrong_install", "This licence key was issued for a different computer / installation." + contact)
    elif lic and out["state"] == "expired":
        over = -int(out.get("days_left") or 0)
        if over > EXPIRED_GRACE_DAYS:
            limit("expired", f"The AuraScan licence expired on {out.get('expires')}." + contact.replace("Contact", "Renew on the Licence page or contact"))
        else:
            out["reminder"] = (f"Your AuraScan licence expired on {out.get('expires')}. Limited mode starts in "
                               f"{EXPIRED_GRACE_DAYS - over + 1} day(s) unless it is renewed.")
    elif not lic:
        start = max(datetime.strptime(st["first_run"], "%Y-%m-%d").date(), datetime.strptime(st["v31"], "%Y-%m-%d").date())
        used = (today - start).days
        left = max(0, plus_pay.TRIAL_DAYS - used)
        out.update(trial_days_left=left, state="trial" if used <= plus_pay.TRIAL_DAYS else "trial_ended")
        if out["state"] == "trial_ended":
            limit("trial_ended", "The free trial has ended. Activate a licence key on the Licence page." + contact.replace("Contact", "To buy one, contact"))
        elif left <= 7:
            out["reminder"] = f"The free trial ends in {left} day(s). Activate a licence key on the Licence page to keep everything."
        else:
            out["reminder"] = ""

    # 3. check-in pass (only for keys issued with check-in)
    if lic and chk and not out["limited"]:
        first = float(st["key_first"].get(kid) or now)
        base = float(lease["at"]) if lease else first
        until = float(lease["until"]) if lease else first + chk * 86400
        eff = max(now, st["hw"])
        ci["overdue_in_days"] = round((until - eff) / 86400, 1)
        if eff > until:
            limit("checkin_overdue", f"This AuraScan has not been able to check its licence with {seller['name']} since "
                  f"{datetime.fromtimestamp(base).strftime('%d %b %Y')}. Connect it to the internet and press “Check now”." + contact,
                  "checkin_overdue")
        elif eff - base > min(REMIND_OFFLINE_DAYS, chk / 2) * 86400:
            days_left = max(0, int((until - eff) // 86400))
            out["reminder"] = (f"AuraScan could not check its licence for {int((eff - base) // 86400)} days. Connect it to the internet: "
                               f"Limited mode starts in {days_left} day(s) otherwise.")
    if out["limited"]:
        out["reminder"] = out["limited_reason"]
    return out


plus_pay.licence_status = full_status


def is_limited():
    try:
        return full_status()
    except Exception as e:      # never lock a site because of a bug in this check
        print("[AuraScan] licence check:", e)
        return {"limited": False}


# =============================================================================
# check-in with the seller
# =============================================================================
def _http(url, body):
    return plus_msg._post(url, json_body=body)


def after_key_change(checkin=True):
    s = core.get_settings()
    key = clean_key(s.get("license_key"))
    if key:
        st = _state()
        kf = dict(st["key_first"])
        kf.setdefault(kid_of(key), time.time())
        _save(key_first=kf)
    _cache["v"] = None
    if checkin:
        try:
            do_checkin()
        except Exception as e:
            print("[AuraScan] check-in after new key:", e)


def do_checkin(_depth=0):
    """-> (ok, message). Asks the Seller Console for a fresh signed pass (and any newer key)."""
    s = core.get_settings()
    key = clean_key(s.get("license_key"))
    lic, _ = plus_pay.verify_key(key) if key else (None, None)
    url = seller_address()
    if not url:
        return False, "No seller address in this copy of AuraScan."
    now = time.time()
    if not lic:
        return _time_sync(url)
    with core.db() as c:
        _set(c, "lic_ci_try", f"{now:.0f}")
        people = c.execute("SELECT COUNT(*) FROM people WHERE active=1").fetchone()[0]
    try:
        st, r = _http(url + "/api/public/licence/checkin", {"key": key, "iid": s.get("install_id") or "", "org": s.get("org_name") or "",
                                                            "version": pro.VERSION, "people": people, "mid": machine_id()})
    except Exception as e:
        _save(extra={"lic_ci_error": f"Could not reach {url}: {str(e)[:160]}"})
        return False, f"Could not reach the seller: {e}"
    if st >= 400 or not isinstance(r, dict):
        msg = (r.get("detail") if isinstance(r, dict) else str(r)[:200]) or f"error {st}"
        _save(extra={"lic_ci_error": f"Seller answered: {msg}"})
        return False, msg
    lease = verify_token(r.get("lease"), "AURALEASE1")
    if not lease or lease.get("kid") != kid_of(key) or (lease.get("iid") or "") != (s.get("install_id") or ""):
        _save(extra={"lic_ci_error": "The answer was not signed by your seller's key (wrong server address?)"})
        return False, "The answer was not signed by your seller's key."
    server_now = float(lease["at"])
    skew = time.time() - server_now
    st_ = _state()
    revoked = dict(st_["revoked"])
    if lease.get("st") == "revoked":
        revoked[kid_of(key)] = {"why": lease.get("why"), "cat": lease.get("cat"), "at": lease.get("rat"), "sel": lease.get("sel")}
    else:
        revoked.pop(kid_of(key), None)
    # the seller's clock is the truth: remember it (this also repairs an accidental future date)
    _save(hw=max(server_now, time.time()) if abs(skew) <= CLOCK_TOLERANCE else server_now, hw_exact=True, revoked=revoked,
          extra={"lic_lease": r["lease"], "lic_ci_error": "", "lic_clock_skew": f"{skew:.0f}" if abs(skew) > CLOCK_TOLERANCE else "0"})
    newer = r.get("key")
    if newer and clean_key(newer) != key and _depth == 0:
        nl, _ = plus_pay.verify_key(newer)
        if nl and (lease.get("st") == "revoked" or nl.get("exp", "") >= (lic or {}).get("exp", "")):
            with core.db() as c:
                _set(c, "license_key", clean_key(newer))
            after_key_change(checkin=False)
            return do_checkin(_depth=1)
    return True, ("Licence REVOKED: " + (lease.get("why") or "")) if lease.get("st") == "revoked" else "Licence checked ✓"


def _time_sync(url):
    """No key (trial) or a key without check-in: only fetch the seller's signed time, to repair a wrong clock."""
    s = core.get_settings()
    try:
        st, r = _http(url + "/api/public/time", {"iid": s.get("install_id") or ""})
    except Exception as e:
        return False, f"Could not reach the seller: {e}"
    t = verify_token((r or {}).get("t") if isinstance(r, dict) else None, "AURATIME1")
    if not t or t.get("iid") != (s.get("install_id") or ""):
        return False, "No signed time from the seller."
    skew = time.time() - float(t["at"])
    _save(hw=max(float(t["at"]), time.time()) if abs(skew) <= CLOCK_TOLERANCE else float(t["at"]), hw_exact=True,
          extra={"lic_clock_skew": f"{skew:.0f}" if abs(skew) > CLOCK_TOLERANCE else "0"})
    return True, "Clock checked ✓" if abs(skew) <= CLOCK_TOLERANCE else "This computer's clock is wrong."


def _loop():
    time.sleep(15)
    next_ci = 0.0
    while True:
        try:
            touch_clock()
            if time.time() >= next_ci:
                s = core.get_settings()
                lic, _ = plus_pay.verify_key(s.get("license_key") or "") if s.get("license_key") else (None, None)
                # every installed key reports in when online (older keys without check-in too: they are never
                # penalised for being offline, but a revocation by the seller still reaches them)
                need = bool(lic) or float(s.get("lic_clock_skew") or 0) != 0 or bool(_state()["revoked"])
                if need:
                    ok, _ = do_checkin()
                    next_ci = time.time() + (CHECK_EVERY if ok else RETRY_EVERY)
                else:
                    next_ci = time.time() + CHECK_EVERY
        except Exception as e:
            print("[AuraScan] licence loop:", e)
            next_ci = time.time() + RETRY_EVERY
        time.sleep(TICK)


_ci_rate = {"t": 0.0}


@router.post("/api/licence/checkin")
def checkin_now(user=Depends(core.current_user)):
    if time.time() - _ci_rate["t"] < 5:
        raise HTTPException(429, "Please wait a few seconds")
    _ci_rate["t"] = time.time()
    ok, msg = do_checkin()
    out = full_status(use_cache=False)
    out.update(checked=ok, message=msg)
    return out


class SupplierIn(BaseModel):
    url: str = ""


@router.post("/api/licence/supplier")
def set_supplier(b: SupplierIn, user=Depends(core.admin_only)):
    url = b.url.strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Type the full address, e.g. https://seller.example.co.ke")
    with core.db() as c:
        _set(c, "lic_supplier_url", url)
    _cache["v"] = None
    pro.audit(user["username"], user["role"], "Changed the supplier address", url or "(automatic)")
    ok, msg = do_checkin() if url else (True, "")
    out = full_status(use_cache=False)
    out.update(checked=ok, message=msg)
    return out


# =============================================================================
# Limited mode guard
# =============================================================================
_A = lambda *p: [re.compile(x) for x in p]          # noqa: E731
ALLOW_WRITES = _A(
    # sign-in, sessions, face login for connected systems
    r"/api/auth/.*", r"/api/v1/login", r"/api/v1/token/verify", r"/api/v1/scan/.*", r"/oauth/.*",
    # recognition, kiosks, gate tablets, external terminals
    r"/api/recognize", r"/api/kiosk/.*", r"/api/public/devices/.*", r"/iclock/.*", r"/api/devices/\d+/test-punch", r"/api/devices/\d+/test",
    # safety and daily running
    r"/api/rollcall/.*", r"/api/doors/\d+/open", r"/api/pickup/verify-.*", r"/api/pickup/send-code",
    r"/api/exams/\d+/scan", r"/api/lessons/\d+/mark", r"/api/visits/\d+/check-(in|out)", r"/api/attendance/manual",
    r"/api/messages/\d+/retry", r"/api/messages/absent-now",
    r"/api/instagram/contacts/\d+/reply",
    # protecting their data
    r"/api/backups", r"/api/backups/restore", r"/api/backups/[^/]+/restore", r"/api/auto/backup-now", r"/api/auto/decrypt-backup",
    r"/api/trust/vault", r"/api/trust/retention/run", r"/api/erase/.*",
    # getting back to normal
    r"/api/licence(/.*)?", r"/api/cloud/(connect|disconnect|sync-now)", r"/api/auto/update(/.*)?", r"/api/auto/restart",
    # public webhooks
    r"/api/public/mpesa/callback/.*", r"/api/public/assistant/.*",
)
ALLOW_BY_METHOD = {
    # repairs to what already exists (a camera's address changed, a user must be disabled, a password reset)
    "PUT": _A(r"/api/cameras/\d+", r"/api/devices/\d+", r"/api/users/\d+", r"/api/people/\d+/consent"),
    "POST": _A(r"/api/cameras/test"),
    # deleting is always allowed (privacy rights: erase a person, faces, old events, a backup)
    "DELETE": _A(r"/api/people/\d+", r"/api/faces/\d+", r"/api/v1/persons/\d+", r"/api/events", r"/api/backups/[^/]+",
                 r"/api/users/\d+", r"/api/cameras/\d+", r"/api/devices/\d+", r"/api/v1/keys/[^/]+", r"/api/v1/sso-clients/\d+",
                 r"/api/instagram/contacts/\d+", r"/api/instagram/contacts/\d+/link"),
}
BLOCK_READS = _A(r"/api/reports/.*", r"/api/insights(/.*)?", r"/api/payroll(/.*)?", r"/api/brain(/.*)?")
NEW_PEOPLE = _A(r"/api/people", r"/api/v1/signup", r"/api/import/commit")


def _match(pats, path):
    return any(p.fullmatch(path) for p in pats)


def blocked(method, path):
    if method in ("GET", "HEAD", "OPTIONS"):
        return _match(BLOCK_READS, path)
    if _match(ALLOW_WRITES, path) or _match(ALLOW_BY_METHOD.get(method, []), path):
        return False
    return True


@core.app.middleware("http")
async def licence_guard(request: Request, call_next):
    path, method = request.url.path, request.method
    if path.startswith(("/api/", "/oauth/")):
        if blocked(method, path):
            st = is_limited()
            if st.get("limited"):
                return JSONResponse({"detail": f"⛔ Limited mode: {st.get('limited_reason')} This action is paused until the licence "
                                               f"is restored. Recognition, attendance, doors, roll call and records keep working.",
                                     "limited": True, "kind": st.get("limited_kind")}, status_code=423)
        if method == "POST" and _match(NEW_PEOPLE, path):
            st = is_limited()
            mx = int(st.get("max_people") or 0)
            if st.get("state") in ("active", "over_limit") and mx and int(st.get("people") or 0) >= mx:
                return JSONResponse({"detail": f"Your plan covers {mx} active people and you have {st.get('people')}. "
                                               f"Upgrade the plan on the Licence page to add more.", "limited": False}, status_code=423)
    return await call_next(request)


core.app.include_router(router)


@core.app.on_event("startup")
def _licence_startup():
    plus_pay.init_db()
    s = core.get_settings()
    m = _marker_read()
    with core.db() as c:
        if not s.get("lic_v31"):                       # first start on 3.1: everyone starts with a fair 30-day window
            _set(c, "lic_v31", core.now_iso()[:10])
    st = _state()
    if not m.get("first_run") or not m.get("v31") or m.get("hw", 0) < st["hw"]:
        _save(hw=max(st["hw"], time.time()))
    if os.environ.get("AURASCAN_NO_LICENCE_LOOP") != "1":
        threading.Thread(target=_loop, daemon=True, name="aurascan-licence").start()
