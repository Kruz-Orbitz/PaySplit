from decimal import Decimal
import hashlib
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.transaction import Transaction
from app.models.beneficiary import Beneficiary
from app.models.ledger import LedgerAccount, LedgerEntry
from app.services.split_engine import post_pair, get_or_create_account
from app.integrations import paystack


def available_collected_kobo(db: Session) -> int:
    incoming = db.query(func.coalesce(func.sum(Transaction.amount), 0)).filter(
        Transaction.transaction_type == "salary_in", Transaction.provider == "paystack",
        Transaction.status == "completed", Transaction.currency == "NGN").scalar()
    outgoing = db.query(func.coalesce(func.sum(Transaction.amount), 0)).filter(
        Transaction.transaction_type == "split", Transaction.beneficiary_id.isnot(None),
        Transaction.status.in_(["initiating", "processing", "otp_required", "completed"]), Transaction.currency == "NGN").scalar()
    return int((Decimal(incoming) - Decimal(outgoing)) * 100)


def initiate_reserved_payout(db: Session, transaction_id: int) -> str:
    """Idempotently dispatch one already-reserved beneficiary amount via Paystack test balance."""
    tx = db.query(Transaction).filter(Transaction.id == transaction_id).with_for_update().first()
    if not tx or tx.transaction_type != "split" or not tx.beneficiary_id:
        raise ValueError("Beneficiary split transaction not found")
    if tx.status != "pending":
        return tx.status
    # Lock all confirmed inbound credits to serialize available-pool checks.
    db.query(Transaction.id).filter(Transaction.transaction_type == "salary_in", Transaction.status == "completed").with_for_update().all()
    amount_kobo = int(Decimal(tx.amount) * 100)
    if available_collected_kobo(db) < amount_kobo:
        return "awaiting_collected_funds"
    transfer_ref = "ps_" + hashlib.sha256(tx.reference.encode()).hexdigest()[:32]
    tx.status = "initiating"
    tx.provider_reference = transfer_ref
    db.commit()

    beneficiary = db.query(Beneficiary).filter(Beneficiary.id == tx.beneficiary_id, Beneficiary.user_id == tx.user_id).first()
    if not beneficiary:
        raise ValueError("Beneficiary linked to this split no longer exists")
    recipient_code = beneficiary.provider_recipient_code
    if not recipient_code:
        recipient = paystack.create_transfer_recipient(beneficiary.name, beneficiary.account_number, beneficiary.bank_code)
        recipient_code = recipient.get("recipient_code")
        if not recipient_code:
            raise paystack.PaystackError("Paystack did not return a transfer recipient code")
        beneficiary.provider_recipient_code = recipient_code
        db.commit()
    response = paystack.initiate_transfer(amount_kobo, recipient_code, transfer_ref, "PaySplit salary allocation")
    current = db.query(Transaction).filter(Transaction.id == tx.id).with_for_update().first()
    status = str(response.get("status", "pending")).lower()
    current.status = "otp_required" if status == "otp" else "processing"
    db.commit()
    if status == "success":
        settle_payout(db, current, succeeded=True)
    elif status in {"failed", "reversed"}:
        settle_payout(db, current, succeeded=False)
    return current.status


def settle_payout(db: Session, split_tx: Transaction, succeeded: bool) -> None:
    """Book a transfer result exactly once; release reserved money on provider failure."""
    split_tx = db.query(Transaction).filter(Transaction.id == split_tx.id).with_for_update().first()
    if split_tx.status in {"completed", "failed"}:
        return
    user_id = split_tx.user_id
    beneficiary = db.query(Beneficiary).filter(Beneficiary.id == split_tx.beneficiary_id, Beneficiary.user_id == user_id).first()
    if not beneficiary:
        raise ValueError("Payout beneficiary not found")
    payable = get_or_create_account(db, user_id, "beneficiary_payable", beneficiary_id=beneficiary.id)
    collection = get_or_create_account(db, user_id, "collection")
    clearing = db.query(LedgerAccount).filter(LedgerAccount.user_id == "SYSTEM", LedgerAccount.account_type == "clearing", LedgerAccount.currency == "NGN").with_for_update().first()
    if not clearing:
        raise ValueError("Paystack clearing ledger account is missing")
    reference = split_tx.provider_reference or split_tx.reference
    if succeeded:
        settlement = Transaction(user_id=user_id, beneficiary_id=beneficiary.id, reference=f"settle_{reference}"[:100],
                                 provider_reference=reference, idempotency_key=hashlib.sha256(f"settle:{reference}".encode()).hexdigest(),
                                 transaction_type="payout", amount=split_tx.amount, currency="NGN", status="completed",
                                 description="Paystack confirmed beneficiary payout")
        db.add(settlement); db.flush()
        post_pair(db, settlement, payable, clearing, Decimal(split_tx.amount))
        split_tx.status = "completed"
    else:
        reversal = Transaction(user_id=user_id, beneficiary_id=beneficiary.id, reference=f"release_{reference}"[:100],
                               provider_reference=reference, idempotency_key=hashlib.sha256(f"release:{reference}".encode()).hexdigest(),
                               transaction_type="payout_release", amount=split_tx.amount, currency="NGN", status="completed",
                               description="Failed Paystack payout; reservation returned to collection balance")
        db.add(reversal); db.flush()
        post_pair(db, reversal, payable, collection, Decimal(split_tx.amount))
        split_tx.status = "failed"
    db.commit()
