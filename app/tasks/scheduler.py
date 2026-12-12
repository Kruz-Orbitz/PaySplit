"""Run a split cycle as soon as a salary credit is provider-confirmed.

The incoming confirmed credit is the pay-cycle trigger. This keeps execution
event-driven and avoids relying on an in-process timer that can be duplicated
or suspended when a free web service sleeps.
"""
from decimal import Decimal, ROUND_HALF_UP
import hashlib

from sqlalchemy.orm import Session

from app.core.config import settings
from app.integrations import paystack
from app.models.beneficiary import Beneficiary
from app.models.ledger import KYCProfile, SalaryCycle
from app.models.split_rule import SplitRule
from app.models.transaction import Transaction
from app.services.paystack_service import initiate_reserved_payout
from app.services.split_engine import execute_cycle


CENT = Decimal("0.01")


def _cycle_key(user_id: str, salary: Transaction) -> str:
    """Return a stable cycle key so webhook retries cannot create a second split."""
    source = f"salary-cycle:{user_id}:{salary.id}:{salary.reference}"
    return hashlib.sha256(source.encode()).hexdigest()


def _validate_beneficiary_payouts(
    db: Session, user_id: str, salary: Transaction
) -> None:
    rules = db.query(SplitRule).filter(
        SplitRule.user_id == user_id,
        SplitRule.is_active.is_(True),
        SplitRule.beneficiary_id.isnot(None),
    ).all()
    if not rules:
        return
    if salary.provider != "paystack":
        raise ValueError(
            "Beneficiary payouts require salary funds collected through Paystack"
        )
    kyc = db.query(KYCProfile).filter(
        KYCProfile.user_id == user_id, KYCProfile.status == "verified"
    ).first()
    if not kyc or kyc.tier < 1:
        raise ValueError("Verified KYC is required before beneficiary disbursement")
    cap = Decimal("50000") if kyc.tier == 1 else Decimal("200000")
    payout_total = sum(
        (
            (rule.amount if rule.rule_type == "fixed"
             else Decimal(salary.amount) * rule.amount / Decimal(100))
            .quantize(CENT, rounding=ROUND_HALF_UP)
            for rule in rules
        ),
        Decimal("0"),
    )
    if payout_total > cap:
        raise ValueError(f"KYC tier {kyc.tier} limit is NGN {cap} per salary cycle")
    for rule in rules:
        if not db.query(Beneficiary.id).filter(
            Beneficiary.id == rule.beneficiary_id,
            Beneficiary.user_id == user_id,
        ).first():
            raise ValueError(f"Rule {rule.id} beneficiary is missing")


def run_salary_cycle(
    db: Session,
    user_id: str,
    salary: Transaction,
    *,
    only_if_rules: bool = False,
) -> tuple[SalaryCycle | None, list[Transaction]]:
    """Execute one salary's active rules once, returning its split transactions.

    Call this in the same DB transaction that records the confirmed salary
    credit. The payment credit and its internal allocations then commit
    together. ``only_if_rules`` is used by automatic triggers so an account
    with no rules simply keeps its salary in the collection balance.
    """
    existing = db.query(SalaryCycle).filter(
        SalaryCycle.salary_transaction_id == salary.id
    ).with_for_update().first()
    if existing:
        rows = db.query(Transaction).filter(
            Transaction.idempotency_key.like(f"{existing.cycle_key}:rule:%")
        ).order_by(Transaction.id).all()
        return existing, rows

    has_rules = db.query(SplitRule.id).filter(
        SplitRule.user_id == user_id, SplitRule.is_active.is_(True)
    ).first() is not None
    if only_if_rules and not has_rules:
        return None, []

    _validate_beneficiary_payouts(db, user_id, salary)
    return execute_cycle(db, user_id, _cycle_key(user_id, salary), salary)


def dispatch_beneficiary_payouts(
    db: Session, split_transactions: list[Transaction]
) -> list[dict]:
    """Dispatch previously reserved beneficiary amounts after the DB commit."""
    allocations = []
    for split_tx in split_transactions:
        status = split_tx.status
        if (
            split_tx.beneficiary_id
            and status == "pending"
            and settings.PAYSTACK_SECRET_KEY
        ):
            try:
                status = initiate_reserved_payout(db, split_tx.id)
            except paystack.PaystackError:
                status = "initiating"
        allocations.append({
            "reference": split_tx.reference,
            "amount": str(split_tx.amount),
            "status": status,
        })
    return allocations
