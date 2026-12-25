"""Run a dedicated team worker against a loopback gateway. Defaults to mock."""
import argparse
import asyncio
import os
from getpass import getpass

import httpx

from backend.evaluations.worker import process_one, WorkerAccessError
from backend.shared.database import AsyncSessionLocal, engine


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--once", action="store_true", help="Process at most one job")
    parser.add_argument("--run-live", action="store_true", help="Allow metered live gateway calls")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    key = os.environ.pop("TOMATO_EVAL_TEAM_KEY", "").strip() or getpass("Team API key: ").strip()
    if not key:
        parser.error("Team key required")
    mode = "live" if args.run_live else "mock"
    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{args.port}",
                                     trust_env=False, timeout=29) as client:
            health = await client.get("/health")
            if health.status_code != 200 or health.json().get("service") != "tomato-ai-gateway":
                raise SystemExit("Check gateway port")
            print("Evaluation worker started in", mode, "mode", flush=True)
            while True:
                result = await process_one(AsyncSessionLocal, client, key, mode=mode)
                if args.once or result != "idle":
                    print(result, flush=True)
                if args.once:
                    return
                if result == "idle":
                    await asyncio.sleep(2)
    except WorkerAccessError:
        raise SystemExit("Active team key required") from None
    except Exception as exc:
        raise SystemExit(f"Worker stopped ({type(exc).__name__})") from None
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
