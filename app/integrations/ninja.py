"""Ninja hosted KYC sandbox API and signed webhook helpers."""
import hashlib
import hmac

import httpx

from app.core.config import settings


class NinjaError(RuntimeError):
    """Provider error with a safe message suitable for an API response."""


def verify_identity(*, reference: str, id_type: str, id_number: str,
                    first_name: str, last_name: str, date_of_birth: str | None = None) -> dict:
    key = settings.NINJA_API_KEY
    base_url = settings.NINJA_BASE_URL.rstrip("/")
    if not key or not key.startswith("sk_sandbox_"):
        raise NinjaError("Configure a Ninja sandbox secret key beginning with sk_sandbox_")
    if base_url != "https://api.sandbox.ninja.boucloud.io":
        raise NinjaError("PaySplit identity checks are restricted to Ninja's sandbox API")
    body = {
        "idType": id_type,
        "mode": "verify",
        "idNumber": id_number,
        "firstName": first_name,
        "lastName": last_name,
        "reference": reference,
    }
    if date_of_birth:
        body["dateOfBirth"] = date_of_birth
    try:
        response = httpx.post(
            f"{base_url}/api/identity/identify",
            headers={"Authorization": f"Bearer {key}"},
            json=body,
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise NinjaError("Ninja sandbox is temporarily unreachable") from exc
    if response.status_code >= 500:
        raise NinjaError("Ninja sandbox is temporarily unavailable")
    try:
        payload = response.json()
    except ValueError as exc:
        raise NinjaError("Ninja sandbox returned an unreadable response") from exc
    if response.status_code >= 400:
        raise NinjaError(f"Ninja sandbox rejected the verification request (HTTP {response.status_code})")
    return {
        "verified": payload.get("verified") is True,
        "recommendation": str(payload.get("recommendation", "reject")).lower(),
        "score": payload.get("score"),
    }


def create_verification_link(*, reference: str, email: str) -> str:
    if not settings.NINJA_API_KEY or not settings.NINJA_FLOW_ID:
        raise NinjaError("Ninja sandbox API key and hosted KYC flow ID are required")
    try:
        response = httpx.post(
            f"{settings.NINJA_BASE_URL.rstrip('/')}/api/flows/{settings.NINJA_FLOW_ID}/links",
            headers={"Authorization": f"Bearer {settings.NINJA_API_KEY}"},
            json={"customer_email": email, "customer_ref": reference},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise NinjaError("Ninja sandbox is temporarily unreachable") from exc
    if response.status_code >= 400:
        raise NinjaError(f"Ninja sandbox rejected the verification link request (HTTP {response.status_code})")
    try:
        url = response.json().get("url")
    except (ValueError, AttributeError):
        url = None
    if not isinstance(url, str) or not url.startswith("https://"):
        raise NinjaError("Ninja sandbox returned an invalid verification link")
    return url


def verify_webhook(raw_body: bytes, signature: str) -> bool:
    secret = settings.NINJA_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = "hmac-sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
