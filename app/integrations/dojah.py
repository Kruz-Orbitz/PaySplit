"""Dojah EasyOnboard configuration and signed webhook verification."""
import hashlib
import hmac
from app.core.config import settings


def verify_webhook(raw_body: bytes, signature: str) -> bool:
    """Dojah documents x-dojah-signature as HMAC-SHA256 over exact raw bytes."""
    secret = settings.DOJAH_WEBHOOK_SECRET
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def widget_config() -> dict:
    if not settings.DOJAH_WIDGET_ID:
        raise RuntimeError("Set DOJAH_WIDGET_ID for an EasyOnboard flow configured for BVN/NIN and liveness")
    return {"widget_id": settings.DOJAH_WIDGET_ID}
