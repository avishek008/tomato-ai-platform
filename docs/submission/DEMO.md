# Five-minute demonstration

Use [Setup](SETUP.md) with mock mode and synthetic orders. Keep the key entry prompt and admin sign-in off screen. Prepare one active team and retain its key for the worker, refund demo and trace search.

## 0:00–0:45 · Show the operator controls

Open Teams and choose a demo team. Show the INR limit, token limit and held amounts. In Budget & routing choose Best quality and preview a sample order question. Add a draft blocked topic and preview a matching question. Close without saving if the policy should remain unchanged. Previewing the configuration makes no inference call.

## 0:45–2:10 · Compare two versions

Under Prompts create a new unique slug such as `order-demo`. Set the user template to `First {{order}}`. Save and activate v1. Create v2 with `Second {{order}}` and leave v1 active. Saving a revision does not switch the release.

Choose Evaluations → New evaluation. Select versions 1 and 2, model `mock-model`, and 64 output tokens. Add the following two cases. Use the v2 mock echo button after filling each order.

| order | Expected answer |
| --- | --- |
| ORD-1001 | Mock response: Second ORD-1001 |
| ORD-1002 | Mock response: Second ORD-1002 |

Queue four calls, then run `PROVIDER_MODE=mock python -m scripts.run_evaluation_worker --once` with the same team key. Refresh the job. Expect 0/2 for v1 and 2/2 for v2. The mock echoes the user text. A change confined to the system prompt could leave the scores identical. This test verifies comparison mechanics.

## 2:10–3:00 · Follow one request

Expand Case results and copy a request ID. Open Traces and connect with the worker’s original key. Find the request and point out provider, elapsed time, attempt count and cache bypass. Show the corresponding request in the team’s budget history. Trace writes are asynchronous. The team’s current key cannot retrieve another key’s history if the original key was rotated.

## 3:00–4:20 · Demonstrate a safe replay

On a fresh demo ledger, use ORD-1005 and the damaged reason. Day seven qualifies for ₹500. Submit it again. The new amount is ₹0. For ORD-1002 the nine-day age makes the request ineligible.

On an existing ledger, ORD-1001, ORD-1003 and ORD-1005 may already have refunds. Show the duplicate result as evidence of persistence. If a fresh approval is needed, start the local web process with a temporary home directory from the activated virtual environment. This creates a separate synthetic sandbox and leaves the original ledger untouched.

```bash
demo_home=$(mktemp -d) && HOME="$demo_home" PROVIDER_MODE=mock python -m backend.refund_agent.web
```

Stop the previous server on port 8002 first. The temporary ledger remains in that directory after shutdown. The web client uses a fixed local demo prompt. Publishing the registry example does not change the refund policy.

## 4:20–5:00 · Discuss the measurements

Open [the verification record](RESULTS.md). Explain the 4.41 to 11.02 requests/s increase alongside the 243.7 to 652.6 ms p95 increase. Mention the local mock delay, small samples and single gateway worker. Show why a billing ledger and best-effort telemetry have different jobs.

## Questions to rehearse

**How do you avoid double refunds?** Application code checks eligibility and derives the amount from the order. SQLite enforces one record per order, including concurrent retries. A real payment provider would also need its own idempotency key.

**What happens after an upstream timeout?** A provider may already have processed the request. Preserve uncertain usage for reconciliation. A new attempt has its own reservation.

**Why can a cache hit be unsafe?** Similar language can describe opposite actions. Restrict reuse to approved answers with compatible intent, tenant and inference settings.

**How would you scale this?** First measure several teams under sustained load. Track database pool waits, trace queue drops, provider throttles and latency distributions. Use those measurements to choose what to change. The current local benchmark establishes a baseline only.
