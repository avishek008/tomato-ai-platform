from datetime import timedelta
from decimal import Decimal
from unittest import TestCase
from uuid import uuid4
from backend.control_plane.analytics_query import Window, TeamPage, query, metrics


class TestAnalytics(TestCase):
    def test_default(self):
        w = Window()
        self.assertEqual(w.end - w.start, timedelta(days=1))

    def test_bounds(self):
        for opts in (dict(start="2026-01-01T00:00:00"),
                     dict(start="2026-01-01T00:00:00Z", end="2026-03-01T00:00:00Z"),
                     dict(limit=101), dict(limit=0), dict(status="unknown")):
            with self.assertRaises(ValueError):
                TeamPage(**opts)

    def test_both_sources_scoped(self):
        page = TeamPage(team_id=uuid4(), cursor=uuid4(), limit=2)
        sql, params = query("teams", page)
        self.assertEqual(sql.count("team_id = :team"), 2)
        self.assertEqual(sql.count("team_id > :cursor"), 2)
        self.assertEqual(params["take"], 3)

    def test_no_traces(self):
        row = metrics(dict(traced_requests=0, successes=0, cache_hits=0,
                           cache_misses=0, spent_inr=Decimal("0.000000000001"), used_tokens=100))
        self.assertIsNone(row["success_rate"])
        self.assertIsNone(row["cache_hit_rate"])
        self.assertEqual(row["spent_inr"], "0.000000000001")

    def test_rates(self):
        row = metrics(dict(traced_requests=4, successes=3, cache_hits=1,
                           cache_misses=1, spent_inr=Decimal(0), used_tokens=1))
        self.assertEqual(row["success_rate"], 0.75)
        self.assertEqual(row["cache_hit_rate"], 0.5)
