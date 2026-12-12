from sqlalchemy import Column, Integer, String, Numeric, DateTime, ForeignKey, UniqueConstraint, CheckConstraint, Index
from sqlalchemy.sql import func
from app.db.database import Base
from app.core.encryption import EncryptedString


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    account_type = Column(String(30), nullable=False)  # collection, wallet, beneficiary_payable, clearing
    wallet_id = Column(Integer, ForeignKey("wallets.id"), nullable=True)
    beneficiary_id = Column(Integer, ForeignKey("beneficiaries.id"), nullable=True)
    currency = Column(String(3), nullable=False, default="NGN")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    __table_args__ = (
        Index("uq_ledger_collection_account", "user_id", "currency", unique=True,
              postgresql_where=(account_type == "collection"),
              sqlite_where=(account_type == "collection")),
        Index("uq_ledger_clearing_account", "user_id", "currency", unique=True,
              postgresql_where=(account_type == "clearing"),
              sqlite_where=(account_type == "clearing")),
        Index("uq_ledger_wallet_account", "user_id", "wallet_id", "currency", unique=True,
              postgresql_where=(account_type == "wallet"),
              sqlite_where=(account_type == "wallet")),
        Index("uq_ledger_beneficiary_account", "user_id", "beneficiary_id", "currency", unique=True,
              postgresql_where=(account_type == "beneficiary_payable"),
              sqlite_where=(account_type == "beneficiary_payable")),
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_ledger_amount_positive"),
        CheckConstraint("direction IN ('debit', 'credit')", name="ck_ledger_direction"),
        UniqueConstraint("transaction_id", "line_number", name="uq_ledger_transaction_line"),
    )
    id = Column(Integer, primary_key=True)
    transaction_id = Column(Integer, ForeignKey("transactions.id"), nullable=False, index=True)
    line_number = Column(Integer, nullable=False)
    account_id = Column(Integer, ForeignKey("ledger_accounts.id"), nullable=False, index=True)
    direction = Column(String(6), nullable=False)  # debit or credit
    amount = Column(Numeric(15, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="NGN")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SalaryCycle(Base):
    __tablename__ = "salary_cycles"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    cycle_key = Column(String(120), nullable=False, unique=True)
    salary_transaction_id = Column(Integer, ForeignKey("transactions.id"), nullable=True)
    status = Column(String(20), nullable=False, default="pending")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id = Column(Integer, primary_key=True)
    provider = Column(String(30), nullable=False)
    event_id = Column(String(180), nullable=False)
    payload_hash = Column(String(64), nullable=False)
    status = Column(String(20), nullable=False, default="received")
    received_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_webhook_provider_event"),)


class KYCProfile(Base):
    __tablename__ = "kyc_profiles"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, unique=True, index=True)
    country = Column(String(2), nullable=False, default="NG")
    provider = Column(String(30), nullable=False, default="dojah")
    status = Column(String(20), nullable=False, default="unverified")
    tier = Column(Integer, nullable=False, default=0)
    provider_reference = Column(String(180), nullable=True, unique=True, index=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, index=True)
    action = Column(String(100), nullable=False)
    resource_type = Column(String(50), nullable=True)
    resource_id = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CollectionAccount(Base):
    __tablename__ = "collection_accounts"
    id = Column(Integer, primary_key=True)
    user_id = Column(String, nullable=False, unique=True, index=True)
    provider = Column(String(30), nullable=False, default="paystack")
    provider_customer_code = Column(String(100), nullable=True, unique=True, index=True)
    provider_email = Column(String(255), nullable=False, unique=True, index=True)
    account_number = Column(EncryptedString(), nullable=True)
    account_name = Column(String(180), nullable=True)
    bank_name = Column(String(100), nullable=True)
    currency = Column(String(3), nullable=False, default="NGN")
    status = Column(String(20), nullable=False, default="active")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
