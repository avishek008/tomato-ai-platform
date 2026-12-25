import os
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from pydantic import ValidationError

from backend.control_plane.admin_auth import AdminAccess
from backend.control_plane.admin_schemas import TeamCreate


class TestAccess(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        token = "b" * 64
        env = patch.dict(os.environ, TOMATO_ADMIN_TOKEN=token)
        env.start()
        self.addCleanup(env.stop)
        self.auth = {"Authorization": "Bearer " + token}
        app = FastAPI()
        app.add_middleware(AdminAccess)

        @app.post("/")
        async def endpoint(body: TeamCreate):
            return body

        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)

    async def test_disabled(self):
        for token in ("", "short", "x"*64):
            os.environ["TOMATO_ADMIN_TOKEN"] = token
            self.assertEqual((await self.client.post("/", headers=self.auth)).status_code, 503)

    async def test_rejected_before_parsing(self):
        for value in ("", "Bearer tm_test", "Bearer " + "a"*64):
            r = await self.client.post("/", headers={"Authorization": value}, content=b"{")
            self.assertEqual(r.status_code, 401)
            self.assertEqual(r.headers["cache-control"], "no-store")

    async def test_multiple_headers(self):
        r = await self.client.post("/", headers=list(self.auth.items()) * 2)
        self.assertEqual(r.status_code, 401)

    async def test_authorized(self):
        r = await self.client.post("/", headers=self.auth, json={"name": " Sales "})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["name"], "Sales")
        self.assertEqual(r.headers["cache-control"], "no-store")

    def test_invalid(self):
        for data in ({"name": " "}, {"token_budget": -1}, {"rpm": True}, {"routing_policy": "bad"},
                     {"blocked_topics": ["X", " x "]}, {"budget_inr": "1.0000001"},
                     {"is_active": False}, {"id": "private"}, {"api_key": "secret"}):
            with self.subTest(fields=list(data)), self.assertRaises(ValidationError):
                TeamCreate.model_validate({"name": "demo"} | data)
