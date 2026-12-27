# Tomato AI Platform

Tomato gives each team an OpenAI-compatible chat endpoint with its own keys, routing policy, spending limits and request history. A single request ID connects the answer to its trace and provider attempts. A team can compare prompt revisions offline or split live requests between models.

[Workspace](https://16.179.255.152/) · [Public comparison](https://16.179.255.152/lab/) · [Refund simulator](https://16.179.255.152/refunds/) · [Architecture](ARCHITECTURE.md) · [Requirements and evidence](docs/submission/AUDIT.md)

## Hosted access

Create an account with a name, email and a unique demo password of 12–128 characters. Sign in again with email and password. No operator token or one-time login code is required. Email serves as an identifier. Password recovery by email is unavailable. Use synthetic data. Requests can be retained and live inference consumes quota.

| Surface | What runs | Credential |
| --- | --- | --- |
| Workspace | Manage teams, keys, limits, routing rules, blocked topics and versioned prompts | Account session |
| Playground and Traces | Live Groq and OpenRouter requests, streaming, fallback and request lookup | Team API key issued under Teams → Team & keys |
| Evaluations | Background jobs comparing pinned revisions with stored expected answers | Account session and a mock worker |
| A/B experiments | Create, query and stop experiments. Split non-streaming traffic by stable cohort | Account session for management and matching team key for inference |
| Refund simulator | Synthetic orders, tool calls through the mock gateway and duplicate prevention | Public, no payment |
| Public lab | Aggregate synthetic comparison and public report preview | Public, read-only |

A new team starts at 15 requests per minute, 10,000 tokens and ₹2. The workspace permits up to three teams per account, 30 RPM per key, 20,000 tokens and ₹5 per team. Shared registration and provider limits also apply. The **key determines billing**. Save it when issued and revoke it when finished. Signing out leaves team keys valid.

## Gateway contract

Use [provider discovery](https://16.179.255.152/api/eval/providers) for the configured names. The evaluator can provision a disposable team with `POST /api/eval/team` and use its returned `api_key`. This creates persistent records. Regular users can issue a team key in the workspace.

The following example sends **one live request** from a Python environment with HTTPX installed. It may incur charges. Paste the team key at the hidden prompt.

```python
from getpass import getpass
import httpx

response = httpx.post(
    "https://16.179.255.152/v1/chat/completions",
    headers={"Authorization": "Bearer " + getpass("Team key ").strip()},
    json={
        "model": "auto",
        "messages": [{"role": "user", "content": "Reply with exactly OK."}],
        "max_tokens": 512,
        "stream": False,
    },
    timeout=130,
)
print(response.status_code, response.headers.get("X-Tomato-Request-ID"))
response.raise_for_status()
print(response.json()["choices"][0]["message"]["content"])
```

Unknown model names including `auto` use team policy. The standard endpoint supports SSE with `stream: true` and tool calls. In evaluation mode, `X-Tomato-Chaos: fail-provider=openrouter` simulates a provider outage for a request. Read the actual provider and fallback headers before attributing a result. A 429 can reflect rate or budget limits. Inspect the trace and budget history before retrying. [Local API examples](docs/submission/API.md)

## Run locally without Docker

Use Python 3.12, Node 20.20.2, npm, PostgreSQL 16 with pgvector and Redis. Start from a fresh checkout.

```bash
git clone https://github.com/avishek008/tomato-ai-platform.git
cd tomato-ai-platform
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt -r backend/requirements-embeddings.txt
(cd frontend && npm ci)
test -f .env || cp .env.example .env
```

Follow [database and model preparation](docs/submission/SETUP.md) before launching services. Configure separate migration and runtime credentials and use isolated development databases. Start each service in its own terminal from the repository root with the virtual environment activated.

| Process | Development command |
| --- | --- |
| Gateway | `PROVIDER_MODE=mock EVAL_ENABLED=false HF_HUB_OFFLINE=1 python -m uvicorn backend.gateway.main:app --host 127.0.0.1 --port 8000` |
| Control plane | Set the private `TOMATO_ADMIN_TOKEN` as described in setup, then run `PROVIDER_MODE=mock EVAL_ENABLED=false python -m uvicorn backend.control_plane.main:app --host 127.0.0.1 --port 8001` |
| Console | `cd frontend && npm run dev` |

Check `http://127.0.0.1:8000/ready`. Open the [local admin console](http://127.0.0.1:5173/#admin). The Vite development proxy covers admin and trace routes. Hosted signup and the full Playground require the HTTPS reverse proxy, [workspace broker](workspace20/README.md) and [experiment service](phase19/README.md). Deployment scripts are host-specific. Review origins, paths and secrets before using another host.

## Tests and reports

```bash
python -B -m unittest -v workspace20.tests
(cd phase19 && python -B -m experiments.tests)
(cd frontend && npm test && npm run build)
bash phase19/check-mcp.sh
```

The MCP check prepares a separate SDK environment and uses fixtures. For team reports, launch `workspace20/reports.py` over stdio in that environment. Supply `TOMATO_WORKSPACE_KEY` via the client's secret store. Generate the 24-hour report key in Playground. The four tools are `team_usage`, `provider_performance`, `experiments` and `experiment_report`. Only one report key is active per account. Changing the password or replacing or revoking the key invalidates it. The [operator companion](phase19/README.md) has six tools with separate access rules.

For the full mock release check see [setup](docs/submission/SETUP.md) and run `bash scripts/check_release_local.sh --run-mock` only against prepared development databases. It creates test data.

## Measurements and open limits

| Experiment | Observed result | Interpretation |
| --- | --- | --- |
| [50 simultaneous streams](docs/submission/BENCHMARK.md) | 50/50 completed. Gateway overhead excluding mock provider time was 1,180.80 ms p50 and **1,883.14 ms p95** | The under-50-ms p95 goal was missed on one laptop worker. This was a single-team test. |
| [Dedicated live evaluation](docs/submission/LIVE_EVALUATION.md) | 7/8 calls reached the intended model and all seven matched. One fallback was excluded. | Two revisions, two models, two cases. The normal workspace worker uses mock inference. |
| Workspace experiment | Groq 306 ms and 116 tokens. OpenRouter 897 ms and 86 tokens. Both on target. | One request per arm verifies routing only. The public lab uses a separate trial. |

[Earlier mock measurements](docs/submission/RESULTS.md) use a different workload. Pending reservations require reconciliation. The single-host deployment has no demonstrated high availability or 40-team capacity guarantee.

## AI usage

ChatGPT assisted with design, implementation, testing, troubleshooting and documentation. The developer ran the laptop and hosted checks, reviewed results and integrated the changes. [AI usage log](docs/submission/AI_USAGE.md)

## Sampled shadow traffic

The [opt-in Python client](shadow29/README.md) mirrors successful text requests to a candidate model through the gateway. [Live comparison report](shadow29/REPORT.md)
