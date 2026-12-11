from decimal import Decimal
from sqlalchemy.orm import Session
from app.models.transaction import Transaction
from app.models.ledger import LedgerAccount, LedgerEntry
from app.services.split_engine import get_or_create_account, post_pair


def record_salary_credit(db: Session, user_id: str, reference: str, amount: Decimal, idempotency_key: str):
    """Post a provider-confirmed inbound credit once; caller owns the DB transaction."""
    tx = db.query(Transaction).filter(Transaction.reference == reference).with_for_update().first()
    if not tx or tx.user_id != user_id or tx.transaction_type != "salary_in":
        raise ValueError("Unknown salary collection reference")
    if Decimal(tx.amount) != Decimal(amount):
        raise ValueError("Provider amount does not match collection intent")
    if tx.status == "completed":
        raise ValueError("Collection reference was already settled")
    clearing = db.query(LedgerAccount).filter(LedgerAccount.user_id == "SYSTEM", LedgerAccount.account_type == "clearing", LedgerAccount.currency == "NGN").with_for_update().first()
    if not clearing:
        clearing = LedgerAccount(user_id="SYSTEM", account_type="clearing", currency="NGN")
        db.add(clearing); db.flush()
    collection = get_or_create_account(db, user_id, "collection")
    tx.status = "completed"
    post_pair(db, tx, clearing, collection, Decimal(amount))
    return tx, True
