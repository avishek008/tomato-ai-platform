from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class KeyName(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def printable(cls, value):
        if not value.isprintable():
            raise ValueError("Invalid name")
        return value


class KeyView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    team_id: UUID
    name: str
    key_prefix: str
    is_active: bool
    created_at: datetime
    last_used_at: datetime | None


class IssuedKey(BaseModel):
    key: KeyView
    api_key: str = Field(repr=False)


class KeyPage(BaseModel):
    items: list[KeyView]
    next_cursor: UUID | None
