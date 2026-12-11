"""Create new tables and apply additive columns for existing PostgreSQL installs."""
from sqlalchemy import text
from app.db.database import engine, Base
from app.db import base  # noqa: F401 - imports all models into metadata
from app.core.config import settings
from app.core.encryption import encrypt_value


Base.metadata.create_all(bind=engine)

with engine.begin() as connection:
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(160)"))
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS provider_reference VARCHAR(160)"))
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS provider VARCHAR(30)"))
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS provider_transaction_id VARCHAR(100)"))
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS checkout_url VARCHAR(500)"))
    connection.execute(text("ALTER TABLE transactions ADD COLUMN IF NOT EXISTS beneficiary_id INTEGER REFERENCES beneficiaries(id)"))
    connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_transactions_idempotency_key ON transactions (idempotency_key)"))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_transactions_provider_reference ON transactions (provider_reference)"))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_transactions_provider ON transactions (provider)"))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_transactions_provider_transaction_id ON transactions (provider_transaction_id)"))
    connection.execute(text("ALTER TABLE beneficiaries ALTER COLUMN account_number TYPE VARCHAR(255)"))
    connection.execute(text("ALTER TABLE beneficiaries ADD COLUMN IF NOT EXISTS provider_recipient_code VARCHAR(100)"))
    legacy = connection.execute(text("SELECT id, account_number FROM beneficiaries WHERE account_number NOT LIKE 'enc:%'")).all()
    if legacy and not settings.DATA_ENCRYPTION_KEY:
        raise RuntimeError("Set DATA_ENCRYPTION_KEY before migrating existing beneficiary account numbers")
    for beneficiary_id, account_number in legacy:
        connection.execute(
            text("UPDATE beneficiaries SET account_number = :account_number WHERE id = :id"),
            {"account_number": encrypt_value(account_number), "id": beneficiary_id},
        )

print("PaySplit database tables and additive MVP migration are ready.")
