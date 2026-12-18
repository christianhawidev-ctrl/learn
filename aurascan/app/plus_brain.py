"""AuraScan 3.3: Organisation Brain.

Shows the whole organisation (school, firm, hospital, church, ...) as ONE living brain:
every person, group, gate, door, camera, device, message channel, routine and system account
is a neuron; every relationship stored in the database is a synapse.  Lobes follow the real brain:

  frontal    = people (roles -> groups -> persons)        "who we are"
  parietal   = places & access (check-points, doors)       "where we move"
  occipital  = vision (cameras, face terminals, tablets)   "what we see"
  temporal   = messages & assistants (SMS, WhatsApp, IG)   "how we talk"
  cerebellum = routines (shifts, lessons, exams)           "timing & rhythm"
  brainstem  = system & security (accounts, keys, SSO)     "vital functions"
  thalamus   = the database core that relays everything

Read-only: it never changes anything.  Live signals (recognitions, passages, terminal punches,
messages) are sent as "pulses" so the brain fires as things happen.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query

from app import main as core

router = APIRouter()
MAX_PEOPLE = 1500          # neurons drawn for people (the rest are counted inside their group)
MAX_SEEN = 700             # live "seen today at" synapses
MAX_MSG = 250              # "messaged in the last 24 h" synapses
MAX_ROUTINE = 220

OK_KINDS = {"granted", "present", "late", "passage", "back_in", "login_success", "signup", "door_open", "arrival", "in", "out"}
BAD_KINDS = {"denied", "spoof", "unknown", "login_failed", "signup_blocked", "door_error", "watchlist"}


def _tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _cols(c, t):
    return {r[1] for r in c.execute(f"PRAGMA table_info({t})")}


def _csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _initials(name):
    return "".join(w[0] for w in (name or "?").split()[:2]).upper() or "?"


def _today():
    return datetime.now().strftime("%Y-%m-%d")


class _G:
    """Small graph builder: nodes are dicts, edges are [a, b, kind]."""

    def __init__(self):
        self.nodes, self.edges, self.ids = [], [], set()

    def node(self, nid, t, lobe, name, parent=None, size=1, **info):
        if nid in self.ids:
            return nid
        self.ids.add(nid)
        n = {"id": nid, "t": t, "l": lobe, "n": str(name or "")[:80], "s": size}
        if parent:
            n["p"] = parent
            self.edges.append([parent, nid, "tree"])
        if info:
            n["i"] = {k: v for k, v in info.items() if v not in (None, "")}
        self.nodes.append(n)
        return nid

    def edge(self, a, b, kind):
        if a in self.ids and b in self.ids and a != b:
            self.edges.append([a, b, kind])


def build(user) -> dict:
    s = core.get_settings()
    hide_names = user.get("role") == "viewer"
    today = _today()
    school = (s.get("org_type") or "school") == "school"
    g = _G()
    stats = {}
    with core.db() as c:
        T = _tables(c)
        org = s.get("org_name") or "My Organisation"
        g.node("core", "core", "core", org, size=10, org_type=s.get("org_type") or "school")

        lobes = [("people", "Students & Staff" if school else "People & Teams"), ("access", "Places & Access"),
                 ("vision", "Vision"), ("comms", "Messages & Assistants"), ("routine", "Routines & Time"),
                 ("system", "System & Security")]
        for lid, lname in lobes:
            g.node("L:" + lid, "lobe", lid, lname, "core", size=7)

        # ---------------- people (frontal lobe) ----------------
        pcols = _cols(c, "people")
        kind_col = "kind" if "kind" in pcols else "''"
        rows = c.execute(f"""SELECT p.id, p.name, p.person_code, COALESCE(NULLIF(p.role,''),'Member') role,
                                    COALESCE(NULLIF(p.group_name,''),'') grp, {kind_col} kind, p.access_allowed,
                                    (SELECT COUNT(*) FROM faces f WHERE f.person_id=p.id) nf,
                                    a.check_in, a.late
                             FROM people p LEFT JOIN attendance a ON a.person_id=p.id AND a.day=?
                             WHERE COALESCE(p.active,1)=1""", (today,)).fetchall()
        total = len(rows)
        present = sum(1 for r in rows if r["check_in"])
        late = sum(1 for r in rows if r["check_in"] and r["late"])
        faces = sum(1 for r in rows if r["nf"])
        # choose which people become neurons: everyone present today first, then a stable sample
        rnd = random.Random(42)
        chosen = [r for r in rows if r["check_in"]]
        rest = [r for r in rows if not r["check_in"]]
        rnd.shuffle(rest)
        chosen = (chosen + rest)[:MAX_PEOPLE]
        chosen_ids = {r["id"] for r in chosen}
        role_count, grp_count = {}, {}
        for r in rows:
            role_count[r["role"]] = role_count.get(r["role"], 0) + 1
            gk = (r["role"], r["grp"])
            grp_count[gk] = grp_count.get(gk, 0) + 1
        for role, n in sorted(role_count.items(), key=lambda x: -x[1]):
            g.node("R:" + role, "role", "people", role, "L:people", size=n, count=n)
        for (role, grp), n in sorted(grp_count.items(), key=lambda x: -x[1]):
            gid = f"G:{role}|{grp}"
            g.node(gid, "group", "people", grp or f"{role} (no group)", "R:" + role, size=n, count=n, role=role)
        for r in chosen:
            g.node(f"P:{r['id']}", "person", "people", _initials(r["name"]) if hide_names else r["name"],
                   f"G:{r['role']}|{r['grp']}", size=1, pid=r["id"], code=None if hide_names else r["person_code"],
                   role=r["role"], group=r["grp"], present=1 if r["check_in"] else 0, late=1 if r["late"] else 0,
                   at=(r["check_in"] or "")[11:16], face=1 if r["nf"] else 0, blocked=0 if r["access_allowed"] else 1)
        stats.update(people=total, present=present, late=late, faces=faces, people_drawn=len(chosen))
        groups_by_name = {}
        for (role, grp) in grp_count:
            if grp:
                groups_by_name.setdefault(grp.lower(), []).append(f"G:{role}|{grp}")

        # ---------------- places & access (parietal) ----------------
        cp_by_name = {}
        if "checkpoints" in T:
            for r in c.execute("SELECT id, name, kind, counts_attendance FROM checkpoints ORDER BY id"):
                nid = g.node(f"C:{r['id']}", "checkpoint", "access", r["name"], "L:access", size=3, kind=r["kind"],
                             attendance=r["counts_attendance"])
                cp_by_name[(r["name"] or "").lower()] = nid
        if "doors" in T:
            for r in c.execute("SELECT id, name, kind, checkpoints, allowed_roles, allowed_groups, hours, enabled, last_result FROM doors"):
                did = g.node(f"D:{r['id']}", "door", "access", r["name"], "L:access", size=2, kind=r["kind"],
                             hours=r["hours"], enabled=r["enabled"], last=r["last_result"])
                for cp in _csv(r["checkpoints"]):
                    g.edge(did, cp_by_name.get(cp.lower()), "wire")
                for role in _csv(r["allowed_roles"]):
                    for k in role_count:
                        if k.lower() == role.lower():
                            g.edge(did, "R:" + k, "access")
                for grp in _csv(r["allowed_groups"]):
                    for gid in groups_by_name.get(grp.lower(), []):
                        g.edge(did, gid, "access")

        # ---------------- vision (occipital) ----------------
        vis_by_name = {}
        if "cameras" in T:
            for r in c.execute("SELECT id, name, checkpoint, enabled FROM cameras"):
                nid = g.node(f"V:{r['id']}", "camera", "vision", r["name"] or f"Camera {r['id']}", "L:vision", size=2,
                             enabled=r["enabled"], checkpoint=r["checkpoint"])
                g.edge(nid, cp_by_name.get((r["checkpoint"] or "").lower()), "wire")
                vis_by_name[(r["name"] or "").lower()] = nid
        if "face_devices" in T:
            for r in c.execute("SELECT id, name, brand, checkpoint, status, enabled, last_seen FROM face_devices"):
                nid = g.node(f"F:{r['id']}", "device", "vision", r["name"] or f"Terminal {r['id']}", "L:vision", size=2,
                             brand=r["brand"], status=r["status"], enabled=r["enabled"], last_seen=r["last_seen"])
                g.edge(nid, cp_by_name.get((r["checkpoint"] or "").lower()), "wire")
                vis_by_name[(r["name"] or "").lower()] = nid
        if "kiosks" in T:
            for r in c.execute("SELECT id, name, checkpoint, enabled, last_seen FROM kiosks"):
                nid = g.node(f"K:{r['id']}", "kiosk", "vision", r["name"] or f"Tablet {r['id']}", "L:vision", size=2,
                             enabled=r["enabled"], last_seen=r["last_seen"])
                g.edge(nid, cp_by_name.get((r["checkpoint"] or "").lower()), "wire")
        g.node("V:browser", "camera", "vision", "Built-in scanner", "L:vision", size=2, note="Browser camera / Live Recognition")

        # live wiremesh: who was seen at which check-point today
        seen = 0
        if "passages" in T:
            for r in c.execute("""SELECT person_id, checkpoint, MAX(ts) ts FROM passages WHERE ts>=? AND person_id IS NOT NULL
                                  GROUP BY person_id, checkpoint ORDER BY ts DESC LIMIT ?""", (today, MAX_SEEN)):
                a = cp_by_name.get((r["checkpoint"] or "").lower())
                if a and r["person_id"] in chosen_ids:
                    g.edge(f"P:{r['person_id']}", a, "seen"); seen += 1
        for r in c.execute("SELECT person_id, camera FROM attendance WHERE day=? AND check_in IS NOT NULL LIMIT ?", (today, MAX_SEEN)):
            if seen >= MAX_SEEN:
                break
            a = cp_by_name.get((r["camera"] or "").lower()) or vis_by_name.get((r["camera"] or "").lower())
            if a and r["person_id"] in chosen_ids:
                g.edge(f"P:{r['person_id']}", a, "seen"); seen += 1

        # ---------------- messages & assistants (temporal) ----------------
        since7 = (datetime.now() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        since1 = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S")
        ch_count = {}
        if "messages" in T:
            for r in c.execute("SELECT channel, COUNT(*) n FROM messages WHERE ts>=? GROUP BY channel", (since7,)):
                ch_count[(r["channel"] or "sms").lower()] = r["n"]
        names = {"sms": "SMS", "whatsapp": "WhatsApp", "email": "E-mail", "instagram": "Instagram DMs"}
        for ch in ("sms", "whatsapp", "email"):
            g.node("M:" + ch, "channel", "comms", names[ch], "L:comms", size=2 + min(ch_count.get(ch, 0), 500) / 60,
                   sent_7d=ch_count.get(ch, 0))
        ig_contacts = ig_linked = 0
        if "ig_contacts" in T:
            ig_contacts = c.execute("SELECT COUNT(*) FROM ig_contacts").fetchone()[0]
            ig_linked = c.execute("SELECT COUNT(*) FROM ig_contacts WHERE phone<>''").fetchone()[0]
        g.node("M:instagram", "channel", "comms", names["instagram"], "L:comms", size=2 + min(ig_contacts, 300) / 40,
               connected=1 if s.get("ig_user_id") else 0, conversations=ig_contacts, linked=ig_linked,
               sent_7d=ch_count.get("instagram", 0))
        asked = 0
        if "assistant_log" in T:
            asked = c.execute("SELECT COUNT(*) FROM assistant_log WHERE ts>=?", (since7,)).fetchone()[0]
        g.node("M:assistant", "assistant", "comms", "Assistant (EN / SW)", "L:comms", size=3, questions_7d=asked,
               on=s.get("assistant_on"))
        g.edge("M:assistant", "M:whatsapp", "wire"); g.edge("M:assistant", "M:sms", "wire"); g.edge("M:assistant", "M:instagram", "wire")
        msg_edges = 0
        if "messages" in T:
            for r in c.execute("""SELECT person_id, channel, MAX(ts) ts FROM messages WHERE ts>=? AND person_id IS NOT NULL
                                  GROUP BY person_id, channel ORDER BY ts DESC LIMIT ?""", (since1, MAX_MSG)):
                if r["person_id"] in chosen_ids:
                    g.edge(f"P:{r['person_id']}", "M:" + (r["channel"] or "sms").lower(), "msg"); msg_edges += 1
        stats["messages_7d"] = sum(ch_count.values())

        # ---------------- routines (cerebellum) ----------------
        nr = 0
        if "shifts" in T:
            for r in c.execute("SELECT id, name, start, end FROM shifts"):
                g.node(f"S:{r['id']}", "shift", "routine", r["name"], "L:routine", size=3, time=f"{r['start']}-{r['end']}")
            for r in c.execute("SELECT shift_id, target_type, target FROM shift_assign"):
                sid, tt, tg = f"S:{r['shift_id']}", (r["target_type"] or "").lower(), r["target"] or ""
                if tt == "person":
                    g.edge(sid, f"P:{tg}", "routine")
                elif tt == "role":
                    g.edge(sid, "R:" + tg, "routine")
                else:
                    for gid in groups_by_name.get(tg.lower(), []):
                        g.edge(sid, gid, "routine")
        if "lessons" in T:
            for r in c.execute("SELECT id, group_name, subject, teacher, checkpoint, weekday, start FROM lessons LIMIT ?", (MAX_ROUTINE,)):
                lid = g.node(f"LS:{r['id']}", "lesson", "routine", f"{r['subject']} · {r['group_name']}", "L:routine", size=1.5,
                             teacher=r["teacher"], room=r["checkpoint"], time=r["start"])
                for gid in groups_by_name.get((r["group_name"] or "").lower(), []):
                    g.edge(lid, gid, "routine")
                g.edge(lid, cp_by_name.get((r["checkpoint"] or "").lower()), "wire")
                nr += 1
        if "exams" in T:
            for r in c.execute("SELECT id, name, day, checkpoint, groups FROM exams ORDER BY day DESC LIMIT 40"):
                eid = g.node(f"E:{r['id']}", "exam", "routine", r["name"], "L:routine", size=2, day=r["day"], room=r["checkpoint"])
                for grp in _csv(r["groups"]):
                    for gid in groups_by_name.get(grp.lower(), []):
                        g.edge(eid, gid, "routine")
                g.edge(eid, cp_by_name.get((r["checkpoint"] or "").lower()), "wire")
        # family / host links between people
        if "pickup_auth" in T:
            for r in c.execute("SELECT child_id, adult_id FROM pickup_auth WHERE adult_id IS NOT NULL LIMIT 600"):
                g.edge(f"P:{r['child_id']}", f"P:{r['adult_id']}", "family")
        if "visits" in T:
            for r in c.execute("SELECT person_id, host_id FROM visits WHERE expected_day=? AND host_id IS NOT NULL", (today,)):
                g.edge(f"P:{r['person_id']}", f"P:{r['host_id']}", "family")

        # ---------------- system & security (brainstem) ----------------
        for r in c.execute("SELECT id, username, role FROM users ORDER BY id LIMIT 60"):
            g.node(f"U:{r['id']}", "account", "system", r["username"], "L:system", size=2, role=r["role"])
        keys = c.execute("SELECT COUNT(*) FROM api_keys WHERE active=1").fetchone()[0] if "api_keys" in T else 0
        g.node("Y:keys", "integration", "system", "Connected systems (API keys)", "L:system", size=2 + min(keys, 20) / 4, active=keys)
        if "oidc_clients" in T:
            for r in c.execute("SELECT id, name FROM oidc_clients WHERE active=1 LIMIT 30"):
                g.node(f"O:{r['id']}", "integration", "system", r["name"] or "SSO app", "Y:keys", size=1.5, kind="Face sign-in (SSO)")
        g.node("Y:licence", "licence", "system", "Licence", "L:system", size=2.5, plan=s.get("license_plan") or "")
        g.node("Y:backup", "backup", "system", "Backups & Cloud", "L:system", size=2,
               cloud=1 if s.get("cloud_url") or s.get("cloud_site_key") else 0)

        events_today = c.execute("SELECT COUNT(*) FROM events WHERE ts>=?", (today,)).fetchone()[0]
        if "passages" in T:
            events_today += c.execute("SELECT COUNT(*) FROM passages WHERE ts>=?", (today,)).fetchone()[0]
        if "device_punches" in T:
            events_today += c.execute("SELECT COUNT(*) FROM device_punches WHERE ts>=?", (today,)).fetchone()[0]

    stats.update(neurons=len(g.nodes), synapses=len(g.edges), signals_today=events_today, seen_links=seen, msg_links=msg_edges)
    return {"org": org, "school": school, "generated": core.now_iso(), "hide_names": hide_names,
            "nodes": g.nodes, "edges": g.edges, "stats": stats, "cursor": _cursor()}


# ---------------------------------------------------------------- live pulses
def _cursor():
    cur = {}
    with core.db() as c:
        T = _tables(c)
        for k, t in (("e", "events"), ("p", "passages"), ("d", "device_punches"), ("m", "messages")):
            cur[k] = (c.execute(f"SELECT COALESCE(MAX(id),0) FROM {t}").fetchone()[0] if t in T else 0)
    return cur


def _kind(t):
    t = (t or "").lower()
    return "ok" if t in OK_KINDS else "bad" if t in BAD_KINDS else "info"


def pulses(user, e=0, p=0, d=0, m=0, replay=0) -> dict:
    hide = user.get("role") == "viewer"
    out = []
    with core.db() as c:
        T = _tables(c)
        cps = {(r[1] or "").lower(): f"C:{r[0]}" for r in c.execute("SELECT id,name FROM checkpoints")} if "checkpoints" in T else {}
        cams = {(r[1] or "").lower(): f"V:{r[0]}" for r in c.execute("SELECT id,name FROM cameras")} if "cameras" in T else {}

        def where(name):
            k = (name or "").lower()
            return cps.get(k) or cams.get(k) or "V:browser"

        def nm(name):
            return _initials(name) if hide else (name or "Unknown face")

        if replay:   # first open: replay the latest signals so the brain is alive at once
            cur = _cursor()
            e, p, d, m = (max(0, cur["e"] - replay), max(0, cur["p"] - replay // 2),
                          max(0, cur["d"] - replay // 2), max(0, cur["m"] - replay // 4))
        for r in c.execute("SELECT id, person_id, name, type, camera, ts FROM events WHERE id>? ORDER BY id LIMIT 60", (e,)):
            e = r["id"]
            out.append({"k": _kind(r["type"]), "type": r["type"], "person": r["person_id"], "at": where(r["camera"]), "ref": f"EV:{r['id']}",
                        "name": nm(r["name"]), "place": r["camera"] or "", "ts": (r["ts"] or "")[11:16]})
        if "passages" in T:
            for r in c.execute("SELECT id, person_id, name, checkpoint, action, ts FROM passages WHERE id>? ORDER BY id LIMIT 60", (p,)):
                p = r["id"]
                out.append({"k": "ok" if (r["action"] or "") != "denied" else "bad", "type": r["action"] or "passage", "ref": f"PS:{r['id']}",
                            "person": r["person_id"], "at": cps.get((r["checkpoint"] or "").lower(), "L:access"),
                            "name": nm(r["name"]), "place": r["checkpoint"] or "", "ts": (r["ts"] or "")[11:16]})
        if "device_punches" in T:
            for r in c.execute("SELECT id, device_id, person_id, name, result, ts FROM device_punches WHERE id>? ORDER BY id LIMIT 60", (d,)):
                d = r["id"]
                out.append({"k": "bad" if (r["result"] or "").lower() in ("denied", "unknown", "fail") else "ok",
                            "type": "terminal", "person": r["person_id"], "at": f"F:{r['device_id']}", "ref": f"DP:{r['id']}",
                            "name": nm(r["name"]), "place": "Face terminal", "ts": (r["ts"] or "")[11:16]})
        if "messages" in T:
            for r in c.execute("SELECT id, person_id, channel, kind, ts FROM messages WHERE id>? ORDER BY id LIMIT 60", (m,)):
                m = r["id"]
                out.append({"k": "msg", "type": r["kind"] or "message", "person": r["person_id"], "ref": f"MSG:{r['id']}",
                            "at": "M:" + (r["channel"] or "sms").lower(), "name": "", "place": (r["channel"] or "sms").upper(),
                            "ts": (r["ts"] or "")[11:16]})
    return {"cursor": {"e": e, "p": p, "d": d, "m": m}, "pulses": out[-120:]}


# ---------------------------------------------------------------- 3D brain (company-brain-3d tree)
COLOR = {"people": "#a78bfa", "access": "#fbbf24", "vision": "#22d3ee", "comms": "#f472b6", "routine": "#34d399", "system": "#60a5fa"}
REGION = {"people": "frontal", "access": "parietal", "vision": "occipital", "comms": "temporal", "routine": "stem"}
PAGE = {"person": "people", "group": "people", "role": "people", "checkpoint": "cameras", "camera": "cameras", "door": "doors",
        "device": "devices", "kiosk": "devices", "channel": "messages", "assistant": "assistant", "shift": "hr", "lesson": "school",
        "exam": "school", "account": "settings", "integration": "developers", "licence": "licence", "backup": "system"}
MAX_SIB = 9


def _n(nid, title, desc="", value=None, children=None, **extra):
    d = {"id": nid, "title": str(title or "?")[:60]}
    if desc:
        d["description"] = desc[:160]
    if value not in (None, ""):
        d["value"] = str(value)
    if children:
        d["children"] = children
    d.update({k: v for k, v in extra.items() if v not in (None, "")})
    return d


def _bucket(items, pid, max_n=MAX_SIB, smart=False):
    """Keep every level readable (the 3D brain wants <= 9 siblings): group long lists into A-F style ranges.
    smart=True first tries natural families such as "Form 1 E/N/S/W" -> "Form 1"."""
    if len(items) <= max_n:
        return items
    if smart:
        fam = {}
        for it in items:
            w = it["title"].split()
            fam.setdefault(" ".join(w[:-1]) if len(w) > 1 else it["title"], []).append(it)
        if 2 <= len(fam) <= max_n and any(len(v) > 1 for v in fam.values()):
            out = []
            for i, (k, v) in enumerate(sorted(fam.items())):
                if len(v) == 1:
                    out.append(v[0])
                else:
                    total = sum(int(x["value"].split()[0]) if str(x.get("value", "")).split()[:1] and str(x["value"]).split()[0].isdigit() else 0 for x in v)
                    out.append(_n(f"{pid}^{i}", k, f"{len(v)} groups" + (f" · {total} people" if total else ""),
                                  f"{total} people" if total else len(v), _bucket(v, f"{pid}^{i}", max_n)))
            return out
    items = sorted(items, key=lambda x: x["title"].lower())
    nb = -(-len(items) // max_n)                    # how many buckets
    k = -(-len(items) // nb)                        # how many per bucket
    out = []
    for bi in range(0, len(items), k):
        part = items[bi:bi + k]
        a, b = part[0]["title"], part[-1]["title"]
        la, lb = a[:1].upper(), b[:1].upper()
        title = (f"{la}–{lb}" if la != lb else f"{a[:14]} – {b[:14]}") if len(part) > 1 else a
        out.append(_n(f"{pid}~{bi // k}", title, f"{len(part)} items", len(part), part))
    return _bucket(out, pid + "~", max_n)


def _msg_leaves(user, per=12):
    """Latest messages per channel for the 3D brain (bodies only for admins / operators)."""
    out = {}
    try:
        from app import plus_powers as PW
        res = PW.messages(user, 80)
    except Exception:
        return out
    names = {"sms": "M:sms", "whatsapp": "M:whatsapp", "email": "M:email", "instagram": "M:instagram", "assistant": "M:assistant"}
    for m in res["messages"]:
        k = names.get(m["channel"])
        if not k or len(out.get(k, [])) >= per:
            continue
        who = (m.get("about") or {}).get("name") or m.get("to") or ""
        title = (("← " if m["dir"] == "in" else "→ ") + (who or "message"))[:60]
        out.setdefault(k, []).append({"ref": m["ref"], "title": title, "t": m["t"],
                                      "desc": f"{m['day']} {m['t']} · " + (m["preview"] or "")})
    return out


def tree(user) -> dict:
    g = build(user)
    nodes, by = g["nodes"], {}
    for n in g["nodes"]:
        by[n["id"]] = n
    kids = {}
    for n in nodes:
        if n.get("p"):
            kids.setdefault(n["p"], []).append(n)
    seen_at = {}
    for a, b, k in g["edges"]:
        if k == "seen":
            seen_at[b] = seen_at.get(b, 0) + 1
    st = g["stats"]
    hide = g["hide_names"]
    msg_leaves = _msg_leaves(user)

    def person(n, pre):
        i = n.get("i", {})
        if i.get("present"):
            desc = f"{i.get('role', '')} · {i.get('group') or 'no group'} · in at {i.get('at', '')}" + (" (late)" if i.get("late") else "")
        else:
            desc = f"{i.get('role', '')} · {i.get('group') or 'no group'} · not seen today"
        if i.get("blocked"):
            desc += " · access blocked"
        return _n(pre + n["id"], n["n"], desc, i.get("at") if i.get("present") else "—", page="people",
                  q=None if hide else (i.get("code") or n["n"]), ref=n["id"])

    def people_of(group_node, pre, only=None):
        ps = [p for p in kids.get(group_node["id"], []) if p["t"] == "person"]
        if only == "in":
            ps = [p for p in ps if p.get("i", {}).get("present")]
        elif only == "late":
            ps = [p for p in ps if p.get("i", {}).get("late")]
        elif only == "out":
            ps = [p for p in ps if not p.get("i", {}).get("present")]
        return sorted((person(p, pre) for p in ps), key=lambda x: x["title"].lower())

    def group(gn, pre, only=None):
        i = gn.get("i", {})
        ps = people_of(gn, pre, only)
        if only is None:
            pin = [p for p in ps if p.get("value") not in ("—", None)]
            pout = [p for p in ps if p.get("value") == "—"]
            gid = pre + gn["id"]
            ch = []
            if pin:
                ch.append(_n(gid + ":in", "In today", f"{len(pin)} seen today", len(pin), _bucket(pin, gid + ":in", 12)))
            if pout:
                ch.append(_n(gid + ":out", "Not in yet", f"{len(pout)} not seen today", len(pout), _bucket(pout, gid + ":out", 12)))
            drawn = len(ps)
            more = (i.get("count") or drawn) - drawn
            return _n(gid, gn["n"], f"{i.get('count', drawn)} people" + (f" ({more} more not drawn)" if more > 0 else ""),
                      f"{i.get('count', drawn)} people", ch or None, page="people")
        if not ps:
            return None
        return _n(pre + gn["id"], gn["n"], f"{len(ps)} people", len(ps), _bucket(ps, pre + gn["id"], 12), page="people")

    def leaf(n, pre):
        i = n.get("i", {})
        t = n["t"]
        bits = []
        if t == "checkpoint":
            bits = [i.get("kind") or "place", f"{seen_at.get(n['id'], 0)} people seen here today"]
            val = seen_at.get(n["id"], 0)
        elif t in ("camera", "device", "kiosk"):
            bits = [{"camera": "Camera", "device": "Face terminal", "kiosk": "Gate tablet"}[t], i.get("brand"), i.get("status"),
                    i.get("checkpoint"), i.get("note")]
            val = "on" if i.get("enabled", 1) else "off"
        elif t == "door":
            bits = [i.get("kind") or "door", f"hours {i['hours']}" if i.get("hours") else "", f"last: {i['last']}" if i.get("last") else ""]
            val = "on" if i.get("enabled", 1) else "off"
        elif t == "channel":
            bits = [f"{i.get('sent_7d', 0)} sent in 7 days"] + ([f"{i.get('conversations', 0)} conversations"] if "conversations" in i else [])
            val = i.get("sent_7d", 0)
        elif t == "assistant":
            bits = [f"{i.get('questions_7d', 0)} questions in 7 days", "English & Kiswahili"]
            val = i.get("questions_7d", 0)
        elif t == "shift":
            bits = ["Work shift", i.get("time")]
            val = i.get("time")
        elif t == "lesson":
            bits = [i.get("teacher"), i.get("room"), i.get("time")]
            val = i.get("time")
        elif t == "exam":
            bits = ["Exam", i.get("day"), i.get("room")]
            val = i.get("day")
        elif t == "account":
            bits = [f"AuraScan sign-in · {i.get('role', '')}"]
            val = i.get("role")
        elif t == "integration":
            bits = [i.get("kind") or "Systems linked to AuraScan", f"{i['active']} active keys" if "active" in i else ""]
            val = i.get("active")
        elif t == "licence":
            bits = ["Your AuraScan licence", i.get("plan")]
            val = i.get("plan") or "—"
        elif t == "backup":
            bits = ["Backups and cloud copy", "cloud on" if i.get("cloud") else "local backups"]
            val = "cloud" if i.get("cloud") else "local"
        else:
            val = None
        ch = [leaf(c, pre) for c in kids.get(n["id"], []) if c["t"] != "person"]
        if t in ("channel", "assistant"):      # 3.5: the latest messages become neurons you can tap and read
            ch += [_n(pre + m["ref"], m["title"], m["desc"], m["t"], ref=m["ref"]) for m in msg_leaves.get(n["id"], [])]
        return _n(pre + n["id"], n["n"], " · ".join(str(b) for b in bits if b), val, _bucket(ch, pre + n["id"]) if ch else None,
                  page=PAGE.get(t), ref=n["id"])

    # ---- lens 1: the whole organisation, one region per brain lobe
    regions = []
    for lobe in ("people", "access", "vision", "comms", "routine", "system"):
        L = by.get("L:" + lobe)
        if not L:
            continue
        pre = "o:"
        if lobe == "people":
            roles = []
            for r in kids.get(L["id"], []):
                gs = [group(gn, pre) for gn in kids.get(r["id"], []) if gn["t"] == "group"]
                gs = [x for x in gs if x]
                cnt = r.get("i", {}).get("count", 0)
                roles.append(_n(pre + r["id"], r["n"], f"{cnt} {r['n'].lower()} in {len(gs)} groups", f"{cnt}", _bucket(gs, pre + r["id"], smart=True), page="people"))
            ch = _bucket(roles, pre + L["id"])
            desc = f"{st.get('people', 0)} people · {st.get('present', 0)} in today · {st.get('late', 0)} late"
            val = f"{st.get('people', 0)} people"
        else:
            ch = _bucket([leaf(c, pre) for c in kids.get(L["id"], [])], pre + L["id"], smart=True)
            desc = {"access": "Gates, check-points and doors: where people move",
                    "vision": "Cameras, face terminals and gate tablets: what AuraScan sees",
                    "comms": "SMS, WhatsApp, e-mail, Instagram and the assistant: how AuraScan talks",
                    "routine": "Shifts, lessons and exams: the rhythm of the day",
                    "system": "Sign-in accounts, connected systems, licence and backups"}[lobe]
            val = len(ch)
        regions.append(_n(pre + L["id"], L["n"], desc, val, ch or None, color=COLOR[lobe], region=REGION.get(lobe), page=None))

    # ---- lens 2: today
    pre = "t:"
    roles_in, roles_late, roles_out = [], [], []
    for r in kids.get("L:people", []):
        for bucket_list, only in ((roles_in, "in"), (roles_late, "late"), (roles_out, "out")):
            gs = [group(gn, pre + only + ":", only) for gn in kids.get(r["id"], []) if gn["t"] == "group"]
            gs = [x for x in gs if x]
            if gs:
                n_people = sum(int(x["value"]) for x in gs)
                bucket_list.append(_n(f"{pre}{only}:{r['id']}", r["n"], f"{n_people} {r['n'].lower()}", n_people, _bucket(gs, f"{pre}{only}:{r['id']}", smart=True)))
    places = sorted([leaf(by[c], pre) for c in seen_at if c in by and by[c]["t"] in ("checkpoint", "camera", "device", "kiosk")],
                    key=lambda x: -(x.get("value") if isinstance(x.get("value"), int) else 0))
    msgs = [leaf(c, pre + "m:") for c in kids.get("L:comms", []) if c["t"] == "channel"]
    today = [
        _n(pre + "in", "In today", f"{st.get('present', 0)} of {st.get('people', 0)} people are in", st.get("present", 0),
           _bucket(roles_in, pre + "in") or None, color="#34d399", region="frontal", page="attendance"),
        _n(pre + "late", "Late", f"{st.get('late', 0)} came in late", st.get("late", 0), _bucket(roles_late, pre + "late") or None,
           color="#fbbf24", region="parietal", page="attendance"),
        _n(pre + "out", "Not in yet", f"{max(0, st.get('people', 0) - st.get('present', 0))} not seen today",
           max(0, st.get("people", 0) - st.get("present", 0)), _bucket(roles_out, pre + "out") or None, color="#94a3b8", region="temporal",
           page="attendance"),
        _n(pre + "where", "Where people were seen", f"{st.get('seen_links', 0)} sightings at {len(places)} places today", len(places),
           _bucket(places, pre + "where") or None, color="#22d3ee", region="occipital", page="cameras"),
        _n(pre + "talk", "Messages", f"{st.get('messages_7d', 0)} messages in the last 7 days", st.get("messages_7d", 0),
           _bucket(msgs, pre + "talk") or None, color="#f472b6", region="stem", page="messages"),
    ]
    return {"version": 1, "title": g["org"],
            "description": f"{st.get('neurons', 0)} neurons · {st.get('synapses', 0)} synapses",
            "children": [_n("lens:org", "Whole organisation", "Every part of your organisation, one brain region each", None, regions),
                         _n("lens:today", "Today", "Who is in, who is late and where people were seen today", None, today)],
            "stats": st, "hide_names": hide, "generated": g["generated"]}


@router.get("/api/brain")
def brain(user=Depends(core.current_user)):
    return build(user)


@router.get("/api/brain/tree")
def brain_tree(user=Depends(core.current_user)):
    return tree(user)


@router.get("/api/brain/pulse")
def brain_pulse(e: int = Query(0), p: int = Query(0), d: int = Query(0), m: int = Query(0), replay: int = Query(0, ge=0, le=40),
                user=Depends(core.current_user)):
    return pulses(user, e, p, d, m, replay)


core.app.include_router(router)
