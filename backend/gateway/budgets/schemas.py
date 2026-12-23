from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class BudgetEstimate:
    """Estimated resources required for one provider attempt."""

    input_tokens: int
    max_output_tokens: int
    total_tokens: int
    estimated_cost_inr: Decimal


@dataclass(frozen=True, slots=True)
class ActualUsage:
    """Actual usage reported by a provider."""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    actual_cost_inr: Decimal


@dataclass(frozen=True, slots=True)
class AvailableBudget:
    """Team budget remaining after usage and reservations."""

    available_inr: Decimal
    available_tokens: int