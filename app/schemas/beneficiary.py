from pydantic import BaseModel, Field, field_validator


class BeneficiaryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    account_number: str = Field(min_length=10, max_length=10, pattern=r"^\d{10}$")
    bank_code: str = Field(min_length=3, max_length=10, pattern=r"^\d+$")
    bank_name: str = Field(min_length=2, max_length=100)


class BeneficiaryResponse(BaseModel):
    id: int
    name: str
    account_number: str
    bank_code: str
    bank_name: str

    @field_validator("account_number", mode="before")
    @classmethod
    def mask_account_number(cls, value):
        value = str(value)
        return "*" * max(0, len(value) - 4) + value[-4:]

    class Config:
        from_attributes = True
