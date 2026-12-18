"""AuraScan Trust pack (Kenya Data Protection Act 2019 helpers).

* Face data encrypted at rest (AES-256-GCM): face embeddings in the database, face photos and
  snapshots on disk. The key is kept OUTSIDE the data folder (so a copied / pushed data folder is
  useless without it) and can be downloaded as a recovery key.
* Consent: status per person, printable bilingual consent forms, optional "no face scan without
  consent", withdrawal deletes the face data but keeps attendance records.
* Retention: automatic deletion after the periods the organisation chooses (all OFF by default:
  nothing is ever deleted unless the owner turns it on).
* DPA checklist, pre-filled DPIA document and per-person data export (subject access requests).
"""
import base64
import hashlib
import io
import json
import os
import secrets
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app import main as core
from app import pro

router = APIRouter()
MAGIC = b"AV1\x00"

core.DEFAULT_SETTINGS.update({
    "vault_on": "0",                 # encrypt NEW face data (existing data: "Encrypt existing" button)
    "vault_key_id": "",              # fingerprint of the key that encrypted the data
    "require_consent": "0",          # 1 = no face scan unless consent is recorded
    "retain_events_days": "0",       # 0 = keep forever
    "retain_snapshots_days": "0",
    "retain_leaver_faces_days": "0", # delete face data of people inactive this long
    "retain_visitor_days": "0",      # delete visitor records (and faces) this long after the visit
    "dpo_name": "", "dpo_contact": "", "odpc_reg_no": "",
})
core.ADMIN_ONLY_SETTING_KEYS |= {"vault_on", "require_consent", "retain_events_days", "retain_snapshots_days",
                                 "retain_leaver_faces_days", "retain_visitor_days"}


# =============================================================================
# Vault
# =============================================================================
def key_dir() -> Path:
    d = os.environ.get("AURASCAN_KEY_DIR")
    if d:
        return Path(d)
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / ("AuraScan" if os.environ.get("APPDATA") else ".aurascan")


def _install_id() -> str:
    with core.db() as c:
        r = c.execute("SELECT value FROM settings WHERE key='secret'").fetchone()
    return hashlib.sha256(((r[0] if r else "") + "|vault").encode()).hexdigest()[:16]


def key_path() -> Path:
    return key_dir() / f"vault-{_install_id()}.key"


def _fp(key: bytes) -> str:
    return hashlib.sha256(b"aurascan-vault" + key).hexdigest()[:12]


class AesVault:
    def __init__(self):
        self.key = None
        self.load()

    @property
    def enabled(self):
        return bool(self.key) and core.setting("vault_on") == "1"

    def load(self):
        try:
            self._load()
        except Exception:
            self.key, self._aes = None, None

    def _load(self):
        env = os.environ.get("AURASCAN_VAULT_KEY")
        k = None
        if env:
            try:
                k = base64.urlsafe_b64decode(env.strip() + "==")
            except Exception:
                k = None
        else:
            try:
                p = key_path()
                if p.exists():
                    k = base64.urlsafe_b64decode(p.read_text().strip() + "==")
            except Exception:
                k = None
        self.key = k if k and len(k) == 32 else None
        self._aes = AESGCM(self.key) if self.key else None

    def create(self):
        k = AESGCM.generate_key(bit_length=256)
        p = key_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(base64.urlsafe_b64encode(k).decode())
        try:
            os.chmod(p, 0o600)
        except Exception:
            pass
        self.load()
        return k

    def seal(self, b: bytes) -> bytes:
        if not b or not self.enabled or b.startswith(MAGIC):
            return b
        n = secrets.token_bytes(12)
        return MAGIC + n + self._aes.encrypt(n, b, MAGIC)

    def open(self, b: bytes) -> bytes:
        if not b or not b.startswith(MAGIC):
            return b
        if not self._aes:
            raise ValueError("encryption key missing")
        return self._aes.decrypt(b[4:16], b[16:], MAGIC)

    def seal_force(self, b: bytes) -> bytes:
        if not b or b.startswith(MAGIC):
            return b
        n = secrets.token_bytes(12)
        return MAGIC + n + self._aes.encrypt(n, b, MAGIC)


VAULT = AesVault()
core.VAULT[0] = VAULT


def _files():
    with core.db() as c:
        faces = [r[0] for r in c.execute("SELECT image_path FROM faces WHERE image_path IS NOT NULL")]
        snaps = [r[0] for r in c.execute("SELECT snapshot FROM events WHERE snapshot IS NOT NULL")]
    return [core.DATA / p for p in faces + snaps if p]


def vault_status():
    with core.db() as c:
        rows = c.execute("SELECT embedding FROM faces").fetchall()
    enc = sum(1 for r in rows if r[0] and bytes(r[0]).startswith(MAGIC))
    files = [p for p in _files() if p.exists()]
    fenc = 0
    for p in files:
        with open(p, "rb") as f:
            fenc += f.read(4) == MAGIC
    return {"on": core.setting("vault_on") == "1", "has_key": bool(VAULT.key), "key_id": _fp(VAULT.key) if VAULT.key else "",
            "data_key_id": core.setting("vault_key_id"), "key_file": str(key_path()) if not os.environ.get("AURASCAN_VAULT_KEY") else "environment variable",
            "faces": len(rows), "faces_encrypted": enc, "files": len(files), "files_encrypted": fenc,
            "unreadable": getattr(core.engine, "unreadable", 0) if core.engine else 0}


_vault_lock = threading.Lock()


def convert_all(encrypt=True):
    """Encrypt (or decrypt) every face embedding, face photo and snapshot already stored."""
    with _vault_lock:
        n = 0
        with core.db() as c:
            for r in c.execute("SELECT id, embedding FROM faces").fetchall():
                b = bytes(r[1] or b"")
                nb = VAULT.seal_force(b) if encrypt else VAULT.open(b)
                if nb != b:
                    c.execute("UPDATE faces SET embedding=? WHERE id=?", (nb, r[0]))
                    n += 1
        for p in _files():
            if not p.exists():
                continue
            b = p.read_bytes()
            nb = VAULT.seal_force(b) if encrypt else VAULT.open(b)
            if nb != b:
                tmp = p.with_suffix(".tmp")
                tmp.write_bytes(nb)
                os.replace(tmp, p)
                n += 1
        core.engine.reload()
        return n


class VaultIn(BaseModel):
    action: str            # enable | disable | import
    key: str = ""


@router.get("/api/trust/vault")
def get_vault(user=Depends(core.admin_only)):
    return vault_status()


@router.post("/api/trust/vault")
def set_vault(b: VaultIn, user=Depends(core.admin_only)):
    if b.action == "import":
        try:
            k = base64.urlsafe_b64decode(b.key.strip().replace("AURASCAN-KEY-", "") + "==")
            assert len(k) == 32
        except Exception:
            raise HTTPException(400, "That is not a valid AuraScan recovery key")
        want = core.setting("vault_key_id")
        if want and _fp(k) != want:
            raise HTTPException(400, "This key does not match the one your face data was encrypted with")
        p = key_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(base64.urlsafe_b64encode(k).decode())
        VAULT.load()
        core.engine.reload()
        pro.audit(user["username"], user["role"], "Imported the encryption recovery key", "")
        return vault_status()
    if b.action == "enable":
        if not VAULT.key:
            VAULT.create()
        with core.db() as c:
            c.execute("UPDATE settings SET value='1' WHERE key='vault_on'")
            c.execute("UPDATE settings SET value=? WHERE key='vault_key_id'", (_fp(VAULT.key),))
        n = convert_all(True)
        pro.audit(user["username"], user["role"], "Turned on face data encryption", f"{n} items encrypted")
        return {**vault_status(), "converted": n}
    if b.action == "disable":
        if not VAULT.key:
            raise HTTPException(400, "The encryption key is missing on this computer: import the recovery key first")
        n = convert_all(False)
        with core.db() as c:
            c.execute("UPDATE settings SET value='0' WHERE key='vault_on'")
        pro.audit(user["username"], user["role"], "Turned off face data encryption", f"{n} items decrypted")
        return {**vault_status(), "converted": n}
    raise HTTPException(400, "Unknown action")


@router.get("/api/trust/recovery-key")
def recovery_key(user=Depends(core.admin_only)):
    if not VAULT.key:
        raise HTTPException(404, "No encryption key yet")
    pro.audit(user["username"], user["role"], "Downloaded the encryption recovery key", "")
    txt = (f"AuraScan encryption RECOVERY KEY\r\nOrganisation: {core.setting('org_name')}\r\nCreated: {core.now_iso()}\r\n\r\n"
           f"AURASCAN-KEY-{base64.urlsafe_b64encode(VAULT.key).decode().rstrip('=')}\r\n\r\n"
           "Keep this safe and private (e.g. printed in the school safe / a password manager).\r\n"
           "Without it, encrypted face data cannot be read on another computer or after re-installing Windows.\r\n"
           "Never store it in the AuraScan folder or on GitHub.\r\n")
    return Response(txt, media_type="text/plain", headers={"Content-Disposition": 'attachment; filename="AuraScan-RECOVERY-KEY.txt"'})


# =============================================================================
# Consent
# =============================================================================
def init_db():
    with core.db() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(people)")]
        for col, typ in (("consent_status", "TEXT DEFAULT ''"), ("consent_at", "TEXT"), ("consent_by", "TEXT"),
                         ("consent_method", "TEXT"), ("inactive_since", "TEXT")):
            if col not in cols:
                c.execute(f"ALTER TABLE people ADD COLUMN {col} {typ}")
        c.execute("""CREATE TRIGGER IF NOT EXISTS trg_people_inactive AFTER UPDATE OF active ON people
                     WHEN NEW.active=0 AND COALESCE(OLD.active,1)<>0
                     BEGIN UPDATE people SET inactive_since=datetime('now','localtime') WHERE id=NEW.id; END""")
        c.execute("""CREATE TRIGGER IF NOT EXISTS trg_people_active AFTER UPDATE OF active ON people
                     WHEN NEW.active=1 BEGIN UPDATE people SET inactive_since=NULL WHERE id=NEW.id; END""")
        c.execute("UPDATE people SET inactive_since=datetime('now','localtime') WHERE active=0 AND inactive_since IS NULL")
        c.execute("CREATE TABLE IF NOT EXISTS trust_kv(key TEXT PRIMARY KEY, value TEXT)")
        c.execute("""CREATE TABLE IF NOT EXISTS retention_log(id INTEGER PRIMARY KEY, ts TEXT, what TEXT, count INTEGER)""")
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


CONSENT = ("given", "refused", "withdrawn", "")


class ConsentIn(BaseModel):
    status: str
    by: str = ""            # who gave it (parent / guardian / the person)
    method: str = "paper"   # paper | verbal | digital


def _delete_faces(pid):
    with core.db() as c:
        paths = [r[0] for r in c.execute("SELECT image_path FROM faces WHERE person_id=?", (pid,))]
        n = c.execute("DELETE FROM faces WHERE person_id=?", (pid,)).rowcount
    for p in paths:
        try:
            (core.DATA / p).unlink(missing_ok=True)
        except Exception:
            pass
    return n


@router.put("/api/people/{pid}/consent")
def set_consent(pid: int, b: ConsentIn, user=Depends(pro.staff_only)):
    if b.status not in CONSENT:
        raise HTTPException(400, "status must be given, refused or withdrawn")
    with core.db() as c:
        if not c.execute("SELECT 1 FROM people WHERE id=?", (pid,)).fetchone():
            raise HTTPException(404, "Person not found")
        c.execute("UPDATE people SET consent_status=?, consent_at=?, consent_by=?, consent_method=? WHERE id=?",
                  (b.status, core.now_iso(), b.by[:120], b.method[:20], pid))
    removed = 0
    if b.status in ("withdrawn", "refused"):
        removed = _delete_faces(pid)
        core.engine.reload()
    pro.audit(user["username"], user["role"], f"Consent {b.status or 'cleared'}", f"person #{pid}" + (f", {removed} face(s) deleted" if removed else ""))
    return {"ok": True, "faces_deleted": removed}


@router.get("/api/trust/consent")
def consent_overview(group: str = "", user=Depends(core.current_user)):
    sql = ("SELECT id, name, person_code, group_name, role, consent_status, consent_at, consent_by, "
           "(SELECT COUNT(*) FROM faces f WHERE f.person_id=p.id) AS faces FROM people p WHERE active=1 AND COALESCE(kind,'')<>'visitor'")
    args = []
    if group:
        sql += " AND group_name=?"
        args.append(group)
    with core.db() as c:
        rows = [dict(r) for r in c.execute(sql + " ORDER BY group_name, name", args)]
    summ = {k or "none": 0 for k in CONSENT}
    for r in rows:
        summ[r["consent_status"] or "none"] = summ.get(r["consent_status"] or "none", 0) + 1
    return {"summary": summ, "people": rows, "faces_without_consent": sum(1 for r in rows if r["faces"] and r["consent_status"] != "given")}


@core.app.middleware("http")
async def consent_guard(request: Request, call_next):
    """With 'require consent' on, a face scan can only be enrolled for someone whose consent is recorded."""
    p = request.url.path
    if request.method == "POST" and p.startswith("/api/v1/persons/") and p.endswith("/faces") and core.setting("require_consent") == "1":
        try:
            pid = int(p.split("/")[4])
            with core.db() as c:
                r = c.execute("SELECT consent_status FROM people WHERE id=?", (pid,)).fetchone()
            if r and (r[0] or "") != "given":
                return JSONResponse({"detail": "Consent is not recorded for this person. Record consent (People → Consent, or Trust & Privacy) before the face scan."}, status_code=403)
        except (ValueError, IndexError):
            pass
    return await call_next(request)


# ---------------------------------------------------------------- PDFs (latin-1 only)
def _pdf():
    from fpdf import FPDF
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, 16)
    pdf.set_margins(16, 14, 16)
    return pdf


def _t(s):
    return str(s or "").replace("\u2013", "-").replace("\u2014", "-").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"').encode("latin-1", "replace").decode("latin-1")


def _para(pdf, txt, size=10, style="", h=5):
    pdf.set_font("Helvetica", style, size)
    pdf.multi_cell(0, h, _t(txt), new_x="LMARGIN", new_y="NEXT")


def _consent_page(pdf, s, person=None):
    org = s.get("org_name") or "Our organisation"
    pdf.add_page()
    _para(pdf, org, 15, "B", 7)
    _para(pdf, "Consent for the use of face recognition / Idhini ya kutumia utambuzi wa uso", 12, "B", 6)
    pdf.ln(2)
    if person:
        _para(pdf, f"Name / Jina: {person['name']}      ID: {person.get('person_code') or '-'}      Class / Group: {person.get('group_name') or '-'}", 10, "B")
    else:
        _para(pdf, "Name / Jina: ______________________________   ID: ____________   Class / Group: ____________", 10, "B")
    pdf.ln(2)
    retain = s.get("retain_leaver_faces_days") or "0"
    keep = f"{retain} days after the person leaves" if retain != "0" else "until the person leaves and consent is withdrawn or the record is deleted"
    en = [
        ("What we collect", "A live scan of the face is turned into a numeric face template and a small photo. It is used only to record attendance and to control entry at our premises."),
        ("Why", f"Accurate attendance, safety (knowing who is on site, emergency roll call) and security at {org}."),
        ("Who can see it", "Only authorised staff of the organisation. It is not sold or shared for marketing. Face data stays on our own AuraScan computer"
         + (" and is encrypted." if s.get("vault_on") == "1" else ".")),
        ("How long", f"Face data is kept {keep}. Attendance records are kept as our policy and the law require."),
        ("Your rights", "You may refuse, or withdraw consent at any time (the face data is then deleted and another way of marking attendance is used). "
         "You may ask to see, correct or delete your data, and complain to the Office of the Data Protection Commissioner (www.odpc.go.ke)."),
    ]
    for h, b in en:
        _para(pdf, h, 10, "B")
        _para(pdf, b, 9)
    if s.get("dpo_name") or s.get("dpo_contact"):
        _para(pdf, f"Data protection contact: {s.get('dpo_name', '')} {s.get('dpo_contact', '')}", 9, "B")
    pdf.ln(1)
    _para(pdf, "Kwa Kiswahili", 10, "B")
    _para(pdf, "Tunachukua picha ya uso moja kwa moja (live) na kuigeuza kuwa alama ya kidijitali, kwa ajili ya mahudhurio na usalama tu. "
               "Wafanyakazi walioidhinishwa pekee ndio wanaoiona; haiuzwi wala kushirikishwa kwa matangazo. Unaweza kukataa au kuondoa idhini "
               "wakati wowote na data ya uso itafutwa. Una haki ya kuona, kurekebisha au kufuta data yako, na kulalamika kwa Ofisi ya Kamishna wa "
               "Ulinzi wa Data (www.odpc.go.ke).", 9)
    pdf.ln(3)
    _para(pdf, "[  ] I AGREE / NAKUBALI          [  ] I DO NOT AGREE / SIKUBALI", 11, "B", 7)
    _para(pdf, "For a learner under 18 this form must be signed by a parent or guardian. / Kwa mwanafunzi chini ya miaka 18, mzazi au mlezi asaini.", 8, "I")
    pdf.ln(4)
    _para(pdf, "Name of person signing / Jina: ________________________________   Relationship / Uhusiano: ______________", 10)
    pdf.ln(3)
    _para(pdf, "Signature / Sahihi: ______________________________      Date / Tarehe: ____________________", 10)
    pdf.ln(3)
    _para(pdf, "Phone / Simu: ______________________________", 10)


@router.get("/api/trust/consent-form.pdf")
def consent_form(person_id: int = 0, group: str = "", user=Depends(core.current_user)):
    s = core.get_settings()
    pdf = _pdf()
    with core.db() as c:
        if person_id:
            people = [dict(r) for r in c.execute("SELECT * FROM people WHERE id=?", (person_id,))]
        elif group:
            people = [dict(r) for r in c.execute("SELECT * FROM people WHERE group_name=? AND active=1 ORDER BY name", (group,))]
        else:
            people = [None]
    for p in people or [None]:
        _consent_page(pdf, s, p)
    name = "consent-form" + (f"-{group}" if group else "") + ".pdf"
    return Response(bytes(pdf.output()), media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{name}"'})


# =============================================================================
# Retention
# =============================================================================
def run_retention():
    s = core.get_settings()
    out = {}
    now = datetime.now()

    def days(k):
        try:
            return max(0, int(s.get(k) or 0))
        except ValueError:
            return 0
    d = days("retain_snapshots_days")
    if d:
        cut = (now - timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S")
        with core.db() as c:
            rows = c.execute("SELECT id, snapshot FROM events WHERE snapshot IS NOT NULL AND ts<?", (cut,)).fetchall()
            for r in rows:
                (core.DATA / r[1]).unlink(missing_ok=True)
            c.execute("UPDATE events SET snapshot=NULL WHERE snapshot IS NOT NULL AND ts<?", (cut,))
        out["snapshots"] = len(rows)
    d = days("retain_events_days")
    if d:
        cut = (now - timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S")
        with core.db() as c:
            for r in c.execute("SELECT snapshot FROM events WHERE ts<? AND snapshot IS NOT NULL", (cut,)).fetchall():
                (core.DATA / r[0]).unlink(missing_ok=True)
            out["events"] = c.execute("DELETE FROM events WHERE ts<?", (cut,)).rowcount
            try:
                out["device_scans"] = c.execute("DELETE FROM device_punches WHERE ts<?", (cut,)).rowcount
            except Exception:
                pass
    d = days("retain_leaver_faces_days")
    if d:
        cut = (now - timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S")
        with core.db() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM people WHERE active=0 AND inactive_since IS NOT NULL AND inactive_since<?", (cut,))]
        out["leaver_faces"] = sum(_delete_faces(i) for i in ids)
    d = days("retain_visitor_days")
    if d:
        cut = (now - timedelta(days=d)).strftime("%Y-%m-%d")
        with core.db() as c:
            ids = [r[0] for r in c.execute("SELECT id FROM people WHERE kind='visitor' AND substr(COALESCE(valid_until, created_at),1,10)<?", (cut,))] \
                if "valid_until" in [r[1] for r in c.execute("PRAGMA table_info(people)")] else \
                [r[0] for r in c.execute("SELECT id FROM people WHERE kind='visitor' AND substr(created_at,1,10)<?", (cut,))]
        out["visitor_faces"] = sum(_delete_faces(i) for i in ids)
    if any(out.values()):
        with core.db() as c:
            for k, v in out.items():
                if v:
                    c.execute("INSERT INTO retention_log(ts,what,count) VALUES(?,?,?)", (core.now_iso(), k, v))
        core.engine.reload()
        pro.audit("system", "", "Retention clean-up", ", ".join(f"{k}: {v}" for k, v in out.items() if v))
    return out


def _retention_loop():
    time.sleep(60)
    while True:
        try:
            run_retention()
        except Exception as e:
            print("[AuraScan] retention:", e)
        time.sleep(6 * 3600)


@router.post("/api/trust/retention/run")
def retention_now(user=Depends(core.admin_only)):
    return run_retention()


@router.get("/api/trust/retention/log")
def retention_log(user=Depends(core.current_user)):
    with core.db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM retention_log ORDER BY id DESC LIMIT 100")]


# =============================================================================
# DPA checklist + DPIA + subject access export
# =============================================================================
CHECKLIST = [
    ("odpc", "Registered with the Office of the Data Protection Commissioner (ODPC) as a data controller", "Kenya DPA s.18; Registration Regulations 2021 (education institutions and biometric processing must register)."),
    ("dpia", "Data Protection Impact Assessment (DPIA) done before using face recognition", "DPA s.31. Use the pre-filled DPIA below, review and sign it, and keep it on file (submit to ODPC if asked)."),
    ("consent", "Written consent recorded (parent / guardian for learners under 18)", "DPA s.30 and s.33. Print consent forms from this page; record each answer on the person."),
    ("notice", "People told what is collected and why (privacy notice at the gate / in the handbook)", "DPA s.29 duty to notify."),
    ("alt", "A non-face way to mark attendance exists for people who refuse", "Consent must be free: manual / card / password option."),
    ("minimise", "Only needed data kept; snapshots and old records deleted on a schedule", "DPA s.25 (minimisation, storage limitation). Set the retention periods on this page."),
    ("encrypt", "Face data encrypted at rest and the recovery key stored safely", "DPA s.41 security safeguards. Turn on encryption on this page."),
    ("access", "Strong admin password, staff accounts with the right roles, audit log reviewed", "DPA s.41. Change the default password; use viewer / operator roles."),
    ("dpo", "Data protection officer / contact person named", "DPA s.24."),
    ("breach", "Breach plan: tell ODPC within 72 hours of a breach", "DPA s.43."),
    ("rights", "Process for access / correction / deletion requests", "DPA s.26. Use 'Export a person's data' below; deleting a person erases their face data."),
    ("transfer", "No face data sent abroad without safeguards (cloud backups / AuraScan Cloud)", "DPA s.48-50. AuraScan Cloud never receives face data; encrypted backups only."),
    ("repo", "Data folder NOT stored in public places (GitHub, shared drives)", "A public copy of the data folder is a reportable breach."),
]


@router.get("/api/trust/checklist")
def get_checklist(user=Depends(core.current_user)):
    with core.db() as c:
        r = c.execute("SELECT value FROM trust_kv WHERE key='checklist'").fetchone()
    done = json.loads(r[0]) if r else {}
    st = vault_status()
    auto = {"encrypt": st["on"] and st["faces_encrypted"] == st["faces"],
            "minimise": any(core.setting(k) not in ("", "0") for k in ("retain_snapshots_days", "retain_events_days", "retain_leaver_faces_days")),
            "dpo": bool(core.setting("dpo_name") or core.setting("dpo_contact")), "odpc": bool(core.setting("odpc_reg_no"))}
    return [{"id": k, "title": t, "help": h, "done": bool(done.get(k)) or auto.get(k, False), "auto": auto.get(k, False)} for k, t, h in CHECKLIST]


class CheckIn(BaseModel):
    id: str
    done: bool


@router.put("/api/trust/checklist")
def set_check(b: CheckIn, user=Depends(core.admin_only)):
    with core.db() as c:
        r = c.execute("SELECT value FROM trust_kv WHERE key='checklist'").fetchone()
        done = json.loads(r[0]) if r else {}
        done[b.id] = b.done
        c.execute("INSERT OR REPLACE INTO trust_kv(key,value) VALUES('checklist',?)", (json.dumps(done),))
    return {"ok": True}


@router.get("/api/trust/dpia.pdf")
def dpia(user=Depends(core.current_user)):
    s = core.get_settings()
    with core.db() as c:
        n_people = c.execute("SELECT COUNT(*) FROM people WHERE active=1").fetchone()[0]
        n_faces = c.execute("SELECT COUNT(DISTINCT person_id) FROM faces").fetchone()[0]
        try:
            n_dev = c.execute("SELECT COUNT(*) FROM face_devices WHERE approved=1").fetchone()[0]
        except Exception:
            n_dev = 0
    org = s.get("org_name") or "The organisation"
    pdf = _pdf()
    pdf.add_page()
    _para(pdf, "Data Protection Impact Assessment (DPIA)", 16, "B", 8)
    _para(pdf, f"{org} - face recognition attendance and access control (AuraScan)", 11, "B")
    _para(pdf, f"Prepared {datetime.now():%d %B %Y} - draft generated by AuraScan, to be reviewed and signed by the organisation.", 9, "I")
    vt = "ON" if s.get("vault_on") == "1" else "OFF (recommended: turn on)"

    def ret(k, what):
        v = s.get(k) or "0"
        return f"{what}: {v} days" if v != "0" else f"{what}: kept until deleted (no automatic period set)"
    sections = [
        ("1. Description of the processing", f"AuraScan records attendance and controls entry for about {n_people} active people "
         f"({n_faces} with face data) using cameras, gate tablets and {n_dev} external face terminal(s). Faces are enrolled ONLY from a live scan "
         "(the person turns their head; photos are refused). A numeric face template (128 numbers) and a small face photo are stored. "
         "Recognition events, attendance times and optional snapshots of unknown/fake-face attempts are stored."),
        ("2. Purpose and lawful basis", "Purposes: attendance, safety (who is on site, emergency roll call), access control, notifying parents. "
         "Lawful basis: consent of the person or of the parent/guardian for children (DPA s.30, s.33); biometric data is sensitive personal data (s.2, s.44)."),
        ("3. Necessity and proportionality", "Face data is used only for the purposes above. A non-face alternative is offered to anyone who refuses. "
         "Photos are never used to enrol; photo search is limited to authorised staff looking up registered members."),
        ("4. Data storage and transfers", "Data is stored on the organisation's own computer. "
         f"Encryption at rest of face data: {vt}. Backups: {s.get('auto_backup') == '1' and 'automatic' or 'manual'}. "
         "AuraScan Cloud (if used) receives attendance summaries only - never face templates or face photos."),
        ("5. Retention", "; ".join([ret("retain_leaver_faces_days", "Face data of people who left"), ret("retain_snapshots_days", "Snapshots"),
                                    ret("retain_events_days", "Recognition events"), ret("retain_visitor_days", "Visitor faces")]) + "."),
        ("6. Risks identified", "a) Unauthorised access to face data; b) misidentification leading to wrong records; c) spoofing with photos; "
         "d) excessive retention; e) loss of data; f) function creep (using data for other purposes); g) children's data."),
        ("7. Measures to reduce the risks", "a) Role-based accounts, audit log, encryption at rest, key kept outside the data folder; "
         "b) match threshold, manual correction of attendance, registered photo shown at exam rooms; c) liveness / anti-spoofing at enrolment and gates; "
         "d) automatic retention periods; e) automatic backups; f) written policy limiting use to the stated purposes; g) parental consent, "
         "withdrawal deletes face data."),
        ("8. Data subject rights", "Access and portability: per-person data export. Correction: edit the record. Deletion: delete the person or withdraw consent. "
         "Complaints: Office of the Data Protection Commissioner, www.odpc.go.ke."),
        ("9. Contacts", f"Data protection contact: {s.get('dpo_name') or '________________'}  {s.get('dpo_contact') or ''}.  ODPC registration no.: {s.get('odpc_reg_no') or '________________'}."),
        ("10. Sign-off", "Reviewed by: ______________________   Position: ______________   Signature: ______________   Date: __________"),
    ]
    for h, b in sections:
        pdf.ln(2)
        _para(pdf, h, 11, "B", 6)
        _para(pdf, b, 9.5)
    return Response(bytes(pdf.output()), media_type="application/pdf", headers={"Content-Disposition": 'inline; filename="AuraScan-DPIA.pdf"'})


@router.get("/api/trust/person/{pid}/export.zip")
def person_export(pid: int, user=Depends(core.admin_only)):
    """Everything AuraScan holds about one person (subject access / portability request)."""
    with core.db() as c:
        p = c.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone()
        if not p:
            raise HTTPException(404, "Person not found")
        p = {k: p[k] for k in p.keys() if k not in ("password_hash", "pw_salt")}
        att = [dict(r) for r in c.execute("SELECT * FROM attendance WHERE person_id=? ORDER BY day", (pid,))]
        evs = [dict(r) for r in c.execute("SELECT id,type,camera,ts,confidence FROM events WHERE person_id=? ORDER BY ts", (pid,))]
        faces = [dict(r) for r in c.execute("SELECT id,image_path,created_at FROM faces WHERE person_id=?", (pid,))]
        extra = {}
        for t in ("messages", "payments", "leave_requests", "visits", "lesson_attendance"):
            try:
                extra[t] = [dict(r) for r in c.execute(f"SELECT * FROM {t} WHERE person_id=?", (pid,))]
            except Exception:
                pass
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("person.json", json.dumps({"person": p, "attendance": att, "events": evs, **extra,
                                              "face_data": "Face templates are numbers usable only by AuraScan; the face photos are included."}, indent=2, default=str))
        for f in faces:
            try:
                z.writestr(f"faces/{f['id']}.jpg", core.read_image_bytes(core.DATA / f["image_path"]))
            except Exception:
                pass
    pro.audit(user["username"], user["role"], "Exported a person's data", f"#{pid}")
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="person-{pid}-data.zip"'})


core.app.include_router(router)


@core.app.on_event("startup")
def _trust_startup():
    init_db()
    had = VAULT.key
    VAULT.load()
    if VAULT.key and not had and core.engine:
        core.engine.reload()
    threading.Thread(target=_retention_loop, daemon=True, name="aurascan-retention").start()
