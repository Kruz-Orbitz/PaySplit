from pydantic import BaseModel
from decimal import Decimal
from datetime import datetime


class TransactionResponse(BaseModel):
    id: int
    reference: str
    transaction_type: str
    amount: Decimal
    currency: str
    status: str
    description: str | None
    created_at: datetime

    class Config:
        from_attributes = True
