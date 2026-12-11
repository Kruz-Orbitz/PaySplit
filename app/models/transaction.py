from sqlalchemy import Column, Integer, String, Numeric, DateTime, ForeignKey
from sqlalchemy.sql import func

from app.db.database import Base


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, nullable=False, index=True)
    wallet_id = Column(Integer, ForeignKey("wallets.id"), nullable=True)
    beneficiary_id = Column(Integer, ForeignKey("beneficiaries.id"), nullable=True)
    reference = Column(String(100), unique=True, nullable=False, index=True)
    transaction_type = Column(String(30), nullable=False)
    amount = Column(Numeric(15, 2), nullable=False)
    currency = Column(String(3), default="NGN", nullable=False)
    status = Column(String(20), default="pending", nullable=False)
    description = Column(String(255), nullable=True)
    idempotency_key = Column(String(160), unique=True, nullable=True, index=True)
    provider_reference = Column(String(160), nullable=True, index=True)
    provider = Column(String(30), nullable=True, index=True)
    provider_transaction_id = Column(String(100), nullable=True, index=True)
    checkout_url = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
