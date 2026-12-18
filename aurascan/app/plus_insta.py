"""AuraScan Instagram Assistant (3.2).

Instagram DMs to the school's / firm's Instagram professional account are answered by AuraScan:

  * LINKED people (parents, staff, admins) get the same answers as the WhatsApp assistant:
    "Is Achieng in school?", "attendance this week", "summary", "absent Grade 7", "hatari" ... (English / Kiswahili).
  * Instagram never tells us a phone number, so a person is LINKED to the phone the school already has for them:
      - by themselves: DM "LINK 0712345678" -> a 6-digit code goes by SMS/WhatsApp to that saved phone -> DM the code back;
      - or by an administrator in AuraScan (Instagram Assistant -> Inbox -> Link).
  * The PUBLIC (not linked) only get the answers the school wrote (fees, admission, hours, location ...).
    No personal information ever goes to an Instagram account that is not linked.
  * Alerts (arrival, late, absent, pick-up ...) are ALSO sent as an Instagram DM to linked parents whose
    24-hour Instagram window is open (Instagram only allows that). SMS / WhatsApp stay the main, guaranteed way.
  * Staff can read and answer DMs from AuraScan (Inbox). Pictures sent by DM are never used for face search.

Meta: "Instagram API with Instagram Login" (graph.instagram.com), permissions instagram_business_basic +
instagram_business_manage_messages, webhook field "messages". The webhook link shares the WhatsApp assistant's secret token.
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel

from app import main as core
from app import pro
from app import plus_msg as pm
from app import plus_assist as pa

router = APIRouter()
GRAPH = "https://graph.instagram.com"
WINDOW = 24 * 3600 - 300            # Instagram's 24-hour messaging window (5 min safety margin)
CODE_TTL = 600                      # link code valid 10 minutes
MAX_CODE_TRIES = 5
MAX_CODES_PER_DAY = 3
WELCOME_GAP = 12 * 3600             # don't repeat the welcome to the same person more than every 12 h
ALERT_KINDS = {"arrival", "late", "departure", "absent", "pickup", "rollcall", "spoof", "unknown", "visitor", "watchlist", "system", "weekly"}

DEFAULT_FAQ = [
    {"keys": "fees, fee, school fees, karo, ada, cost, price", "en": "", "sw": ""},
    {"keys": "admission, admissions, join, enrol, enroll, register, vacancy, nafasi, kujiunga", "en": "", "sw": ""},
    {"keys": "hours, time, open, opening, closing, saa, muda", "en": "", "sw": ""},
    {"keys": "location, where are you, address, directions, mahali, mko wapi", "en": "", "sw": ""},
    {"keys": "contact, phone, call, email, simu", "en": "", "sw": ""},
]
core.DEFAULT_SETTINGS.update({
    "ig_on": "0",
    "ig_user_id": "",            # the Instagram professional account ID (filled by "Check connection")
    "ig_username": "",
    "ig_token": "",              # long-lived Instagram User access token (60 days; AuraScan refreshes it)
    "ig_token_at": "",           # when it was last saved / refreshed (epoch)
    "ig_app_secret": "",         # Meta app secret: checks that webhooks really come from Meta
    "ig_api": "v25.0",
    "ig_public": "1",            # answer the public with the school's own answers
    "ig_self_link": "1",         # people may link themselves with a code sent to their saved phone
    "ig_alerts": "1",            # also send alerts by DM while the 24-hour window is open
    "ig_admins": "1",            # linked admin numbers may ask about everyone (like WhatsApp)
    "ig_welcome": "",            # custom greeting for the public (blank = built-in)
    "ig_faq": json.dumps(DEFAULT_FAQ),
    "ig_keep_days": "90",        # DMs older than this are deleted from AuraScan
})
core.ADMIN_ONLY_SETTING_KEYS |= {"ig_on", "ig_user_id", "ig_username", "ig_token_at", "ig_api", "ig_public", "ig_self_link",
                                 "ig_alerts", "ig_admins", "ig_keep_days"}
core.SECRET_SETTING_KEYS |= {"ig_token", "ig_app_secret"}

PERSONAL = re.compile(r"\b(child|son|daughter|kid|my|in school|attendance|absent|late|present|arrived|where is|is \w+ in|mtoto|mwanangu|"
                      r"yuko|yupo|amefika|ameondoka|mahudhurio|hayupo|summary|muhtasari|risk|hatari|report)\b", re.I)


IG_SW = {"karo", "ngapi", "nini", "gani", "lini", "wapi", "je", "ada", "shule", "nafasi", "muda", "saa", "habari", "mko", "naomba",
         "nataka", "kujiunga", "mahali", "simu", "asante", "karibu", "tafadhali", "mtoto", "mwanangu", "yuko", "yupo", "leo", "jambo", "mambo"}


def _is_sw(text, s):
    if s.get("assistant_lang") in ("en", "sw"):
        return s["assistant_lang"] == "sw"
    return pa.is_sw(text, s) or bool(set(re.findall(r"[a-z]+", (text or "").lower())) & IG_SW)


def init_db():
    with core.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS ig_contacts(id INTEGER PRIMARY KEY, igsid TEXT UNIQUE, username TEXT DEFAULT '', name TEXT DEFAULT '',
                     phone TEXT DEFAULT '', link_method TEXT DEFAULT '', linked_at TEXT, linked_by TEXT DEFAULT '', last_in REAL DEFAULT 0,
                     last_out REAL DEFAULT 0, last_welcome REAL DEFAULT 0, unread INTEGER DEFAULT 0, blocked INTEGER DEFAULT 0, created TEXT)""")
        c.execute("""CREATE TABLE IF NOT EXISTS ig_messages(id INTEGER PRIMARY KEY, ts TEXT, contact_id INTEGER, dir TEXT, text TEXT,
                     who TEXT DEFAULT '', by TEXT DEFAULT '', mid TEXT, status TEXT DEFAULT '', error TEXT DEFAULT '')""")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ig_messages_mid ON ig_messages(mid) WHERE mid IS NOT NULL AND mid<>''")
        c.execute("CREATE INDEX IF NOT EXISTS ig_messages_contact ON ig_messages(contact_id, id)")
        c.execute("""CREATE TABLE IF NOT EXISTS ig_codes(igsid TEXT PRIMARY KEY, phone TEXT, code_hash TEXT, expires REAL, tries INTEGER DEFAULT 0,
                     day TEXT, sent INTEGER DEFAULT 0)""")
        c.execute("CREATE TABLE IF NOT EXISTS ig_code_phone(phone TEXT, day TEXT, n INTEGER, PRIMARY KEY(phone, day))")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def _set(**kv):
    with core.db() as c:
        for k, v in kv.items():
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, str(v)))


def _hash(code, igsid):
    return hashlib.sha256(f"{igsid}:{code}:{core.setting('assistant_token')}".encode()).hexdigest()


# ---------------------------------------------------------------- Instagram Graph API
def _api(method, path, body=None, s=None):
    s = s or core.get_settings()
    tok = s.get("ig_token") or ""
    if not tok:
        raise RuntimeError("Instagram is not connected: paste the access token in Instagram Assistant > Set-up")
    url = f"{GRAPH}/{s.get('ig_api') or 'v25.0'}/{path.lstrip('/')}"
    if method == "GET":
        st, r = pm._post(url + ("&" if "?" in url else "?") + "access_token=" + tok)
    else:
        st, r = pm._post(url, json_body=body or {}, headers={"Authorization": "Bearer " + tok})
    if st >= 400 or (isinstance(r, dict) and r.get("error")):
        err = r.get("error") if isinstance(r, dict) else None
        msg = (err or {}).get("message") if isinstance(err, dict) else str(r)[:200]
        raise RuntimeError(f"Instagram said: {msg or ('error ' + str(st))}")
    return r


def _chunks(text, limit=950):
    """Instagram allows 1000 bytes per message; split on sentences, max 3 parts."""
    out, cur = [], ""
    for part in re.split(r"(?<=[.;!?])\s+", text.strip()):
        cand = (cur + " " + part).strip()
        if len(cand.encode()) <= limit:
            cur = cand
        else:
            if cur:
                out.append(cur)
            while len(part.encode()) > limit:
                cut = part.encode()[:limit].decode("utf-8", "ignore")
                out.append(cut)
                part = part[len(cut):]
            cur = part
    if cur:
        out.append(cur)
    return out[:3] or [""]


def window_open(contact):
    return bool(contact) and time.time() - float(contact.get("last_in") or 0) < WINDOW


def send_dm(contact, text, by="assistant", who="", s=None):
    """Send a DM (inside the 24-hour window) and keep it in the conversation. Returns the message ids."""
    if not window_open(contact):
        raise RuntimeError("Instagram 24-hour window closed: Instagram only allows replies within 24 hours of the person's last message")
    s = s or core.get_settings()
    target = s.get("ig_user_id") or "me"
    mids = []
    for part in _chunks(text):
        r = _api("POST", f"{target}/messages", {"recipient": {"id": contact["igsid"]}, "message": {"text": part}}, s)
        mids.append((r or {}).get("message_id") or "")
    with core.db() as c:
        c.execute("INSERT INTO ig_messages(ts,contact_id,dir,text,who,by,mid,status) VALUES(?,?,?,?,?,?,?,?)",
                  (core.now_iso(), contact["id"], "out", text[:2000], who, by, None, "sent"))   # only incoming ids are kept (to skip re-sent webhooks)
        c.execute("UPDATE ig_contacts SET last_out=? WHERE id=?", (time.time(), contact["id"]))
    return mids


def _contact(igsid=None, cid=None):
    with core.db() as c:
        r = c.execute("SELECT * FROM ig_contacts WHERE " + ("igsid=?" if igsid else "id=?"), (igsid or cid,)).fetchone()
    return dict(r) if r else None


def _upsert(igsid):
    with core.db() as c:
        c.execute("INSERT OR IGNORE INTO ig_contacts(igsid,created) VALUES(?,?)", (igsid, core.now_iso()))
    return _contact(igsid)


def _fetch_profile(contact, s):
    if contact.get("username"):
        return contact
    try:
        r = _api("GET", f"{contact['igsid']}?fields=name,username", s=s)
        with core.db() as c:
            c.execute("UPDATE ig_contacts SET username=?, name=? WHERE id=?", ((r.get("username") or "")[:60], (r.get("name") or "")[:100], contact["id"]))
        contact.update(username=r.get("username") or "", name=r.get("name") or "")
    except Exception:
        pass
    return contact


# ---------------------------------------------------------------- the brain
def _faq(s):
    try:
        rows = json.loads(s.get("ig_faq") or "[]")
        return [r for r in rows if isinstance(r, dict) and (r.get("en") or r.get("sw")) and r.get("keys")]
    except Exception:
        return []


def faq_match(text, s):
    tl = " " + re.sub(r"[^\w\s]", " ", text.lower()) + " "
    best, score = None, 0
    for r in _faq(s):
        for k in [k.strip().lower() for k in str(r["keys"]).split(",") if k.strip()]:
            if re.search(r"(?<!\w)" + re.escape(k) + r"(?!\w)", tl) and len(k) > score:
                best, score = r, len(k)
    return best


def _faq_text(r, sw):
    return (r.get("sw") if sw and r.get("sw") else r.get("en")) or r.get("sw") or ""


def _org(s):
    return s.get("org_name") or "AuraScan"


def _link_help(s, sw):
    if s.get("ig_self_link") != "1":
        return ("Ili kupata habari za mtoto wako hapa, omba ofisi ya shule iunganishe Instagram yako." if sw else
                "To get information about your child here, ask the office to link your Instagram account.")
    return ("Ili kupata habari za mtoto wako hapa, tuma: LINK na namba ya simu ambayo shule inayo, mfano: LINK 0712345678" if sw else
            "To get information about your child here, send LINK and the phone number the school has for you, e.g. LINK 0712345678")


def _welcome(s, sw):
    if s.get("ig_welcome"):
        return s["ig_welcome"]
    topics = [str(r["keys"]).split(",")[0].strip() for r in _faq(s)][:6]
    t = (f"Karibu {_org(s)}! " if sw else f"Welcome to {_org(s)}! ")
    if topics and s.get("ig_public") == "1":
        t += (f"Uliza kuhusu: {', '.join(topics)}. " if sw else f"Ask about: {', '.join(topics)}. ")
    t += _link_help(s, sw) + (" Mfanyakazi pia ataona ujumbe wako." if sw else " A staff member will also see your message.")
    return t


def _role_help(who, people, sw):
    h = (pa.HELP_SW if sw else pa.HELP_EN).get(who, "")
    return h.replace("{child}", people[0]["name"].split()[0] if people else "")


def _identify(phone, s):
    who, people = pa.identify(phone, s)
    if who == "admin" and s.get("ig_admins") != "1":
        return "", []
    return who, people


def _code_channel(s):
    if s.get("wa_provider", "off") != "off":
        return "whatsapp"
    if s.get("msg_provider", "off") != "off":
        return "sms"
    return ""


def _start_link(contact, phone_txt, s, sw):
    """LINK 07xx: always the same answer, whether or not the number is registered (no guessing who is a parent)."""
    same = (f"Kama namba hiyo imesajiliwa {_org(s)}, tumeituma nambari ya siri ya tarakimu 6 kwa SMS/WhatsApp. Itume hapa ndani ya dakika 10."
            if sw else f"If that number is registered with {_org(s)}, a 6-digit code has been sent to it by SMS/WhatsApp. Send the code here within 10 minutes.")
    if s.get("ig_self_link") != "1":
        return _link_help(s, sw)
    ch = _code_channel(s)
    if not ch:
        return ("Kuunganisha kwa nambari ya siri hakupatikani kwa sasa. Omba ofisi iunganishe Instagram yako." if sw else
                "Linking by code is not available right now. Please ask the office to link your Instagram account.")
    phone = pm.norm_phone(phone_txt)
    if len(phone) < 10:
        return ("Andika namba kamili, mfano: LINK 0712345678" if sw else "Please send the full number, e.g. LINK 0712345678")
    day = core.now_iso()[:10]
    with core.db() as c:
        row = c.execute("SELECT * FROM ig_codes WHERE igsid=?", (contact["igsid"],)).fetchone()
        sent_today = row["sent"] if row and row["day"] == day else 0
        pr = c.execute("SELECT n FROM ig_code_phone WHERE phone=? AND day=?", (phone, day)).fetchone()
        if sent_today >= MAX_CODES_PER_DAY or (pr and pr[0] >= MAX_CODES_PER_DAY):
            return ("Umejaribu mara nyingi leo. Jaribu kesho au wasiliana na ofisi." if sw else
                    "Too many tries today. Please try again tomorrow or contact the office.")
        code = f"{secrets.randbelow(900000) + 100000}"
        c.execute("INSERT OR REPLACE INTO ig_codes(igsid,phone,code_hash,expires,tries,day,sent) VALUES(?,?,?,?,0,?,?)",
                  (contact["igsid"], phone, _hash(code, contact["igsid"]), time.time() + CODE_TTL, day, sent_today + 1))
        c.execute("INSERT INTO ig_code_phone(phone,day,n) VALUES(?,?,1) ON CONFLICT(phone,day) DO UPDATE SET n=n+1", (phone, day))
    who, _ = _identify(phone, s)
    if who:   # only registered numbers get an SMS (strangers' numbers are never messaged)
        handle = f"@{contact['username']}" if contact.get("username") else "an Instagram account"
        body = (f"{_org(s)}: nambari yako ya kuunganisha Instagram ni {code}. Itume tu kama ni wewe unayetumia {handle}. Usimpe mtu mwingine."
                if sw else f"{_org(s)}: your Instagram link code is {code}. Send it only if YOU are using {handle} on Instagram. Never share it.")
        pm.queue(phone, body, "ig_code", ch, None)
    return same


def _try_code(contact, code, s, sw):
    with core.db() as c:
        row = c.execute("SELECT * FROM ig_codes WHERE igsid=?", (contact["igsid"],)).fetchone()
    if not row or not row["code_hash"]:
        return None                    # no code pending: not a code message
    if time.time() > row["expires"] or row["tries"] >= MAX_CODE_TRIES:
        with core.db() as c:
            c.execute("UPDATE ig_codes SET code_hash='' WHERE igsid=?", (contact["igsid"],))
        return ("Nambari ya siri imeisha muda. Tuma LINK na namba yako tena." if sw else "That code has expired. Send LINK and your number again.")
    if not hmac.compare_digest(row["code_hash"], _hash(code, contact["igsid"])):
        with core.db() as c:
            c.execute("UPDATE ig_codes SET tries=tries+1 WHERE igsid=?", (contact["igsid"],))
        left = MAX_CODE_TRIES - row["tries"] - 1
        return (f"Nambari si sahihi. Majaribio {left} yamebaki." if sw else f"Wrong code. {left} tries left.")
    who, people = _identify(row["phone"], s)
    with core.db() as c:
        c.execute("UPDATE ig_codes SET code_hash='' WHERE igsid=?", (contact["igsid"],))
        if who:
            c.execute("UPDATE ig_contacts SET phone=?, link_method='code', linked_at=?, linked_by='self (code)' WHERE id=?",
                      (row["phone"], core.now_iso(), contact["id"]))
    if not who:
        return ("Namba hiyo haijasajiliwa. Wasiliana na ofisi." if sw else "That number is not registered. Please contact the office.")
    pro.audit("instagram", "system", "Instagram linked", f"@{contact.get('username') or contact['igsid']} -> {row['phone']} ({who}, by code)")
    return (f"✓ Imeunganishwa na {_org(s)}. " if sw else f"✓ Linked to {_org(s)}. ") + _role_help(who, people, sw)


def respond(contact, text, s=None):
    """-> (who, reply or None). None = stay quiet (a person on staff will see it in the Inbox)."""
    s = s or core.get_settings()
    text = (text or "").strip()[:300]
    sw = _is_sw(text, s)
    tl = text.lower().strip()
    if not text:
        return "", None
    # ---- unlink
    if re.fullmatch(r"(stop|unlink|acha|ondoa)[.! ]*", tl):
        if contact.get("phone"):
            with core.db() as c:
                c.execute("UPDATE ig_contacts SET phone='', link_method='', linked_at=NULL, linked_by='' WHERE id=?", (contact["id"],))
            pro.audit("instagram", "system", "Instagram unlinked", f"@{contact.get('username') or contact['igsid']} (by the person)")
            contact["phone"] = ""
            return "", ("Umeondolewa. Hutapokea habari za mtoto hapa tena." if sw else "Unlinked. You will no longer get personal information here.")
        return "", None if s.get("ig_public") != "1" else _welcome(s, sw)
    # ---- link
    m = re.fullmatch(r"(link|unganisha|jiunge)\s*([+\d][\d\s-]{6,})?", tl)
    if m:
        if contact.get("phone"):
            return "", ("Tayari umeunganishwa. Tuma STOP kuondoa." if sw else "You are already linked. Send STOP to unlink.")
        return "", (_start_link(contact, m.group(2), s, sw) if m.group(2) else _link_help(s, sw))
    if re.fullmatch(r"\d{6}", tl.replace(" ", "")):
        r = _try_code(contact, tl.replace(" ", ""), s, sw)
        if r is not None:
            return ("linked" if r.startswith("✓") else ""), r
    # ---- linked people
    if contact.get("phone"):
        who, people = _identify(contact["phone"], s)
        if not who:    # their phone was removed from the records: the link no longer counts
            with core.db() as c:
                c.execute("UPDATE ig_contacts SET phone='', link_method='' WHERE id=?", (contact["id"],))
            contact["phone"] = ""
            return "", ("Kiungo chako hakitumiki tena (namba yako haipo kwenye kumbukumbu). " if sw else
                        "Your link is no longer valid (your number is not in the records any more). ") + _link_help(s, sw)
        f = faq_match(text, s)
        if f and not PERSONAL.search(text) and s.get("ig_public") == "1":
            return who, _faq_text(f, sw)
        _, out = pa.answer(contact["phone"], text, "instagram")
        return who, out
    # ---- the public: only the school's own answers, never personal information
    f = faq_match(text, s) if s.get("ig_public") == "1" else None
    if f:
        return "public", _faq_text(f, sw)
    if PERSONAL.search(text):
        return "public", (("Kwa usalama, habari za wanafunzi na wafanyakazi hutolewa tu kwa akaunti zilizounganishwa. " if sw else
                           "For safety, information about learners and staff is only given to linked accounts. ") + _link_help(s, sw))
    if time.time() - float(contact.get("last_welcome") or 0) > WELCOME_GAP:
        with core.db() as c:
            c.execute("UPDATE ig_contacts SET last_welcome=? WHERE id=?", (time.time(), contact["id"]))
        return "public", _welcome(s, sw)
    return "public", None


_rate = {}


def incoming(igsid, text, mid="", s=None, attachments=False):
    """One DM arrived. Saves it, answers it (if allowed) and returns the reply text."""
    s = s or core.get_settings()
    if s.get("ig_on") != "1" or not igsid:
        return None
    contact = _upsert(igsid)
    if mid:
        with core.db() as c:
            if c.execute("SELECT 1 FROM ig_messages WHERE mid=?", (mid,)).fetchone():
                return None            # Meta re-sent the same webhook
    with core.db() as c:
        c.execute("INSERT INTO ig_messages(ts,contact_id,dir,text,mid) VALUES(?,?,?,?,?)",
                  (core.now_iso(), contact["id"], "in", (text or ("[picture / attachment]" if attachments else ""))[:2000], mid or None))
        c.execute("UPDATE ig_contacts SET last_in=?, unread=unread+1 WHERE id=?", (time.time(), contact["id"]))
    contact = _fetch_profile(_contact(cid=contact["id"]), s)
    if contact.get("blocked"):
        return None
    hits = [t for t in _rate.get(igsid, []) if time.time() - t < 3600]
    if len(hits) >= 30:
        return None
    _rate[igsid] = hits + [time.time()]
    if attachments and not text:
        sw = _is_sw("", s)
        out, who = ("Tafadhali andika swali lako kwa maneno." if sw else "Please type your question as text. Pictures are not used here."), ""
    else:
        who, out = respond(contact, text, s)
    if out:
        try:
            send_dm(contact, out, "assistant", who, s)
        except Exception as e:
            with core.db() as c:
                c.execute("INSERT INTO ig_messages(ts,contact_id,dir,text,who,by,status,error) VALUES(?,?,?,?,?,?,?,?)",
                          (core.now_iso(), contact["id"], "out", out[:2000], who, "assistant", "failed", str(e)[:300]))
    if who and who not in ("public",) and out:
        with core.db() as c:
            c.execute("UPDATE ig_contacts SET unread=0 WHERE id=?", (contact["id"],))   # fully answered by the assistant
        try:
            with core.db() as c:
                c.execute("INSERT INTO assistant_log(ts,phone,who,channel,question,answer) VALUES(?,?,?,?,?,?)",
                          (core.now_iso(), contact.get("phone") or ("@" + (contact.get("username") or igsid)), who, "instagram", (text or "")[:300], out[:1000]))
        except Exception:
            pass
    return out


# ---------------------------------------------------------------- alerts by DM (hooked into the SMS / WhatsApp queue)
def _queue_hook(to, body, kind, channel, person_id, dedupe):
    s = core.get_settings()
    if s.get("ig_on") != "1" or s.get("ig_alerts") != "1" or kind not in ALERT_KINDS or channel not in ("sms", "whatsapp"):
        return
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM ig_contacts WHERE phone=? AND blocked=0", (to,))]
    if not any(window_open(r) for r in rows):
        return
    key = f"ig:{kind}:{to}:{hashlib.sha1(body.encode()).hexdigest()[:12]}:{int(time.time() // 300)}"
    try:
        with core.db() as c:
            c.execute("INSERT INTO messages(ts,kind,person_id,channel,to_number,body,dedupe) VALUES(?,?,?,?,?,?,?)",
                      (core.now_iso(), kind, person_id, "instagram", to, body[:1500], key))
    except Exception:
        pass        # already queued (e.g. the same alert by SMS and WhatsApp)


def _send_instagram(s, to, body):
    """Worker sender for channel 'instagram': DM every linked account of that phone whose window is open."""
    if s.get("ig_on") != "1":
        raise RuntimeError("Instagram assistant is turned off")
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM ig_contacts WHERE phone=? AND blocked=0", (pm.norm_phone(to),))]
    open_ = [r for r in rows if window_open(r)]
    if not open_:
        raise RuntimeError("Instagram 24-hour window closed: not sent (the SMS/WhatsApp copy still goes)")
    ref = ""
    for r in open_:
        ref = (send_dm(r, body, "alert", "", s) or [""])[0] or ref
    return ref or "instagram", 0


pm.QUEUE_HOOKS.append(_queue_hook)
pm.SENDERS["instagram"] = _send_instagram


# ---------------------------------------------------------------- webhook (same secret link as the WhatsApp assistant)
@router.get("/api/public/assistant/{token}/instagram")
def ig_verify(token: str, request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and secrets.compare_digest(q.get("hub.verify_token", ""), core.setting("assistant_token") or "-"):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "Verification failed")


def _process(body, s):
    me = s.get("ig_user_id") or ""
    for e in body.get("entry", []) or []:
        if me and str(e.get("id") or "") not in ("", me):
            continue                   # not our Instagram account
        for ev in e.get("messaging", []) or []:
            msg = ev.get("message") or {}
            if msg.get("is_echo") or msg.get("is_self") or msg.get("is_deleted"):
                continue
            sender = str((ev.get("sender") or {}).get("id") or "")
            if not sender or sender == me:
                continue
            text = msg.get("text") or ""
            pb = ev.get("postback") or {}
            if not text and pb:
                text = pb.get("title") or pb.get("payload") or ""
            if not text and not msg.get("attachments"):
                continue
            try:
                incoming(sender, text, msg.get("mid") or "", s, attachments=bool(msg.get("attachments")))
            except Exception as ex:
                print("[AuraScan] instagram:", ex)


@router.post("/api/public/assistant/{token}/instagram")
async def ig_incoming(token: str, request: Request, bg: BackgroundTasks):
    pa._tok(token)
    raw = await request.body()
    s = core.get_settings()
    secret = s.get("ig_app_secret") or ""
    if secret:
        sig = request.headers.get("x-hub-signature-256", "")
        good = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            raise HTTPException(401, "Bad signature")
    try:
        body = json.loads(raw or b"{}")
    except Exception:
        return JSONResponse({"ok": True})
    if body.get("object") not in (None, "instagram"):
        return JSONResponse({"ok": True})
    bg.add_task(_process, body, s)      # answer Meta at once; replies go out right after
    return JSONResponse({"ok": True})


# ---------------------------------------------------------------- admin / staff
def _contact_out(r):
    r = dict(r)
    r["window_open"] = window_open(r)
    r["window_left_h"] = max(0, round((WINDOW - (time.time() - float(r.get("last_in") or 0))) / 3600, 1)) if r["window_open"] else 0
    r["linked_as"] = ""
    if r.get("phone"):
        who, people = _identify(r["phone"], core.get_settings())
        r["linked_as"] = who
        r["linked_people"] = [p["name"] for p in people][:5]
    return r


@router.get("/api/instagram/info")
def ig_info(request: Request, user=Depends(core.admin_only)):
    s = core.get_settings()
    tok = core.setting("assistant_token")
    pub = (s.get("public_url") or "").rstrip("/") or str(request.base_url).rstrip("/")
    with core.db() as c:
        n = c.execute("SELECT COUNT(*), SUM(phone<>''), SUM(unread>0) FROM ig_contacts").fetchone()
        sent = c.execute("SELECT COUNT(*) FROM messages WHERE channel='instagram' AND status='sent'").fetchone()[0]
    age = (time.time() - float(s.get("ig_token_at") or 0)) / 86400 if s.get("ig_token_at") else None
    return {"on": s.get("ig_on") == "1", "connected": bool(s.get("ig_token")), "username": s.get("ig_username") or "",
            "user_id": s.get("ig_user_id") or "", "has_secret": bool(s.get("ig_app_secret")),
            "token_age_days": round(age, 1) if age is not None else None,
            "webhook": f"{pub}/api/public/assistant/{tok}/instagram", "verify_token": tok,
            "public_url_set": bool(s.get("public_url")), "code_channel": _code_channel(s),
            "contacts": n[0] or 0, "linked": n[1] or 0, "unread": n[2] or 0, "alerts_sent": sent}


class ConnIn(BaseModel):
    token: str = ""
    app_secret: str = ""


@router.post("/api/instagram/connect")
def ig_connect(b: ConnIn, user=Depends(core.admin_only)):
    """Save the access token (and app secret), check them with Instagram, and switch on message notifications."""
    kv = {}
    if b.token.strip():
        kv.update(ig_token=b.token.strip(), ig_token_at=f"{time.time():.0f}")
    if b.app_secret.strip():
        kv["ig_app_secret"] = b.app_secret.strip()
    if kv:
        _set(**kv)
    s = core.get_settings()
    me = _api("GET", "me?fields=user_id,username,name", s=s)
    uid = str(me.get("user_id") or me.get("id") or "")
    _set(ig_user_id=uid, ig_username=me.get("username") or "")
    sub, sub_err = False, ""
    try:
        r = _api("POST", "me/subscribed_apps?subscribed_fields=messages,messaging_postbacks", {}, core.get_settings())
        sub = bool((r or {}).get("success", True))
    except Exception as e:
        sub_err = str(e)[:200]
    pro.audit(user["username"], user["role"], "Instagram connected", f"@{me.get('username')}")
    return {"ok": True, "username": me.get("username"), "user_id": uid, "subscribed": sub, "subscribe_error": sub_err}


@router.post("/api/instagram/disconnect")
def ig_disconnect(user=Depends(core.admin_only)):
    _set(ig_token="", ig_token_at="", ig_on="0")
    pro.audit(user["username"], user["role"], "Instagram disconnected", "")
    return {"ok": True}


@router.get("/api/instagram/contacts")
def ig_contacts(q: str = "", show: str = "", user=Depends(pro.staff_only)):
    sql, args = "SELECT * FROM ig_contacts WHERE 1=1", []
    if q:
        sql += " AND (username LIKE ? OR name LIKE ? OR phone LIKE ?)"
        args += [f"%{q}%"] * 3
    if show == "linked":
        sql += " AND phone<>''"
    elif show == "public":
        sql += " AND phone=''"
    elif show == "unread":
        sql += " AND unread>0"
    sql += " ORDER BY last_in DESC LIMIT 300"
    with core.db() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
        last = {r[0]: r[1] for r in c.execute("SELECT contact_id, text FROM ig_messages WHERE id IN (SELECT MAX(id) FROM ig_messages GROUP BY contact_id)")}
    out = []
    for r in rows:
        r = _contact_out(r)
        r["last_text"] = (last.get(r["id"]) or "")[:120]
        out.append(r)
    return out


@router.get("/api/instagram/contacts/{cid}")
def ig_thread(cid: int, user=Depends(pro.staff_only)):
    ct = _contact(cid=cid)
    if not ct:
        raise HTTPException(404, "Not found")
    with core.db() as c:
        msgs = [dict(r) for r in c.execute("SELECT id,ts,dir,text,who,by,status,error FROM ig_messages WHERE contact_id=? ORDER BY id DESC LIMIT 200", (cid,))][::-1]
        c.execute("UPDATE ig_contacts SET unread=0 WHERE id=?", (cid,))
    return {"contact": _contact_out(ct), "messages": msgs}


class ReplyIn(BaseModel):
    text: str


@router.post("/api/instagram/contacts/{cid}/reply")
def ig_reply(cid: int, b: ReplyIn, user=Depends(pro.staff_only)):
    ct = _contact(cid=cid)
    if not ct:
        raise HTTPException(404, "Not found")
    if not b.text.strip():
        raise HTTPException(400, "Write a message")
    try:
        send_dm(ct, b.text.strip()[:2000], user["username"], "staff")
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/api/instagram/contacts/{cid}/link")
async def ig_link(cid: int, request: Request, user=Depends(core.admin_only)):
    b = await request.json()
    ct = _contact(cid=cid)
    if not ct:
        raise HTTPException(404, "Not found")
    phone = pm.norm_phone(b.get("phone") or "")
    if not phone and b.get("person_id"):
        with core.db() as c:
            p = c.execute("SELECT * FROM people WHERE id=?", (int(b["person_id"]),)).fetchone()
        if not p:
            raise HTTPException(404, "Person not found")
        field = {"guardian": "guardian_phone", "guardian2": "guardian2_phone", "self": "phone"}.get(b.get("as") or "guardian", "guardian_phone")
        phone = pm.norm_phone(p[field] or "")
        if len(phone) < 10:
            raise HTTPException(400, "That phone is not saved on this person. Add it on their record first.")
    s = core.get_settings()
    who, people = _identify(phone, s)
    if not who:
        raise HTTPException(400, "That number is not a parent, staff or admin number in AuraScan.")
    with core.db() as c:
        c.execute("UPDATE ig_contacts SET phone=?, link_method='admin', linked_at=?, linked_by=? WHERE id=?", (phone, core.now_iso(), user["username"], cid))
    pro.audit(user["username"], user["role"], "Instagram linked", f"@{ct.get('username') or ct['igsid']} -> {phone} ({who})")
    if window_open(ct):
        sw = s.get("assistant_lang") == "sw"
        try:
            send_dm(ct, (f"✓ Imeunganishwa na {_org(s)}. " if sw else f"✓ Linked to {_org(s)}. ") + _role_help(who, people, sw), user["username"], who)
        except Exception:
            pass
    return {"ok": True, "linked_as": who, "people": [p["name"] for p in people][:5]}


@router.delete("/api/instagram/contacts/{cid}/link")
def ig_unlink(cid: int, user=Depends(core.admin_only)):
    ct = _contact(cid=cid)
    if not ct:
        raise HTTPException(404, "Not found")
    with core.db() as c:
        c.execute("UPDATE ig_contacts SET phone='', link_method='', linked_at=NULL, linked_by='' WHERE id=?", (cid,))
    pro.audit(user["username"], user["role"], "Instagram unlinked", f"@{ct.get('username') or ct['igsid']}")
    return {"ok": True}


class BlockIn(BaseModel):
    blocked: bool = True


@router.post("/api/instagram/contacts/{cid}/block")
def ig_block(cid: int, b: BlockIn, user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("UPDATE ig_contacts SET blocked=? WHERE id=?", (1 if b.blocked else 0, cid))
    return {"ok": True}


@router.delete("/api/instagram/contacts/{cid}")
def ig_forget(cid: int, user=Depends(core.admin_only)):
    """Erase a contact and the whole conversation from AuraScan (privacy request)."""
    with core.db() as c:
        c.execute("DELETE FROM ig_messages WHERE contact_id=?", (cid,))
        c.execute("DELETE FROM ig_contacts WHERE id=?", (cid,))
    pro.audit(user["username"], user["role"], "Instagram conversation erased", f"#{cid}")
    return {"ok": True}


class TryIn(BaseModel):
    text: str
    phone: str = ""        # blank = a member of the public; or pretend to be this (linked) number


@router.post("/api/instagram/test")
def ig_test(b: TryIn, user=Depends(core.admin_only)):
    """Try the assistant without Instagram: nothing is sent, no code SMS goes out, nothing is linked."""
    s = core.get_settings()
    fake = {"id": 0, "igsid": "test", "username": "test", "phone": pm.norm_phone(b.phone) if b.phone else "", "last_welcome": 0}
    tl = b.text.strip().lower()
    sw = _is_sw(b.text, s)
    if re.fullmatch(r"(link|unganisha|jiunge)\s*[+\d][\d\s-]{6,}", tl):
        return {"who": "public", "reply": "(test) " + (f"If that number is registered with {_org(s)}, a 6-digit code has been sent to it by SMS/WhatsApp. "
                                                         f"Send the code here within 10 minutes." if not sw else "Nambari ya siri ingetumwa kwa namba hiyo kama imesajiliwa.")}
    if fake["phone"]:
        who, _ = _identify(fake["phone"], s)
        if not who:
            return {"who": "unknown", "reply": "(test) That number is not a parent, staff or admin number, so it could not be linked."}
    who, out = _respond_dry(fake, b.text, s)
    return {"who": who or "public", "reply": out or "(no automatic reply: staff will see it in the Inbox)"}


def _respond_dry(fake, text, s):
    """respond() without writing anything (welcome timer / unlink) for the Try-it box."""
    tl = text.lower().strip()
    if re.fullmatch(r"(stop|unlink|acha|ondoa)[.! ]*", tl):
        return "", "(test) The person would be unlinked."
    if fake.get("phone"):
        who, people = _identify(fake["phone"], s)
        f = faq_match(text, s)
        if f and not PERSONAL.search(text) and s.get("ig_public") == "1":
            return who, _faq_text(f, _is_sw(text, s))
        _, out = pa.answer(fake["phone"], text, "instagram")
        return who, out
    sw = _is_sw(text, s)
    f = faq_match(text, s) if s.get("ig_public") == "1" else None
    if f:
        return "public", _faq_text(f, sw)
    if PERSONAL.search(text):
        return "public", (("Kwa usalama, habari za wanafunzi na wafanyakazi hutolewa tu kwa akaunti zilizounganishwa. " if sw else
                           "For safety, information about learners and staff is only given to linked accounts. ") + _link_help(s, sw))
    return "public", _welcome(s, sw)


class FaqIn(BaseModel):
    faq: list
    welcome: str = ""


@router.put("/api/instagram/faq")
def ig_save_faq(b: FaqIn, user=Depends(core.admin_only)):
    rows = []
    for r in b.faq[:60]:
        if not isinstance(r, dict):
            continue
        keys = ", ".join(k.strip() for k in str(r.get("keys") or "").split(",") if k.strip())[:300]
        en, sw = str(r.get("en") or "").strip()[:900], str(r.get("sw") or "").strip()[:900]
        if keys and (en or sw):
            rows.append({"keys": keys, "en": en, "sw": sw})
    _set(ig_faq=json.dumps(rows), ig_welcome=b.welcome.strip()[:900])
    return {"ok": True, "count": len(rows)}


@router.get("/api/instagram/faq")
def ig_get_faq(user=Depends(pro.staff_only)):
    s = core.get_settings()
    try:
        rows = json.loads(s.get("ig_faq") or "[]")
    except Exception:
        rows = []
    return {"faq": rows, "welcome": s.get("ig_welcome") or "", "default_welcome": _welcome({**s, "ig_welcome": ""}, False)}


# ---------------------------------------------------------------- housekeeping: refresh the token, delete old DMs
def refresh_token(force=False):
    s = core.get_settings()
    if not s.get("ig_token"):
        return False
    at = float(s.get("ig_token_at") or 0)
    if not force and time.time() - at < 7 * 86400:
        return False
    st, r = pm._post(f"{GRAPH}/refresh_access_token?grant_type=ig_refresh_token&access_token={s['ig_token']}")
    if st < 400 and isinstance(r, dict) and r.get("access_token"):
        _set(ig_token=r["access_token"], ig_token_at=f"{time.time():.0f}")
        return True
    return False


def housekeeping():
    try:
        refresh_token()
    except Exception as e:
        print("[AuraScan] instagram token refresh:", e)
    days = max(7, int(core.setting("ig_keep_days") or 90))
    cut = datetime.fromtimestamp(time.time() - days * 86400).isoformat(timespec="seconds")
    with core.db() as c:
        c.execute("DELETE FROM ig_messages WHERE ts<?", (cut,))
        c.execute("DELETE FROM ig_codes WHERE expires<?", (time.time() - 86400,))
        c.execute("DELETE FROM ig_code_phone WHERE day<?", (core.now_iso()[:10],))


def _loop():
    time.sleep(60)
    while True:
        housekeeping()
        time.sleep(12 * 3600)


core.app.include_router(router)


@core.app.on_event("startup")
def _insta_startup():
    init_db()
    threading.Thread(target=_loop, daemon=True).start()
