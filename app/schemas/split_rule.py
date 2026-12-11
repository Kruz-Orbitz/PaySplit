from pydantic import BaseModel, Field, model_validator
from decimal import Decimal


class SplitRuleCreate(BaseModel):
    wallet_id: int | None = None
    beneficiary_id: int | None = None
    rule_type: str
    amount: Decimal = Field(gt=0, max_digits=15, decimal_places=2)

    @model_validator(mode="after")
    def validate_rule(self):
        if self.rule_type not in ("fixed", "percentage"):
            raise ValueError("rule_type must be fixed or percentage")

        if self.rule_type == "percentage" and self.amount > 100:
            raise ValueError("Percentage cannot exceed 100")

        if bool(self.wallet_id) == bool(self.beneficiary_id):
            raise ValueError("Select exactly one wallet or beneficiary")

        return self


class SplitRuleResponse(BaseModel):
    id: int
    wallet_id: int | None
    beneficiary_id: int | None
    rule_type: str
    amount: Decimal
    is_active: bool

    class Config:
        from_attributes = True
