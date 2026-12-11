"""HePaid test checkout API; this adapter refuses non-test credentials."""
import hashlib
import hmac
import time
from urllib.parse import quote
from uuid import uuid4
import httpx
from app.core.config import settings


class HePaidError(RuntimeError):
    pass


def _request(method: str, path: str, *, idempotency_key: str | None = None,
             body=None, timeout_seconds: float = 20.0) -> dict:
    key = settings.HEPAID_SECRET_KEY
    if not key:
        raise HePaidError("HEPAID_SECRET_KEY is not configured")
    if not key.startswith("hp_test_"):
        raise HePaidError("This HePaid adapter is locked to hp_test_ credentials")
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    try:
        response = httpx.request(method, settings.HEPAID_BASE_URL.rstrip("/") + path,
                                 headers=headers, json=body, timeout=timeout_seconds)
    except httpx.HTTPError as exc:
        raise HePaidError("HePaid test API is temporarily unreachable") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise HePaidError("HePaid returned an unreadable response") from exc
    if response.status_code >= 500:
        raise HePaidError("HePaid test API is temporarily unavailable")
    if response.status_code >= 400 or payload.get("success") is not True:
        raise HePaidError(str(payload.get("error") or payload.get("message") or "HePaid request failed")[:240])
    return payload.get("data") or {}


def create_transaction(*, reference: str, amount_kobo: int, email: str, name: str,
                       description: str, callback_url: str, idempotency_key: str) -> dict:
    if not callback_url.startswith("https://"):
        raise HePaidError("HEPAID_CALLBACK_URL must use HTTPS")
    return _request("POST", "/transactions", idempotency_key=idempotency_key, body={
        "reference": reference,
        "amount": amount_kobo,
        "currency": "NGN",
        "customer": {"email": email, "name": name},
        "description": description,
        "callbackUrl": callback_url,
        "metadata": {"paysplitReference": reference},
        "channels": ["Card", "BankTransfer", "USSD"],
        "feeBearer": None,
    })


def verify_transaction(reference: str, *, timeout_seconds: float = 8.0) -> dict:
    return _request(
        "POST",
        f"/transactions/{quote(reference, safe='')}/verify",
        idempotency_key=f"verify-{uuid4().hex}",
        timeout_seconds=timeout_seconds,
    )


def verify_webhook(raw_body: bytes, signature: str, secret: str,
                   tolerance_seconds: int = 300, now: float | None = None) -> bool:
    if not secret.startswith("whsec_") or not signature or not raw_body:
        return False
    parts = {}
    for part in signature.split(","):
        if "=" not in part:
            continue
        name, value = part.strip().split("=", 1)
        parts[name] = value
    timestamp, candidate = parts.get("t", ""), parts.get("v1", "")
    if not timestamp.isdigit() or len(candidate) != 64:
        return False
    current_time = time.time() if now is None else now
    if abs(current_time - int(timestamp)) > tolerance_seconds:
        return False
    expected = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, candidate)
