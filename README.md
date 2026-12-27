# Tomato AI Platform

## Reviewer quick start

Open the [A/B experiment and MCP preview](https://16.179.255.152/lab/) or try the [simulated refund app](https://16.179.255.152/refunds/) without signing in. The refund UI uses mock inference. The [admin dashboard](https://16.179.255.152/) requires an operator token.

The experiment shows a stopped two-request trial using real Groq and OpenRouter models. [Read the results](phase19/LIVE.md) or [configure the local MCP server](phase19/README.md#mcp-client). The browser preview reads HTTPS reports. The MCP client communicates over stdio.

A multi-tenant LLM gateway with a separate administration service, a React console and a refund application. Teams use one chat endpoint while the gateway applies team policy, routes requests and records usage. Operators can trace a request, compare prompt versions and roll back a release without redeploying the application.

**Start here** · [Local setup](docs/submission/SETUP.md) · [Architecture](docs/submission/DESIGN.md) · [API examples](docs/submission/API.md) · [Measured results](docs/submission/RESULTS.md) · [Demo](docs/submission/DEMO.md)

| Component | Entry point | Responsibility |
| --- | --- | --- |
| Gateway | `backend.gateway.main:app` | Chat completions, SSE, tool calls, filtering, routing, reservations and traces |
| Control plane | `backend.control_plane.main:app` | Teams, API keys, limits, policies, analytics, prompt releases and evaluation jobs |
| Console | `frontend/` | Admin workflows and a separate API-key-scoped trace explorer |
| Evaluation worker | `scripts.run_evaluation_worker` | Runs saved cases through the authenticated gateway and compares exact answers |
| Refund application | `backend.refund_agent.web` | Synthetic order lookup, deterministic refund rules and duplicate prevention |

**Verification on 25 December 2026** — 1,027 Python tests and 49 frontend tests passed. The production frontend build succeeded. All 42 mock benchmark requests matched traces and settled reservations. The four-client run reached 11.02 requests/s with 652.6 ms p95. [Method and limits](docs/submission/RESULTS.md)

The local demonstration uses mock providers, PostgreSQL with pgvector, Redis and a separate SQLite ledger for synthetic refunds. Live provider inference is optional and may incur charges. The console uses a single local administrator credential. The refund demo never transfers funds.

## Reviewer access and feature status

- [Try a simulated refund](https://16.179.255.152/refunds/) without signing in. Use synthetic orders only. The refund agent uses a mock gateway and simulated payments.
- For live API tests use the base URL `https://16.179.255.152`. Discover providers at `GET /api/eval/providers`. Request a test team with `POST /api/eval/team` and body `{}`. Keep the returned key private and use it as a Bearer token for chat. Live calls consume shared quota.
- The hosted dashboard requires a private administrator token. For full dashboard access, follow [local setup](docs/submission/SETUP.md) and sign in with the administrator token you generate there.
- On 26 December the local suite passed 1,052 tests including concurrency, cache integration and Hindi digit redaction. Groq and OpenRouter served live requests. The [50-stream benchmark](docs/submission/BENCHMARK.md) missed the latency target. [Live evaluation](docs/submission/LIVE_EVALUATION.md) verified seven of eight target-model responses.

## What to try first

1. Follow [local setup](docs/submission/SETUP.md) to run the gateway, control plane and dashboard. Create a team and issue a key.
2. Make [one chat request](docs/submission/API.md) and look up its request ID with the same key.
3. Use the [five-minute demo](docs/submission/DEMO.md) to compare prompt versions and replay a simulated refund.

## Engineering decisions

- **Usage and cost.** One request can generate multiple attempts. Every provider attempt has its own reservation. Unknown outcomes can stay pending for reconciliation.
- **Reliability.** Provider selection uses team policy, bounded retries and circuit breakers. The gateway supports streaming and tool calls. Trace writes run asynchronously.
- **Cache scope.** Reviewed public FAQ answers can be reused within an eligible scope. Similarity alone cannot authorize reuse.
- **Prompt lifecycle.** Saved versions are immutable. A release pointer controls which version clients use. Evaluation jobs pin specific versions.
- **Refund safety.** The application validates tool arguments and applies a deterministic order policy. A unique ledger entry prevents a duplicate simulated refund.

See [system architecture](ARCHITECTURE.md) for code locations and failure handling.

## Technology

The backend uses Python 3.12, FastAPI, SQLAlchemy, PostgreSQL with pgvector, and Redis. The console uses React, TypeScript, Vite, Tailwind CSS and Recharts. The mock setup runs locally. Live verification included Groq and OpenRouter. Provider availability depends on configuration and credentials.

## Verification

After provisioning the development databases and the embedding model, run the following from the repository root. The checks create synthetic records and exercise mock inference.

```bash
source .venv/bin/activate
bash scripts/check_release_local.sh --run-mock
```

Check that the printed database revision matches the migration head. The benchmark measures end-to-end HTTP calls on one local host. [Results and limitations](docs/submission/RESULTS.md) explains what the timings include.

## AI usage log

ChatGPT assisted with planning, environment setup, architecture, code generation, test design, debugging, the administration UI, refund demonstration, benchmark scripts and documentation. The developer integrated the changes, ran local tests and browser workflows, checked database and gateway behaviour, and committed the work. [Examples and verification](docs/submission/AI_USAGE.md) describe the collaboration and remaining limitations.

## Hosted demo and measured results

[Dashboard](https://16.179.255.152/) · [Refund demo](https://16.179.255.152/refunds/) · [Provider discovery](https://16.179.255.152/api/eval/providers)

Verified on 26 December 2026. The dashboard requires an administrator token. The public refund demo uses synthetic orders, mock inference and simulated payments. Try ORD-1001 twice in the same browser to demonstrate replay protection and ORD-1002 for a decline. Use synthetic data only.

The hosted chat gateway uses Groq and OpenRouter. The evaluator can create a disposable team with `POST /api/eval/team`, use its returned `api_key` as a Bearer token, and call `POST /v1/chat/completions`. The gateway routes unknown models, including `auto`, by team policy. Use `GET /api/eval/providers` to discover provider names. A request with `X-Tomato-Chaos: fail-provider=openrouter` streamed through Groq with fallback enabled. External checks also verified topic rejection and matched both JSON and streaming trace IDs. Shared demo limits and upstream quotas apply. Never commit or publish tokens.

**50 concurrent streams** completed on the development laptop. Gateway overhead excluding measured mock-provider time was **1,180.80 ms p50 and 1,883.14 ms p95**. The under-50-ms p95 goal remains unmet. All 52 requests including warmups matched traces and settlements. [Method, limitations and pool experiments](docs/submission/BENCHMARK.md).

**Live evaluation** compared two prompt revisions across two models and two cases. Seven of eight requests returned verified target-model answers. All seven matched. A Groq fallback was excluded from Liquid accuracy. [Latency, cost and outstanding reservation](docs/submission/LIVE_EVALUATION.md).

ChatGPT also assisted with deployment scripts, streaming diagnostics, acceptance checks, benchmark instrumentation and this results summary. The figures come from runs on the development laptop and EC2.
