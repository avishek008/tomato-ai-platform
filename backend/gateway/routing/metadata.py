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

def build_live_metadata(
    usd_to_inr: Decimal,
    groq_model: str,
    gemini_model: str,
) -> dict[str, ProviderMetadata]:
    """Build live routing metadata using INR pricing."""

    if not usd_to_inr.is_finite() or usd_to_inr <= 0:
        raise ValueError(
            "USD to INR conversion rate must be positive"
        )

    if groq_model != "openai/gpt-oss-20b":
        raise ValueError(
            "Pricing is not configured for this Groq model"
        )

    if gemini_model != "gemini-3.1-flash-lite":
        raise ValueError(
            "Pricing is not configured for this Gemini model"
        )

    return {

        "groq": ProviderMetadata(
            name="groq",
            model=groq_model,

            input_cost_per_million=(
                Decimal("0.17") * usd_to_inr
            ),

            output_cost_per_million=(
                Decimal("0.36") * usd_to_inr
            ),

            latency_ms=750.0,

            quality_score=85.0,
        ),

        "gemini": ProviderMetadata(
            name="gemini",
            model=gemini_model,

            input_cost_per_million=(
                Decimal("0.25") * usd_to_inr
            ),

            output_cost_per_million=(
                Decimal("1.50") * usd_to_inr
            ),

            latency_ms=1300.0,

            quality_score=90.0,
        ),
    }