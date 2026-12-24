import json
import unittest
from decimal import Decimal

from scripts.check_live_structured import EXPECTED, MODELS, Failure, verify


class TestLedger(unittest.TestCase):
    def run_case(self, states, change=None, provider="openrouter"):
        count = states.count("settled")
        price = Decimal("0.000005") if provider == "groq" else Decimal(0)
        rate = Decimal(1) if price else Decimal(0)
        prior = (259, Decimal("0.0051939"))
        expected = prior[0]+5*count, prior[1]+price*count
        rows = []
        for i, status in enumerate(states, 1):
            n = int(status == "settled")
            rows.append(dict(attempt_number=i, status=status, provider=provider,
                             model=MODELS[provider], prompt_tokens=3*n, completion_tokens=2*n,
                             total_tokens=5*n, input_cost_per_million=rate,
                             output_cost_per_million=rate, actual_inr=price*n,
                             used_tokens=expected[0], spent_inr=expected[1],
                             reserved_tokens=0, reserved_inr=0))
        if change:
            rows[0].update(change)
        data = dict(choices=[dict(message=dict(content=json.dumps(EXPECTED)),finish_reason="stop")],
                    usage=dict(prompt_tokens=3*count, completion_tokens=2*count,total_tokens=5*count))
        self.assertEqual(verify(data,provider,rows,prior),expected)

    def test_free_retry(self):
        self.run_case(["released","settled"])

    def test_two_retries_and_repair(self):
        self.run_case(["released","released","settled","settled"], provider="groq")

    def test_direct(self):
        self.run_case(["settled"])

    def test_unresolved(self):
        for state in ("reserved","pending_reconciliation","unknown"):
            with self.assertRaises(Failure):
                self.run_case([state,"settled"])

    def test_bad_release(self):
        for change in (dict(actual_inr=1),dict(prompt_tokens=1),dict(total_tokens=None),
                       dict(attempt_number=2),dict(provider="groq")):
            with self.assertRaises(Failure):
                self.run_case(["released","settled"], change)

    def test_invalid_order(self):
        for states in (["released"],["settled","released","settled"],["settled"]*3,
                       ["released"]*3+["settled"]):
            with self.assertRaises(Failure):
                self.run_case(states)

    def test_unbalanced(self):
        for change in (dict(reserved_tokens=1),dict(reserved_inr=1),dict(used_tokens=0),
                       dict(spent_inr=0),dict(total_tokens=6)):
            with self.assertRaises(Failure):
                self.run_case(["settled"], change)
