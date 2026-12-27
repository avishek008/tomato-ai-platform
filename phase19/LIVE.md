# Hosted verification on 27 December 2026

[View the experiment](https://16.179.255.152/lab/) or [read the aggregate JSON](https://16.179.255.152/lab/demo). Both are public. Trial `f510ccd8-b51c-4c7c-8e85-ab45a357e735` is stopped. The test key was revoked and its team suspended.

## Routing and accounting

The runner selected one cohort per arm under a 50/50 policy. Each received the same text prompt at temperature zero with a 512-token completion limit. Both requests returned HTTP 200, visible text, a normal stop and the assigned model. Neither used fallback. The report showed zero missing ledger entries and zero unresolved attempts for this trial.

| Arm | Serving provider | Model | Duration | Settled tokens | Settled INR |
| --- | --- | --- | ---: | ---: | ---: |
| A | Groq | openai/gpt-oss-20b | 316 ms | 116 | 0.0024075 |
| B | OpenRouter | liquid/lfm-3-1.7b:free | 817 ms | 86 | 0 |

This verifies routing and accounting for two calls. One sample per arm makes p50 and p95 identical. A larger random sample would be needed to compare performance. These durations include provider time.

Two earlier trials fell back to Groq for B and each recorded an unresolved OpenRouter attempt. A separate probe used all 128 completion tokens for reasoning and returned empty content. The gateway rejected that response. The original failures lack equivalent diagnostic data. The updated runner requires a visible answer, a normal stop, the requested model and settled accounting before publication.

## MCP verification

The local stdio client exercised all six tools against the hosted HTTPS APIs. Public checks covered `providers` and `demo_comparison`. Authenticated checks covered `experiments`, `experiment_report`, `provider_performance` and `top_spend_yesterday`. The private report matched the public arms. The spend query returned one leader for 26 December IST. The SDK emitted a lifespan annotation warning and all calls completed.

From the repository root run `bash phase19/check-mcp.sh --live` to repeat the two public checks. The first run installs the MCP SDK in a separate environment. No admin token or inference is required. For private reports see [client setup](README.md#mcp-client).
