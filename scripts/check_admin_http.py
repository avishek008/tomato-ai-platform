"""Read-only local HTTP smoke test. Run as python -m scripts.check_admin_http."""
import asyncio
import os
import secrets
import socket
from uuid import UUID, uuid4

import httpx
import uvicorn

PATH = "/api/admin/teams"


def check(ok, label):
    if not ok:
        raise RuntimeError(f"Failed {label}")
    print("PASS", label)


async def verify(client, token):
    auth = {"Authorization": "Bearer " + token}
    r = await client.get(PATH)
    check(r.status_code == 401, "missing token rejected")
    r = await client.get(PATH, headers={"Authorization": "Bearer tm_example"})
    check(r.status_code == 401, "team-style credential rejected")
    r = await client.get(PATH, headers=auth, params={"limit": 1})
    check(r.status_code == 200, f"authenticated team list HTTP {r.status_code}")
    check("no-store" in r.headers.get("cache-control", ""), "no-store response")
    rows = r.json()["items"]
    check(isinstance(rows, list) and len(rows) <= 1, "page limit")
    forbidden = {"api_keys", "api_key", "key_hash", "key_prefix"}
    if rows:
        row = rows[0]
        team_id = UUID(row["id"])
        detail = await client.get(f"{PATH}/{team_id}", headers=auth)
        check(detail.status_code == 200 and detail.json() == row and not forbidden.intersection(row),
              "team details match list and exclude key fields")
    else:
        print("SKIP team detail because the database has no teams")
    r = await client.get(f"{PATH}/{uuid4()}", headers=auth)
    check(r.status_code == 404, "unknown team")
    for path in ("/api/eval/team", "/v1/chat/completions"):
        r = await client.get(path, headers=auth)
        check(r.status_code == 404, f"route absent {path}")


async def run(app, token):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                access_log=False, ws="none", timeout_graceful_shutdown=3)
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Control plane did not start")
                    await asyncio.sleep(0.02)
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}",
                                         trust_env=False, timeout=10) as client:
                await verify(client, token)
        finally:
            server.should_exit = True
            await task
    print("PASS local admin HTTP check, server stopped")


if __name__ == "__main__":
    token = secrets.token_hex(32)
    os.environ["TOMATO_ADMIN_TOKEN"] = token
    from backend.control_plane.main import app
    asyncio.run(run(app, token))
