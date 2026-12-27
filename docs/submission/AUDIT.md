# Requirements and verification record

27 December 2026 · Application baseline [01329ee](https://github.com/avishek008/tomato-ai-platform/commit/01329ee) · [Tomato checks](https://github.com/avishek008/tomato-ai-platform/actions/runs/52071234142)

This audit maps the supplied Scale AI Engineer brief to implementation notes, test output and hosted observations. The commit identifies the console release and repository snapshot. Services were deployed in stages. No single build identifier was verified for every process.

## Required capabilities

| Area | Evidence | Remaining uncertainty |
| --- | --- | --- |
| M1 · OpenAI-compatible gateway | Hosted JSON and SSE replies, stop reasons, usage, provider headers and trace IDs. Live requests reached Groq and OpenRouter. The refund app exercises tools with a mock provider. | A live tool round trip on each target model needs separate evidence. |
| M2 · Routing and resilience | Cheapest, fastest and best-quality policies. With a simulated OpenRouter outage, a streamed request completed on Groq and showed fallback. | This one test does not cover every policy, circuit transition or failure mode. |
| M3 · Limits and cost | The console rejected a token limit below settled usage. Another team saved 450 tokens with 433 used and 17 available. The subsequent request returned 429. Separate provider attempts appear in the ledger. | The UI combines rate and budget errors. Verify the detailed rejection and check INR-only and RPM-only cases independently. Review pending attempts. |
| M4 · Semantic cache | [Design](DESIGN.md) documents pgvector, scoped entries, intent checks, expiry and a local similarity counterexample. | Repeat a paraphrase hit, changed intent, expired entry and cross-team miss with the hosted encoder configuration. A dashboard cache rate alone cannot verify isolation. |
| M5 · Guardrails | The team saved a blocked topic, received 403 for the blocked prompt and received 200 for an allowed prompt. | Recheck provider-bound synthetic PII, stored metadata and the single-repair limit for invalid structured output. |
| M6 · Versioned prompts and evaluation | The workspace mock job scored v1 at 0/1 and v2 at 1/1 against the v2 echo. The [dedicated evaluation](LIVE_EVALUATION.md) compared two versions and two models and exercised promotion and rollback. | Seven target responses matched across eight planned calls. One fallback cannot be attributed to the target. Mock echo validates workflow only. |
| M7 · Traces and dashboard | A Playground request ID resolved in Traces with provider, status, duration and attempts. Overview showed team usage, spend, p50 and p95. The [load run](BENCHMARK.md) correlated 52 requests including warmups. | The bounded in-process queue can lose telemetry under saturation or a crash. |
| M8 · Refund agent | Through the hosted mock gateway, ORD-1001 received ₹1,500 once. Replay added ₹0. ORD-1002 was declined on day nine. | Simulated payments only. Existing synthetic orders may already have ledger entries. |
| Engineering | Local workspace tests exercised ownership, session, report and worker boundaries. The frontend build passed. GitHub checks succeeded and the recorded 77-commit scan reported no leaks. | The local tests use mock upstream services. Run the complete backend suite on an isolated development database before claiming full coverage of this revision. |

## Contract and additional capabilities

- The gateway accepts Bearer team keys at `POST /v1/chat/completions`. The evaluation interface includes `GET /api/eval/providers`, `POST /api/eval/team`, policy routing for unknown models and the `X-Tomato-Chaos: fail-provider=<name>` header. The read-only deployment check skips provisioning and inference.
- **G1 · Console.** Signup, password change, re-login, key issuance, editable team policy, prompt versions and experiments were exercised. A new account showed a distinct team with zero usage. Local tests denied cross-account requests before forwarding them upstream.
- **G2 · Concurrent streams.** 50 of 50 completed. Gateway p95 excluding the mock provider was 1,883.14 ms against a target below 50 ms. **Target missed.** The [benchmark](BENCHMARK.md) records the hardware, concurrency and timing method.
- **G3 · Shadow traffic.** [Paired synthetic comparison](../../shadow29/REPORT.md) using the optional client. Regular traffic remains unchanged.
- **A/B.** The [public trial](../../phase19/LIVE.md) recorded 316 ms and 817 ms. A distinct workspace trial recorded 306 ms and 897 ms. Each trial had one call per arm. Neither supports a performance ranking.
- **MCP.** Six operator/public tools and four workspace tools were called through stdio. The workspace key retrieved the stopped trial and both arms. Team reports are read-only. The browser preview uses HTTP.
- **Hindi PII.** Dedicated coverage remains unverified.

## Release evidence and scope

The developer's workspace suite passed 8/8 on the laptop. The experiment suite passed 10/10 and the UI suite passed 49/49 in their respective runs. The [earlier full backend result](RESULTS.md) belongs to its recorded revision. The prior deployment check fetched the console assets, public lab, refund and discovery routes, checked anonymous denials and exercised signup validation. It did not create an account.

Before submission, check repository visibility and timing against the original rules, confirm the hosted address and TLS renewal, and verify the final commit's CI status. Keep any unresolved billing attempts open until provider-side evidence supports a disposition. Do not publish credentials, personal data or raw provider logs.

[Project](../../README.md) · [Architecture](../../ARCHITECTURE.md) · [AI usage](AI_USAGE.md)

## Trace detail and release checks

The authenticated request detail lookup reads the budget ledger using the team, issuing key and request ID. It displays the ordered provider and model attempts plus settled tokens and INR. Released attempts do not add charges. Partial totals are flagged, and missing usage is unknown. A cache hit with no attempts has zero provider usage. This read runs only during detail lookup. Historical routing policy names are unavailable.

The developer recorded 1,052 backend tests passing, then reran all five opt-in cases successfully with the dedicated concurrency database and local MiniLM model. The four concurrency cases cover INR, tokens, idempotent settlement and release. These results predate the trace detail change. Seven OpenRouter attempts across six teams still held 3,828 tokens and ₹0 at the infrastructure review. They require separate reconciliation.

The supplied brief lists the 50-stream latency goal and shadow traffic as optional. [Benchmark results](BENCHMARK.md) document the missed target. See the separate client-side shadow report. ChatGPT assisted with this trace enhancement and verification scripts.
