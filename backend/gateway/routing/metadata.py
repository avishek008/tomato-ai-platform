from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class ProviderMetadata:

    name: str

    model: str

    input_cost_per_million: Decimal

    output_cost_per_million: Decimal

    latency_ms: float

    quality_score: float


PROVIDER_METADATA = {
    "mock-primary": ProviderMetadata(
        name="mock-primary",
        model="mock-model",
        input_cost_per_million=Decimal("10"),
        output_cost_per_million=Decimal("30"),
        latency_ms=120.0,
        quality_score=85.0,
    ),

    "mock-secondary": ProviderMetadata(
        name="mock-secondary",
        model="mock-backup-model",
        input_cost_per_million=Decimal("20"),
        output_cost_per_million=Decimal("50"),
        latency_ms=60.0,
        quality_score=95.0,
    ),
}