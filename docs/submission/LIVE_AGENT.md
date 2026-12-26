# Live refund agent verification

On 26 December 2026 an isolated EC2 check used the Tomato gateway with Groq
(`openai/gpt-oss-20b`) and synthetic order ORD-1001. The public refund page
continues to use mock inference. No real payment was made.

The first approach sent prior tool history with a different tool available
on the next request. The second request was rejected (HTTP 400). A separate
turn for each step succeeded. This establishes a working alternative without
identifying the exact upstream rejection reason.

| Step | Gateway request ID | HTTP | Attempts | Fallback |
| --- | --- | ---: | ---: | --- |
| get_order | 4e2d77ec-cf71-479e-8522-38db9292d7f7 | 200 | 1 | No |
| issue_refund | 91a8c46f-6a8e-4ea3-9212-c0fd888a9b7a | 200 | 1 | No |
| Confirmation | 9d4ac38a-0833-4cde-a1c3-f3fd5a730e97 | 200 | 1 | No |

All three requests matched Groq traces. The isolated SQLite ledger held
one simulated refund of INR 1,500. The final model response confirmed
the recorded status. This run used a temporary adapter before the same
turn structure was integrated into the agent.

## How to exercise live mode

With the local gateway on port 8000 configured for live providers and a
dedicated team key, run the following from the repository root. This can
consume provider quota and incur charges. Traces and accounting persist.
The temporary ledger is discarded when the process exits.

```python
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory
import httpx
from backend.refund_agent.agent import run

with TemporaryDirectory() as tmp, httpx.Client(timeout=60, trust_env=False) as client:
    result = run(client, getpass("Team key (hidden) "), "ORD-1001", "damaged",
                 Path(tmp) / "demo.sqlite3", live=True,
                 live_model="openai/gpt-oss-20b", report=print)
    print(result)
```

The default live model remains `auto`. The gateway applies routing and fallback.
Check the actual provider in each trace. The agent validates the tool, order ID
and arguments before execution. Local policy and ledger state determine the
refund. A missing final confirmation cannot undo a recorded refund.
