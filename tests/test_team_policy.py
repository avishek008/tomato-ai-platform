import unittest
from decimal import Decimal
from types import SimpleNamespace

from pydantic import ValidationError
from backend.control_plane.team_policy import TeamPatch, budget_conflict


class TestTeamPolicy(unittest.TestCase):
    def setUp(self):
        self.usage = SimpleNamespace(spent_inr=Decimal("1.000000000001"),
                                     reserved_inr=Decimal("2.000000000001"),
                                     used_tokens=10, reserved_tokens=5)

    def test_partial(self):
        patch = TeamPatch.model_validate({"name": "  Sales ", "blocked_topics": []})
        self.assertEqual(patch.model_dump(exclude_unset=True), {"name": "Sales", "blocked_topics": []})

    def test_invalid(self):
        for bad in ({}, {"rpm": True}, {"rpm": -1}, {"name": " "}, {"token_budget": None},
                    {"budget_inr": "1.0000001"}, {"budget_inr": "NaN"}, {"is_active": False},
                    {"id": "bad"}, {"blocked_topics": ["x", "X"]}, {"routing_policy": "bad"}):
            with self.assertRaises(ValidationError):
                TeamPatch.model_validate(bad)

    def test_precision(self):
        self.assertEqual(budget_conflict({"budget_inr": Decimal("3.000000")}, self.usage),
                         "inr_below_committed")
        self.assertIsNone(budget_conflict({"budget_inr": Decimal("3.000001")}, self.usage))

    def test_tokens(self):
        self.assertEqual(budget_conflict({"token_budget": 14}, self.usage), "tokens_below_committed")
        self.assertIsNone(budget_conflict({"token_budget": 15}, self.usage))

    def test_zero(self):
        values = TeamPatch(rpm=0, token_budget=0, budget_inr="0").model_dump(exclude_unset=True)
        self.assertEqual(values, dict(rpm=0, token_budget=0, budget_inr=Decimal(0)))
