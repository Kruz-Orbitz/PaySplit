"""Authenticated MVP endpoints. Payment execution is intentionally not simulated."""
from decimal import Decimal, ROUND_HALF_UP
import hashlib, json
import re
from uuid import uuid4
from datetime import datetime, timezone
import csv, io
from fastapi.responses import StreamingResponse
from fastapi import APIRouter, Depends, HTTPException, Request, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from supabase import create_client

from app.core.config import settings
from app.db.database import get_db
from app.models.wallet import Wallet
from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.models.ledger import LedgerAccount, LedgerEntry, SalaryCycle, WebhookEvent, KYCProfile, AuditLog
from app.models.ledger import CollectionAccount
from app.schemas.wallet import WalletCreate, WalletResponse
from app.schemas.beneficiary import BeneficiaryCreate, BeneficiaryResponse
from app.schemas.split_rule import SplitRuleCreate, SplitRuleResponse
from app.schemas.transaction import TransactionResponse
from app.schemas.user import UserSignUp, UserSignIn
from app.schemas.payments import CollectionAccountCreate, SalaryCheckoutCreate
from app.schemas.kyc import NinjaVerifyRequest
from app.services.split_engine import balance as ledger_balance, get_or_create_account
from app.services.transaction_service import record_salary_credit
from app.services.paystack_service import settle_payout
from app.tasks.scheduler import run_salary_cycle, dispatch_beneficiary_payouts
from app.integrations import dojah, paystack, hepaid, ninja

router = APIRouter()
bearer = HTTPBearer(auto_error=False)
CENT = Decimal("0.01")


def _signup_failure_detail(exc: Exception, email: str = "", password: str = "") -> str:
    raw_message = getattr(exc, "message", None) or str(exc) or repr(exc)
    message = str(raw_message).lower()
    raw_code = getattr(exc, "code", None)
    code = str(raw_code).lower() if raw_code else ""
    text = f"{code} {message}"
    if settings.APP_ENV == "development" and settings.DEBUG:
        if "already registered" in text or "already exists" in text or "user_already_exists" in text:
            return "This account may already exist; check Supabase Auth users, then try login or password reset."
        if "rate limit" in text or "too many requests" in text:
            return "Supabase email rate limit reached; wait before retrying."
        if "password" in text or "weak_password" in text or "compromised" in text:
            return "Supabase rejected the password policy; choose a new, longer password."
        if "invalid api key" in text or "apikey" in text or "unauthorized" in text:
            return "Supabase rejected the project key; confirm the URL and publishable key are from the same project."
        if "smtp" in text or "error sending" in text or "email provider" in text:
            return "Supabase could not send the confirmation email; check the Auth email provider settings."
        safe_message = str(raw_message)
        for sensitive in (settings.SUPABASE_KEY, email, password):
            if sensitive:
                safe_message = safe_message.replace(sensitive, "[redacted]")
        safe_message = re.sub(
            r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
            "[email redacted]",
            safe_message,
        )
        safe_message = re.sub(
            r"(?i)(password\s*[=:]\s*)[^,\s}\"]+", r"\1[redacted]", safe_message
        )
        if safe_message.strip():
            return f"Supabase signup failed: {safe_message[:180]}"
        error_code = code or type(exc).__name__
        return f"Supabase signup failed ({error_code}); check Supabase Auth logs."
    return "Registration failed; check the email and password requirements."


@router.post("/auth/register")
def register(body: UserSignUp):
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise HTTPException(503, "Supabase Auth is not configured")
    try:
        result = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY).auth.sign_up({"email": body.email, "password": body.password})
        return {"user": result.user.model_dump() if result.user else None,
                "session": result.session.model_dump() if result.session else None,
                "message": "Check your email if confirmation is enabled."}
    except Exception as exc:
        raise HTTPException(400, _signup_failure_detail(exc, body.email, body.password))


@router.post("/auth/login")
def login(body: UserSignIn):
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise HTTPException(503, "Supabase Auth is not configured")
    try:
        result = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY).auth.sign_in_with_password({"email": body.email, "password": body.password})
        return {"user": result.user.model_dump(), "session": result.session.model_dump() if result.session else None}
    except Exception:
        raise HTTPException(401, "Invalid email or password")


def current_user(auth: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if not auth or auth.scheme.lower() != "bearer":
        raise HTTPException(401, "Bearer access token required")
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise HTTPException(503, "Supabase Auth is not configured")
    try:
        user = create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY).auth.get_user(auth.credentials).user
        if not user or not user.id:
            raise ValueError("Invalid user")
        return {"id": str(user.id), "email": user.email}
    except Exception:
        raise HTTPException(401, "Invalid or expired access token")


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return user


@router.post("/wallets", response_model=WalletResponse, status_code=201)
def create_wallet(body: WalletCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = Wallet(user_id=user["id"], name=body.name, balance=Decimal("0.00"), currency="NGN")
    db.add(row); db.commit(); db.refresh(row)
    return row


@router.get("/wallets", response_model=list[WalletResponse])
def list_wallets(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    return db.query(Wallet).filter(Wallet.user_id == user["id"]).all()


@router.put("/wallets/{wallet_id}", response_model=WalletResponse)
def update_wallet(wallet_id: int, body: WalletCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Wallet).filter(Wallet.id == wallet_id, Wallet.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Wallet not found")
    row.name = body.name
    db.add(AuditLog(user_id=user["id"], action="wallet.updated", resource_type="wallet", resource_id=str(row.id)))
    db.commit(); db.refresh(row)
    return row


@router.delete("/wallets/{wallet_id}", status_code=204)
def delete_wallet(wallet_id: int, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Wallet).filter(Wallet.id == wallet_id, Wallet.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Wallet not found")
    if row.balance: raise HTTPException(409, "Wallet with a nonzero balance cannot be deleted")
    db.delete(row); db.commit()


@router.post("/beneficiaries", response_model=BeneficiaryResponse, status_code=201)
def create_beneficiary(body: BeneficiaryCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = Beneficiary(user_id=user["id"], **body.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return row


@router.put("/beneficiaries/{beneficiary_id}", response_model=BeneficiaryResponse)
def update_beneficiary(beneficiary_id: int, body: BeneficiaryCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Beneficiary).filter(Beneficiary.id == beneficiary_id, Beneficiary.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Beneficiary not found")
    for key, value in body.model_dump().items(): setattr(row, key, value)
    db.add(AuditLog(user_id=user["id"], action="beneficiary.updated", resource_type="beneficiary", resource_id=str(row.id)))
    db.commit(); db.refresh(row)
    return row


@router.get("/beneficiaries", response_model=list[BeneficiaryResponse])
def list_beneficiaries(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    return db.query(Beneficiary).filter(Beneficiary.user_id == user["id"]).all()


@router.delete("/beneficiaries/{beneficiary_id}", status_code=204)
def delete_beneficiary(beneficiary_id: int, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Beneficiary).filter(Beneficiary.id == beneficiary_id, Beneficiary.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Beneficiary not found")
    if db.query(SplitRule).filter(SplitRule.beneficiary_id == row.id, SplitRule.is_active.is_(True)).first():
        raise HTTPException(409, "Disable rules using this beneficiary first")
    db.delete(row); db.commit()


def _validate_target(body: SplitRuleCreate, db: Session, uid: str):
    if body.wallet_id:
        ok = db.query(Wallet).filter(Wallet.id == body.wallet_id, Wallet.user_id == uid).first()
    else:
        ok = db.query(Beneficiary).filter(Beneficiary.id == body.beneficiary_id, Beneficiary.user_id == uid).first()
    if not ok: raise HTTPException(404, "Split destination not found")


@router.post("/split-rules", response_model=SplitRuleResponse, status_code=201)
def create_rule(body: SplitRuleCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    _validate_target(body, db, user["id"])
    row = SplitRule(user_id=user["id"], **body.model_dump())
    db.add(row); db.commit(); db.refresh(row)
    return row


@router.put("/split-rules/{rule_id}", response_model=SplitRuleResponse)
def update_rule(rule_id: int, body: SplitRuleCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(SplitRule).filter(SplitRule.id == rule_id, SplitRule.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Split rule not found")
    _validate_target(body, db, user["id"])
    for key, value in body.model_dump().items(): setattr(row, key, value)
    db.commit(); db.refresh(row)
    return row


@router.get("/split-rules", response_model=list[SplitRuleResponse])
def list_rules(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    return db.query(SplitRule).filter(SplitRule.user_id == user["id"]).all()


@router.delete("/split-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(SplitRule).filter(SplitRule.id == rule_id, SplitRule.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Split rule not found")
    db.delete(row); db.commit()


@router.get("/transactions", response_model=list[TransactionResponse])
def transactions(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    return db.query(Transaction).filter(Transaction.user_id == user["id"]).order_by(Transaction.created_at.desc()).limit(200).all()


@router.get("/transactions/{reference}/receipt")
def receipt(reference: str, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Transaction).filter(Transaction.reference == reference, Transaction.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "Transaction not found")
    return {"reference": row.reference, "type": row.transaction_type, "amount": str(row.amount), "currency": row.currency, "status": row.status, "description": row.description, "created_at": row.created_at}


@router.get("/statements.csv")
def statement(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    rows = db.query(Transaction).filter(Transaction.user_id == user["id"]).order_by(Transaction.created_at.asc()).all()
    stream = io.StringIO(); writer = csv.writer(stream)
    writer.writerow(["reference", "type", "amount", "currency", "status", "description", "created_at"])
    for row in rows: writer.writerow([row.reference, row.transaction_type, str(row.amount), row.currency, row.status, row.description or "", row.created_at.isoformat() if row.created_at else ""])
    stream.seek(0)
    return StreamingResponse(iter([stream.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=paysplit-statement.csv"})


@router.post("/splits/preview")
def preview_split(salary_amount: Decimal, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    if salary_amount <= 0 or salary_amount.quantize(CENT) != salary_amount:
        raise HTTPException(422, "salary_amount must be positive and have at most 2 decimal places")
    rules = db.query(SplitRule).filter(SplitRule.user_id == user["id"], SplitRule.is_active.is_(True)).all()
    total = Decimal("0")
    allocations = []
    for rule in rules:
        value = (salary_amount * rule.amount / 100 if rule.rule_type == "percentage" else rule.amount).quantize(CENT, rounding=ROUND_HALF_UP)
        total += value
        allocations.append({"rule_id": rule.id, "wallet_id": rule.wallet_id, "beneficiary_id": rule.beneficiary_id, "amount": str(value)})
    if total > salary_amount:
        raise HTTPException(409, f"Active rules allocate {total}, more than salary {salary_amount}")
    return {"salary_amount": str(salary_amount), "allocations": allocations, "unallocated": str(salary_amount-total)}


@router.post("/splits/execute")
def execute_split(salary_reference: str, cycle_key: str = Header(alias="Idempotency-Key"), db: Session = Depends(get_db), user: dict = Depends(current_user)):
    tx = db.query(Transaction).filter(Transaction.reference == salary_reference, Transaction.user_id == user["id"], Transaction.transaction_type == "salary_in", Transaction.status == "completed").with_for_update().first()
    if not tx: raise HTTPException(404, "Settled salary transaction not found")
    if not cycle_key or len(cycle_key) > 100: raise HTTPException(422, "Idempotency-Key is required and must be at most 100 characters")
    existing_cycle = db.query(SalaryCycle).filter(
        SalaryCycle.salary_transaction_id == tx.id
    ).first()
    try:
        cycle, rows = run_salary_cycle(db, user["id"], tx)
        if not cycle:
            raise ValueError("No salary cycle was created")
        if not existing_cycle:
            db.add(AuditLog(user_id=user["id"], action="salary_split.executed", resource_type="salary_cycle", resource_id=str(cycle.id)))
        db.commit()
        allocations = dispatch_beneficiary_payouts(db, rows)
        return {"cycle_id": cycle.id, "status": cycle.status, "allocations": allocations}
    except ValueError as exc:
        db.rollback(); raise HTTPException(409, str(exc))


@router.get("/balances")
def balances(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    rows = db.query(LedgerAccount).filter(LedgerAccount.user_id == user["id"]).all()
    return [{"account_type": r.account_type, "wallet_id": r.wallet_id, "beneficiary_id": r.beneficiary_id, "currency": r.currency, "balance": str(ledger_balance(db, r.id))} for r in rows]


@router.post("/salary/checkout", status_code=201)
def create_salary_checkout(body: SalaryCheckoutCreate, idempotency_key: str = Header(alias="Idempotency-Key"),
                           db: Session = Depends(get_db), user: dict = Depends(current_user)):
    if not settings.HEPAID_SECRET_KEY:
        raise HTTPException(503, "HePaid test key is not configured in the local environment")
    if not user.get("email"): raise HTTPException(422, "A verified email address is required")
    if not idempotency_key or len(idempotency_key) > 100: raise HTTPException(422, "Idempotency-Key is required and must be at most 100 characters")
    if body.amount.quantize(CENT) != body.amount or body.amount > Decimal("9999999999999.99"):
        raise HTTPException(422, "Amount must be NGN with at most 2 decimal places")
    scoped = hashlib.sha256(f"{user['id']}:{idempotency_key}".encode()).hexdigest()
    tx = db.query(Transaction).filter(Transaction.idempotency_key == scoped).first()
    if tx:
        if tx.user_id != user["id"] or tx.provider != "hepaid" or Decimal(tx.amount) != body.amount:
            raise HTTPException(409, "Idempotency-Key was already used for a different request")
        if tx.checkout_url:
            return {"reference": tx.reference, "amount": str(tx.amount), "currency": "NGN", "status": tx.status, "checkoutUrl": tx.checkout_url}
    else:
        reference = f"psh_{scoped[:48]}"
        tx = Transaction(user_id=user["id"], reference=reference, transaction_type="salary_in", amount=body.amount,
                         currency="NGN", status="pending", provider="hepaid", provider_reference=reference,
                         description="HePaid hosted salary collection", idempotency_key=scoped)
        db.add(tx); db.flush()
        db.add(AuditLog(user_id=user["id"], action="salary.checkout_created", resource_type="transaction", resource_id=reference))
        db.commit()
    amount_kobo = int(body.amount * 100)
    try:
        result = hepaid.create_transaction(reference=tx.reference, amount_kobo=amount_kobo, email=user["email"],
                                           name=body.customer_name, description="PaySplit salary collection",
                                           callback_url=settings.HEPAID_CALLBACK_URL, idempotency_key=scoped)
    except hepaid.HePaidError as exc:
        raise HTTPException(502, str(exc))
    if (str(result.get("mode", "")).lower() != "test" or result.get("reference") != tx.reference or
            int(result.get("amount", -1)) != amount_kobo or result.get("currency") != "NGN" or
            not result.get("checkoutUrl")):
        raise HTTPException(502, "HePaid response did not match the test checkout request")
    tx.provider_transaction_id = str(result.get("id", "")) or None
    tx.checkout_url = str(result["checkoutUrl"])
    db.commit()
    return {"reference": tx.reference, "amount": str(tx.amount), "currency": "NGN", "status": "pending", "checkoutUrl": tx.checkout_url}


@router.post("/salary/checkout/{reference}/verify")
def verify_salary_checkout(reference: str, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    tx = db.query(Transaction).filter(Transaction.reference == reference, Transaction.user_id == user["id"],
                                      Transaction.transaction_type == "salary_in", Transaction.provider == "hepaid").with_for_update().first()
    if not tx: raise HTTPException(404, "HePaid checkout not found")
    if tx.status == "completed": return {"reference": tx.reference, "status": "completed", "credited": True}
    try:
        verified = hepaid.verify_transaction(tx.reference)
    except hepaid.HePaidError as exc:
        raise HTTPException(502, str(exc))
    status = str(verified.get("status", "")).lower()
    amount_kobo = int(Decimal(tx.amount) * 100)
    if status in {"failed", "abandoned"}:
        tx.status = "failed"; db.commit()
        return {"reference": tx.reference, "status": "failed", "credited": False}
    if status != "succeeded":
        return {"reference": tx.reference, "status": status or "pending", "credited": False}
    if (verified.get("reference") != tx.reference or verified.get("currency") != "NGN" or
            int(verified.get("amount", -1)) != amount_kobo or int(verified.get("amountPaid", -1)) != amount_kobo or
            int(verified.get("amountRefunded", 0)) != 0 or str(verified.get("mode", "")).lower() != "test"):
        raise HTTPException(409, "HePaid verification result did not match the expected test payment")
    try:
        record_salary_credit(db, user["id"], tx.reference, Decimal(tx.amount), tx.idempotency_key or tx.reference)
        db.add(AuditLog(user_id=user["id"], action="salary.checkout_verified", resource_type="transaction", resource_id=tx.reference))
        cycle, split_rows = run_salary_cycle(db, user["id"], tx, only_if_rules=True)
        if cycle:
            db.add(AuditLog(user_id=user["id"], action="salary_split.automatically_executed", resource_type="salary_cycle", resource_id=str(cycle.id)))
        db.commit()
    except ValueError as exc:
        db.rollback(); raise HTTPException(409, str(exc))
    response = {"reference": tx.reference, "status": "completed", "credited": True}
    if cycle:
        response["split_cycle"] = {
            "id": cycle.id,
            "status": cycle.status,
            "allocations": dispatch_beneficiary_payouts(db, split_rows),
        }
    return response


@router.post("/webhooks/hepaid")
async def hepaid_webhook(
    request: Request,
    hepaid_signature: str = Header(default="", alias="HePaid-Signature"),
    hepaid_event_id: str = Header(default="", alias="HePaid-Event-Id"),
    hepaid_event_type: str = Header(default="", alias="HePaid-Event-Type"),
    db: Session = Depends(get_db),
):
    if not settings.HEPAID_WEBHOOK_SECRET:
        raise HTTPException(503, "HePaid webhook secret is not configured")
    raw = await request.body()
    if len(raw) > 1_000_000:
        raise HTTPException(413, "Webhook payload is too large")
    if not hepaid.verify_webhook(raw, hepaid_signature, settings.HEPAID_WEBHOOK_SECRET):
        raise HTTPException(401, "Invalid HePaid webhook signature")
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid JSON payload")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Webhook payload must be a JSON object")
    event_id = hepaid_event_id.strip()
    event_type = hepaid_event_type.strip()
    if (not event_id or len(event_id) > 180 or payload.get("id") != event_id or
            not event_type or payload.get("type") != event_type):
        raise HTTPException(400, "Webhook event headers do not match the payload")

    payload_hash = hashlib.sha256(raw).hexdigest()
    event = db.query(WebhookEvent).filter(
        WebhookEvent.provider == "hepaid", WebhookEvent.event_id == event_id
    ).with_for_update().first()
    if event and event.payload_hash != payload_hash:
        raise HTTPException(409, "HePaid event ID was reused with a different payload")
    if event and event.status in {"processed", "ignored", "unmatched", "rejected"}:
        return {"ok": True, "duplicate": True, "status": event.status}
    if not event:
        event = WebhookEvent(provider="hepaid", event_id=event_id,
                             payload_hash=payload_hash, status="received")
        db.add(event)
        db.flush()

    if str(payload.get("mode", "")).lower() != "test":
        event.status = "ignored"
        db.commit()
        return {"ok": True, "status": "ignored_live_event"}
    if event_type == "ping":
        event.status = "processed"
        db.commit()
        return {"ok": True, "status": "ping_received"}
    if event_type not in {"payment.succeeded", "payment.failed"}:
        event.status = "ignored"
        db.commit()
        return {"ok": True, "status": "ignored"}

    data = payload.get("data")
    reference = str(data.get("reference", "")) if isinstance(data, dict) else ""
    if not reference:
        event.status = "rejected"
        db.commit()
        return {"ok": True, "status": "missing_reference"}
    tx = db.query(Transaction).filter(
        Transaction.reference == reference,
        Transaction.provider == "hepaid",
        Transaction.transaction_type == "salary_in",
    ).with_for_update().first()
    if not tx:
        event.status = "unmatched"
        db.commit()
        return {"ok": True, "status": "unmatched"}
    if tx.status == "completed":
        event.status = "processed"
        db.commit()
        return {"ok": True, "status": "already_credited"}

    try:
        verified = hepaid.verify_transaction(reference, timeout_seconds=7.0)
    except hepaid.HePaidError as exc:
        event.status = "retry"
        db.commit()
        raise HTTPException(503, str(exc))

    state = str(verified.get("status", "")).lower()
    try:
        amount_kobo = int(Decimal(tx.amount) * 100)
        verified_amount = int(verified.get("amount", -1))
        amount_paid = int(verified.get("amountPaid", -1))
        amount_refunded = int(verified.get("amountRefunded", 0))
    except (ValueError, TypeError):
        amount_kobo = verified_amount = amount_paid = -1
        amount_refunded = 0
    matches = (
        verified.get("reference") == tx.reference and
        verified.get("currency") == "NGN" and
        verified_amount == amount_kobo and
        str(verified.get("mode", "")).lower() == "test"
    )
    if not matches:
        event.status = "rejected"
        db.commit()
        return {"ok": True, "status": "verification_mismatch"}
    if state == "succeeded" and (amount_paid != amount_kobo or amount_refunded != 0):
        event.status = "rejected"
        db.commit()
        return {"ok": True, "status": "verification_mismatch"}
    if state == "succeeded":
        try:
            record_salary_credit(db, tx.user_id, tx.reference, Decimal(tx.amount),
                                 tx.idempotency_key or event_id)
            db.add(AuditLog(user_id=tx.user_id, action="salary.checkout_verified",
                            resource_type="transaction", resource_id=tx.reference))
            cycle, split_rows = run_salary_cycle(db, tx.user_id, tx, only_if_rules=True)
            if cycle:
                db.add(AuditLog(user_id=tx.user_id, action="salary_split.automatically_executed",
                                resource_type="salary_cycle", resource_id=str(cycle.id)))
        except ValueError as exc:
            db.rollback()
            raise HTTPException(409, str(exc))
        event.status = "processed"
        db.commit()
        response = {"ok": True, "status": "credited"}
        if cycle:
            response["split_cycle"] = {
                "id": cycle.id,
                "status": cycle.status,
                "allocations": dispatch_beneficiary_payouts(db, split_rows),
            }
        return response
    if state in {"failed", "abandoned"}:
        tx.status = "failed"
        event.status = "processed"
        db.commit()
        return {"ok": True, "status": "failed"}

    event.status = "retry"
    db.commit()
    raise HTTPException(503, "HePaid transaction status is not final; retry webhook")


@router.post("/payouts/{split_reference}/reconcile")
def reconcile_payout(split_reference: str, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(Transaction).filter(Transaction.reference == split_reference, Transaction.user_id == user["id"],
                                       Transaction.transaction_type == "split", Transaction.beneficiary_id.isnot(None)).first()
    if not row or row.status not in {"initiating", "processing", "otp_required"} or not row.provider_reference:
        raise HTTPException(404, "No pending provider payout found")
    try:
        verified = paystack.verify_transfer(row.provider_reference)
        if not verified:
            beneficiary = db.query(Beneficiary).filter(Beneficiary.id == row.beneficiary_id, Beneficiary.user_id == user["id"]).first()
            if not beneficiary: raise HTTPException(404, "Beneficiary not found")
            recipient_code = beneficiary.provider_recipient_code
            if not recipient_code:
                recipient = paystack.create_transfer_recipient(beneficiary.name, beneficiary.account_number, beneficiary.bank_code)
                recipient_code = recipient.get("recipient_code")
                beneficiary.provider_recipient_code = recipient_code; db.commit()
            paystack.initiate_transfer(int(Decimal(row.amount) * 100), recipient_code, row.provider_reference, "PaySplit salary allocation")
            return {"reference": row.reference, "status": "processing"}
    except paystack.PaystackError as exc:
        raise HTTPException(502, str(exc))
    state = str(verified.get("status", "")).lower()
    if state == "success": settle_payout(db, row, succeeded=True)
    elif state in {"failed", "reversed"}: settle_payout(db, row, succeeded=False)
    return {"reference": row.reference, "status": state or row.status}


def _collection_payload(row: CollectionAccount):
    return {"status": row.status, "bank_name": row.bank_name, "account_name": row.account_name,
            "account_number": row.account_number, "currency": row.currency}


@router.post("/collection-account", status_code=202)
def create_collection_account(body: CollectionAccountCreate, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    if settings.PAYSTACK_MODE != "test": raise HTTPException(403, "This build is locked to Paystack test mode")
    if not user.get("email"): raise HTTPException(422, "A verified email address is required")
    if not body.consent: raise HTTPException(422, "Customer consent is required for Paystack account assignment")
    profile = db.query(KYCProfile).filter(KYCProfile.user_id == user["id"], KYCProfile.status == "verified", KYCProfile.tier >= 1).first()
    if not profile or profile.country != "NG": raise HTTPException(403, "Complete Nigerian Dojah KYC before requesting a Paystack NGN account")
    email = user["email"].lower()
    row = db.query(CollectionAccount).filter(CollectionAccount.user_id == user["id"]).first()
    if row and row.status == "active": return _collection_payload(row)
    if row and row.status in {"assigning", "identifying"}: return _collection_payload(row)
    if not row:
        row = CollectionAccount(user_id=user["id"], provider="paystack", provider_email=email,
                                provider_customer_code=None, account_number=None, account_name=None,
                                bank_name=None, status="assigning")
        db.add(row)
    else:
        row.status = "assigning"; row.provider_email = email
    db.add(AuditLog(user_id=user["id"], action="collection_account.requested", resource_type="collection_account", resource_id=user["id"]))
    db.commit()
    try:
        paystack.assign_dedicated_account(email, body.first_name, body.last_name, body.phone,
                                          body.bvn, body.account_number, body.bank_code)
    except paystack.PaystackError as exc:
        raise HTTPException(502, str(exc))
    return _collection_payload(row)


@router.get("/collection-account")
def get_collection_account(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(CollectionAccount).filter(CollectionAccount.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "No collection account requested")
    return _collection_payload(row)


@router.post("/collection-account/refresh")
def refresh_collection_account(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    row = db.query(CollectionAccount).filter(CollectionAccount.user_id == user["id"]).first()
    if not row: raise HTTPException(404, "No collection account request found")
    try:
        customer = paystack.get_customer(row.provider_customer_code or row.provider_email)
    except paystack.PaystackError as exc:
        raise HTTPException(502, str(exc))
    dva = customer.get("dedicated_account") or {}
    if dva.get("account_number"):
        row.provider_customer_code = customer.get("customer_code")
        row.account_number = str(dva["account_number"])
        row.account_name = str(dva.get("account_name", ""))
        row.bank_name = str((dva.get("bank") or {}).get("name", ""))
        row.status = "active"
        db.commit()
    return _collection_payload(row)


def _paystack_event_id(payload: dict, data: dict, raw: bytes) -> str:
    identity = data.get("id") or data.get("reference") or data.get("customer_code") or (data.get("customer") or {}).get("customer_code")
    return f"{payload.get('event', 'unknown')}:{identity}"[:180] if identity else hashlib.sha256(raw).hexdigest()


def _process_paystack_transfer_event(db: Session, event: WebhookEvent, data: dict, event_type: str):
    reference = str(data.get("reference", ""))
    if not reference:
        event.status = "ignored"; db.commit(); return {"ok": True, "status": "ignored"}
    try:
        verified = paystack.verify_transfer(reference)
    except paystack.PaystackError as exc:
        db.rollback(); raise HTTPException(503, str(exc))
    state = str(verified.get("status", "")).lower()
    amount = int(data.get("amount", -1))
    split_tx = db.query(Transaction).filter(Transaction.transaction_type == "split", Transaction.provider_reference == reference).with_for_update().first()
    if not split_tx:
        event.status = "unmatched"; db.commit(); return {"ok": True, "status": "unmatched"}
    if int(verified.get("amount", -2)) != amount or amount != int(Decimal(split_tx.amount) * 100):
        db.rollback(); raise HTTPException(409, "Paystack transfer amount mismatch")
    success = event_type == "transfer.success" and state == "success"
    failure = event_type == "transfer.failed" and state in {"failed", "reversed"}
    if not success and not failure:
        db.rollback(); raise HTTPException(409, "Paystack transfer verification is not final")
    settle_payout(db, split_tx, succeeded=success)
    event.status = "processed"; db.commit()
    return {"ok": True, "status": "completed" if success else "failed"}


@router.post("/webhooks/paystack")
async def paystack_webhook(request: Request, paystack_signature: str = Header(default="", alias="Paystack-Signature"),
                           x_paystack_signature: str = Header(default="", alias="X-Paystack-Signature"),
                           db: Session = Depends(get_db)):
    raw = await request.body()
    try:
        valid = paystack.verify_webhook(raw, paystack_signature, x_paystack_signature)
    except paystack.PaystackError as exc:
        raise HTTPException(503, str(exc))
    if not valid: raise HTTPException(401, "Invalid Paystack webhook signature")
    try: payload = json.loads(raw)
    except Exception: raise HTTPException(400, "Invalid JSON payload")
    event_type = str(payload.get("event", "")); data = payload.get("data") or {}
    event_id = _paystack_event_id(payload, data, raw)
    old = db.query(WebhookEvent).filter(WebhookEvent.provider == "paystack", WebhookEvent.event_id == event_id).first()
    if old and old.status == "processed": return {"ok": True, "duplicate": True}
    event = old or WebhookEvent(provider="paystack", event_id=event_id,
                                payload_hash=hashlib.sha256(raw).hexdigest(), status="received")
    if not old: db.add(event); db.flush()

    if event_type in {"customeridentification.success", "customeridentification.failed"}:
        email = str(data.get("email", "")).lower()
        account = db.query(CollectionAccount).filter(CollectionAccount.provider_email == email).with_for_update().first()
        if account:
            account.provider_customer_code = data.get("customer_code") or account.provider_customer_code
            account.status = "identifying" if event_type.endswith("success") else "failed"
        event.status = "processed"; db.commit()
        return {"ok": True, "status": account.status if account else "unmatched"}

    if event_type in {"dedicatedaccount.assign.success", "dedicatedaccount.assign.failed"}:
        customer = data.get("customer") or {}; email = str(customer.get("email", "")).lower()
        account = db.query(CollectionAccount).filter(CollectionAccount.provider_email == email).with_for_update().first()
        dva = data.get("dedicated_account") or {}
        if account and event_type.endswith("success") and dva.get("account_number"):
            account.provider_customer_code = customer.get("customer_code")
            account.account_number = str(dva["account_number"])
            account.account_name = str(dva.get("account_name", ""))
            account.bank_name = str((dva.get("bank") or {}).get("name", ""))
            account.status = "active"
        elif account: account.status = "failed"
        event.status = "processed"; db.commit()
        return {"ok": True, "status": account.status if account else "unmatched"}

    if event_type == "charge.success":
        reference = str(data.get("reference", "")); customer_code = (data.get("customer") or {}).get("customer_code")
        authorization = data.get("authorization") or {}
        if not reference or authorization.get("channel") != "dedicated_nuban":
            event.status = "ignored"; db.commit(); return {"ok": True, "status": "ignored"}
        account = db.query(CollectionAccount).filter(CollectionAccount.provider_customer_code == customer_code, CollectionAccount.status == "active").first()
        if not account:
            event.status = "unmatched"; db.commit(); return {"ok": True, "status": "unmatched"}
        try: verified = paystack.verify_transaction(reference)
        except paystack.PaystackError as exc:
            db.rollback(); raise HTTPException(503, str(exc))
        amount_kobo = int(data.get("amount", -1))
        if (verified.get("status") != "success" or verified.get("currency") != "NGN" or
                int(verified.get("amount", -2)) != amount_kobo or
                (verified.get("customer") or {}).get("customer_code") != account.provider_customer_code):
            db.rollback(); raise HTTPException(409, "Paystack transaction verification did not match the webhook")
        existing = db.query(Transaction).filter(Transaction.provider_reference == reference, Transaction.transaction_type == "salary_in").first()
        if not existing:
            ngn_amount = (Decimal(amount_kobo) / Decimal(100)).quantize(CENT)
            tx = Transaction(user_id=account.user_id, reference=f"salary_{reference}"[:100], provider_reference=reference, provider="paystack",
                             transaction_type="salary_in", amount=ngn_amount, currency="NGN", status="pending",
                             description="Paystack dedicated account salary credit",
                             idempotency_key=hashlib.sha256(f"paystack:salary:{reference}".encode()).hexdigest())
            db.add(tx); db.flush()
            existing = tx
        try:
            if existing.status != "completed":
                record_salary_credit(db, account.user_id, existing.reference, Decimal(amount_kobo) / Decimal(100), event_id)
            previous_cycle = db.query(SalaryCycle.id).filter(
                SalaryCycle.salary_transaction_id == existing.id
            ).first()
            cycle, split_rows = run_salary_cycle(db, account.user_id, existing, only_if_rules=True)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(409, str(exc))
        if cycle and not previous_cycle:
            db.add(AuditLog(user_id=account.user_id, action="salary_split.automatically_executed",
                            resource_type="salary_cycle", resource_id=str(cycle.id)))
        event.status = "processed"; db.commit()
        response = {"ok": True, "status": "credited"}
        if cycle:
            response["split_cycle"] = {
                "id": cycle.id,
                "status": cycle.status,
                "allocations": dispatch_beneficiary_payouts(db, split_rows),
            }
        return response

    if event_type in {"transfer.success", "transfer.failed"}:
        return _process_paystack_transfer_event(db, event, data, event_type)
    event.status = "ignored"; db.commit()
    return {"ok": True, "status": "ignored"}


@router.post("/kyc/session")
def create_kyc_session(country: str = "NG", db: Session = Depends(get_db), user: dict = Depends(current_user)):
    country = country.upper()
    provider = "ninja" if settings.NINJA_API_KEY or settings.NINJA_FLOW_ID else "dojah"
    if provider == "ninja":
        if country != "NG":
            raise HTTPException(422, "Ninja hosted KYC currently supports Nigerian identity verification only")
        if not settings.NINJA_API_KEY or not settings.NINJA_FLOW_ID:
            raise HTTPException(503, "Configure NINJA_API_KEY and NINJA_FLOW_ID in the service environment")
    else:
        if not settings.DOJAH_WIDGET_ID:
            raise HTTPException(503, "Configure a Dojah EasyOnboard widget, or configure a Ninja sandbox API key and flow ID")
        if country not in {"NG", "GH", "KE", "UG", "ZA", "ZW", "GB", "CA"}:
            raise HTTPException(422, "Country is not enabled in this Dojah KYC flow")
    profile = db.query(KYCProfile).filter(KYCProfile.user_id == user["id"]).first()
    reference = f"PS-{uuid4().hex}"
    if not profile:
        profile = KYCProfile(user_id=user["id"], country=country, provider=provider, status="pending", provider_reference=reference)
        db.add(profile)
    else:
        profile.status = "pending"; profile.provider_reference = reference; profile.country = country; profile.provider = provider
    if provider == "ninja":
        if not user.get("email"):
            raise HTTPException(422, "A verified account email is required to create a hosted KYC link")
        try:
            verification_url = ninja.create_verification_link(reference=reference, email=user["email"])
        except ninja.NinjaError as exc:
            raise HTTPException(502, str(exc)) from exc
        db.commit()
        return {"provider": "ninja", "reference_id": reference, "verification_url": verification_url,
                "note": "Open this one-time hosted link to complete sandbox identity verification."}
    db.commit()
    return {"widget_id": settings.DOJAH_WIDGET_ID, "reference_id": reference, "provider": "dojah", "note": "Launch the configured EasyOnboard widget and pass this reference_id as the flow reference/metadata. Do not send NIN/BVN through this API."}


@router.get("/kyc/status")
def kyc_status(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    profile = db.query(KYCProfile).filter(KYCProfile.user_id == user["id"]).first()
    if not profile: return {"status": "unverified", "tier": 0, "country": "NG"}
    return {"status": profile.status, "tier": profile.tier, "country": profile.country, "verified_at": profile.verified_at}


@router.post("/kyc/verify")
def verify_kyc(body: NinjaVerifyRequest, db: Session = Depends(get_db), user: dict = Depends(current_user)):
    """Verify a Nigerian NIN/BVN in Ninja sandbox without persisting the submitted ID."""
    reference = f"PS-{uuid4().hex}"
    try:
        result = ninja.verify_identity(
            reference=reference,
            id_type=body.id_type,
            id_number=body.id_number,
            first_name=body.first_name,
            last_name=body.last_name,
            date_of_birth=body.date_of_birth,
        )
    except ninja.NinjaError as exc:
        code = 503 if "unreachable" in str(exc) or "unavailable" in str(exc) else 502
        raise HTTPException(code, str(exc)) from exc
    profile = db.query(KYCProfile).filter(KYCProfile.user_id == user["id"]).first()
    if not profile:
        profile = KYCProfile(user_id=user["id"], country="NG", provider="ninja")
        db.add(profile)
    profile.country = "NG"
    profile.provider = "ninja"
    profile.provider_reference = reference
    recommendation = result["recommendation"]
    profile.status = "verified" if result["verified"] else ("review" if recommendation == "review" else "failed")
    profile.tier = 1 if result["verified"] else 0
    profile.verified_at = datetime.now(timezone.utc) if result["verified"] else None
    db.commit()
    return {"status": profile.status, "tier": profile.tier,
            "recommendation": recommendation, "score": result["score"],
            "provider": "ninja", "reference": reference,
            "note": "The submitted ID number was sent to Ninja over HTTPS and was not stored by PaySplit."}


@router.post("/webhooks/dojah")
async def dojah_webhook(request: Request, x_dojah_signature: str = Header(default=""), db: Session = Depends(get_db)):
    raw = await request.body()
    if not settings.DOJAH_WEBHOOK_SECRET: raise HTTPException(503, "Dojah webhook secret is not configured")
    if not dojah.verify_webhook(raw, x_dojah_signature): raise HTTPException(401, "Invalid Dojah webhook signature")
    try: payload = json.loads(raw)
    except Exception: raise HTTPException(400, "Invalid JSON payload")
    reference = payload.get("reference_id")
    if not reference: raise HTTPException(422, "reference_id is required")
    event_id = str(payload.get("event_id") or hashlib.sha256(raw).hexdigest())
    ev = db.query(WebhookEvent).filter(WebhookEvent.provider == "dojah", WebhookEvent.event_id == event_id).first()
    if ev: return {"ok": True, "duplicate": True}
    ev = WebhookEvent(provider="dojah", event_id=event_id, payload_hash=hashlib.sha256(raw).hexdigest(), status="received"); db.add(ev)
    profile = db.query(KYCProfile).filter(KYCProfile.provider_reference == reference).with_for_update().first()
    if not profile: ev.status="unmatched"; db.commit(); return {"ok": True, "status": "unmatched"}
    terminal = payload.get("verification_status")
    if terminal not in {"Completed", "Failed", "Abandoned"}:
        ev.status = "awaiting_result"; db.commit(); return {"ok": True, "status": "pending"}
    data = payload.get("data") or {}
    gov = data.get("government_data") or {}
    selfie = data.get("selfie") or {}
    id_type = str(payload.get("id_type", "")).upper()
    valid_id_type = id_type in {"BVN", "NIN"} if profile.country == "NG" else bool(id_type)
    passed = (payload.get("verification_status") == "Completed" and payload.get("status") is True and
              gov.get("status") is True and selfie.get("status") is True and payload.get("verification_mode") == "LIVENESS" and valid_id_type)
    profile.status = "verified" if passed else "failed"
    profile.tier = 1 if passed else 0
    profile.verified_at = datetime.now(timezone.utc) if passed else None
    ev.status = "processed"; db.commit()
    return {"ok": True, "status": profile.status}


@router.post("/webhooks/ninja")
async def ninja_webhook(request: Request, x_ninja_signature: str = Header(default=""), db: Session = Depends(get_db)):
    raw = await request.body()
    if not settings.NINJA_WEBHOOK_SECRET:
        raise HTTPException(503, "Ninja hosted KYC webhook secret is not configured")
    if not ninja.verify_webhook(raw, x_ninja_signature):
        raise HTTPException(401, "Invalid Ninja webhook signature")
    try:
        payload = json.loads(raw)
    except Exception as exc:
        raise HTTPException(400, "Invalid JSON payload") from exc
    if payload.get("event") != "verification.completed":
        return {"ok": True, "status": "ignored"}
    data = payload.get("data") or {}
    reference = data.get("customer_ref")
    event_id = str(payload.get("event_id") or hashlib.sha256(raw).hexdigest())
    if not reference:
        raise HTTPException(422, "data.customer_ref is required")
    existing = db.query(WebhookEvent).filter(WebhookEvent.provider == "ninja", WebhookEvent.event_id == event_id).first()
    if existing:
        return {"ok": True, "duplicate": True}
    event = WebhookEvent(provider="ninja", event_id=event_id,
                         payload_hash=hashlib.sha256(raw).hexdigest(), status="received")
    db.add(event)
    profile = db.query(KYCProfile).filter(
        KYCProfile.provider == "ninja", KYCProfile.provider_reference == reference
    ).with_for_update().first()
    if not profile:
        event.status = "unmatched"
        db.commit()
        return {"ok": True, "status": "unmatched"}
    outcome = str(data.get("outcome", "")).lower()
    status = str(data.get("status", "")).lower()
    id_type = str(data.get("id_type", "")).lower()
    passed = status == "completed" and outcome == "verified" and id_type in {"nin", "bvn"}
    profile.status = "verified" if passed else ("review" if outcome == "review" else "failed")
    profile.tier = 1 if passed else 0
    profile.verified_at = datetime.now(timezone.utc) if passed else None
    event.status = "processed"
    db.commit()
    return {"ok": True, "status": profile.status}


@router.get("/audit")
def audit_history(db: Session = Depends(get_db), user: dict = Depends(current_user)):
    rows = db.query(AuditLog).filter(AuditLog.user_id == user["id"]).order_by(AuditLog.created_at.desc()).limit(200).all()
    return [{"action": r.action, "resource_type": r.resource_type, "resource_id": r.resource_id, "created_at": r.created_at} for r in rows]


@router.post("/auth/password-reset")
def password_reset(email: str):
    if not settings.SUPABASE_URL or not settings.SUPABASE_KEY:
        raise HTTPException(503, "Supabase Auth is not configured")
    try:
        create_client(settings.SUPABASE_URL, settings.SUPABASE_KEY).auth.reset_password_email(email)
    except Exception:
        # Avoid revealing whether an account exists.
        pass
    return {"message": "If that account exists, a password reset email has been sent."}
