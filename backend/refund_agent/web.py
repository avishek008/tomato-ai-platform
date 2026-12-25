"""Local, single-operator mock refund demo. Run with python -m backend.refund_agent.web."""
from getpass import getpass
from pathlib import Path
from threading import Lock
import sqlite3

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict

from .agent import run
from .ledger import ORDERS, REASONS, lookup

HOST = "127.0.0.1:8002"
ORIGIN = "http://" + HOST
STATIC = Path(__file__).with_name("refund_ui")


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    order: str
    reason: str


def create_app(key, ledger, transport=None):
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    gate = Lock()

    @app.middleware("http")
    async def local(request: Request, call_next):
        h = request.headers
        if h.get("host") != HOST or h.get("origin", ORIGIN) != ORIGIN:
            return JSONResponse({"detail": "Local access only"}, 403)
        if request.method == "POST" and (
            h.get("origin") != ORIGIN or h.get("x-tomato-demo") != "refund"
        ):
            return JSONResponse({"detail": "Open the local demo page"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    @app.get("/app.css")
    def css():
        return FileResponse(STATIC / "app.css")

    @app.get("/app.js")
    def js():
        return FileResponse(STATIC / "app.js", media_type="text/javascript")

    @app.get("/orders")
    def orders():
        return [lookup(order) for order in ORDERS]

    @app.post("/refund")
    def refund(data: Submission):
        if data.order not in ORDERS or data.reason not in REASONS:
            raise HTTPException(422, "Select a demo order and reason.")
        if not gate.acquire(blocking=False):
            raise HTTPException(409, "Another request is in progress.")
        try:
            with httpx.Client(timeout=60, trust_env=False, follow_redirects=False,
                              transport=transport) as client:
                result = run(client, key, data.order, data.reason, ledger, live=False)
            result["new_refund_paise"] = (
                result["amount_paise"] if result["status"] == "simulated_refund" else 0
            )
            return result
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            message = {
                401: "Restart the demo with an active team key.",
                403: "Check team access and topic restrictions.",
                422: "Check the gateway is running in mock mode.",
                429: "Rate limit reached. Wait before retrying.",
            }.get(code, "Check the gateway and team budget.")
            raise HTTPException(502, message) from None
        except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError,
                AttributeError, sqlite3.Error):
            raise HTTPException(502, "Could not confirm the result. Check the local gateway and ledger.") from None
        finally:
            gate.release()
    return app


if __name__ == "__main__":
    token = getpass("Team API key: ").strip()
    if not token.startswith("tm_") or not token.isascii() or not token.isprintable():
        raise SystemExit("Use a team API key.")
    folder = Path.home()/".local"/"state"/"tomato-refund-demo"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    uvicorn.run(create_app(token, folder/"ledger.sqlite3"), host="127.0.0.1",
                port=8002, access_log=False)
