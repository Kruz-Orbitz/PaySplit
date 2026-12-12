from typing import Literal

from pydantic import BaseModel, Field


class NinjaVerifyRequest(BaseModel):
    id_type: Literal["nin", "bvn"]
    id_number: str = Field(min_length=11, max_length=11, pattern=r"^\d{11}$")
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    date_of_birth: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
