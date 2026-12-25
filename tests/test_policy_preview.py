from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from pydantic import ValidationError

from backend.control_plane.admin_schemas import TeamCreate
from backend.control_plane.policy_preview import Preview, ranking


class TestPreview(TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(provider_mode="mock")

    def test_ranking(self):
        rows = ranking(self.settings, "cheapest", "auto", 10, 100)
        self.assertEqual(rows[0].provider, "mock-primary")
        self.assertEqual(rows[0].estimated_inr, Decimal("0.0031"))

    def test_speed_quality(self):
        for policy in ("fastest", "best_quality"):
            self.assertEqual(ranking(self.settings, policy, "auto", 1, 1)[0].provider, "mock-secondary")

    def test_explicit_model(self):
        rows = ranking(self.settings, "cheapest", "mock-backup-model", 1, 1)
        self.assertEqual(rows[0].provider, "mock-secondary")

    def test_live_prices_offline(self):
        settings = SimpleNamespace(provider_mode="live", active_providers="groq,openrouter",
                                   usd_to_inr=Decimal("90"), groq_model="openai/gpt-oss-20b",
                                   gemini_model="gemini-3.1-flash-lite",
                                   openrouter_model="liquid/lfm-3-1.7b:free")
        free, paid = ranking(settings, "cheapest", "auto", 100, 100)
        self.assertEqual(free.provider, "openrouter")
        self.assertEqual(free.estimated_inr, 0)
        self.assertEqual(paid.estimated_inr, Decimal("0.00477"))

    def test_normalized_duplicates(self):
        for topics in (["alpha-beta", "alpha_beta"], ["---"], ["ＡＢＣ", "abc"]):
            with self.assertRaises(ValidationError):
                TeamCreate(name="Team", blocked_topics=topics)
            with self.assertRaises(ValidationError):
                Preview(text="example", blocked_topics=topics)

    def test_input(self):
        for args in (dict(text=""), dict(text="x"*4097), dict(text="x", max_tokens=True),
                     dict(text="x", routing_policy="other"), dict(text="x", team_id="wrong")):
            with self.assertRaises(ValidationError):
                Preview(**args)
