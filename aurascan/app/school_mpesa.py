"""Small, school-scoped Safaricom Daraja client used by School Hub finance.

No payment state is kept here.  The caller persists the provider identifiers and
reconciles callbacks; this module only performs authenticated Daraja HTTPS calls.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Optional


class DarajaError(RuntimeError):
    def __init__(self, message: str, status: int = 0, code: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code


def normalize_phone(value: str) -> str:
    digits = "".join(c for c in str(value or "") if c.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif digits.startswith("+") is False and digits.startswith("254") is False and len(digits) == 9:
        digits = "254" + digits
    if not digits.startswith("254") or len(digits) != 12:
        raise ValueError("Enter a valid Kenyan phone number")
    return digits


class DarajaClient:
    def __init__(self, *, environment: str, consumer_key: str, consumer_secret: str,
                 shortcode: str, passkey: str, timeout: float = 20, opener=None):
        if environment not in {"sandbox", "live"}:
            raise ValueError("environment must be sandbox or live")
        if not all((consumer_key, consumer_secret, shortcode, passkey)):
            raise ValueError("Daraja credentials are incomplete")
        self.base_url = "https://api.safaricom.co.ke" if environment == "live" else "https://sandbox.safaricom.co.ke"
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret
        self.shortcode = str(shortcode)
        self.passkey = passkey
        self.timeout = timeout
        self.opener = opener or urllib.request.urlopen
        self._token: Optional[str] = None
        self._token_expiry = 0

    def _request(self, path: str, payload: Optional[dict] = None, *, oauth: bool = False) -> dict:
        headers = {"Accept": "application/json"}
        data = None
        if oauth:
            credentials = base64.b64encode(f"{self.consumer_key}:{self.consumer_secret}".encode()).decode()
            headers["Authorization"] = "Basic " + credentials
        else:
            if not self._token or time.time() >= self._token_expiry:
                token = self._request("/oauth/v1/generate?grant_type=client_credentials", oauth=True)
                self._token = str(token.get("access_token") or "")
                if not self._token:
                    raise DarajaError("Daraja did not return an access token", code="token")
                self._token_expiry = time.time() + max(60, int(token.get("expires_in", 3599)) - 60)
            headers["Authorization"] = "Bearer " + self._token
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload or {}).encode()
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers,
                                         method="POST" if data is not None else "GET")
        try:
            with self.opener(request, timeout=self.timeout) as response:
                raw = response.read()
                status = response.status
        except urllib.error.HTTPError as error:
            raw = error.read()
            status = error.code
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise DarajaError("Daraja is unreachable; no payment status was changed", code="network") from error
        try:
            result = json.loads(raw or b"{}")
        except (TypeError, ValueError) as error:
            raise DarajaError("Daraja returned an invalid response", status, "invalid_response") from error
        if status >= 400:
            message = result.get("errorMessage") or result.get("ResponseDescription") or "Daraja request failed"
            raise DarajaError(str(message)[:300], status, str(result.get("errorCode") or result.get("ResponseCode") or status))
        return result

    @staticmethod
    def _password(shortcode: str, passkey: str) -> tuple[str, str]:
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        password = base64.b64encode(f"{shortcode}{passkey}{timestamp}".encode()).decode()
        return password, timestamp

    def stk_push(self, *, phone: str, amount: float, reference: str, description: str,
                 callback_url: str, till: str = "") -> dict:
        phone = normalize_phone(phone)
        amount = int(round(float(amount)))
        if amount < 1:
            raise ValueError("Amount must be at least KES 1")
        password, timestamp = self._password(self.shortcode, self.passkey)
        is_till = bool(till)
        payload = {
            "BusinessShortCode": till if is_till else self.shortcode,
            "Password": password, "Timestamp": timestamp,
            "TransactionType": "CustomerBuyGoodsOnline" if is_till else "CustomerPayBillOnline",
            "Amount": amount, "PartyA": phone, "PartyB": till if is_till else self.shortcode,
            "PhoneNumber": phone, "CallBackURL": callback_url,
            "AccountReference": reference[:12], "TransactionDesc": description[:13],
        }
        result = self._request("/mpesa/stkpush/v1/processrequest", payload)
        if str(result.get("ResponseCode")) != "0" or not result.get("CheckoutRequestID"):
            raise DarajaError(str(result.get("ResponseDescription") or "Daraja did not accept the STK push")[:300],
                              code=str(result.get("ResponseCode") or "rejected"))
        return result

    def stk_query(self, checkout_request_id: str) -> dict:
        if not checkout_request_id:
            raise ValueError("CheckoutRequestID is required")
        password, timestamp = self._password(self.shortcode, self.passkey)
        return self._request("/mpesa/stkpushquery/v1/query", {
            "BusinessShortCode": self.shortcode, "Password": password,
            "Timestamp": timestamp, "CheckoutRequestID": checkout_request_id,
        })

    def b2c_payment(self, *, phone: str, amount: float, reference: str, remarks: str,
                    callback_url: str, initiative: str = "BusinessPayment") -> dict:
        """Request a real B2C refund/payment; the caller must reconcile its result."""
        phone = normalize_phone(phone)
        amount = int(round(float(amount)))
        if amount < 1:
            raise ValueError("Amount must be at least KES 1")
        password, timestamp = self._password(self.shortcode, self.passkey)
        # B2C uses the same credential pair but a different endpoint and security
        # credential flow.  Schools requiring B2C must configure a Daraja app with
        # that product enabled; an error is returned rather than a local success.
        payload = {
            "InitiatorName": self.consumer_key, "SecurityCredential": self.passkey,
            "CommandID": "BusinessPayment", "Amount": amount, "PartyA": self.shortcode,
            "PartyB": phone, "Remarks": remarks[:100], "QueueTimeOutURL": callback_url,
            "ResultURL": callback_url, "Occasion": reference[:100],
        }
        # Daraja B2C requires an additional security-credential encryption flow.
        # Refuse to send an incorrectly formed request instead of pretending it works.
        raise DarajaError("B2C refunds require a configured Daraja security-credential flow; no refund was sent", code="b2c_not_configured")
