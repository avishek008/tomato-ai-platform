# Tomato experiments and MCP

This optional service handles explicit A/B traffic. It runs on loopback port 8019 behind the existing HTTPS server at /lab/. It leaves the regular gateway, evaluation hooks, refunds and dashboard routes in place. The default public view reads only the aggregate results of a two-call synthetic experiment. The demo starts empty. No administrator login is needed to inspect it.

## Installation on the existing Tomato host

Run commands from the folder containing this file. The scripts target the Ubuntu laptop and its existing deployment at 16.179.255.152. They assume an authenticated SSH host, the existing Python 3.12 virtual environment, Node and the current live deployment with Groq and OpenRouter. Review the scripts before running them.

1. Run `bash run.sh --check`. This runs the gateway tests, JS syntax check and real MCP stdio handshake with offline fixtures. A separate Python environment under ~/.local/share/tomato-mcp-19 installs the MCP SDK from PyPI. No EC2 connection, key entry or inference.
2. Run `bash run.sh --deploy` and confirm INSTALL. This installs a separate service, verifies private control access and adds a single /lab/ location and redirect. It backs up Nginx, tests its configuration and reloads it. Keep SSH open. On an installation error check the output before retrying. Code and state can remain after rollback. The installer refuses to overwrite existing installations.
3. Run `bash run.sh --live` only if you accept possible charges and have quota. Confirm LIVE to create a synthetic team, route one new completion to each arm and verify assigned provider, success and ledger settlement. The test stops the trial, revokes its key and suspends its team. Synthetic rows and accounting persist. If interrupted, check the printed team ID and revoke its keys before suspension. A provider error, fallback or incomplete accounting prevents publication of that sample. Retry later only if quota allows. Two calls establish routing, not statistical significance.
4. Visit https://16.179.255.152/lab/ and check the two public arms. The MCP tools tab previews the same HTTP reports. The MCP protocol runs separately in the companion below.
5. From the downloaded folder, `bash run.sh --copy` copies this directory into a clean ~/tomato-ai-platform/phase19 checkout for review. Do not commit credentials or runtime databases. No automatic Git writes beyond the new files.
6. `bash run.sh --rollback` restores Nginx if the deployed file is still unchanged and disables the lab. Revert this layer before any older live-gateway rollback. It does not remove stored records. No live public chat routes are switched to the lab.

## Running a private experiment

Use the lab's Admin sign in with your existing administrator token. It is kept in page memory until reload. Select an active team, give the experiment a name without personal information, set B's traffic percentage (0–100), and create it. The assignment is stable for a fixed trial ID and opaque cohort header. Stop and recreate a trial to change weights. Never use names, emails, phone numbers or account identifiers as cohort strings.

Point an OpenAI-compatible client at the base URL https://16.179.255.152/lab/trials/EXPERIMENT_UUID/v1. Supply a key for that experiment's team, set the extra header X-Tomato-Cohort to a random persistent identifier, and send a non-streaming chat with model auto. Example using environment variables provided by the caller:

```python
import httpx, os
from uuid import UUID
trial = UUID(os.environ["EXPERIMENT_ID"])
r = httpx.post(f"https://16.179.255.152/lab/trials/{trial}/v1/chat/completions",
    headers={"Authorization":"Bearer "+os.environ["TEAM_KEY"],
             "X-Tomato-Cohort":"synthetic-034"},
    json={"model":"auto","messages":[{"role":"user","content":"What is a tomato?"}]},
    timeout=125)
print(r.status_code,r.headers.get("X-Tomato-Arm"),r.headers.get("X-Tomato-Provider"))
```

Select the experiment and refresh the report. The endpoint accepts text chats, temperature, up to 512 output tokens and optional request-scoped chaos. Regular streaming and tool calls stay on the original endpoint. Splitting uses a hash of the experiment ID and cohort modulo 10,000. Each request selects one intended model. Provider retries and fallback stay inside the live gateway with its original guardrails, quotas, keys and budgets. Callers supply cohort IDs, so this is not an enforcement mechanism.

SQLite stores trial names, team IDs, allocations and request metadata. It does not store prompts, completions, cohort values or keys. A read-only PostgreSQL query joins by team and request ID, summing all settled attempts and listing unsettled attempts separately. Costs are gateway accounting. Success is HTTP 2xx among completed requests. Latency uses nearest-rank p50/p95 over the gateway round trip including retries. A process crash can leave unfinished rows. Old reports may lose cost details when accounting data expires. This is a single-worker demo with reports computed on demand, not a long-term warehouse. Time-based reports include test teams. The synthetic demo deliberately chooses one cohort per arm. Arm labels describe intended routes. Confirm actual serving providers separately.

## MCP client

From this folder run `bash check-mcp.sh --live` after deployment. It prints the command and argument for configuring an MCP stdio client. Launch the Python executable shown with the absolute path to experiments/mcp_server.py as its sole argument. The client must have the local files. This is a local stdio server backed by the live HTTPS APIs, not an HTTP MCP endpoint. No provider key is needed.

- providers and demo_comparison are public.
- top_spend_yesterday uses the previous calendar day in Asia/Kolkata and returns all tied leaders with positive settled INR.
- provider_performance covers the trailing 24 hours.
- experiments and experiment_report list and compare administrator trials.

Private reports require TOMATO_ADMIN_TOKEN supplied securely to the trusted local process. Use a client secret store. Never paste the value into a conversation, tool argument or tracked file. The companion only issues GET requests and restricts paths, but the underlying admin token remains privileged. Leave it unset for public review.

ChatGPT assisted with the feature design, code, UI, tests and installer. See [the hosted verification results](LIVE.md).
