from decimal import Decimal
from sqlalchemy.orm import Session
from app.models.wallet import Wallet
from app.models.ledger import LedgerAccount
from app.services.split_engine import balance


def get_wallet(db: Session, user_id: str, wallet_id: int, *, lock: bool = False):
    q = db.query(Wallet).filter(Wallet.id == wallet_id, Wallet.user_id == user_id)
    return q.with_for_update().first() if lock else q.first()


def get_wallet_balance(db: Session, user_id: str, wallet_id: int) -> Decimal:
    wallet = get_wallet(db, user_id, wallet_id)
    if not wallet:
        raise LookupError("Wallet not found")
    account = db.query(LedgerAccount).filter(LedgerAccount.user_id == user_id, LedgerAccount.account_type == "wallet", LedgerAccount.wallet_id == wallet_id).first()
    return balance(db, account.id) if account else Decimal("0.00")
