from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.wallet import Wallet
from app.models.beneficiary import Beneficiary
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.models.ledger import LedgerAccount, LedgerEntry, SalaryCycle

CENT = Decimal("0.01")


def balance(db: Session, account_id: int) -> Decimal:
    credit = db.query(func.coalesce(func.sum(LedgerEntry.amount), 0)).filter(LedgerEntry.account_id == account_id, LedgerEntry.direction == "credit").scalar()
    debit = db.query(func.coalesce(func.sum(LedgerEntry.amount), 0)).filter(LedgerEntry.account_id == account_id, LedgerEntry.direction == "debit").scalar()
    return Decimal(credit) - Decimal(debit)


def post_pair(db: Session, transaction: Transaction, debit_account: LedgerAccount, credit_account: LedgerAccount, amount: Decimal):
    amount = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    if amount <= 0:
        raise ValueError("Ledger amount must be positive")
    db.add_all([
        LedgerEntry(transaction_id=transaction.id, line_number=1, account_id=debit_account.id, direction="debit", amount=amount),
        LedgerEntry(transaction_id=transaction.id, line_number=2, account_id=credit_account.id, direction="credit", amount=amount),
    ])


def get_or_create_account(db: Session, user_id: str, account_type: str, wallet_id=None, beneficiary_id=None) -> LedgerAccount:
    query = db.query(LedgerAccount).filter(LedgerAccount.user_id == user_id, LedgerAccount.account_type == account_type)
    query = query.filter(LedgerAccount.wallet_id == wallet_id, LedgerAccount.beneficiary_id == beneficiary_id)
    account = query.with_for_update().first()
    if not account:
        account = LedgerAccount(user_id=user_id, account_type=account_type, wallet_id=wallet_id, beneficiary_id=beneficiary_id)
        db.add(account); db.flush()
    return account


def compute_allocations(db: Session, user_id: str, amount: Decimal):
    amount = Decimal(amount).quantize(CENT)
    rules = db.query(SplitRule).filter(SplitRule.user_id == user_id, SplitRule.is_active.is_(True)).order_by(SplitRule.id).all()
    allocations = []
    total = Decimal("0.00")
    for rule in rules:
        destination = (db.query(Wallet).filter(Wallet.id == rule.wallet_id, Wallet.user_id == user_id).first() if rule.wallet_id else
                       db.query(Beneficiary).filter(Beneficiary.id == rule.beneficiary_id, Beneficiary.user_id == user_id).first())
        if not destination:
            raise ValueError(f"Rule {rule.id} destination is missing")
        part = amount * rule.amount / Decimal(100) if rule.rule_type == "percentage" else rule.amount
        part = Decimal(part).quantize(CENT, rounding=ROUND_HALF_UP)
        if part:
            total += part
            allocations.append((rule, part))
    if total > amount:
        raise ValueError("Active rules allocate more than the salary amount")
    return allocations


def execute_cycle(db: Session, user_id: str, cycle_key: str, salary_transaction: Transaction):
    """Post funded salary into destination wallets / beneficiary payable reserves once."""
    existing = db.query(SalaryCycle).filter(SalaryCycle.cycle_key == cycle_key).first()
    if existing:
        prior = db.query(Transaction).filter(Transaction.idempotency_key.like(f"{cycle_key}:rule:%")).order_by(Transaction.id).all()
        return existing, prior
    cycle = SalaryCycle(user_id=user_id, cycle_key=cycle_key, salary_transaction_id=salary_transaction.id, status="processing")
    db.add(cycle); db.flush()
    source = get_or_create_account(db, user_id, "collection")
    allocations = compute_allocations(db, user_id, Decimal(salary_transaction.amount))
    results = []
    for rule, amount in allocations:
        if balance(db, source.id) < amount:
            raise ValueError("Insufficient collected salary balance")
        target_type = "wallet" if rule.wallet_id else "beneficiary_payable"
        target = get_or_create_account(db, user_id, target_type, wallet_id=rule.wallet_id, beneficiary_id=rule.beneficiary_id)
        tx = Transaction(user_id=user_id, wallet_id=rule.wallet_id, beneficiary_id=rule.beneficiary_id,
                         reference=f"split_{cycle_key[:60]}_{rule.id}",
                         idempotency_key=f"{cycle_key}:rule:{rule.id}", transaction_type="split", amount=amount,
                         currency="NGN", status="completed" if rule.wallet_id else "pending",
                         description="Salary split to savings wallet" if rule.wallet_id else "Reserved for beneficiary payout")
        db.add(tx); db.flush()
        post_pair(db, tx, source, target, amount)
        if rule.wallet_id:
            wallet = db.query(Wallet).filter(Wallet.id == rule.wallet_id, Wallet.user_id == user_id).with_for_update().first()
            wallet.balance = Decimal(wallet.balance) + amount
        results.append(tx)
    cycle.status = "completed"
    return cycle, results
