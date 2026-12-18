"""AuraScan Insights: trends, patterns, chronic absence, dropout / attrition early warning and the
weekly summary (email + SMS/WhatsApp to the head / manager). Read-only: never changes records."""
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
core.DEFAULT_SETTINGS.update({
    "risk_roles": "Student",          # who the early-warning looks at (blank = everyone)
    "weekly_report": "0",             # 1 = send the weekly summary every Monday morning
    "weekly_report_email": "",        # extra address (blank = backup / report email from Settings)
    "weekly_report_phones": "",       # SMS/WhatsApp numbers for the short version
    "weekly_report_time": "07:00",
})
core.ADMIN_ONLY_SETTING_KEYS |= {"weekly_report_email", "weekly_report_phones"}
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SW_DOW = ["Jumatatu", "Jumanne", "Jumatano", "Alhamisi", "Ijumaa", "Jumamosi", "Jumapili"]


def _work():
    return {int(x) for x in (core.setting("work_days") or "0,1,2,3,4").split(",") if x.strip().isdigit()}


def _excused(start, end):
    out = set()
    for h in pro.EXCUSED_HOOKS:
        try:
            out |= set(h(start, end))
        except Exception:
            pass
    return out


def _holidays(start, end):
    try:
        from app import plus_hr
        return set(plus_hr.holiday_set(start, end))
    except Exception:
        return set()


def _people(roles=None, group=""):
    sql, args = "SELECT id,name,person_code,role,group_name,created_at,guardian_phone,phone FROM people WHERE active=1 AND COALESCE(kind,'')<>'visitor'", []
    if roles:
        sql += " AND role IN (%s)" % ",".join("?" * len(roles))
        args += roles
    if group:
        sql += " AND group_name=?"
        args.append(group)
    with core.db() as c:
        return [dict(r) for r in c.execute(sql + " ORDER BY group_name, name", args)]


def _att(start, end):
    with core.db() as c:
        return {(r[0], r[1]): (r[2], r[3]) for r in c.execute("SELECT person_id, day, check_in, late FROM attendance WHERE day BETWEEN ? AND ?", (start, end))}


def _days(d0, d1):
    out, d = [], d0
    while d <= d1:
        out.append(d)
        d += timedelta(days=1)
    return out


def risk_list(days=28, roles=None, group="", today=None):
    today = today or date.today()
    if roles is None:
        roles = [r.strip() for r in (core.setting("risk_roles") or "").split(",") if r.strip()]
    d0 = today - timedelta(days=days - 1)
    s0, s1 = d0.isoformat(), today.isoformat()
    work, hol = _work(), _holidays(s0, s1)
    exc, att = _excused(s0, s1), _att(s0, s1)
    cal = [d for d in _days(d0, today) if d.weekday() in work and d.isoformat() not in hol]
    half = today - timedelta(days=days // 2)
    out = []
    for p in _people(roles, group):
        since = (p["created_at"] or "0000")[:10]
        exp = [d for d in cal if d.isoformat() >= since and (p["id"], d.isoformat()) not in exc]
        if len(exp) < 5:
            continue
        pres = [d for d in exp if (p["id"], d.isoformat()) in att]
        late = sum(1 for d in pres if att[(p["id"], d.isoformat())][1])
        rate = len(pres) / len(exp)
        consec = 0
        for d in reversed(exp):
            if d == today and (p["id"], d.isoformat()) not in att and datetime.now().hour < 12:
                continue          # today's morning is not over yet
            if (p["id"], d.isoformat()) in att:
                break
            consec += 1
        e1, e2 = [d for d in exp if d < half], [d for d in exp if d >= half]
        r1 = sum(1 for d in e1 if (p["id"], d.isoformat()) in att) / len(e1) if e1 else rate
        r2 = sum(1 for d in e2 if (p["id"], d.isoformat()) in att) / len(e2) if e2 else rate
        absent_dow = defaultdict(int)
        for d in exp:
            if (p["id"], d.isoformat()) not in att:
                absent_dow[d.weekday()] += 1
        score = (1 - rate) * 55 + min(consec, 6) * 7 + max(0.0, r1 - r2) * 35 + (late / max(1, len(pres))) * 10
        reasons, sw = [], []
        if consec >= 2:
            reasons.append(f"absent {consec} school/work days in a row")
            sw.append(f"hayupo siku {consec} mfululizo")
        if rate < 0.9:
            reasons.append(f"attendance {round(rate * 100)}% in the last {days} days")
            sw.append(f"mahudhurio {round(rate * 100)}% siku {days} zilizopita")
        if r1 - r2 >= 0.15:
            reasons.append(f"dropping: {round(r1 * 100)}% → {round(r2 * 100)}%")
            sw.append(f"yanashuka: {round(r1 * 100)}% → {round(r2 * 100)}%")
        if absent_dow:
            dmax = max(absent_dow, key=absent_dow.get)
            if absent_dow[dmax] >= 3 and absent_dow[dmax] >= 0.5 * (len(exp) - len(pres)):
                reasons.append(f"often away on {DOW[dmax]}s")
                sw.append(f"mara nyingi hayupo {SW_DOW[dmax]}")
        if pres and late / len(pres) >= 0.4:
            reasons.append(f"late {late} of {len(pres)} days")
            sw.append(f"amechelewa siku {late} kati ya {len(pres)}")
        level = "high" if score >= 40 else "medium" if score >= 22 else "low"
        if level != "low":
            out.append({"id": p["id"], "name": p["name"], "person_code": p["person_code"], "group_name": p["group_name"], "role": p["role"],
                        "rate": round(rate * 100), "consecutive": consec, "trend": round((r2 - r1) * 100), "late": late,
                        "score": round(score), "level": level, "reasons": reasons, "reasons_sw": sw})
    out.sort(key=lambda r: -r["score"])
    return out


def overview(weeks=12):
    today = date.today()
    d0 = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    s0, s1 = d0.isoformat(), today.isoformat()
    work, hol = _work(), _holidays(s0, s1)
    exc, att = _excused(s0, s1), _att(s0, s1)
    people = _people()
    wk = defaultdict(lambda: [0, 0, 0])            # expected, present, late
    dow = defaultdict(lambda: [0, 0])
    grp = defaultdict(lambda: [0, 0, 0])
    arrivals = defaultdict(int)
    for d in _days(d0, today):
        ds = d.isoformat()
        if d.weekday() not in work or ds in hol:
            continue
        monday = (d - timedelta(days=d.weekday())).isoformat()
        for p in people:
            if (p["created_at"] or "0000")[:10] > ds or (p["id"], ds) in exc:
                continue
            a = att.get((p["id"], ds))
            g = p["group_name"] or "(no group)"
            wk[monday][0] += 1
            dow[d.weekday()][0] += 1
            if d >= today - timedelta(days=27):
                grp[g][0] += 1
            if a:
                wk[monday][1] += 1
                wk[monday][2] += 1 if a[1] else 0
                dow[d.weekday()][1] += 1
                if d >= today - timedelta(days=27):
                    grp[g][1] += 1
                    grp[g][2] += 1 if a[1] else 0
                    if a[0]:
                        arrivals[a[0][11:15] + "0"] += 1
    pct = lambda a, b: round(100 * a / b, 1) if b else None
    weeks_out = [{"week": k, "rate": pct(v[1], v[0]), "punctuality": pct(v[1] - v[2], v[1]), "expected": v[0]} for k, v in sorted(wk.items())]
    groups = sorted([{"group": k, "rate": pct(v[1], v[0]), "late_pct": pct(v[2], v[1]), "expected": v[0]} for k, v in grp.items()],
                    key=lambda r: (r["rate"] is None, r["rate"] or 0))
    dow_out = [{"day": DOW[k], "rate": pct(v[1], v[0])} for k, v in sorted(dow.items())]
    rl = risk_list()
    tips = []
    if len(weeks_out) >= 2 and weeks_out[-2]["rate"] is not None and weeks_out[-1]["rate"] is not None:
        diff = weeks_out[-1]["rate"] - weeks_out[-2]["rate"]
        if abs(diff) >= 3:
            tips.append(f"Attendance {'rose' if diff > 0 else 'fell'} {abs(round(diff, 1))} points this week compared with last week.")
    if dow_out:
        worst = min((d for d in dow_out if d["rate"] is not None), key=lambda d: d["rate"], default=None)
        best = max((d for d in dow_out if d["rate"] is not None), key=lambda d: d["rate"], default=None)
        if worst and best and best["rate"] - worst["rate"] >= 4:
            tips.append(f"{worst['day']} is the weakest day ({worst['rate']}% vs {best['rate']}% on {best['day']}).")
    if groups and groups[0]["rate"] is not None and len(groups) > 1:
        tips.append(f"Lowest attendance in the last 4 weeks: {groups[0]['group']} ({groups[0]['rate']}%).")
    hi = sum(1 for r in rl if r["level"] == "high")
    if hi:
        tips.append(f"{hi} {'person needs' if hi == 1 else 'people need'} urgent follow-up (high dropout / absence risk).")
    return {"weeks": weeks_out, "groups": groups, "weekdays": dow_out, "arrivals": sorted(arrivals.items()), "risk": rl[:100],
            "risk_counts": {"high": hi, "medium": sum(1 for r in rl if r["level"] == "medium")}, "tips": tips}


@router.get("/api/insights")
def get_insights(user=Depends(core.current_user)):
    return overview()


@router.get("/api/insights/risk")
def get_risk(group: str = "", days: int = 28, all_roles: bool = False, user=Depends(core.current_user)):
    return risk_list(max(14, min(days, 120)), [] if all_roles else None, group)


# ---------------------------------------------------------------- weekly summary
def weekly_text(short=False):
    o = overview(weeks=3)
    s = core.get_settings()
    w = o["weeks"][-2] if len(o["weeks"]) >= 2 else (o["weeks"][-1] if o["weeks"] else {})
    lines = [f"AuraScan weekly summary - {s.get('org_name')}",
             f"Last week attendance: {w.get('rate', '-')}%, on time: {w.get('punctuality', '-')}%."]
    lines += o["tips"][:3 if short else 10]
    if o["risk"]:
        lines.append("Follow up: " + "; ".join(f"{r['name']} ({r['group_name'] or '-'}): {r['reasons'][0] if r['reasons'] else ''}"
                                             for r in o["risk"][:3 if short else 15]))
    return "\n".join(lines)


def send_weekly():
    s = core.get_settings()
    sent = []
    if s.get("smtp_host") and (s.get("weekly_report_email") or s.get("alert_email_to")):
        try:
            pro.send_email({**s, "alert_email_to": s.get("weekly_report_email") or s.get("alert_email_to")},
                           f"AuraScan weekly summary - {s.get('org_name')}", weekly_text())
            sent.append("email")
        except Exception as e:
            print("[AuraScan] weekly email:", e)
    phones = s.get("weekly_report_phones") or ""
    if phones:
        from app import plus_msg as pm
        body = weekly_text(short=True)[:900]
        for ph in pm.split_phones(phones):
            pm.queue(ph, body, "weekly", "whatsapp" if s.get("wa_provider", "off") != "off" else "sms", None,
                     dedupe=f"weekly{date.today().isoformat()}{ph}")
        sent.append("phones")
    return sent


def _weekly_loop():
    time.sleep(90)
    while True:
        try:
            now = datetime.now()
            s = core.get_settings()
            hh, mm = [int(x) for x in (s.get("weekly_report_time") or "07:00").split(":")[:2]]
            if s.get("weekly_report") == "1" and now.weekday() == 0 and (now.hour, now.minute) >= (hh, mm):
                key = f"weekly_sent_{now.date().isoformat()}"
                with core.db() as c:
                    done = c.execute("SELECT value FROM settings WHERE key='weekly_last_sent'").fetchone()
                if not done or done[0] != key:
                    send_weekly()
                    with core.db() as c:
                        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('weekly_last_sent',?)", (key,))
        except Exception as e:
            print("[AuraScan] weekly summary:", e)
        time.sleep(300)


@router.get("/api/insights/weekly-preview")
def weekly_preview(user=Depends(core.current_user)):
    return {"text": weekly_text(), "short": weekly_text(short=True)}


@router.post("/api/insights/weekly-send")
def weekly_send(user=Depends(core.admin_only)):
    return {"sent": send_weekly()}


core.app.include_router(router)


@core.app.on_event("startup")
def _ins_startup():
    with core.db() as c:
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
    threading.Thread(target=_weekly_loop, daemon=True, name="aurascan-weekly").start()
