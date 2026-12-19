"""AuraScan Assistant: answers WhatsApp / SMS messages in English or Kiswahili.

Parents (their phone is saved as the guardian phone):  "Is Achieng in school?", "Yuko shule?", "attendance this week"
Admins / head teacher / manager (numbers listed in settings): "summary", "absent Grade 7", "late", "where is Kamau",
"risk" (dropout early warning), "on site". Kiswahili: "muhtasari", "hawajafika Grade 7", "waliochelewa", "Kamau yuko wapi", "hatari".
Strangers get nothing but a polite refusal: no personal data ever goes to an unknown number.

Works with Africa's Talking (SMS + incoming SMS), Meta WhatsApp Cloud API, Twilio (SMS / WhatsApp) or any system via JSON.
"""
import json
import re
import secrets
import time
from datetime import date, datetime, timedelta
from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel

from app import main as core
from app import pro
from app import plus_msg as pm

router = APIRouter()
core.DEFAULT_SETTINGS.update({
    "assistant_on": "0",
    "assistant_token": "",            # secret part of the incoming-message links
    "assistant_admin_phones": "",     # numbers allowed to ask about everyone (alert numbers are included too)
    "assistant_self": "1",            # staff / students may ask about themselves from their own phone
    "assistant_lang": "auto",         # auto | en | sw
    "public_url": "",                 # this AuraScan's internet address (e.g. the Cloudflare tunnel link), used in links
})
core.ADMIN_ONLY_SETTING_KEYS |= {"assistant_on", "assistant_admin_phones", "assistant_self", "assistant_lang"}
core.SECRET_SETTING_KEYS |= {"assistant_token"}

SW_WORDS = {"yuko", "yupo", "hayupo", "shule", "leo", "wapi", "mahudhurio", "habari", "msaada", "nani", "wangapi", "hali", "je", "amefika",
            "ameondoka", "wiki", "hii", "mtoto", "mwanangu", "muhtasari", "hawajafika", "waliochelewa", "wamechelewa", "hatari", "watoro",
            "walio", "ndani", "shikamoo", "jambo", "sasa", "mambo", "asante", "tafadhali", "kazini", "amefika?", "wanafunzi", "wafanyakazi"}
HELP_EN = {"parent": "Ask: 'Is {child} in school?' or 'attendance this week'.",
           "admin": "Commands: summary · absent [class] · late · where is [name] · risk · on site · week",
           "self": "Ask: 'my attendance' or 'this week'."}
HELP_SW = {"parent": "Uliza: '{child} yuko shule?' au 'mahudhurio wiki hii'.",
           "admin": "Amri: muhtasari · hawajafika [darasa] · waliochelewa · [jina] yuko wapi · hatari · walio ndani · wiki",
           "self": "Uliza: 'mahudhurio yangu' au 'wiki hii'."}


def init_db():
    with core.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS assistant_log(id INTEGER PRIMARY KEY, ts TEXT, phone TEXT, who TEXT, channel TEXT,
                     question TEXT, answer TEXT)""")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        r = c.execute("SELECT value FROM settings WHERE key='assistant_token'").fetchone()
        if not r or not r[0]:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('assistant_token',?)", (secrets.token_urlsafe(18),))


def is_sw(text, s):
    if s.get("assistant_lang") in ("en", "sw"):
        return s["assistant_lang"] == "sw"
    words = set(re.findall(r"[a-z?]+", text.lower()))
    return len(words & SW_WORDS) >= 1


def _phones_equal(a, b):
    a, b = pm.norm_phone(a), pm.norm_phone(b)
    return bool(a) and a == b


def identify(phone, s):
    p = pm.norm_phone(phone)
    admins = {pm.norm_phone(x) for x in pm.split_phones((s.get("assistant_admin_phones") or "") + "," + (s.get("alert_phones") or "")) if x}
    if p and p in admins:
        return "admin", []
    with core.db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM people WHERE active=1 AND (guardian_phone<>'' OR guardian2_phone<>'' OR phone<>'')")]
    kids = [r for r in rows if _phones_equal(r.get("guardian_phone"), p) or _phones_equal(r.get("guardian2_phone"), p)]
    if kids:
        return "parent", kids
    if s.get("assistant_self") == "1":
        me = [r for r in rows if _phones_equal(r.get("phone"), p)]
        if me:
            return "self", me[:1]
    return "", []


# ---------------------------------------------------------------- facts
def _status_today(p):
    today = date.today().isoformat()
    with core.db() as c:
        a = c.execute("SELECT check_in, check_out, late FROM attendance WHERE person_id=? AND day=?", (p["id"], today)).fetchone()
    st = {"in": a[0][11:16] if a and a[0] else None, "out": a[1][11:16] if a and a[1] else None, "late": bool(a and a[2]), "note": ""}
    if not a:
        try:
            from app import plus_hr
            lv = plus_hr.leave_map(today, today)
            if (p["id"], today) in lv:
                st["note"] = "leave:" + lv[(p["id"], today)]
            elif today in plus_hr.holiday_set(today, today):
                st["note"] = "holiday"
        except Exception:
            pass
        if not st["note"] and date.today().weekday() not in {int(x) for x in (core.setting("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()}:
            st["note"] = "weekend"
    return st


def _say_status(p, sw):
    st = _status_today(p)
    n = p["name"].split()[0] if sw else p["name"]
    if st["in"]:
        if sw:
            t = f"{n} alifika {st['in']}" + (" (alichelewa)" if st["late"] else "") + (f" na akaondoka {st['out']}." if st["out"] else ", bado yuko ndani.")
        else:
            t = f"{n} arrived at {st['in']}" + (" (late)" if st["late"] else "") + (f" and left at {st['out']}." if st["out"] else " and is still in.")
        return t
    if st["note"].startswith("leave"):
        return f"{n} yuko likizoni leo." if sw else f"{n} is on approved leave today."
    if st["note"] == "holiday":
        return "Leo ni sikukuu." if sw else "Today is a holiday."
    if st["note"] == "weekend":
        return f"{n} hajaonekana leo (si siku ya kazi/shule)." if sw else f"{n} has not been seen today (not a working/school day)."
    return f"{n} hajafika leo bado." if sw else f"{n} has not arrived today yet."


def _say_week(p, sw):
    t = date.today()
    d0 = t - timedelta(days=t.weekday())
    with core.db() as c:
        rows = c.execute("SELECT day, check_in, late FROM attendance WHERE person_id=? AND day BETWEEN ? AND ?", (p["id"], d0.isoformat(), t.isoformat())).fetchall()
    work = {int(x) for x in (core.setting("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()}
    exp = sum(1 for i in range((t - d0).days + 1) if (d0 + timedelta(days=i)).weekday() in work)
    late = sum(1 for r in rows if r[2])
    n = p["name"]
    return (f"{n}: siku {len(rows)} kati ya {exp} wiki hii" + (f", amechelewa {late}." if late else ".")) if sw else \
        (f"{n}: present {len(rows)} of {exp} days this week" + (f", late {late}." if late else "."))


def _find(text, people):
    words = [w for w in re.findall(r"[a-zA-Z']+", text.lower()) if len(w) >= 3]
    best, bs = None, 0
    for p in people:
        parts = [x for x in re.findall(r"[a-zA-Z']+", p["name"].lower()) if len(x) >= 3]
        sc = sum(2 if w in parts else (1 if any(x.startswith(w) or w.startswith(x) for x in parts if len(w) >= 4) else 0) for w in words)
        code = str(p.get("person_code") or "").lower()
        if code and code in text.lower().split():
            sc += 5
        if sc > bs:
            best, bs = p, sc
    return best if bs >= 2 else None


def _group_in(text):
    with core.db() as c:
        groups = [r[0] for r in c.execute("SELECT DISTINCT group_name FROM people WHERE active=1 AND group_name<>''")]
    tl = text.lower()
    hits = [g for g in groups if g.lower() in tl]
    return max(hits, key=len) if hits else ""


def answer(phone, text, channel="sms"):
    s = core.get_settings()
    text = (text or "").strip()[:300]
    sw = is_sw(text, s)
    org = s.get("org_name") or "ELIMUVEX"
    who, people = identify(phone, s)
    tl = text.lower()
    if not who:
        out = (f"Samahani, namba hii haijasajiliwa {org}. Tafadhali wasiliana na ofisi." if sw else
               f"Sorry, this number is not registered with {org}. Please contact the office.")
        return who, out
    if re.search(r"\b(help|msaada|menu|start|hi|hello|habari|jambo|mambo|sasa)\b", tl) and len(tl) < 25:
        h = (HELP_SW if sw else HELP_EN)[who].replace("{child}", people[0]["name"].split()[0] if people else "")
        return who, (f"{org}: " + h)
    if who in ("parent", "self"):
        target = [_find(text, people)] if len(people) > 1 and _find(text, people) else people
        if re.search(r"week|wiki|attendance|mahudhurio|month|mwezi", tl):
            return who, " ".join(_say_week(p, sw) for p in target)
        return who, " ".join(_say_status(p, sw) for p in target)
    # ------------- admin
    today = date.today().isoformat()
    rows = core.attendance_report(today)
    grp = _group_in(text)
    if grp:
        rows = [r for r in rows if r["group_name"] == grp]
    gtxt = f" ({grp})" if grp else ""
    if re.search(r"\b(risk|hatari|dropout|watoro|warning)\b", tl):
        from app import plus_insights
        rl = plus_insights.risk_list(group=grp)[:8]
        if not rl:
            return who, "Hakuna aliye hatarini kwa sasa." if sw else "Nobody is flagged right now."
        head = "Wanaohitaji ufuatiliaji" if sw else "Need follow-up"
        return who, f"{head}{gtxt}: " + "; ".join(f"{r['name']} ({r['group_name'] or '-'}) - {(r['reasons_sw'] if sw else r['reasons'])[0] if r['reasons'] else ''}" for r in rl)
    if re.search(r"absent|hawajafika|hayupo|wasiofika|missing|hawapo", tl):
        ab = [r for r in rows if r["status"] == "absent"]
        names = ", ".join(r["name"] for r in ab[:25]) + (f" +{len(ab) - 25}" if len(ab) > 25 else "")
        return who, ((f"Hawajafika leo{gtxt}: {len(ab)}. " if sw else f"Absent today{gtxt}: {len(ab)}. ") + names).strip()
    if re.search(r"\blate\b|waliochelewa|wamechelewa|kuchelewa", tl):
        lt = [r for r in rows if r["status"] == "late"]
        return who, ((f"Waliochelewa leo{gtxt}: {len(lt)}. " if sw else f"Late today{gtxt}: {len(lt)}. ") + ", ".join(f"{r['name']} {r['check_in'][11:16]}" for r in lt[:25])).strip()
    if re.search(r"on ?site|walio ndani|inside|ndani", tl):
        n = sum(1 for r in rows if r["check_in"] and not r["check_out"])
        return who, (f"Walio ndani sasa{gtxt}: {n}." if sw else f"On site now{gtxt}: {n}.")
    if re.search(r"where|wapi|is .* in|yuko|amefika|status|hali ya", tl) or not re.search(r"summary|muhtasari|today|leo|week|wiki", tl):
        with core.db() as c:
            everyone = [dict(r) for r in c.execute("SELECT * FROM people WHERE active=1")]
        p = _find(text, everyone)
        if p:
            return who, _say_status(p, sw) + (f" ({p['group_name']})" if p.get("group_name") else "")
        if re.search(r"where|wapi|yuko", tl):
            return who, "Sikumpata mtu huyo. Andika jina kamili." if sw else "I could not find that person. Send the full name."
    pres = sum(1 for r in rows if r["status"] in ("present", "late"))
    late = sum(1 for r in rows if r["status"] == "late")
    absn = sum(1 for r in rows if r["status"] == "absent")
    exc = sum(1 for r in rows if r["status"] in ("leave", "holiday", "off"))
    tot = len(rows)
    if sw:
        return who, f"{org} leo{gtxt}: wamefika {pres}/{tot}, waliochelewa {late}, hawajafika {absn}" + (f", likizo/mapumziko {exc}" if exc else "") + "."
    return who, f"{org} today{gtxt}: present {pres}/{tot}, late {late}, absent {absn}" + (f", on leave/off {exc}" if exc else "") + "."


_rate = {}


def handle(phone, text, channel):
    s = core.get_settings()
    if s.get("assistant_on") != "1":
        return None
    p = pm.norm_phone(phone)
    hits = [t for t in _rate.get(p, []) if time.time() - t < 3600]
    if len(hits) >= 30:
        return None
    _rate[p] = hits + [time.time()]
    who, out = answer(p, text, channel)
    with core.db() as c:
        c.execute("INSERT INTO assistant_log(ts,phone,who,channel,question,answer) VALUES(?,?,?,?,?,?)",
                  (core.now_iso(), p, who or "unknown", channel, (text or "")[:300], out[:1000]))
    return out


def _tok(token):
    if not token or not secrets.compare_digest(token, core.setting("assistant_token") or "-"):
        raise HTTPException(404, "Not found")


# ---------------------------------------------------------------- incoming webhooks
@router.post("/api/public/assistant/{token}/africastalking")
async def at_incoming(token: str, request: Request):
    _tok(token)
    f = await request.form()
    out = handle(f.get("from", ""), f.get("text", ""), "sms")
    if out:
        pm.queue(pm.norm_phone(f.get("from", "")), out, "assistant", "sms", None)
    return PlainTextResponse("OK")


@router.get("/api/public/assistant/{token}/meta")
def meta_verify(token: str, request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and secrets.compare_digest(q.get("hub.verify_token", ""), core.setting("assistant_token") or "-"):
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(403, "Verification failed")


@router.post("/api/public/assistant/{token}/meta")
async def meta_incoming(token: str, request: Request):
    _tok(token)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": True})
    s = core.get_settings()
    for e in body.get("entry", []):
        for ch in e.get("changes", []):
            for m in (ch.get("value") or {}).get("messages", []) or []:
                if m.get("type") != "text":
                    continue
                out = handle(m.get("from", ""), (m.get("text") or {}).get("body", ""), "whatsapp")
                if out:
                    try:   # free-form replies are allowed inside the 24 h customer-service window
                        pm.send_whatsapp({**s, "wa_template": ""}, pm.norm_phone(m.get("from", "")), out)
                    except Exception as ex:
                        print("[AuraScan] assistant reply:", ex)
    return JSONResponse({"ok": True})


@router.post("/api/public/assistant/{token}/twilio")
async def twilio_incoming(token: str, request: Request):
    _tok(token)
    f = await request.form()
    frm = str(f.get("From", ""))
    out = handle(frm.replace("whatsapp:", ""), f.get("Body", ""), "whatsapp" if frm.startswith("whatsapp:") else "sms")
    xml = f"<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response>{f'<Message>{escape(out)}</Message>' if out else ''}</Response>"
    return Response(xml, media_type="application/xml")


class AskIn(BaseModel):
    phone: str = ""
    text: str
    # generic systems may also send {"from": "...", "message": "..."}


@router.post("/api/public/assistant/{token}")
async def generic_incoming(token: str, request: Request):
    _tok(token)
    try:
        b = await request.json()
    except Exception:
        b = dict(await request.form())
    out = handle(b.get("phone") or b.get("from") or "", b.get("text") or b.get("message") or "", "webhook")
    return {"reply": out}


# ---------------------------------------------------------------- admin
@router.post("/api/assistant/test")
def assistant_test(b: AskIn, user=Depends(core.admin_only)):
    who, out = answer(b.phone or (pm.split_phones(core.setting("alert_phones")) or ["+254700000000"])[0], b.text, "test")
    return {"who": who or "unknown", "reply": out}


@router.get("/api/assistant/info")
def assistant_info(request: Request, user=Depends(core.admin_only)):
    s = core.get_settings()
    with core.db() as c:
        tok = c.execute("SELECT value FROM settings WHERE key='assistant_token'").fetchone()[0]
        log = [dict(r) for r in c.execute("SELECT * FROM assistant_log ORDER BY id DESC LIMIT 50")]
    pub = (s.get("public_url") or "").rstrip("/") or str(request.base_url).rstrip("/")
    base = f"{pub}/api/public/assistant/{tok}"
    return {"on": s.get("assistant_on") == "1", "links": {"africastalking": base + "/africastalking", "meta": base + "/meta", "meta_verify_token": tok,
                                                         "twilio": base + "/twilio", "generic": base}, "log": log}


@router.post("/api/assistant/new-token")
def new_token(user=Depends(core.admin_only)):
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('assistant_token',?)", (secrets.token_urlsafe(18),))
    return {"ok": True}


# ---------------------------------------------------------------- Kiswahili message templates
TEMPLATES = {
    "sw": {
        "tpl_arrival": "{name} amefika {org} saa {time}.",
        "tpl_departure": "{name} ameondoka {org} saa {time}.",
        "tpl_late": "{name} amefika {org} AKICHELEWA saa {time}.",
        "tpl_absent": "{name} hajafika {org} leo ({date}). Tafadhali wasiliana nasi kama hili si la kawaida.",
        "tpl_spoof": "TAHADHARI ELIMUVEX {org}: uso bandia (picha/skrini) umeonyeshwa {camera} saa {time}, akijifanya {name}.",
        "tpl_unknown": "TAHADHARI ELIMUVEX {org}: mtu asiyejulikana {camera} saa {time}.",
        "tpl_rollcall": "DHARURA {org}: hesabu ya watu imeanza saa {time}. Watu {count} wa kuthibitishwa. Nendeni eneo la mkusanyiko.",
        "tpl_visitor": "{name} amefika mapokezi {org} kukuona (saa {time}).",
        "tpl_watch": "ORODHA YA UANGALIZI {org}: {name} ameonekana {camera} saa {time}. {reason}",
    },
    "en": {
        "tpl_arrival": "{name} arrived at {org} at {time}.",
        "tpl_departure": "{name} left {org} at {time}.",
        "tpl_late": "{name} arrived LATE at {org} at {time}.",
        "tpl_absent": "{name} has not arrived at {org} today ({date}). Please contact us if this is unexpected.",
        "tpl_spoof": "ELIMUVEX ALERT {org}: fake face (photo/screen) shown at {camera} at {time}, posing as {name}.",
        "tpl_unknown": "ELIMUVEX ALERT {org}: unknown person at {camera} at {time}.",
        "tpl_rollcall": "EMERGENCY at {org}: roll call started at {time}. {count} people to account for. Go to the assembly point.",
        "tpl_visitor": "{name} has arrived at {org} reception to see you ({time}).",
        "tpl_watch": "ELIMUVEX WATCHLIST {org}: {name} seen at {camera} at {time}. {reason}",
    },
}


class LangIn(BaseModel):
    lang: str


@router.post("/api/messages/templates/language")
def set_template_lang(b: LangIn, user=Depends(core.admin_only)):
    t = TEMPLATES.get(b.lang)
    if not t:
        raise HTTPException(400, "Language must be en or sw")
    with core.db() as c:
        for k, v in t.items():
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)", (k, v))
    pro.audit(user["username"], user["role"], "Message language", b.lang)
    return {"ok": True, "templates": t}


core.app.include_router(router)


@core.app.on_event("startup")
def _assist_startup():
    init_db()
