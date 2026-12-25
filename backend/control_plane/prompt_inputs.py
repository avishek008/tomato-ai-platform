"""Control-plane input validation for immutable prompt drafts."""
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .prompt_templates import variables


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    system_template: str = Field(default="", max_length=16384)
    user_template: str = Field(min_length=1, max_length=16384)

    @model_validator(mode="after")
    def check_slots(self) -> Self:
        variables(self.system_template, self.user_template)
        return self


class CreatePrompt(Draft):
    slug: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")


class NewVersion(Draft):
    expected_latest: int = Field(ge=1, le=2147483646)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    values: dict[str, str] = Field(default_factory=dict, max_length=32)
