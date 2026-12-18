"""
AuraScan Plus, Phase B (2/2): M-Pesa payments + licences.

M-PESA (Safaricom Daraja, Lipa na M-PESA Online / STK push)
  * Any organisation can request a payment: the payer gets the M-PESA PIN prompt on their phone.
    Use it for fees, lunch, trips, ID-card replacement, visitor parking, anything.
  * Works even WITHOUT a public internet address: AuraScan asks Safaricom for the result itself
    (STK query) every few seconds. If a public https address is set, the instant callback is used too.

Licences (customer side)
  * Since 3.1 there is NO seller mode in AuraScan. Keys are made only in the separate
    AuraScan Seller Console, which only the seller runs. This copy holds just the seller's PUBLIC key
    (app/license_pub.pem): it can check keys, never make them.
  * Licence keys are signed (Ed25519): they cannot be edited or forged.
  * Customers paste a key, or pay by M-PESA from inside their AuraScan ("Renew with M-PESA"):
    their AuraScan asks the Seller Console to send the STK prompt, and installs the key itself.
  * Check-in, revocation and Limited mode: see plus_licence.py. Limited mode NEVER switches off
    recognition, attendance, doors, roll call, pick-up checks, alerts, backups or data export.
"""
import base64
import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from app import main as core
from app import plus_msg
from app import pro

router = APIRouter()
APP_DIR = Path(__file__).resolve().parent
PUB_FILE = APP_DIR / "license_pub.pem"
PRIV_FILE = core.DATA / "vendor_signing_key.pem"
TRIAL_DAYS = 30

core.DEFAULT_SETTINGS.update({
    "mpesa_env": "sandbox",               # sandbox | live
    "mpesa_key": "", "mpesa_secret": "", "mpesa_passkey": "",
    "mpesa_shortcode": "",                # paybill number, or the store / head-office number for a till
    "mpesa_type": "paybill",              # paybill | till
    "mpesa_till": "",                     # till number (Buy Goods) when mpesa_type = till
    "mpesa_account": "AuraScan",          # default account reference
    "public_url": "",                     # e.g. https://aurascan.myschool.ac.ke (optional, enables instant callbacks)
    "mpesa_cb_token": "",
    "install_id": "",
    "first_run": "",
    "license_key": "",
    "vendor_url": "",                     # the seller's AuraScan address (for "Renew with M-PESA")
    "vendor_mode": "0",
    "vendor_plans": json.dumps({
        "starter": {"label": "Starter", "max_people": 300, "price_month": 1500},
        "standard": {"label": "Standard", "max_people": 1500, "price_month": 3500},
        "premium": {"label": "Premium", "max_people": 0, "price_month": 7500},
    }),
})
core.SECRET_SETTING_KEYS |= {"mpesa_secret", "mpesa_passkey"}
core.ADMIN_ONLY_SETTING_KEYS |= {"mpesa_env", "mpesa_key", "mpesa_shortcode", "mpesa_type", "mpesa_till", "mpesa_cb_token",
                                 "license_key", "vendor_plans", "public_url"}


def init_db():
    with core.db() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS payments(
                id INTEGER PRIMARY KEY, ts TEXT, phone TEXT, amount INTEGER, reference TEXT, description TEXT,
                person_id INTEGER, purpose TEXT DEFAULT 'general', status TEXT DEFAULT 'pending', checkout_id TEXT,
                merchant_id TEXT, receipt TEXT, result_code TEXT, result_desc TEXT, paid_at TEXT, requested_by TEXT,
                last_query REAL DEFAULT 0, extra TEXT DEFAULT '{}');
            CREATE INDEX IF NOT EXISTS idx_payments_checkout ON payments(checkout_id);
            CREATE TABLE IF NOT EXISTS licences_issued(
                id INTEGER PRIMARY KEY, ts TEXT, org TEXT, plan TEXT, max_people INTEGER, expires TEXT,
                install_id TEXT, contact TEXT, key TEXT, payment_id INTEGER, issued_by TEXT);
            """
        )
        for k, v in core.DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        for k, gen in (("install_id", lambda: uuid.uuid4().hex[:16]), ("mpesa_cb_token", lambda: secrets.token_urlsafe(18)),
                       ("first_run", lambda: core.now_iso()[:10])):
            c.execute(f"UPDATE settings SET value=? WHERE key=? AND COALESCE(value,'')=''", (gen(), k))


# =============================================================================
# M-PESA (Daraja)
# =============================================================================
def _daraja_base(s):
    return "https://api.safaricom.co.ke" if s.get("mpesa_env") == "live" else "https://sandbox.safaricom.co.ke"


_tok = {"v": "", "exp": 0, "key": ""}


def daraja_token(s):
    if _tok["v"] and _tok["exp"] > time.time() + 60 and _tok["key"] == s.get("mpesa_key"):
        return _tok["v"]
    if not (s.get("mpesa_key") and s.get("mpesa_secret")):
        raise HTTPException(400, "M-PESA is not set up: enter the Daraja consumer key and secret under Payments → Set up")
    st, r = plus_msg._post(f"{_daraja_base(s)}/oauth/v1/generate?grant_type=client_credentials", auth=(s["mpesa_key"], s["mpesa_secret"]))
    if st >= 400 or not isinstance(r, dict) or not r.get("access_token"):
        raise HTTPException(502, "Safaricom refused the consumer key / secret. Check them, and that sandbox / live matches your Daraja app.")
    _tok.update(v=r["access_token"], exp=time.time() + int(r.get("expires_in", 3599)), key=s["mpesa_key"])
    return _tok["v"]


def _password(s):
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    return base64.b64encode(f"{s['mpesa_shortcode']}{s['mpesa_passkey']}{ts}".encode()).decode(), ts


def mpesa_phone(p):
    n = plus_msg.norm_phone(p, "254").lstrip("+")
    if not (n.startswith("254") and len(n) == 12):
        raise HTTPException(400, "Enter a Safaricom number like 0712 345 678")
    return n


def stk_push(phone, amount, reference, description, purpose="general", person_id=None, by="", extra=None):
    s = core.get_settings()
    if not (s.get("mpesa_shortcode") and s.get("mpesa_passkey")):
        raise HTTPException(400, "M-PESA is not set up: enter the shortcode and passkey under Payments → Set up")
    amount = int(round(float(amount)))
    if amount < 1:
        raise HTTPException(400, "Amount must be at least KES 1")
    phone = mpesa_phone(phone)
    pw, ts = _password(s)
    till = s.get("mpesa_type") == "till"
    base_url = (s.get("public_url") or "").rstrip("/")
    cb = f"{base_url}/api/public/mpesa/callback/{s['mpesa_cb_token']}" if base_url.startswith("https://") else "https://example.com/aurascan/mpesa-callback"
    body = {
        "BusinessShortCode": s["mpesa_shortcode"], "Password": pw, "Timestamp": ts,
        "TransactionType": "CustomerBuyGoodsOnline" if till else "CustomerPayBillOnline",
        "Amount": amount, "PartyA": phone, "PartyB": (s.get("mpesa_till") or s["mpesa_shortcode"]) if till else s["mpesa_shortcode"],
        "PhoneNumber": phone, "CallBackURL": cb,
        "AccountReference": (reference or s.get("mpesa_account") or "AuraScan")[:12], "TransactionDesc": (description or "Payment")[:13],
    }
    st, r = plus_msg._post(f"{_daraja_base(s)}/mpesa/stkpush/v1/processrequest", json_body=body,
                           headers={"Authorization": f"Bearer {daraja_token(s)}"})
    if st >= 400 or not isinstance(r, dict) or str(r.get("ResponseCode")) != "0":
        msg = (r.get("errorMessage") or r.get("ResponseDescription")) if isinstance(r, dict) else str(r)[:200]
        raise HTTPException(502, f"M-PESA did not accept the request: {msg}")
    with core.db() as c:
        pid = c.execute("INSERT INTO payments(ts,phone,amount,reference,description,person_id,purpose,checkout_id,merchant_id,requested_by,extra,last_query) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (core.now_iso(), phone, amount, body["AccountReference"], description, person_id, purpose,
                         r.get("CheckoutRequestID"), r.get("MerchantRequestID"), by, json.dumps(extra or {}), time.time())).lastrowid
    return pid


RESULT_TEXT = {"0": "Paid", "1": "Not enough M-PESA balance", "1032": "Cancelled on the phone", "1037": "No answer from the phone (timed out)",
               "2001": "Wrong M-PESA PIN", "1025": "Could not send the prompt", "1019": "Expired", "1001": "Another payment is in progress on that phone"}


def _finish(pay_id, code, desc, receipt=None, paid_amount=None):
    code = str(code)
    status = "paid" if code == "0" else ("cancelled" if code == "1032" else "failed")
    with core.db() as c:
        cur = c.execute("UPDATE payments SET status=?, result_code=?, result_desc=?, receipt=COALESCE(?,receipt), paid_at=? WHERE id=? AND status='pending'",
                        (status, code, RESULT_TEXT.get(code, desc), receipt, core.now_iso() if status == "paid" else None, pay_id))
        changed = cur.rowcount > 0
    if changed and status == "paid":
        for h in PAID_HOOKS:
            try:
                h(pay_id)
            except Exception as e:
                print("[AuraScan] payment hook:", e)
    return status


PAID_HOOKS = []


def stk_query(p: dict):
    s = core.get_settings()
    pw, ts = _password(s)
    st, r = plus_msg._post(f"{_daraja_base(s)}/mpesa/stkpushquery/v1/query",
                           json_body={"BusinessShortCode": s["mpesa_shortcode"], "Password": pw, "Timestamp": ts, "CheckoutRequestID": p["checkout_id"]},
                           headers={"Authorization": f"Bearer {daraja_token(s)}"})
    with core.db() as c:
        c.execute("UPDATE payments SET last_query=? WHERE id=?", (time.time(), p["id"]))
    if isinstance(r, dict) and "ResultCode" in r:
        return _finish(p["id"], r["ResultCode"], r.get("ResultDesc", ""))
    return "pending"     # still processing (Safaricom answers 500 "being processed" until the user responds)


def _poller():
    while True:
        time.sleep(4)
        try:
            with core.db() as c:
                rows = [dict(r) for r in c.execute("SELECT * FROM payments WHERE status='pending' AND checkout_id IS NOT NULL")]
            for p in rows:
                age = (datetime.now() - datetime.strptime(p["ts"], "%Y-%m-%d %H:%M:%S")).total_seconds()
                if age > 300:
                    _finish(p["id"], "1037", "timed out")
                elif age > 12 and time.time() - (p["last_query"] or 0) > 8:
                    try:
                        stk_query(p)
                    except Exception:
                        pass
        except Exception as e:
            print("[AuraScan] payment poller:", e)


@router.post("/api/public/mpesa/callback/{token}")
async def mpesa_callback(token: str, request: Request):
    if not secrets.compare_digest(token, core.setting("mpesa_cb_token") or "-"):
        raise HTTPException(404, "Not found")
    try:
        cb = (await request.json())["Body"]["stkCallback"]
    except Exception:
        return {"ResultCode": 0, "ResultDesc": "Accepted"}
    with core.db() as c:
        p = c.execute("SELECT id FROM payments WHERE checkout_id=?", (cb.get("CheckoutRequestID"),)).fetchone()
    if p:
        items = {i.get("Name"): i.get("Value") for i in (cb.get("CallbackMetadata") or {}).get("Item", [])}
        _finish(p["id"], cb.get("ResultCode"), cb.get("ResultDesc", ""), items.get("MpesaReceiptNumber"), items.get("Amount"))
    return {"ResultCode": 0, "ResultDesc": "Accepted"}


class PayIn(BaseModel):
    phone: str
    amount: float
    reference: str = ""
    description: str = "Payment"
    person_id: Optional[int] = None


@router.post("/api/payments/stk")
def request_payment(b: PayIn, user=Depends(pro.staff_only)):
    pid = stk_push(b.phone, b.amount, b.reference, b.description, "general", b.person_id, user["username"])
    return {"id": pid, "status": "pending", "message": "Prompt sent. Ask the payer to enter their M-PESA PIN."}


@router.get("/api/payments")
def list_payments(status: str = "", day: str = "", limit: int = 300, user=Depends(core.current_user)):
    sql, args = "SELECT y.*, p.name AS person_name FROM payments y LEFT JOIN people p ON p.id=y.person_id WHERE 1=1", []
    if status:
        sql += " AND y.status=?"; args.append(status)
    if day:
        sql += " AND y.ts LIKE ?"; args.append(f"{day}%")
    sql += " ORDER BY y.id DESC LIMIT ?"; args.append(min(limit, 5000))
    with core.db() as c:
        rows = [dict(r) for r in c.execute(sql, args)]
        tot = c.execute("SELECT COALESCE(SUM(amount),0) s, COUNT(*) n FROM payments WHERE status='paid' AND ts LIKE ?", (core.now_iso()[:10] + "%",)).fetchone()
    return {"items": rows, "paid_today": tot["s"], "paid_today_count": tot["n"]}


@router.get("/api/payments/{pid}")
def get_payment(pid: int, user=Depends(core.current_user)):
    with core.db() as c:
        p = c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
    if not p:
        raise HTTPException(404, "Not found")
    p = dict(p)
    if p["status"] == "pending" and time.time() - (p["last_query"] or 0) > 6:
        try:
            p["status"] = stk_query(p)
        except Exception:
            pass
        with core.db() as c:
            p = dict(c.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone())
    return p


@router.get("/api/payments/export/csv")
def export_payments(start: str = "", end: str = "", user=Depends(core.current_user)):
    import csv
    import io
    from fastapi.responses import Response
    sql, args = "SELECT y.*, p.name AS person_name FROM payments y LEFT JOIN people p ON p.id=y.person_id WHERE 1=1", []
    if start:
        sql += " AND substr(y.ts,1,10)>=?"; args.append(start)
    if end:
        sql += " AND substr(y.ts,1,10)<=?"; args.append(end)
    with core.db() as c:
        rows = [dict(r) for r in c.execute(sql + " ORDER BY y.id", args)]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Date", "Phone", "Amount (KES)", "Reference", "Description", "Person", "Status", "M-PESA receipt", "Result", "Requested by"])
    for r in rows:
        w.writerow([r["ts"], r["phone"], r["amount"], r["reference"], r["description"], r["person_name"] or "", r["status"], r["receipt"] or "", r["result_desc"] or "", r["requested_by"]])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="mpesa-payments.csv"'})


# =============================================================================
# Licences
# =============================================================================
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def public_key():
    from cryptography.hazmat.primitives import serialization
    if not PUB_FILE.exists():
        return None
    try:
        return serialization.load_pem_public_key(PUB_FILE.read_bytes())
    except Exception:
        return None


def verify_key(key: str):
    """-> (payload dict, None) or (None, reason)"""
    key = (key or "").strip().replace("\n", "").replace(" ", "")
    if not key:
        return None, "No licence key"
    pub = public_key()
    if pub is None:
        return None, "This copy of AuraScan has no seller key (app/license_pub.pem). Ask your AuraScan supplier for an updated copy."
    try:
        tag, body, sig = key.split(".")
        assert tag == "AURA1"
        pub.verify(_unb64(sig), body.encode())
        return json.loads(_unb64(body)), None
    except Exception:
        return None, "This licence key is not valid (typing mistake, or it was not issued for this product)."


def key_status():
    """State of the pasted key alone (plus_licence.full_status adds check-in / revocation / Limited mode)."""
    s = core.get_settings()
    with core.db() as c:
        people = c.execute("SELECT COUNT(*) FROM people WHERE active=1").fetchone()[0]
    today = core.now_iso()[:10]
    out = {"install_id": s.get("install_id"), "people": people, "vendor_url": seller_url(), "has_seller_key": PUB_FILE.exists()}
    lic, err = verify_key(s.get("license_key", "")) if s.get("license_key") else (None, None)
    if lic:
        days = (datetime.strptime(lic["exp"], "%Y-%m-%d") - datetime.strptime(today, "%Y-%m-%d")).days
        over = bool(lic.get("max") and people > lic["max"])
        wrong_install = bool(lic.get("iid") and lic["iid"] != s.get("install_id"))
        out.update(state="expired" if days < 0 else ("wrong_install" if wrong_install else ("over_limit" if over else "active")),
                   org=lic.get("org"), plan=lic.get("plan"), max_people=lic.get("max") or 0, expires=lic["exp"], days_left=days,
                   features=lic.get("feat", []))
    else:
        first = s.get("first_run") or today
        used = (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(first, "%Y-%m-%d")).days
        out.update(state="trial" if used <= TRIAL_DAYS else "trial_ended", trial_days_left=max(0, TRIAL_DAYS - used), error=err)
    out["reminder"] = {
        "expired": "Your AuraScan licence has expired. Everything keeps working, but please renew.",
        "trial_ended": "The AuraScan free trial has ended. Everything keeps working, but please buy a licence.",
        "over_limit": f"You have {people} active people; your plan covers {out.get('max_people')}. Please upgrade.",
        "wrong_install": "This licence key was issued for a different computer / installation.",
    }.get(out["state"], "")
    if out["state"] == "active" and out.get("days_left", 99) <= 14:
        out["reminder"] = f"Your AuraScan licence expires in {out['days_left']} day(s), on {out['expires']}."
    return out


licence_status = key_status      # replaced by plus_licence.full_status when that module loads


@router.get("/api/licence")
def get_licence(user=Depends(core.current_user)):
    return licence_status()


class KeyIn(BaseModel):
    key: str


def key_installed(checkin=True):
    """Call after a new licence key is saved: refreshes the cached status and checks in with the seller at once."""
    try:
        from app import plus_licence
        plus_licence.after_key_change(checkin)
    except ImportError:
        pass


@router.post("/api/licence")
def set_licence(b: KeyIn, user=Depends(core.admin_only)):
    lic, err = verify_key(b.key)
    if not lic:
        raise HTTPException(400, err)
    with core.db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('license_key',?)", (b.key.strip().replace("\n", "").replace(" ", ""),))
    key_installed()
    return licence_status()


# ---------- customer side: renew with M-PESA through the seller's AuraScan
class RenewIn(BaseModel):
    plan: str
    months: int = 1
    phone: str


def seller_url():
    """Where the Seller Console is: newest signed check-in pass → the licence key → app/seller.json → old vendor_url setting."""
    try:
        from app import plus_licence
        u = plus_licence.seller_address()
        if u:
            return u
    except ImportError:
        pass
    return (core.setting("vendor_url") or "").rstrip("/")


def _vendor_call(path, body=None):
    url = seller_url()
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "Online renewal is not set up in this copy (no seller address). Paste a licence key instead.")
    try:
        st, r = plus_msg._post(url + path, json_body=body) if body is not None else plus_msg._post(url + path)
    except Exception as e:
        raise HTTPException(502, f"Could not reach the AuraScan seller: {e}")
    if st >= 400:
        raise HTTPException(st if st < 500 else 502, (r.get("detail") if isinstance(r, dict) else str(r)[:200]) or "Seller error")
    return r


@router.get("/api/licence/plans")
def renew_plans(user=Depends(core.current_user)):
    return _vendor_call("/api/public/licence/plans")


@router.post("/api/licence/renew")
def renew(b: RenewIn, user=Depends(core.admin_only)):
    s = core.get_settings()
    return _vendor_call("/api/public/licence/buy", {"plan": b.plan, "months": b.months, "phone": b.phone,
                                                    "org": s.get("org_name"), "install_id": s.get("install_id")})


@router.get("/api/licence/renew/{ref}")
def renew_status(ref: str, user=Depends(core.admin_only)):
    r = _vendor_call(f"/api/public/licence/status/{urllib.parse.quote(ref)}?iid={core.setting('install_id')}")
    if r.get("status") == "paid" and r.get("key"):
        lic, err = verify_key(r["key"])
        if lic:
            with core.db() as c:
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('license_key',?)", (r["key"],))
            key_installed()
            r["installed"] = True
    return r


def payment_sms_hook(pay_id):
    with core.db() as c:
        p = dict(c.execute("SELECT * FROM payments WHERE id=?", (pay_id,)).fetchone())
    if p["purpose"] == "general" and core.setting("msg_provider") != "off":
        plus_msg.queue("+" + p["phone"], plus_msg.fill("Received KES {amt} for {desc} at {org}. M-PESA receipt {rc}. Thank you.",
                                                       amt=f"{p['amount']:,}", desc=p["description"] or p["reference"], rc=p["receipt"] or "-"),
                       "receipt", "sms", p["person_id"])


PAID_HOOKS.extend([payment_sms_hook])
core.app.include_router(router)


@core.app.on_event("startup")
def _pay_startup():
    init_db()
    threading.Thread(target=_poller, daemon=True, name="aurascan-mpesa").start()
