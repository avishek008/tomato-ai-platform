from datetime import UTC, datetime
from unittest import TestCase
from uuid import uuid4

from pydantic import ValidationError
from backend.control_plane.key_schemas import IssuedKey, KeyName, KeyView


class TestKeySchema(TestCase):
    def test_name(self):
        self.assertEqual(KeyName(name="  service  ").name, "service")

    def test_invalid(self):
        for name in ("", " ", "a"*101, "a\nb", None):
            with self.assertRaises(ValidationError):
                KeyName(name=name)

    def test_mass_assignment(self):
        for field in ("is_active", "team_id", "key_prefix", "key_hash", "api_key"):
            with self.assertRaises(ValidationError):
                KeyName(name="app", **{field: "unsafe"})

    def test_projection(self):
        key = KeyView.model_validate(dict(id=uuid4(), team_id=uuid4(), name="api",
            key_prefix="tm_demo", key_hash="hidden", is_active=True,
            created_at=datetime.now(UTC), last_used_at=None))
        self.assertNotIn("key_hash", key.model_dump())
        self.assertNotIn("private", repr(IssuedKey(key=key, api_key="private")))
