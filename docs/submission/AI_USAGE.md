# AI assistance and verification

ChatGPT contributed to the implementation throughout the project. The following examples connect the generated work to observable checks.

| Area | AI assistance | Developer verification |
| --- | --- | --- |
| Gateway and providers | Proposed service boundaries, generated request handling, provider adapters, guardrails and tests | Ran mock regression suites and selected live provider checks |
| Accounting | Drafted reservation and retry handling and verification scripts | Inspected the database after an OpenRouter retry. Attempt one was released with zero tokens and attempt two settled for 462 tokens. The original verifier had rejected this valid sequence |
| Semantic cache | Generated embedding, cache eligibility and integration code | Ran MiniLM against real local vectors and pgvector. Compared paraphrase and cancellation scores and checked two unbilled hits |
| Console and evaluations | Generated React workflows, comparison logic and test cases | Tested key rotation, suspension, prompt activation, rollback, gateway tracing and worker completion in the browser and terminal |
| Refund demo | Generated agent, mock tool support, ledger, UI and tests | Found and corrected an installer conflict with an existing package initializer. Verified CLI and browser replay, the seven-day boundary and expired orders |
| Documentation and release checks | Drafted scripts, diagrams, setup instructions and benchmark interpretation | Ran the release script and supplied terminal output for the [verification record](RESULTS.md) |

## Limits of the evidence

The measured suite used local mock providers and a provisioned development environment. Selected live provider checks were separate. The scripted refund tool sequence and mock evaluation answers test integration mechanics. They do not demonstrate live decision quality. Fresh-machine setup, sustained multi-team load and production deployment remain separate validation tasks.

## 27 December 2026 · Experiments and MCP

ChatGPT assisted with the [Phase 19 implementation](../../phase19/README.md), tests, deployment scripts, diagnosis of reasoning-token exhaustion and documentation. I ran the checks and verified the hosted comparison and six MCP calls. The two-request sample demonstrates routing only.

## Workspace and submission audit · 27 December 2026

ChatGPT assisted with the workspace and Playground changes, comparison layout, test scripts and documentation. The developer deployed the console and checked signup, password changes, streaming, fallback, limits, prompt versions, reports and simulated refunds. The MCP verification initially assumed structured output. Parsing the JSON text response located the existing experiment and confirmed both arms. The [audit](AUDIT.md) distinguishes mock and live observations, attributes older results to their original workloads and records the missed latency target.

ChatGPT assisted with the shadow client, tests and reporting scripts. Verification uses simulated failures and a separate live synthetic comparison through the deployed gateway.
