from decimal import Decimal
import hashlib
import hmac
import json
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import endpoints
from app.core.config import settings
from app.db import base as models  # noqa: F401 - register all model tables
from app.db.database import Base, get_db
from app.main import app
from app.models.ledger import LedgerAccount, LedgerEntry, SalaryCycle
from app.models.wallet import Wallet
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.models.ledger import WebhookEvent


@pytest.fixture
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(settings, "HEPAID_SECRET_KEY", "hp_test_unit")
    monkeypatch.setattr(
        settings, "HEPAID_CALLBACK_URL", "https://client.example/return"
    )
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[endpoints.current_user] = lambda: {
        "id": "user-test-1",
        "email": "demo@example.com",
    }
    with TestClient(app) as test_client:
        yield test_client, test_session
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_checkout_is_idempotent_and_pending_verification_does_not_credit(
    client, monkeypatch
):
    test_client, test_session = client
    created = []

    def create_transaction(**kwargs):
        created.append(kwargs)
        return {
            "id": "provider-tx-1",
            "mode": "Test",
            "reference": kwargs["reference"],
            "amount": kwargs["amount_kobo"],
            "currency": "NGN",
            "checkoutUrl": "https://checkout.example/test-token",
        }

    monkeypatch.setattr(endpoints.hepaid, "create_transaction", create_transaction)
    response = test_client.post(
        "/api/v1/salary/checkout",
        headers={"Idempotency-Key": "checkout-1"},
        json={"amount": "5000.00", "customer_name": "Demo User"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["checkoutUrl"] == "https://checkout.example/test-token"

    repeated = test_client.post(
        "/api/v1/salary/checkout",
        headers={"Idempotency-Key": "checkout-1"},
        json={"amount": "5000.00", "customer_name": "Demo User"},
    )
    assert repeated.status_code == 201
    assert repeated.json()["reference"] == body["reference"]
    assert len(created) == 1

    monkeypatch.setattr(
        endpoints.hepaid,
        "verify_transaction",
        lambda reference: {"reference": reference, "status": "Pending", "mode": "Test"},
    )
    pending = test_client.post(
        f"/api/v1/salary/checkout/{body['reference']}/verify"
    )
    assert pending.status_code == 200
    assert pending.json()["credited"] is False
    with test_session() as db:
        assert db.query(LedgerEntry).count() == 0


def test_verified_test_payment_credits_ledger_once(client, monkeypatch):
    test_client, test_session = client

    def create_transaction(**kwargs):
        return {
            "id": "provider-tx-2",
            "mode": "Test",
            "reference": kwargs["reference"],
            "amount": kwargs["amount_kobo"],
            "currency": "NGN",
            "checkoutUrl": "https://checkout.example/test-token-2",
        }

    monkeypatch.setattr(endpoints.hepaid, "create_transaction", create_transaction)
    response = test_client.post(
        "/api/v1/salary/checkout",
        headers={"Idempotency-Key": "checkout-2"},
        json={"amount": "5000.00", "customer_name": "Demo User"},
    )
    reference = response.json()["reference"]
    monkeypatch.setattr(
        endpoints.hepaid,
        "verify_transaction",
        lambda supplied_reference: {
            "reference": supplied_reference,
            "status": "Succeeded",
            "mode": "Test",
            "amount": 500000,
            "amountPaid": 500000,
            "amountRefunded": 0,
            "currency": "NGN",
        },
    )

    settled = test_client.post(f"/api/v1/salary/checkout/{reference}/verify")
    assert settled.status_code == 200
    assert settled.json() == {
        "reference": reference,
        "status": "completed",
        "credited": True,
    }
    repeated = test_client.post(f"/api/v1/salary/checkout/{reference}/verify")
    assert repeated.status_code == 200
    assert repeated.json()["credited"] is True

    with test_session() as db:
        tx = db.query(Transaction).filter_by(reference=reference).one()
        assert tx.status == "completed"
        assert Decimal(tx.amount) == Decimal("5000.00")
        assert db.query(LedgerEntry).filter_by(transaction_id=tx.id).count() == 2
        assert db.query(LedgerAccount).count() == 2


def test_confirmed_salary_automatically_executes_active_wallet_rules_once(
    client, monkeypatch
):
    test_client, test_session = client
    with test_session() as db:
        wallet = Wallet(
            user_id="user-test-1",
            name="Savings",
            balance=Decimal("0.00"),
            currency="NGN",
        )
        db.add(wallet)
        db.flush()
        db.add(
            SplitRule(
                user_id="user-test-1",
                wallet_id=wallet.id,
                rule_type="percentage",
                amount=Decimal("10.00"),
                is_active=True,
            )
        )
        wallet_id = wallet.id
        db.commit()

    monkeypatch.setattr(
        endpoints.hepaid,
        "create_transaction",
        lambda **kwargs: {
            "id": "provider-auto-cycle-tx",
            "mode": "Test",
            "reference": kwargs["reference"],
            "amount": kwargs["amount_kobo"],
            "currency": "NGN",
            "checkoutUrl": "https://checkout.example/auto-cycle-token",
        },
    )
    checkout = test_client.post(
        "/api/v1/salary/checkout",
        headers={"Idempotency-Key": "auto-cycle-checkout"},
        json={"amount": "5000.00", "customer_name": "Demo User"},
    )
    reference = checkout.json()["reference"]
    monkeypatch.setattr(
        endpoints.hepaid,
        "verify_transaction",
        lambda supplied_reference: {
            "reference": supplied_reference,
            "status": "Succeeded",
            "mode": "Test",
            "amount": 500000,
            "amountPaid": 500000,
            "amountRefunded": 0,
            "currency": "NGN",
        },
    )

    settled = test_client.post(f"/api/v1/salary/checkout/{reference}/verify")
    assert settled.status_code == 200
    result = settled.json()
    assert result["credited"] is True
    assert result["split_cycle"]["status"] == "completed"
    assert result["split_cycle"]["allocations"][0]["amount"] == "500.00"

    # The manual execute endpoint can safely retry the already-automatic cycle.
    repeated = test_client.post(
        f"/api/v1/splits/execute?salary_reference={reference}",
        headers={"Idempotency-Key": "a-different-retry-key"},
    )
    assert repeated.status_code == 200
    assert repeated.json()["cycle_id"] == result["split_cycle"]["id"]

    with test_session() as db:
        wallet = db.query(Wallet).filter_by(id=wallet_id).one()
        assert Decimal(wallet.balance) == Decimal("500.00")
        salary = db.query(Transaction).filter_by(reference=reference).one()
        assert db.query(SalaryCycle).filter_by(salary_transaction_id=salary.id).count() == 1
        assert db.query(Transaction).filter_by(transaction_type="split").count() == 1


def test_signed_hepaid_webhook_credits_once_and_deduplicates(client, monkeypatch):
    test_client, test_session = client
    monkeypatch.setattr(settings, "HEPAID_WEBHOOK_SECRET", "whsec_test_secret")
    monkeypatch.setattr(
        endpoints.hepaid,
        "create_transaction",
        lambda **kwargs: {
            "id": "provider-webhook-tx",
            "mode": "Test",
            "reference": kwargs["reference"],
            "amount": kwargs["amount_kobo"],
            "currency": "NGN",
            "checkoutUrl": "https://checkout.example/webhook-token",
        },
    )
    checkout = test_client.post(
        "/api/v1/salary/checkout",
        headers={"Idempotency-Key": "webhook-checkout"},
        json={"amount": "5000.00", "customer_name": "Demo User"},
    )
    reference = checkout.json()["reference"]
    verification_calls = []

    def verify_transaction(supplied_reference, *, timeout_seconds):
        verification_calls.append((supplied_reference, timeout_seconds))
        return {
            "reference": supplied_reference,
            "status": "Succeeded",
            "mode": "Test",
            "amount": 500000,
            "amountPaid": 500000,
            "amountRefunded": 0,
            "currency": "NGN",
        }

    monkeypatch.setattr(endpoints.hepaid, "verify_transaction", verify_transaction)
    payload = {
        "id": "evt_hepaid_1",
        "type": "payment.succeeded",
        "mode": "Test",
        "data": {"reference": reference},
    }
    raw = json.dumps(payload, separators=(",", ":")).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(
        b"whsec_test_secret", f"{timestamp}.".encode() + raw, hashlib.sha256
    ).hexdigest()
    headers = {
        "HePaid-Signature": f"t={timestamp},v1={signature}",
        "HePaid-Event-Id": payload["id"],
        "HePaid-Event-Type": payload["type"],
        "Content-Type": "application/json",
    }

    response = test_client.post("/api/v1/webhooks/hepaid", content=raw, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "credited"
    repeated = test_client.post(
        "/api/v1/webhooks/hepaid", content=raw, headers=headers
    )
    assert repeated.status_code == 200
    assert repeated.json()["duplicate"] is True
    assert len(verification_calls) == 1
    assert verification_calls[0] == (reference, 7.0)

    with test_session() as db:
        tx = db.query(Transaction).filter_by(reference=reference).one()
        assert tx.status == "completed"
        assert db.query(LedgerEntry).filter_by(transaction_id=tx.id).count() == 2
        assert db.query(WebhookEvent).filter_by(provider="hepaid").count() == 1


def test_hepaid_webhook_rejects_invalid_signature(client, monkeypatch):
    test_client, test_session = client
    monkeypatch.setattr(settings, "HEPAID_WEBHOOK_SECRET", "whsec_test_secret")
    payload = {"id": "evt_bad_signature", "type": "ping", "mode": "Test", "data": {}}
    raw = json.dumps(payload).encode()
    response = test_client.post(
        "/api/v1/webhooks/hepaid",
        content=raw,
        headers={
            "HePaid-Signature": "t=1,v1=" + "0" * 64,
            "HePaid-Event-Id": payload["id"],
            "HePaid-Event-Type": payload["type"],
        },
    )
    assert response.status_code == 401
    with test_session() as db:
        assert db.query(WebhookEvent).filter_by(provider="hepaid").count() == 0
