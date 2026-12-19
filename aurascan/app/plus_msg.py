"""
AuraScan Plus, Phase B (1/2): SMS and WhatsApp messages.

Providers: Africa's Talking (SMS, Kenya / Africa), Twilio (SMS + WhatsApp, worldwide),
Meta WhatsApp Cloud API, or any HTTP webhook (connect your own SMS gateway / Zapier / n8n).

Automatic messages:
  * Parent / guardian: arrival, departure, late arrival, absent by a set time.
  * Security: fake-face (spoof) and unknown-face alerts to chosen phone numbers.
  * Emergency roll call started: to the chosen phone numbers.
  * Broadcast: any message to the parents or people of a role / group.
Every message is queued, retried up to 3 times and listed in the Messages log.
"""
import base64
import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app import main as core
from app import plus_ops
from app import pro

router = APIRouter()

core.DEFAULT_SETTINGS.update({
    "msg_provider": "off",              # off | africastalking | twilio | webhook
    "msg_country_code": "254",
    "at_username": "", "at_api_key": "", "at_sender_id": "", "at_env": "live",
    "tw_sid": "", "tw_token": "", "tw_from_sms": "", "tw_from_wa": "",
    "wa_provider": "off",               # off | meta | twilio
    "wa_token": "", "wa_phone_id": "", "wa_template": "", "wa_lang": "en",
    "msg_webhook_url": "",
    "msg_parent_channel": "sms",        # sms | whatsapp | both
    "msg_roles": "Student",             # whose guardians are notified (blank = everyone)
    "msg_fallback_person": "0",         # no guardian phone -> message the person's own phone
    "notify_arrival": "0", "notify_departure": "0", "notify_late": "0", "notify_absent": "0",
    "absent_time": "10:00",
    "alert_phones": "",                 # security alerts go to these numbers (comma separated)
    "sms_alert_spoof": "1", "sms_alert_unknown": "0", "sms_alert_rollcall": "1",
    "tpl_arrival": "{name} arrived at {org} at {time}.",
    "tpl_departure": "{name} left {org} at {time}.",
    "tpl_late": "{name} arrived LATE at {org} at {time}.",
    "tpl_absent": "{name} has not arrived at {org} today ({date}). Please contact us if this is unexpected.",
    "tpl_spoof": "ELIMUVEX ALERT {org}: fake face (photo/screen) shown at {camera} at {time}, posing as {name}.",
    "tpl_unknown": "ELIMUVEX ALERT {org}: unknown person at {camera} at {time}.",
    "tpl_rollcall": "EMERGENCY at {org}: roll call started at {time}. {count} people to account for. Go to the assembly point.",
})
core.SECRET_SETTING_KEYS |= {"at_api_key", "tw_token", "wa_token"}
core.ADMIN_ONLY_SETTING_KEYS |= {"at_username", "at_sender_id", "at_env", "tw_sid", "tw_from_sms", "tw_from_wa", "wa_phone_id",
                                 "wa_template", "msg_webhook_url", "alert_phones"}


def init_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS messages(
                id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, person_id INTEGER, channel TEXT, to_number TEXT,
                body TEXT, status TEXT DEFAULT 'queued', provider_ref TEXT, error TEXT, cost TEXT,
                attempts INTEGER DEFAULT 0, next_try REAL DEFAULT 0, sent_at TEXT, dedupe TEXT);
            CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_dedupe ON messages(dedupe) WHERE dedupe IS NOT NULL;
            """
        )
        cols = {r[1] for r in c.execute("PRAGMA table_info(people)")}
        for col in ("guardian_name", "guardian_phone", "guardian_email", "guardian2_phone"):
            if col not in cols:
                c.execute(f"ALTER TABLE people ADD COLUMN {col} TEXT DEFAULT ''")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


# =============================================================================
# Phone numbers
# =============================================================================
def norm_phone(p: str, cc: str = None) -> str:
    """0712 345 678 / 712345678 / 254712345678 / +254712345678 -> +254712345678"""
    cc = (cc or core.setting("msg_country_code") or "254").lstrip("+")
    s = "".join(ch for ch in str(p or "") if ch.isdigit() or ch == "+")
    if not s:
        return ""
    if s.startswith("+"):
        return "+" + s[1:].lstrip("+")
    if s.startswith("00"):
        return "+" + s[2:]
    if s.startswith(cc) and len(s) > 9:
        return "+" + s
    if s.startswith("0"):
        return f"+{cc}{s[1:]}"
    if len(s) == 9:
        return f"+{cc}{s}"
    return "+" + s


def split_phones(s: str):
    out = []
    for x in (s or "").replace(";", ",").replace("\n", ",").split(","):
        n = norm_phone(x)
        if len(n) >= 10 and n not in out:
            out.append(n)
    return out


# =============================================================================
# Providers
# =============================================================================
def _post(url, data=None, json_body=None, headers=None, auth=None, timeout=20):
    h = dict(headers or {})
    if json_body is not None:
        body = json.dumps(json_body).encode()
        h.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = urllib.parse.urlencode(data).encode()
        h.setdefault("Content-Type", "application/x-www-form-urlencoded")
    else:
        body = None
    if auth:
        h["Authorization"] = "Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    req = urllib.request.Request(url, data=body, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip().startswith(("{", "[")) else raw)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, raw


AT_ERR = {401: "risk hold", 402: "sender ID not approved for your account", 403: "invalid phone number", 404: "unsupported number",
          405: "Africa's Talking balance too low: top up", 406: "number has blocked promotional SMS", 407: "could not route",
          409: "do-not-disturb rejection", 500: "provider error", 501: "gateway error", 502: "rejected by gateway"}


def send_sms(s, to, body):
    prov = s.get("msg_provider", "off")
    if prov == "africastalking":
        if not (s.get("at_username") and s.get("at_api_key")):
            raise RuntimeError("Africa's Talking user name / API key not set")
        host = "api.sandbox.africastalking.com" if s.get("at_env") == "sandbox" or s.get("at_username") == "sandbox" else "api.africastalking.com"
        data = {"username": s["at_username"], "to": to, "message": body}
        if s.get("at_sender_id"):
            data["from"] = s["at_sender_id"]
        st, r = _post(f"https://{host}/version1/messaging", data=data, headers={"apiKey": s["at_api_key"], "Accept": "application/json"})
        if st >= 400 or not isinstance(r, dict):
            raise RuntimeError(f"Africa's Talking HTTP {st}: {str(r)[:160]}")
        rec = (r.get("SMSMessageData", {}).get("Recipients") or [{}])[0]
        code = int(rec.get("statusCode") or 0)
        if code not in (100, 101, 102):
            raise RuntimeError(AT_ERR.get(code, r.get("SMSMessageData", {}).get("Message") or rec.get("status") or "not sent"))
        return rec.get("messageId", ""), rec.get("cost", "")
    if prov == "twilio":
        if not (s.get("tw_sid") and s.get("tw_token") and s.get("tw_from_sms")):
            raise RuntimeError("Twilio SID / token / sender number not set")
        st, r = _post(f"https://api.twilio.com/2010-04-01/Accounts/{s['tw_sid']}/Messages.json",
                      data={"To": to, "From": s["tw_from_sms"], "Body": body}, auth=(s["tw_sid"], s["tw_token"]))
        if st >= 400:
            raise RuntimeError(f"Twilio: {r.get('message') if isinstance(r, dict) else r}")
        return r.get("sid", ""), r.get("price") or ""
    if prov == "webhook":
        return _webhook(s, to, body, "sms")
    raise RuntimeError("SMS is turned off: choose a provider under Messages → Set up")


def send_whatsapp(s, to, body):
    prov = s.get("wa_provider", "off")
    if prov == "meta":
        if not (s.get("wa_token") and s.get("wa_phone_id")):
            raise RuntimeError("WhatsApp access token / phone number ID not set")
        if s.get("wa_template"):
            payload = {"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template",
                       "template": {"name": s["wa_template"], "language": {"code": s.get("wa_lang") or "en"},
                                    "components": [{"type": "body", "parameters": [{"type": "text", "text": body[:1000]}]}]}}
        else:
            payload = {"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "text", "text": {"body": body}}
        st, r = _post(f"https://graph.facebook.com/v20.0/{s['wa_phone_id']}/messages", json_body=payload,
                      headers={"Authorization": f"Bearer {s['wa_token']}"})
        if st >= 400:
            err = r.get("error", {}) if isinstance(r, dict) else {}
            raise RuntimeError(f"WhatsApp: {err.get('message') or r}")
        return (r.get("messages") or [{}])[0].get("id", ""), ""
    if prov == "twilio":
        if not (s.get("tw_sid") and s.get("tw_token") and s.get("tw_from_wa")):
            raise RuntimeError("Twilio WhatsApp sender not set")
        st, r = _post(f"https://api.twilio.com/2010-04-01/Accounts/{s['tw_sid']}/Messages.json",
                      data={"To": "whatsapp:" + to, "From": "whatsapp:" + norm_phone(s["tw_from_wa"]), "Body": body}, auth=(s["tw_sid"], s["tw_token"]))
        if st >= 400:
            raise RuntimeError(f"Twilio WhatsApp: {r.get('message') if isinstance(r, dict) else r}")
        return r.get("sid", ""), ""
    if s.get("msg_provider") == "webhook":
        return _webhook(s, to, body, "whatsapp")
    raise RuntimeError("WhatsApp is turned off: choose a WhatsApp provider under Messages → Set up")


def _webhook(s, to, body, channel):
    url = s.get("msg_webhook_url", "")
    if not url.startswith(("http://", "https://")):
        raise RuntimeError("Webhook address not set")
    st, r = _post(url, json_body={"to": to, "message": body, "channel": channel, "org": s.get("org_name"), "source": "AuraScan"})
    if st >= 400:
        raise RuntimeError(f"Webhook HTTP {st}")
    return (r.get("id", "") if isinstance(r, dict) else ""), ""


# =============================================================================
# Queue
# =============================================================================
QUEUE_HOOKS = []      # add-ons (e.g. Instagram) may copy a queued message to another channel: f(to, body, kind, channel, person_id, dedupe)
SENDERS = {}          # extra channels for the worker: {"instagram": f(settings, to, body) -> (ref, cost)}


def queue(to, body, kind="manual", channel="sms", person_id=None, dedupe=None):
    to = norm_phone(to)
    if len(to) < 10:
        return None
    try:
        with core.db() as c:
            mid = c.execute("INSERT INTO messages(ts,kind,person_id,channel,to_number,body,dedupe) VALUES(?,?,?,?,?,?,?)",
                            (core.now_iso(), kind, person_id, channel, to, body[:1500], dedupe)).lastrowid
    except Exception:   # duplicate (dedupe) -> already queued / sent today
        _wake.set()
        return None
    for h in QUEUE_HOOKS:
        try:
            h(to, body, kind, channel, person_id, dedupe)
        except Exception as e:
            print("[AuraScan] message hook:", e)
    _wake.set()
    return mid


_wake = threading.Event()


def _worker():
    while True:
        _wake.wait(3)
        _wake.clear()
        try:
            with core.db() as c:
                rows = [dict(r) for r in c.execute(
                    "SELECT * FROM messages WHERE status='queued' AND next_try<=? ORDER BY id LIMIT 20", (time.time(),))]
            if not rows:
                continue
            s = core.get_settings()
            for m in rows:
                try:
                    sender = SENDERS.get(m["channel"]) or (send_whatsapp if m["channel"] == "whatsapp" else send_sms)
                    ref, cost = sender(s, m["to_number"], m["body"])
                    with core.db() as c:
                        c.execute("UPDATE messages SET status='sent', provider_ref=?, cost=?, sent_at=?, attempts=attempts+1, error='' WHERE id=?",
                                  (ref, cost, core.now_iso(), m["id"]))
                except Exception as e:
                    n = m["attempts"] + 1
                    final = n >= 3 or "turned off" in str(e) or "not set" in str(e) or "invalid phone" in str(e) or "window closed" in str(e)
                    with core.db() as c:
                        c.execute("UPDATE messages SET status=?, error=?, attempts=?, next_try=? WHERE id=?",
                                  ("failed" if final else "queued", str(e)[:300], n, time.time() + 30 * n, m["id"]))
        except Exception as e:
            print("[AuraScan] message worker:", e)
            time.sleep(5)


def fill(tpl, **kw):
    kw.setdefault("org", core.setting("org_name"))
    kw.setdefault("time", datetime.now().strftime("%H:%M"))
    kw.setdefault("date", datetime.now().strftime("%d %b %Y"))
    out = tpl
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v if v is not None else ""))
    return out


# =============================================================================
# Automatic messages
# =============================================================================
def _role_ok(s, person):
    roles = [r.strip().lower() for r in (s.get("msg_roles") or "").split(",") if r.strip()]
    return not roles or (person.get("role") or "").strip().lower() in roles


def guardian_targets(s, person):
    """[(phone, channel)] for a person's guardians (falls back to the person's own phone if allowed)."""
    phones = [p for p in (norm_phone(person.get("guardian_phone")), norm_phone(person.get("guardian2_phone"))) if len(p) >= 10]
    if not phones and s.get("msg_fallback_person") == "1" and len(norm_phone(person.get("phone"))) >= 10:
        phones = [norm_phone(person.get("phone"))]
    ch = s.get("msg_parent_channel", "sms")
    chans = ["sms", "whatsapp"] if ch == "both" else [ch]
    return [(p, c) for p in phones for c in chans]


def _person(pid):
    with core.db() as c:
        r = c.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
    return dict(r) if r else {}


_last_alert = {}


def msg_hook(ctx):
    s = core.get_settings()
    if s.get("msg_provider", "off") == "off" and s.get("wa_provider", "off") == "off":
        return
    day = core.now_iso()[:10]
    t = ctx["type"]
    if t == "granted" and ctx.get("action") in ("check_in", "check_out", "back_in"):
        p = _person(ctx["person_id"])
        if not p or not _role_ok(s, p):
            return
        late = False
        if ctx["action"] == "check_in":
            with core.db() as c:
                r = c.execute("SELECT late FROM attendance WHERE person_id=? AND day=?", (p["id"], day)).fetchone()
            late = bool(r and r["late"])
        if ctx["action"] in ("check_in", "back_in"):
            kind = "late" if late and s.get("notify_late") == "1" else "arrival"
            if kind == "arrival" and s.get("notify_arrival") != "1":
                return
        else:
            kind = "departure"
            if s.get("notify_departure") != "1":
                return
        body = fill(s.get(f"tpl_{kind}", ""), name=p["name"], camera=ctx.get("camera"), group=p.get("group_name"))
        for phone, ch in guardian_targets(s, p):
            queue(phone, body, kind, ch, p["id"], dedupe=f"{kind}:{p['id']}:{day}:{phone}:{ch}" if kind != "departure" else None)
    elif t in ("spoof", "unknown") and s.get(f"sms_alert_{t}") == "1" and s.get("alert_phones"):
        gap = max(60, int(s.get("alert_min_interval") or 60))
        if time.time() - _last_alert.get(t, 0) < gap:
            return
        _last_alert[t] = time.time()
        body = fill(s.get(f"tpl_{t}", ""), name=(ctx.get("person") or {}).get("name", ""), camera=ctx.get("camera"))
        for phone in split_phones(s["alert_phones"]):
            queue(phone, body, t, "sms")


def rollcall_hook(rid, count):
    s = core.get_settings()
    if s.get("sms_alert_rollcall") != "1" or not s.get("alert_phones"):
        return
    body = fill(s.get("tpl_rollcall", ""), count=count)
    for phone in split_phones(s["alert_phones"]):
        queue(phone, body, "rollcall", "sms", dedupe=f"rollcall:{rid}:{phone}")


def absent_check(force=False):
    """Once a day after absent_time (work days only): tell guardians of people not yet seen."""
    s = core.get_settings()
    if s.get("notify_absent") != "1":
        return 0
    now = datetime.now()
    wd = [int(x) for x in (s.get("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()]
    if not force and (now.weekday() not in wd or now.strftime("%H:%M") < (s.get("absent_time") or "10:00")):
        return 0
    day = core.now_iso()[:10]
    with core.db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT p.* FROM people p WHERE p.active=1 AND NOT EXISTS (SELECT 1 FROM attendance a WHERE a.person_id=p.id AND a.day=?)", (day,))]
        try:   # approved leave (Phase C) is not absence
            on_leave = {r[0] for r in c.execute("SELECT person_id FROM leave_requests WHERE status='approved' AND ? BETWEEN start_day AND end_day", (day,))}
        except Exception:
            on_leave = set()
    n = 0
    for p in rows:
        if p["id"] in on_leave or not _role_ok(s, p):
            continue
        body = fill(s.get("tpl_absent", ""), name=p["name"], group=p.get("group_name"))
        for phone, ch in guardian_targets(s, p):
            if queue(phone, body, "absent", ch, p["id"], dedupe=f"absent:{p['id']}:{day}:{phone}:{ch}"):
                n += 1
    return n


def _scheduler():
    while True:
        try:
            absent_check()
        except Exception as e:
            print("[AuraScan] absent check:", e)
        time.sleep(60)


# =============================================================================
# API
# =============================================================================
class GuardianIn(BaseModel):
    guardian_name: str = ""
    guardian_phone: str = ""
    guardian2_phone: str = ""
    guardian_email: str = ""


@router.put("/api/people/{pid}/guardian")
def save_guardian(pid: int, b: GuardianIn, user=Depends(pro.staff_only)):
    with core.db() as c:
        if not c.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone():
            raise HTTPException(404, "Person not found")
        c.execute("UPDATE people SET guardian_name=?, guardian_phone=?, guardian2_phone=?, guardian_email=? WHERE id=?",
                  (b.guardian_name.strip(), b.guardian_phone.strip(), b.guardian2_phone.strip(), b.guardian_email.strip(), pid))
    return {"ok": True}


@router.get("/api/messages")
def list_messages(status: str = "", kind: str = "", limit: int = 300, user=Depends(core.current_user)):
    sql, args = "SELECT m.*, p.name AS person_name FROM messages m LEFT JOIN people p ON p.id=m.person_id WHERE 1=1", []
    if status:
        sql += " AND m.status=?"; args.append(status)
    if kind:
        sql += " AND m.kind=?"; args.append(kind)
    sql += " ORDER BY m.id DESC LIMIT ?"; args.append(min(limit, 5000))
    with core.db() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
    if user["role"] == "viewer":
        for r in rows:
            r["to_number"] = r["to_number"][:-4] + "****" if r["to_number"] else ""
    return rows


@router.get("/api/messages/stats")
def message_stats(user=Depends(core.current_user)):
    s = core.get_settings()
    day = core.now_iso()[:10]
    with core.db() as c:
        st = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM messages WHERE ts LIKE ? GROUP BY status", (f"{day}%",))}
        with_g = c.execute("SELECT COUNT(*) FROM people WHERE active=1 AND COALESCE(guardian_phone,'')<>''").fetchone()[0]
        total = c.execute("SELECT COUNT(*) FROM people WHERE active=1").fetchone()[0]
    return {"sms": s.get("msg_provider"), "whatsapp": s.get("wa_provider"), "today": st, "with_guardian_phone": with_g, "people": total}


@router.get("/api/messages/balance")
def balance(user=Depends(core.admin_only)):
    s = core.get_settings()
    if s.get("msg_provider") != "africastalking":
        return {"balance": None}
    host = "api.sandbox.africastalking.com" if s.get("at_env") == "sandbox" or s.get("at_username") == "sandbox" else "api.africastalking.com"
    st, r = _post(f"https://{host}/version1/user?username={urllib.parse.quote(s.get('at_username', ''))}",
                  headers={"apiKey": s.get("at_api_key", ""), "Accept": "application/json"})
    if st >= 400 or not isinstance(r, dict):
        raise HTTPException(502, f"Could not read the balance (HTTP {st}). Check the user name and API key.")
    return {"balance": r.get("UserData", {}).get("balance")}


class TestIn(BaseModel):
    to: str
    channel: str = "sms"
    message: str = ""


@router.post("/api/messages/test")
def test_message(b: TestIn, user=Depends(core.admin_only)):
    to = norm_phone(b.to)
    if len(to) < 10:
        raise HTTPException(400, "Enter a full phone number, e.g. 0712 345 678")
    s = core.get_settings()
    body = b.message or fill("Test message from ELIMUVEX at {org} ({time}). Messages are working.")
    try:
        ref, cost = (send_whatsapp if b.channel == "whatsapp" else send_sms)(s, to, body)
    except Exception as e:
        with core.db() as c:
            c.execute("INSERT INTO messages(ts,kind,channel,to_number,body,status,error,attempts) VALUES(?,?,?,?,?,?,?,1)",
                      (core.now_iso(), "test", b.channel, to, body, "failed", str(e)[:300]))
        raise HTTPException(400, f"Not sent: {e}")
    with core.db() as c:
        c.execute("INSERT INTO messages(ts,kind,channel,to_number,body,status,provider_ref,cost,sent_at,attempts) VALUES(?,?,?,?,?,?,?,?,?,1)",
                  (core.now_iso(), "test", b.channel, to, body, "sent", ref, cost, core.now_iso()))
    return {"ok": True, "to": to, "ref": ref, "cost": cost}


class BroadcastIn(BaseModel):
    message: str
    target: str = "guardians"     # guardians | people | phones
    role: str = ""
    group: str = ""
    phones: str = ""
    channel: str = "sms"          # sms | whatsapp | both
    dry_run: bool = False


@router.post("/api/messages/broadcast")
def broadcast(b: BroadcastIn, user=Depends(core.admin_only)):
    if not b.message.strip() and not b.dry_run:
        raise HTTPException(400, "Write the message first")
    chans = ["sms", "whatsapp"] if b.channel == "both" else [b.channel]
    targets = []
    if b.target == "phones":
        targets = [(p, None, "") for p in split_phones(b.phones)]
    else:
        sql, args = "SELECT * FROM people WHERE active=1", []
        if b.role:
            sql += " AND role=?"; args.append(b.role)
        if b.group:
            sql += " AND group_name=?"; args.append(b.group)
        with core.db() as c:
            people = [dict(r) for r in c.execute(sql, args)]
        for p in people:
            nums = [p.get("guardian_phone"), p.get("guardian2_phone")] if b.target == "guardians" else [p.get("phone")]
            for n in nums:
                n = norm_phone(n)
                if len(n) >= 10:
                    targets.append((n, p["id"], p["name"]))
    if b.dry_run:
        return {"recipients": len(targets) * len(chans), "sample": [t[0][:-4] + "****" for t in targets[:5]]}
    n = 0
    for phone, pid, name in targets:
        for ch in chans:
            if queue(phone, fill(b.message, name=name), "broadcast", ch, pid):
                n += 1
    return {"queued": n}


@router.post("/api/messages/{mid}/retry")
def retry(mid: int, user=Depends(pro.staff_only)):
    with core.db() as c:
        c.execute("UPDATE messages SET status='queued', attempts=0, next_try=0, error='' WHERE id=? AND status='failed'", (mid,))
    _wake.set()
    return {"ok": True}


@router.post("/api/messages/absent-now")
def absent_now(user=Depends(core.admin_only)):
    return {"queued": absent_check(force=True)}


core.EVENT_HOOKS.append(msg_hook)
plus_ops.ROLLCALL_HOOKS.append(rollcall_hook)
core.app.include_router(router)


@core.app.on_event("startup")
def _msg_startup():
    init_db()
    threading.Thread(target=_worker, daemon=True, name="aurascan-sms").start()
    threading.Thread(target=_scheduler, daemon=True, name="aurascan-absent").start()
