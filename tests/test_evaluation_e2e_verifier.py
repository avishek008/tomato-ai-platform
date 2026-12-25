import os
import unittest
from unittest.mock import patch
from uuid import uuid4

from scripts.check_evaluation_e2e import CheckError, environment, verify


class TestVerification(unittest.TestCase):
    def setUp(self):
        self.rows, self.summary, self.billing, self.traces = [], [], [], []
        self.balance = dict(used_tokens=12, spent_inr="0.0002", reserved_tokens=0, reserved_inr="0")
        for version in (1, 2):
            success = version == 2
            self.summary.append(dict(version=version, model="mock-model", total=2, errors=0,
                                     passed=2 if success else 0, mismatches=0 if success else 2,
                                     accuracy=int(success)))
            for case in ("first", "second"):
                rid = str(uuid4())
                self.rows.append(dict(request_id=rid, version=version, case_key=case,
                                      outcome="pass" if success else "mismatch", model="mock-model"))
                self.billing.append(dict(request_id=rid, provider="mock-primary", api_key_id="key",
                                         status="settled", attempt_number=1, model="mock-model",
                                         prompt_tokens=2, completion_tokens=1, total_tokens=3,
                                         actual_inr="0.00005"))
                self.traces.append(dict(request_id=rid, provider="mock-primary", outcome="success",
                                        http_status=200, cache="BYPASS", fallback=False,
                                        streaming=False, attempts=1))

    def validate(self):
        verify(dict(items=self.rows, summary=self.summary), self.billing, self.balance, self.traces, "key")

    def test_valid(self):
        self.validate()

    def test_wrong_score(self):
        self.summary[0]["accuracy"] = 1
        self.assertRaises(CheckError, self.validate)

    def test_duplicate_case(self):
        self.rows[0]["case_key"] = "second"
        self.assertRaises(CheckError, self.validate)

    def test_missing_trace(self):
        self.traces.pop()
        self.assertRaises(CheckError, self.validate)

    def test_cached_output(self):
        self.traces[1]["cache"] = "HIT"
        self.assertRaises(CheckError, self.validate)

    def test_wrong_key(self):
        self.billing[0]["api_key_id"] = "other"
        self.assertRaises(CheckError, self.validate)

    def test_unsettled(self):
        self.billing[0]["status"] = "pending_reconciliation"
        self.assertRaises(CheckError, self.validate)

    def test_incorrect_price_even_if_totals_agree(self):
        self.billing[0]["actual_inr"] = "0.00006"
        self.balance["spent_inr"] = "0.00021"
        self.assertRaises(CheckError, self.validate)

    def test_outstanding_hold(self):
        self.balance["reserved_tokens"] = 1
        self.assertRaises(CheckError, self.validate)

    def test_mock_environment(self):
        with patch.dict(os.environ, PROVIDER_MODE="live", TOMATO_EVAL_TEAM_KEY="key",
                        TOMATO_ADMIN_TOKEN="admin", EVAL_ENABLED="true"):
            env = environment()
        self.assertEqual(env["PROVIDER_MODE"], "mock")
        self.assertEqual(env["EVAL_ENABLED"], "false")
        self.assertNotIn("TOMATO_EVAL_TEAM_KEY", env)
        self.assertNotIn("TOMATO_ADMIN_TOKEN", env)
