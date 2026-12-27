# Tomato AI system architecture

The gateway handles chat traffic. A separate control plane manages configuration and evaluation jobs. Both depend on PostgreSQL. The trace writer runs inside the gateway process. Evaluation runs in a separate worker process.

[Component diagram and request lifecycle](docs/submission/DESIGN.md) · [API guide](docs/submission/API.md) · [Measured results](docs/submission/RESULTS.md)

## Following a request in the code

| Question | Start here | What to inspect |
| --- | --- | --- |
| Which team owns this request? | [Authentication](backend/gateway/auth.py) and [router](backend/gateway/router.py) | Key validation, tenant scope, limits and guardrails |
| Which provider is selected? | [Routing engine](backend/gateway/routing/engine.py) and [factory](backend/gateway/providers/factory.py) | Policy ordering and configured runtime adapters |
| What happens after an upstream failure? | [Executor](backend/gateway/routing/executor.py) and [stream executor](backend/gateway/streaming/executor.py) | Deadlines, circuit breakers and fallback boundaries |
| What gets billed? | [Request budget](backend/gateway/budgets/execution.py) and [service](backend/gateway/budgets/service.py) | Reservations, settlements, releases and pending reconciliation |
| When can an answer be reused? | [Cache eligibility](backend/gateway/cache/eligibility.py) and [repository](backend/gateway/cache/repository.py) | Approved answers, scope, intent, expiry and pgvector similarity |
| How can an operator investigate? | [Middleware](backend/gateway/tracing/middleware.py), [pipeline](backend/gateway/tracing/pipeline.py) and [writer](backend/gateway/tracing/writer.py) | Request lifecycle, bounded queue and database batches |
| How are releases compared? | [Evaluation worker](backend/evaluations/worker.py) and [runner](backend/evaluations/runner.py) | Job ownership, gateway invocation and exact-match scoring |
| Who controls the refund amount? | [Agent](backend/refund_agent/agent.py) and [ledger](backend/refund_agent/ledger.py) | Tool validation, order data, eligibility and duplicate prevention |

## Failure example

If an upstream call times out, the provider may have processed it. A new attempt needs a separate reservation. Use the request ID to find all its attempts. An ambiguous first attempt can remain pending even if a later attempt succeeds. The trace captures the request outcome, while the ledger owns financial state.

## State and recovery

| State | Location | Operational consequence |
| --- | --- | --- |
| Teams, key records, policies and releases | PostgreSQL | Both services require the database |
| Reservations and settled usage | PostgreSQL | Reconcile unresolved attempts before treating funds as available |
| Rate limits | Redis | Monitor Redis availability separately from the database |
| Semantic cache | PostgreSQL with pgvector | Bypass cache when the encoder is unavailable |
| Trace events awaiting persistence | Bounded queue in gateway memory | A crash or saturation can lose telemetry |
| Persisted traces and evaluation jobs | PostgreSQL | Trace writes may lag HTTP completion. Evaluation progress requires a worker |
| Synthetic refunds | Local SQLite file | CLI and web app share state for one operating-system user |

The console uses different credentials for administration and trace lookup. The refund web process holds a team key on the server and sends inference requests only to the loopback gateway. Its fixed synthetic order catalogue and local ledger are intended for a single-user demonstration.

## Experiment routing and reporting

Nginx forwards the optional /lab/ routes to a single process on loopback port 8019. It checks team membership and chooses a model by hashing the trial ID with an opaque cohort ID. The same cohort stays in its assigned arm for that trial. The live gateway on port 8016 handles inference, policies, retries and accounting. The standard chat endpoint remains independent of the experiment service.

SQLite stores assignments, request IDs, serving providers and timings. Reports join PostgreSQL reservations by team and request ID, separating fallback from assignment and unresolved attempts from settled totals. A crash can leave an unfinished event. The public report exposes only selected synthetic aggregates. A [local MCP server](phase19/README.md#mcp-client) reads HTTPS reports and requires an operator token for private data.
