from pydantic import BaseModel, Field
from decimal import Decimal


class CollectionAccountCreate(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    phone: str = Field(min_length=10, max_length=20)
    bvn: str = Field(min_length=11, max_length=11, pattern=r"^\d{11}$")
    account_number: str = Field(min_length=10, max_length=10, pattern=r"^\d{10}$")
    bank_code: str = Field(min_length=3, max_length=10, pattern=r"^\d+$")
    consent: bool


class CollectionAccountResponse(BaseModel):
    status: str
    bank_name: str | None = None
    account_name: str | None = None
    account_number: str | None = None
    currency: str = "NGN"


class SalaryCheckoutCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)
    customer_name: str = Field(min_length=2, max_length=120)
