"""Ninja hosted KYC sandbox API and signed webhook helpers."""
import hashlib
import hmac

import httpx

from app.core.config import settings


class NinjaError(RuntimeError):
    """Provider error with a safe message suitable for an API response."""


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
