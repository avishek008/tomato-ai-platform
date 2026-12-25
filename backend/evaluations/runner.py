"""Run one team and one prompt per comparison, using an injected gateway caller."""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from time import monotonic
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.control_plane.prompt_templates import render


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Case(Input):
    key: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    values: dict[str, Annotated[str, Field(max_length=8192)]] = Field(max_length=32)
    expected: str = Field(min_length=1, max_length=4096)


Version = Annotated[int, Field(ge=1, le=2147483647)]
Model = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_./:~-]+$")]


class Plan(Input):
    versions: list[Version] = Field(min_length=1, max_length=5)
    models: list[Model] = Field(min_length=1, max_length=5)
    cases: list[Case] = Field(min_length=1, max_length=100)
    max_tokens: int = Field(default=128, ge=1, le=2048)

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        for items in (self.versions, self.models, [case.key for case in self.cases]):
            if len(set(items)) != len(items):
                raise ValueError("Duplicate comparison entry")
        if "auto" in self.models or "openrouter/free" in self.models:
            raise ValueError("Specify a fixed model for evaluation")
        if any(not case.expected.strip() for case in self.cases):
            raise ValueError("Empty expected answer")
        if len(self.versions) * len(self.models) * len(self.cases) > 100:
            raise ValueError("At most 100 calls per plan")
        return self


@dataclass(frozen=True)
class Revision:
    team_id: UUID
    prompt_id: UUID
    version: int
    system_template: str
    user_template: str


@dataclass(frozen=True)
class Invocation:
    team_id: UUID
    prompt_id: UUID
    version: int
    case_key: str
    model: str
    messages: list[dict[str, str]]
    max_tokens: int
    temperature: float = 0.0


@dataclass(frozen=True)
class Reply:
    model: str
    content: str
    request_id: UUID
    fallback: bool = False
    finish_reason: str = "stop"
    cache_hit: bool = False


@dataclass(frozen=True)
class Result:
    version: int
    model: str
    case_key: str
    outcome: Literal["pass", "mismatch", "timeout", "error", "wrong_model", "incomplete", "cached"]
    elapsed_ms: int
    request_id: UUID | None


def score(reply: Reply, model: str, expected: str) -> str:
    if reply.cache_hit:
        return "cached"
    if reply.fallback or reply.model != model:
        return "wrong_model"
    if reply.finish_reason != "stop" or not isinstance(reply.content, str) or not reply.content.strip():
        return "incomplete"
    return "pass" if reply.content.strip() == expected.strip() else "mismatch"


async def run(plan: Plan, *, team_id: UUID, prompt_id: UUID, revisions: list[Revision],
              invoke: Callable[[Invocation], Awaitable[Reply]], timeout: float = 30,
              before_call: Callable[[], Awaitable[None]] | None = None) -> list[Result]:
    """Preflight every rendering before the first call. The caller owns metering and retries."""
    plan = Plan.model_validate(plan.model_dump())
    selected = {rev.version: rev for rev in revisions}
    if (len(selected) != len(revisions) or set(selected) != set(plan.versions)
            or any(r.team_id != team_id or r.prompt_id != prompt_id for r in revisions)):
        raise ValueError("Revision set does not match evaluation scope")
    if not 0 < timeout <= 300:
        raise ValueError("Invalid timeout")
    work = []
    for version in plan.versions:
        rev = selected[version]
        for model in plan.models:
            for case in plan.cases:
                messages = render(rev.system_template, rev.user_template, case.values)
                work.append((Invocation(team_id, prompt_id, version, case.key, model, messages,
                                        plan.max_tokens), case.expected))

    results = []
    for call, expected in work:
        if before_call is not None:
            await before_call()
        start = monotonic()
        request_id = None
        try:
            async with asyncio.timeout(timeout):
                reply = await invoke(call)
            if not isinstance(reply, Reply) or not isinstance(reply.request_id, UUID):
                raise ValueError("Invalid evaluation reply")
            request_id = reply.request_id
            outcome = score(reply, call.model, expected)
        except TimeoutError:
            outcome = "timeout"
        except Exception:
            # Do not store provider errors, messages, raw responses or credentials.
            outcome = "error"
        results.append(Result(call.version, call.model, call.case_key, outcome,
                              int((monotonic() - start) * 1000), request_id))
    return results


def summarize(results: list[Result]) -> list[dict]:
    groups = {}
    for row in results:
        group = groups.setdefault((row.version, row.model), dict(
            version=row.version, model=row.model, total=0, passed=0, mismatches=0, errors=0))
        group["total"] += 1
        key = {"pass": "passed", "mismatch": "mismatches"}.get(row.outcome, "errors")
        group[key] += 1
    return [dict(g, accuracy=g["passed"] / g["total"]) for g in groups.values()]
