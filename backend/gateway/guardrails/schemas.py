from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from backend.gateway.schemas import ChatCompletionRequest


@dataclass(frozen=True, slots=True)
class RedactionResult:
    request: "ChatCompletionRequest" = field(repr=False)
    counts: dict[str, int]

    @property
    def total(self) -> int:
        return sum(self.counts.values())
