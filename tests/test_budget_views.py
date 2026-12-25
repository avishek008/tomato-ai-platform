from datetime import datetime, UTC
from decimal import Decimal
from uuid import uuid4
from unittest import TestCase

from backend.control_plane.budget_views import balance


class TestBalance(TestCase):
    def setUp(self):
        self.row = dict(team_id=uuid4(), is_active=True, updated_at=datetime.now(UTC),
                        budget_inr=Decimal("50"), spent_inr=Decimal("1.000000000001"),
                        reserved_inr=Decimal("2"), token_budget=100, used_tokens=45, reserved_tokens=5)

    def test_precision(self):
        self.assertEqual(balance(self.row).remaining_inr, Decimal("46.999999999999"))

    def test_token_holds(self):
        self.assertEqual(balance(self.row).remaining_tokens, 50)

    def test_overrun(self):
        item = balance(self.row | dict(budget_inr=Decimal("3"), token_budget=0))
        self.assertEqual(item.remaining_inr, Decimal("-0.000000000001"))
        self.assertEqual(item.remaining_tokens, -50)

    def test_json(self):
        self.assertEqual(balance(self.row).model_dump(mode="json")["spent_inr"], "1.000000000001")
