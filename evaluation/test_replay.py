"""Synthetic replay contract checks without credentials or network."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .fixture import FIXTURE, synthetic_context
from .replay import load_checkpoint, replay, save_checkpoint
from tools.gemini import Gemini
from tools.quota import QuotaExceeded


class ReplayTests(unittest.TestCase):
    def setUp(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.vector = [1.0] + [0.0] * 767
        self.context = synthetic_context({cid: self.vector for cid in fixture["conversations"]})

    def test_date_bounds_reach_both_prompt_and_sql(self):
        question = "How many sales lines are recorded?"
        sent = []

        def turn(model, history, *, final):
            sent.append(json.loads(history[0]["parts"][0]["text"]))
            if len(sent) == 1:
                return {"parts": [{"functionCall": {"name": "execute_sql",
                                                    "args": {"query": "SELECT count(*) FROM sales"}}}]}
            return {"parts": [{"text": "Three lines. [SQL]"}]}

        with patch.object(Gemini, "turn", side_effect=turn):
            record = replay(self.context, question, {question: self.vector}, start="2026-08-01", end="2026-08-01")

        self.assertEqual(sent[0], dict(question=question, start="2026-08-01", end="2026-08-01"))
        self.assertEqual(record["trace"][0]["result"]["rows"], [[3]])
        self.assertEqual(record["tools"], ["execute_sql"])
        self.assertEqual(record["status"], "completed")

    def test_checkpoint_refuses_stale_fingerprint(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Q01.json"
            saved = {"fingerprint": "new", "status": "completed"}
            save_checkpoint(path, saved)
            self.assertEqual(load_checkpoint(path, "new"), saved)
            with self.assertRaisesRegex(ValueError, "Stale checkpoint"):
                load_checkpoint(path, "old")

    def test_interruption_is_visible(self):
        with patch.object(Gemini, "turn", side_effect=QuotaExceeded("example limit")):
            record = replay(self.context, "How many sales lines?", {})
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error"], "QuotaExceeded")
        self.assertEqual(record["tools"], [])
