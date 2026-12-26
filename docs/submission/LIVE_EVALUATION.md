# Refund eligibility evaluation · 26 December 2026

The deployed evaluation job compared two prompt revisions on deliveries aged 7 and 9 days. Expected answers were APPROVE at the inclusive boundary and DECLINE outside it. Both prompts requested a single uppercase label. V2 stated the inclusive rule explicitly. A dedicated live worker ran the eight combinations through the gateway. The evaluation team was suspended and its key revoked after testing.

| Prompt | Target | Exact matches / verified | Verified / planned | Mean verified latency | Settled INR for verified calls | Verified tokens |
|---|---|---:|---:|---:|---:|---:|
| V1 | liquid/lfm-3-1.7b:free | 1/1 | 1/2 | 941 ms | 0 | 258 |
| V1 | openai/gpt-oss-20b | 2/2 | 2/2 | 273 ms | 0.010323 | 421 |
| V2 | liquid/lfm-3-1.7b:free | 2/2 | 2/2 | 980 ms | 0 | 405 |
| V2 | openai/gpt-oss-20b | 2/2 | 2/2 | 301.5 ms | 0.0066582 | 329 |

All seven verified target-model calls matched. For Liquid V1 only the 9-day case was verified. The 7-day call fell back to Groq after an OpenRouter attempt. The runner classified that response as wrong_model and excluded it from Liquid accuracy. Its 2,334 ms elapsed time is also excluded from the verified mean. The initiating provider error was not recorded in the supplied audit. Two cases cannot establish general superiority.

Across both tested cases Groq V2 used 92 fewer tokens and cost INR 0.0036648 less than V1. Its mean elapsed time increased by 28.5 ms. The Liquid V2 9-day call succeeded on a retry after the first reservation was released.

Eight requests generated ten provider reservations. Eight settled for INR 0.0241677 and 1,686 tokens including the Groq fallback (INR 0.0071865 and 273 tokens). One reservation was released and one OpenRouter attempt remained pending reconciliation at audit time (774 reserved tokens and INR 0 reserved). The hold is separate from settled totals. No provider-side usage inference was made.

The test activated V1, promoted V2 and restored V1 without restarting a service. The refund demo itself continued to use mock inference. The live evaluation used a separate team.
