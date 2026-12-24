"""Conservative eligibility for reviewed, public FAQs. No I/O or model loading."""
from dataclasses import dataclass
from hashlib import sha256
import json
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from backend.gateway.schemas import ChatCompletionRequest


def _digest(*parts):
    data = json.dumps(parts, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode("ascii")).hexdigest()


@dataclass(frozen=True, slots=True)
class Candidate:
    team_id: UUID
    scope_hash: str
    prompt_hash: str
    text: str


# Server-reviewed English questions. Keep transactional and account-specific
# prompts out. Never derive these intent names from untrusted request fields.
_FAQS = {
    "what is the refund policy?": "refund-policy",
    "what is your refund policy?": "refund-policy",
    "what are the rules for refunds?": "refund-policy",
    "how can i get a refund for my order?": "refund-instructions",
    "how do i request a refund on my purchase?": "refund-instructions",
    "how can i cancel a refund for my order?": "cancel-refund-instructions",
    "how do i cancel a refund request?": "cancel-refund-instructions",
}


def candidate(request: "ChatCompletionRequest", *, team_id: UUID,
              policy_version: str, routing_policy: str, enabled: bool,
              redacted: bool, failed_provider: str | None = None) -> Candidate | None:
    """Call after auth, rate limiting and guardrails. Only use trusted context.

    Use the same checks before lookup and storage. Combine scope_hash with
    team_id and the selected provider, model and embedding version in CacheScope.
    """
    if enabled is not True or redacted is not False or failed_provider is not None:
        return None
    if not isinstance(team_id, UUID) or not team_id.int:
        return None
    if any(not isinstance(s, str) or not s.strip() for s in (policy_version, routing_policy)):
        return None
    if request.stream or request.response_format is not None or request.has_tool_context():
        return None
    if request.temperature != 0 or len(request.messages) != 1:
        return None
    message = request.messages[0]
    if message.role != "user" or not message.content:
        return None
    text = message.content
    if len(text) > 256 or not text.isascii() or not text.isprintable():
        return None
    intent = _FAQS.get(" ".join(text.lower().split()))
    if intent is None:
        return None
    scope = _digest("faq-en-v1", str(team_id), policy_version, routing_policy,
                    request.model, request.temperature, request.max_tokens, intent)
    return Candidate(team_id, scope, _digest(scope, text), text)


def cacheable_answer(completion, *, approved: bool) -> bool:
    """A separate trusted output policy must approve the answer for public reuse."""
    if approved is not True or len(completion.choices) != 1:
        return False
    choice = completion.choices[0]
    msg = choice.message
    return (choice.index == 0 and choice.finish_reason == "stop"
            and msg.role == "assistant" and not msg.tool_calls
            and msg.extra_content is None and bool(msg.content and msg.content.strip())
            and len(msg.content.encode("utf-8")) <= 8192)
