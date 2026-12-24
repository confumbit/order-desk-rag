import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from tools import quota


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "quota.json"
        self.now = datetime(2026, 8, 1, 12, tzinfo=timezone.utc).timestamp()
        self.addCleanup(patch.stopall)
        patch.object(quota, "STATE_PATH", self.path).start()
        patch.object(quota.time, "time", side_effect=lambda: self.now).start()
        patch.object(quota.time, "sleep", side_effect=self.advance).start()

    def advance(self, seconds):
        self.now += seconds

    def test_generation_and_embedding_have_separate_limits(self):
        for _ in range(15):
            quota.reserve(100)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1)
        for _ in range(60):
            quota.reserve(100, embedding=True)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, embedding=True)
        self.advance(60)
        quota.reserve(1)

    def test_token_limits(self):
        quota.reserve(249999)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(2)
        quota.reserve(20000, embedding=True)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, embedding=True)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(20001, embedding=True, evaluation=True)

    def test_evaluation_waits_and_persists_attempts(self):
        for _ in range(15):
            quota.reserve(1, evaluation=True)
        before = self.now
        quota.reserve(1, evaluation=True)
        self.assertEqual(self.now - before, 60)
        state = json.loads(self.path.read_text())
        self.assertEqual(state["evaluation_attempts"], 16)
        state["evaluation_attempts"] = 149
        self.path.write_text(json.dumps(state))
        quota.reserve(1, embedding=True, evaluation=True)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, evaluation=True)
        quota.reserve(1)

    def test_daily_limits_use_pacific_midnight(self):
        for minute in range(34):
            for _ in range(min(15, 500 - minute * 15)):
                quota.reserve(1)
            self.advance(60)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, evaluation=True)
        quota.reserve(1, embedding=True)
        self.now = datetime(2026, 8, 2, 7, tzinfo=timezone.utc).timestamp()
        quota.reserve(1)
        self.assertEqual(str(quota._pacific_day(datetime(2026, 1, 2, 7, tzinfo=timezone.utc).timestamp())), "2026-01-01")

    def test_legacy_events_count_for_both(self):
        self.path.write_text(json.dumps({"events": [[self.now, 20000]], "until": 0}))
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, embedding=True)
        quota.reserve(1)

    def test_cooldown_persists(self):
        quota.cooldown()
        self.advance(59)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, evaluation=True)
        self.advance(1)
        quota.reserve(1)

    def test_judge_has_separate_daily_cap_and_run_budget(self):
        judge = "gemini-3.8-flash"
        app = "gemini-3.5-flash-lite"
        quota._write({"events": [], "until": 0, "evaluation_attempts": 150})
        for _ in range(4):
            for _ in range(5):
                quota.reserve(1, model=judge, evaluation=True, evaluation_run="new-run")
            with self.assertRaises(quota.QuotaExceeded):
                quota.reserve(1, model=judge)
            quota.reserve(1, model=app, evaluation=True, evaluation_run="new-run")
            self.advance(60)
        with self.assertRaisesRegex(quota.QuotaExceeded, "daily"):
            quota.reserve(1, model=judge)
        self.assertEqual(quota._read()["evaluation_runs"]["new-run"], 24)
        self.assertEqual(quota._read()["evaluation_attempts"], 150)

    def test_invalid_estimate(self):
        for value in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                quota.reserve(value)

    def test_batch_and_project_headroom(self):
        day = str(quota._pacific_day(self.now))
        quota._write(dict(events=[], until=0, embedding_offsets={day: 965}))
        quota.reserve(100, embedding=True, units=5, evaluation=True)
        state = quota._read()
        self.assertEqual(len(state["events"]), 5)
        self.assertEqual(sum(e[1] for e in state["events"]), 100)
        self.assertEqual(state["evaluation_attempts"], 1)
        self.advance(61)
        with self.assertRaises(quota.QuotaExceeded):
            quota.reserve(1, embedding=True)
        quota.reserve(1)


if __name__ == "__main__":
    unittest.main()
