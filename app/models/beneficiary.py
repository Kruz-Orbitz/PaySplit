from sqlalchemy import Column, Integer, String, ForeignKey, DateTime
from sqlalchemy.sql import func

from app.db.database import Base
from app.core.encryption import EncryptedString


class Beneficiary(Base):
    __tablename__ = "beneficiaries"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String, nullable=False, index=True)
    name = Column(String(100), nullable=False)
    account_number = Column(EncryptedString(), nullable=False)
    bank_code = Column(String(20), nullable=False)
    bank_name = Column(String(100), nullable=False)
    provider_recipient_code = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
