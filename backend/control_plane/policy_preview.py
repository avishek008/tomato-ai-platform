"""Preview the configured ordering and literal topic rules for one user message."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.gateway.guardrails.exceptions import RedactionError
from backend.gateway.guardrails.redactor import redact_request
from backend.gateway.guardrails.topics import BlockedTopicError, enforce_topics
from backend.gateway.routing.engine import RoutingEngine
from backend.gateway.routing.metadata import PROVIDER_METADATA, build_live_metadata
from backend.gateway.schemas import ChatCompletionRequest
from .admin_schemas import TeamCreate, Topic

Policy = Literal["cheapest", "fastest", "best_quality"]


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=4096, repr=False)
    model: str = Field(default="auto", min_length=1, max_length=200)
    max_tokens: int = Field(default=512, strict=True, ge=1, le=2147483647)
    routing_policy: Policy | None = None
    blocked_topics: list[Topic] | None = Field(default=None, max_length=128)

    @field_validator("blocked_topics")
    @classmethod
    def check_topics(cls, value):
        if value is not None:
            return TeamCreate(name="Preview", blocked_topics=value).blocked_topics
        return None


class Option(BaseModel):
    provider: str
    model: str
    estimated_inr: Decimal
    configured_latency_ms: float
    configured_quality: float


class Result(BaseModel):
    mode: Literal["mock", "live"]
    routing_policy: Policy
    decision: Literal["allowed", "team_suspended", "blocked_topic", "redaction_failed"]
    redactions: int = 0
    providers: list[Option] = Field(default_factory=list)


@dataclass
class Names:
    names: tuple[str, ...]

    def list_providers(self):
        return list(self.names)


def ranking(settings, policy, model, input_tokens, output_tokens):
    if settings.provider_mode == "mock":
        metadata = PROVIDER_METADATA
    elif settings.provider_mode == "live":
        active = tuple(name.strip().lower() for name in settings.active_providers.split(","))
        metadata = build_live_metadata(
            settings.usd_to_inr, settings.groq_model, settings.gemini_model,
            active_providers=active, openrouter_model=settings.openrouter_model,
        )
    else:
        raise ValueError("Invalid mode")
    engine = RoutingEngine(registry=Names(tuple(metadata)), metadata=metadata)
    order = engine.rank_providers(policy, model, input_tokens, output_tokens)
    return [
        Option(provider=name, model=metadata[name].model,
               estimated_inr=engine.estimate_cost(metadata[name], input_tokens, output_tokens),
               configured_latency_ms=metadata[name].latency_ms,
               configured_quality=metadata[name].quality_score)
        for name in order
    ]


def preview(team, payload, settings):
    policy = payload.routing_policy or team.routing_policy
    topics = team.blocked_topics if payload.blocked_topics is None else payload.blocked_topics
    context = dict(mode=settings.provider_mode, routing_policy=policy)
    if not team.is_active:
        return Result(**context, decision="team_suspended")
    request = ChatCompletionRequest(model=payload.model, max_tokens=payload.max_tokens,
                                    messages=[{"role": "user", "content": payload.text}])
    try:
        enforce_topics(request, topics)
        sanitized = redact_request(request)
    except BlockedTopicError:
        return Result(**context, decision="blocked_topic")
    except RedactionError:
        return Result(**context, decision="redaction_failed")
    choices = ranking(settings, policy, payload.model,
                      sanitized.request.routing_input_tokens(), payload.max_tokens)
    return Result(**context, decision="allowed", redactions=sanitized.total, providers=choices)
