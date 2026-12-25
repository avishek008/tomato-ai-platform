# Local API field guide

Start with [local setup](SETUP.md). Use the gateway on port 8000 with a team key. Use the control plane on port 8001 with the admin token. Both use an Authorization header with the Bearer scheme. Keep credentials out of URLs, screenshots and source files.

## Chat and trace correlation

Run this example in the project virtual environment against the mock gateway. It sends a synthetic request and prints the trace ID without printing the key. Traces can take a moment to appear.

```python
from getpass import getpass
from time import sleep
import httpx

key = getpass("Team key: ").strip()
with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False,
                  headers={"Authorization": "Bearer " + key}, timeout=30) as client:
    response = client.post("/v1/chat/completions", json={
        "model": "mock-model",
        "messages": [{"role": "user", "content": "Check sample order ORD-1005"}],
        "max_tokens": 64, "temperature": 0
    })
    response.raise_for_status()
    rid = response.headers["X-Tomato-Request-ID"]
    print(rid, response.json()["usage"])
    for attempt in range(5):
        trace = client.get("/v1/traces/" + rid)
        if trace.status_code != 404:
            break
        sleep(1)
    trace.raise_for_status()
    print(trace.json())
```

| Gateway route | Purpose |
| --- | --- |
| GET /health and GET /ready | Process and readiness checks |
| POST /v1/chat/completions | Chat messages, optional tools or SSE streaming |
| POST /v1/prompts/{slug}/chat/completions | Resolve the active prompt using a values object |
| GET /v1/traces | List traces for the original team and key |
| GET /v1/traces/summary | Aggregates for matching requests |
| GET /v1/traces/{request_id} | Inspect one gateway request |

For streaming, set `stream` to true, consume SSE data lines and handle the final `[DONE]` marker. Collect streamed tool argument fragments before parsing. A subsequent tool result must reference a pending call ID, with exactly one result for each call before normal messages resume.

Trace filters include start, end, provider, outcome, cache, streaming and fallback. Use timezone-aware timestamps. Start is inclusive, end exclusive, with a maximum window of 31 days. Preserve the original filters and pass the opaque next cursor on later pages. A job UUID and a gateway request UUID identify different objects.

## Administration

Use `/api/admin/teams` for team creation and listing. The routes below are relative to `/api/admin/teams/{team_id}`.

| Method | Path | Action |
| --- | --- | --- |
| PATCH | team root | Change only supplied settings |
| POST | /suspend or /activate | Change team availability |
| GET, POST | /keys | List or issue keys |
| POST | /keys/{key_id}/rotate or /keys/{key_id}/revoke | Manage access |
| GET | /budget, /budget/providers, /budget/reservations | Usage, holds and attempt history |
| GET | /policy | Read routing and blocked topics |
| POST | /policy/preview | Evaluate a draft without inference |
| GET, POST | /prompts | List or create a prompt |
| GET, POST | /prompts/{id}/versions | List revisions or append with expected_latest |
| POST | /prompts/{id}/versions/{version}/preview | Render a saved template with sample values |
| PUT | /prompts/{id}/release | Set version with expected_active, initially null |
| GET, POST | /evaluations | List jobs or submit a comparison |
| GET | /evaluations/{id} and /evaluations/{id}/results | Read state and completed scores |
| POST | /evaluations/{id}/cancel | Request cancellation |

The admin analytics routes use `/api/admin/analytics/` followed by summary, teams, daily or providers. Use the same reporting window when comparing totals. A 409 can indicate stale state, a contested update or a budget floor. Read the current record before retrying. A 422 indicates an invalid or rejected input. Inspect the returned code without logging credentials or private content.
