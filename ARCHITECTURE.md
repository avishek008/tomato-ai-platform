# Tomato AI architecture

A request has two separate identities. The account session determines which teams a person can manage. The API key determines whose budget a chat consumes. Selecting a team in the browser cannot authorize an inference request.

## Service boundaries

```mermaid
flowchart TD
  UI[React workspace] -->|Session cookie| W[Workspace broker]
  W -->|Allowlisted operations| CP[Control plane]
  W -->|Owned trials| L[Experiment service]
  UI -->|Team key and cohort| L
  UI -->|Team key| G[Gateway]
  L -->|Assigned model and team key| G
  CP --> DB[(PostgreSQL and pgvector)]
  E[Evaluation worker] -->|Claim job| DB
  E -->|Team key| G
  R[Refund agent] -->|Server-held team key| G
  G -->|RPM| K[(Redis)]
  G -->|Policy, cache and ledger| DB
  G -->|Adapter| P[Groq, OpenRouter or mock]
  G --> Q[Bounded trace queue]
  Q --> T[Batch writer]
  T --> DB
```

Nginx serves the built console at the HTTPS origin. It routes /workspace/ to the broker, /lab/ to the experiment service and standard chat and trace requests to the gateway. Administrative operations use separate operator credentials. The gateway reads control state from PostgreSQL on the request path. A control-plane HTTP round trip for each chat would add latency and a failure dependency.

## One chat, multiple attempts

1. **Identify the caller.** Authenticate the bearer key, establish the team and check the Redis request limit. Resolve any selected prompt release in that team's scope.
2. **Apply policy.** Enforce blocked topics and sanitize supported text and tool data. Pattern matching can miss sensitive inputs. Use synthetic examples.
3. **Decide whether reuse is allowed.** Only eligible requests can use reviewed answers with matching scope, intent, generation context and expiry. pgvector similarity ranks candidates. A local cancellation question scored 0.867170 against an FAQ, higher than a valid paraphrase at 0.833292. A similarity threshold alone would have admitted the wrong intent.
4. **Select the provider.** Resolve explicit models or apply cheapest, fastest or best-quality routing. Respect circuit state and retry limits. Skip unavailable providers. Once client-visible streaming begins, restarting on another provider risks duplicating output.
5. **Account per attempt.** Reserve prompt and output capacity before dispatch. Settle reported usage on completion. Release a hold for a known rejection. Keep ambiguous outcomes pending for reconciliation. Each retry or fallback needs its own reservation.
6. **Return and record.** Correlate the response, trace and reservations with the request ID. An in-memory queue lets the gateway return without waiting for a trace batch to commit. A saturated queue or crash can lose telemetry. Use the reservation ledger to investigate spend even when a trace is missing.

A successful fallback can leave an earlier attempt unresolved. For example, an OpenRouter response exhausted the output allowance on reasoning tokens and contained no visible answer. The gateway rejected the response. A later Groq answer could satisfy the caller while the original usage still needed review. The Playground displays finish reason, token count and empty or truncated answer warnings. Increasing the output allowance improved the synthetic check but cannot guarantee a visible answer.

## State and ownership

| Record | Store and relationship | Consequence |
| --- | --- | --- |
| Account, session, report key | Workspace SQLite. One owner maps to team IDs, and each report key selects one owned team. | Salted scrypt password hashes and hashed opaque credentials. A password change invalidates old sessions and report keys. |
| Team and keys | PostgreSQL. One team owns many keys, policies, budgets and prompts. | The broker checks ownership before forwarding an operation. Revocation or suspension controls live key access. |
| Prompt and job | PostgreSQL. A prompt has immutable revisions and an active pointer. Jobs pin versions, models and cases. | Activation checks the expected release. Rollback selects an earlier revision without a restart. |
| Usage | PostgreSQL. Request ID plus attempt number identifies an attempt. | A fallback can incur additional cost. Unsettled usage can reduce available budget. |
| Trace | In-memory queue then PostgreSQL | Persistence can lag the response. Query with the issuing team key. |
| Experiment | Lab SQLite stores trial configuration and request outcomes. Workspace SQLite links accounts to trials. | Correlate provider outcomes with the team ledger. Back up both databases alongside PostgreSQL. |
| Synthetic refund | Local SQLite, unique order entry | Replaying an eligible order returns the existing result with zero additional refund. |

## Evaluation and live traffic

**Evaluation** compares rendered cases against trimmed expected answers. A worker sends requests through the gateway and records per-combination results. The standard workspace worker uses mock responses and limits a plan to eight calls. A separate live run recorded latency, cost and model attribution. Exact matching is appropriate for short labels. It does not measure open-ended quality.

**A/B routing** sends one non-streaming request to the chosen arm. The lab verifies the team key, hashes the trial ID with the opaque cohort ID and maps it into 10,000 buckets. A configured split is a probability across cohorts. Repeat requests from the same cohort stay assigned to the same arm. The lab forwards to the standard gateway, where the ordinary policy, retry and budget checks still apply. Reports distinguish assigned arm, actual provider, fallback count, latency and settled usage. Stopping a trial preserves its reports. This experiment does not mirror requests to a shadow provider.

**MCP** uses stdio locally and reads HTTPS reports. The team companion offers four read-only tools scoped to one report key. The separate six-tool companion combines public data and privileged operator reports. Neither companion needs a provider credential.

**Refunds** use the gateway for model interaction. The application validates tool arguments, checks the order, determines eligibility and amount, then records one simulated result. A damaged or incorrect item is eligible through day seven. A cancelled order requires the cancellation reason. No payment processor is connected.

## Operations and limitations

The broker runs as a single worker on the configured origin. Its secure, HTTP-only, strict same-site cookie is scoped to /workspace/ for 24 hours. Use the [workspace configuration](workspace20/README.md) and [lab configuration](phase19/README.md) when reviewing reverse proxy and host assumptions. Protect server credentials and coordinate backups across the separate stores. A worker crash can leave temporary keys or incomplete jobs requiring attention.

The measured [50-stream benchmark](docs/submission/BENCHMARK.md) missed the latency target. Before increasing concurrency, measure queueing, connection acquisition, reservation transactions and scheduling separately. Repeat the same workload after each change. A durable event queue and shared account and experiment storage would address trace loss and multi-host coordination at additional operational cost.

[Core design notes](docs/submission/DESIGN.md) · [API examples](docs/submission/API.md) · [Evidence matrix](docs/submission/AUDIT.md) · [Home](README.md)

## Optional shadow client

A bounded client-side queue sends a sanitized copy to a second gateway team. The caller receives the primary response independently. Candidate workers use separate budgets and skip tools. Both clients share infrastructure. Jobs are volatile. [Implementation and trade-offs](shadow29/README.md)
