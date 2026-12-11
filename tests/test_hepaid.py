import hashlib
import hmac
import time

import httpx
import pytest

from app.integrations import hepaid


def test_create_transaction_sends_test_checkout_request(monkeypatch):
    monkeypatch.setattr(hepaid.settings, "HEPAID_SECRET_KEY", "hp_test_unit")
    monkeypatch.setattr(hepaid.settings, "HEPAID_BASE_URL", "https://sandbox.example/v1/")
    captured = {}

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"success": True, "data": {"reference": "ps_test_1", "status": "Pending"}}

    def request(method, url, **kwargs):
        captured.update(method=method, url=url, **kwargs)
        return Response()

    monkeypatch.setattr(hepaid.httpx, "request", request)
    result = hepaid.create_transaction(
        reference="ps_test_1",
        amount_kobo=500000,
        email="demo@example.com",
        name="Demo User",
        description="Salary collection",
        callback_url="https://client.example/return",
        idempotency_key="idem-1",
    )

    assert result["status"] == "Pending"
    assert captured["method"] == "POST"
    assert captured["url"] == "https://sandbox.example/v1/transactions"
    assert captured["headers"]["Authorization"] == "Bearer hp_test_unit"
    assert captured["headers"]["Idempotency-Key"] == "idem-1"
    assert captured["json"]["amount"] == 500000
    assert captured["json"]["currency"] == "NGN"
    assert captured["json"]["reference"] == "ps_test_1"


def test_verify_transaction_escapes_reference(monkeypatch):
    monkeypatch.setattr(hepaid.settings, "HEPAID_SECRET_KEY", "hp_test_unit")
    captured = []

    class Response:
        status_code = 200

        @staticmethod
        def json():
            return {"success": True, "data": {"status": "Succeeded"}}

    def request(method, url, **kwargs):
        captured.append({"method": method, "url": url, **kwargs})
        return Response()

    monkeypatch.setattr(hepaid.httpx, "request", request)
    hepaid.verify_transaction("reference/with slash")
    hepaid.verify_transaction("reference/with slash")

    assert captured[0]["method"] == "POST"
    assert captured[0]["url"].endswith("/transactions/reference%2Fwith%20slash/verify")
    first_key = captured[0]["headers"]["Idempotency-Key"]
    second_key = captured[1]["headers"]["Idempotency-Key"]
    assert first_key.startswith("verify-")
    assert second_key.startswith("verify-")
    assert first_key != second_key


def test_live_key_is_rejected_before_network_call(monkeypatch):
    monkeypatch.setattr(hepaid.settings, "HEPAID_SECRET_KEY", "hp_live_unit")
    monkeypatch.setattr(
        hepaid.httpx,
        "request",
        lambda *args, **kwargs: pytest.fail("network must not be called with a live key"),
    )

    with pytest.raises(hepaid.HePaidError, match="locked to hp_test"):
        hepaid.verify_transaction("reference")


def test_callback_must_use_https(monkeypatch):
    monkeypatch.setattr(hepaid.settings, "HEPAID_SECRET_KEY", "hp_test_unit")
    monkeypatch.setattr(
        hepaid.httpx,
        "request",
        lambda *args, **kwargs: pytest.fail("network must not be called for HTTP callback"),
    )

    with pytest.raises(hepaid.HePaidError, match="must use HTTPS"):
        hepaid.create_transaction(
            reference="ps_test_1",
            amount_kobo=100,
            email="demo@example.com",
            name="Demo User",
            description="Salary collection",
            callback_url="http://client.example/return",
            idempotency_key="idem-1",
        )


def test_network_errors_are_sanitized(monkeypatch):
    monkeypatch.setattr(hepaid.settings, "HEPAID_SECRET_KEY", "hp_test_unit")

    def raise_network_error(*args, **kwargs):
        raise httpx.ConnectError("private transport details")

    monkeypatch.setattr(hepaid.httpx, "request", raise_network_error)

    with pytest.raises(hepaid.HePaidError, match="temporarily unreachable"):
        hepaid.verify_transaction("reference")


def test_webhook_signature_uses_raw_body_and_timestamp():
    secret = "whsec_test_secret"
    raw_body = b'{"id":"evt_1","type":"ping"}'
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256
    ).hexdigest()

    assert hepaid.verify_webhook(
        raw_body, f"t={timestamp},v1={signature}", secret
    )
    assert not hepaid.verify_webhook(
        raw_body + b" ", f"t={timestamp},v1={signature}", secret
    )
    assert not hepaid.verify_webhook(
        raw_body, f"t={timestamp},v1={signature}", secret, now=int(timestamp) + 301
    )
    assert not hepaid.verify_webhook(
        raw_body, f"t={timestamp},v1={signature}", "wrong-prefix"
    )
