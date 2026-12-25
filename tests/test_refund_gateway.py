"""Exercise the installed FastAPI app with the project's authenticated test client."""
import asyncio

import httpx
import pytest

from backend.refund_agent.agent import run
from backend.shared.config import get_settings


@pytest.mark.anyio
async def test_refund_gateway_roundtrip(authenticated_client, tmp_path):
    if get_settings().provider_mode != "mock":
        pytest.skip("Requires PROVIDER_MODE=mock")
    loop = asyncio.get_running_loop()
    key = authenticated_client.headers["Authorization"].split(" ", 1)[1]
    ledger = tmp_path / "orders.sqlite3"

    def forward(request):
        response = asyncio.run_coroutine_threadsafe(
            authenticated_client.post(
                request.url.path, content=request.content,
                headers={k: request.headers[k] for k in (
                    "Authorization", "Content-Type", "X-Tomato-Evaluation"
                )},
            ), loop,
        ).result(timeout=60)
        assert response.status_code == 200
        return httpx.Response(200, json=response.json(), headers={
            "X-Tomato-Request-ID": response.headers["X-Tomato-Request-ID"]
        })

    def exercise():
        with httpx.Client(transport=httpx.MockTransport(forward)) as client:
            for order, status, count in (
                ("ORD-1001", "simulated_refund", 3),
                ("ORD-1001", "already_refunded", 3),
                ("ORD-1002", "denied", 2),
            ):
                result = run(client, key, order, "damaged", ledger)
                assert result["status"] == status
                assert result["model_confirmed"]
                assert len(result["request_ids"]) == count

    await asyncio.to_thread(exercise)
