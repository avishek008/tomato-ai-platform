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
        "mock-primary", "mock-model", Decimal("10"), Decimal("30"), 120.0, 85.0
    ),
    "mock-secondary": ProviderMetadata(
        "mock-secondary", "mock-backup-model", Decimal("20"), Decimal("50"), 60.0, 95.0
    ),
}


def build_live_metadata(
    usd_to_inr: Decimal,
    groq_model: str,
    gemini_model: str,
    *,
    active_providers: tuple[str, ...] = ("groq", "gemini"),
    openrouter_model: str = "",
) -> dict[str, ProviderMetadata]:
    """Prices in INR per million tokens. Scores are routing configuration."""
    if not usd_to_inr.is_finite() or usd_to_inr <= 0:
        raise ValueError("USD to INR conversion rate must be positive")
    if not active_providers or len(set(active_providers)) != len(active_providers):
        raise ValueError("Expected a nonempty set of distinct active providers")

    result = {}
    for name in active_providers:
        if name == "groq":
            if groq_model != "openai/gpt-oss-20b":
                raise ValueError("Pricing is not configured for this Groq model")
            result[name] = ProviderMetadata(
                name, groq_model, Decimal("0.17") * usd_to_inr,
                Decimal("0.36") * usd_to_inr, 750.0, 85.0
            )
        elif name == "gemini":
            if gemini_model != "gemini-3.1-flash-lite":
                raise ValueError("Pricing is not configured for this Gemini model")
            result[name] = ProviderMetadata(
                name, gemini_model, Decimal("0.25") * usd_to_inr,
                Decimal("1.50") * usd_to_inr, 1300.0, 90.0
            )
        elif name == "openrouter":
            if (not openrouter_model.endswith(":free") or "/" not in openrouter_model
                    or openrouter_model.startswith("~") or "," in openrouter_model
                    or any(c.isspace() for c in openrouter_model)):
                raise ValueError("OpenRouter requires a pinned :free model")
            # Provisional ranking defaults. Replace with measured latency and eval scores.
            result[name] = ProviderMetadata(
                name, openrouter_model, Decimal(0), Decimal(0), 2000.0, 80.0
            )
        else:
            raise ValueError("Unknown active provider")
    return result
