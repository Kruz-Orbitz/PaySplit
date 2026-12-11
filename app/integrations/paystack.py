"""Paystack test-mode API, signed webhook verification, and payout helpers."""
import hashlib
import hmac
import time
from urllib.parse import quote
import httpx

from app.core.config import settings


class PaystackError(RuntimeError):
    pass


def _secret() -> str:
    key = settings.PAYSTACK_SECRET_KEY
    if not key:
        raise PaystackError("PAYSTACK_SECRET_KEY is not configured")
    if settings.PAYSTACK_MODE == "test" and not key.startswith("sk_test_"):
        raise PaystackError("PaySplit is locked to Paystack test mode; configure a test secret key")
    return key


def request(method: str, path: str, *, params=None, body=None) -> dict:
    key = _secret()
    try:
        response = httpx.request(
            method,
            settings.PAYSTACK_BASE_URL.rstrip("/") + path,
            params=params,
            json=body,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise PaystackError("Paystack is temporarily unreachable; retry safely") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise PaystackError("Paystack returned an unreadable response") from exc
    if response.status_code >= 500:
        raise PaystackError("Paystack is temporarily unavailable")
    if response.status_code >= 400 or payload.get("status") is not True:
        message = str(payload.get("message") or "Paystack request failed")
        raise PaystackError(message[:240])
    return payload.get("data") or {}


def assign_dedicated_account(email: str, first_name: str, last_name: str, phone: str,
                             bvn: str, account_number: str, bank_code: str) -> dict:
    # The provided identity and bank data is sent to Paystack and not persisted by PaySplit.
    return request("POST", "/dedicated_account/assign", body={
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
        "phone": phone,
        "preferred_bank": "test-bank",
        "country": "NG",
        "bvn": bvn,
        "account_number": account_number,
        "bank_code": bank_code,
    })


def get_customer(identifier: str) -> dict:
    return request("GET", f"/customer/{quote(identifier, safe='@.+-_')}")


def verify_transaction(reference: str) -> dict:
    return request("GET", f"/transaction/verify/{quote(reference, safe='')}")


def create_transfer_recipient(name: str, account_number: str, bank_code: str) -> dict:
    return request("POST", "/transferrecipient", body={
        "type": "nuban", "name": name, "account_number": account_number,
        "bank_code": bank_code, "currency": "NGN",
    })


def verify_transfer(reference: str) -> dict:
    try:
        return request("GET", f"/transfer/verify/{quote(reference, safe='')}")
    except PaystackError as exc:
        message = str(exc).lower()
        if "not found" in message or "does not exist" in message or "could not find" in message:
            return {}
        raise


def initiate_transfer(amount_kobo: int, recipient_code: str, reference: str, reason: str) -> dict:
    return request("POST", "/transfer", body={
        "source": "balance", "amount": amount_kobo, "currency": "NGN",
        "recipient": recipient_code, "reference": reference, "reason": reason[:100],
    })


def verify_webhook(raw_body: bytes, signing_header: str, legacy_header: str = "") -> bool:
    key = _secret()
    signing_secret = settings.PAYSTACK_WEBHOOK_SECRET
    if signing_header and signing_secret:
        parts = {}
        signatures = []
        for part in signing_header.split(","):
            if "=" not in part:
                continue
            name, value = part.strip().split("=", 1)
            if name == "t":
                parts["t"] = value
            elif name == "v1":
                signatures.append(value.split(":", 1)[-1])
        try:
            timestamp = int(parts.get("t", ""))
        except ValueError:
            timestamp = 0
        if timestamp and abs(int(time.time()) - timestamp) <= 300:
            signed = parts["t"].encode() + b"." + raw_body
            expected = hmac.new(signing_secret.encode(), signed, hashlib.sha512).hexdigest()
            if any(hmac.compare_digest(expected, candidate) for candidate in signatures):
                return True
    if legacy_header:
        legacy = hmac.new(key.encode(), raw_body, hashlib.sha512).hexdigest()
        if hmac.compare_digest(legacy, legacy_header):
            return True
    return False
