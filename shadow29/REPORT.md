# Shadow traffic comparison

2026-12-27 14:01 UTC

2 of 2 pairs verified. Exact agreement in 2 of 2 verified pairs.

| Days | Role | Served by | HTTP | Time (ms) | Tokens | INR | Pair |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 7 | primary | groq | 200 | 395 | 169 | 0.0037998 | match |
| 7 | candidate | openrouter | 200 | 1515 | 272 | 0 | match |
| 9 | primary | groq | 200 | 337 | 148 | 0.0031194 | match |
| 9 | candidate | openrouter | 200 | 6711 | 139 | 0 | match |

Primary targets openai/gpt-oss-20b on Groq. Candidate targets liquid/lfm-3-1.7b:free on OpenRouter. Time measures the client call through the gateway, including transport and provider time. Trace lookups are excluded. Dashes indicate unavailable values. Only completed, on-target, uncached pairs with complete accounting count. Agreement compares trimmed text and does not measure correctness. These two synthetic cases cannot establish a winner.
