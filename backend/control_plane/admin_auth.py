"""Single-operator authentication for the local control plane only."""
import os
import re
import secrets

from starlette.responses import JSONResponse


class AdminAccess:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = os.environ.get("TOMATO_ADMIN_TOKEN", "")
        headers = {"Cache-Control": "no-store"}
        if not re.fullmatch(r"[0-9a-f]{64}", token):
            response = JSONResponse({"detail": "Administration disabled"}, 503, headers)
            return await response(scope, receive, send)
        auth = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
        if len(auth) != 1 or not secrets.compare_digest(auth[0], b"Bearer " + token.encode("ascii")):
            headers["WWW-Authenticate"] = "Bearer"
            response = JSONResponse({"detail": "Admin authentication required"}, 401, headers)
            return await response(scope, receive, send)

        async def no_store(message):
            if message["type"] == "http.response.start":
                raw = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                message = dict(message, headers=raw + [(b"cache-control", b"no-store")])
            await send(message)

        await self.app(scope, receive, no_store)
