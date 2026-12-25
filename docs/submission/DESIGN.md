# Architecture and design decisions

## Request and management paths

```mermaid
flowchart TD
  UI["React console"] -->|Admin token| CP["Control plane"]
  CP -->|Policies, releases and jobs| DB[("PostgreSQL + pgvector")]
  DB -->|Claim team job| W["Evaluation worker"]
  W -->|Team key| G["Gateway"]
  UI -->|Trace lookup with team key| G
  C["Chat client"] --> G
  A["Refund app"] -->|Team key| G
  A --> L[("Local demo ledger")]
  G -->|Rate limit| R[("Redis")]
  G -->|Policy, budget and cache| DB
  G -->|Selected adapter| P["Mock, Groq, Gemini or OpenRouter"]
  G -->|Metadata| Q["Bounded in-process queue"]
  Q --> T["Batch trace writer"]
  T --> DB
```

The gateway handles each inference request without calling the admin HTTP service. Both services rely on the database. Redis holds rate-limit state. PostgreSQL holds the semantic cache and usage ledger. A trace search requires the team and key that produced the request. Administrative analytics use the separate operator credential.

## One request can have several provider attempts

1. Authenticate the key, establish the tenant and enforce the request limit. Resolve a published template under that tenant when applicable.
2. Check blocked topics and sanitize a request copy. Inspect supported tool data as well as text. Pattern-based redaction can miss sensitive data. Use synthetic inputs for demonstrations.
3. For an eligible reviewed FAQ, compare embeddings against unexpired entries in the matching scope. A hit can complete without provider billing. Otherwise rank providers by policy and model.
4. Skip unavailable circuits. Reserve the estimated prompt and maximum output budget before each provider call. Different attempts share a request ID and have distinct attempt numbers.
5. Settle reported usage on completion. An explicit upstream rejection can release the hold. An ambiguous failure can leave a pending hold for reconciliation. A settlement error must never trigger another model call.
6. Return the response or SSE events. Once streaming output reaches the client, replaying a second provider response could duplicate text. Treat interruptions and unsettled usage as separate operational concerns.

The trace writer batches metadata outside the inference path. Queue saturation, process termination or persistent storage errors can lose traces. Use the budget ledger for accounting and correlate trace records by request ID. A missing trace alone cannot establish that a call was free.

## Why semantic similarity needs a policy

In the local MiniLM check, a paraphrase scored 0.833292, while a cancellation question scored 0.867170. A threshold low enough for the paraphrase admitted both by distance. The application also checks intent, tenant, generation context and approved answers. The lower 0.8 threshold was a test condition. The cache is intended for reviewed public FAQs. A disabled encoder or an unavailable cache leaves normal inference available.

## Prompt releases and comparisons

Creating a version appends a revision. Activation changes a release pointer. An expected-current check protects against concurrent overwrites. Rollback selects an earlier revision. Evaluation plans pin versions and model names, render all selected cases, and compare trimmed exact answers. The worker uses a team API key and submits through the gateway. Cases are stored, so use synthetic inputs. Mock echo verifies execution and scoring mechanics. It does not judge the quality of a refund decision.

## Refund boundary

The CLI and local web app share one SQLite ledger per OS user. A lookup runs first. Application rules determine eligibility and the amount. Only eligible cases reach the simulated refund tool. The agent checks the requested order, allowed tool, call ID, argument shape and sequence. A unique order ID prevents a second ledger entry. Losing the final confirmation cannot undo a recorded refund.

The demo uses hard-coded orders, a fixed system prompt and a scripted mock tool sequence. The separate registry example does not govern this agent. Real deployment would require customer authentication, per-tenant order ownership, a payment backend with idempotency, audit controls and reconciliation. The local admin token would also need replacement with individual identities and scoped permissions.
