"""Synthetic checks for database-only reconstruction of reviewed passages."""
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import unittest
from unittest.mock import MagicMock

from retrieval.query import MODEL
from retrieval.search import SearchIndex, chunk_id
from retrieval.snapshot import reconstruct


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        stamp = datetime(2026, 8, 1, tzinfo=timezone.utc)
        self.messages = [
            ("test", "a", False, "[Delivery point AABBCCDD, Sample, Bengaluru]", stamp, 1),
            ("test", "b", True, "Ready", stamp, 2),
        ]
        self.text = "customer: [Location: Sample, Bengaluru]\nstore: Ready"
        self.chunk = (chunk_id("v", "test", 0), "test", 0, ["a", "b"], MODEL,
                      hashlib.sha256(self.text.encode()).hexdigest(), True)

    def test_load_without_import_files(self):
        db = MagicMock()
        db.transaction.return_value = nullcontext()
        db.execute.return_value.fetchall.side_effect = [
            [("v",)], [self.chunk], [("test",)], self.messages, [], []
        ]
        self.messages[1] += ("a",)
        index = SearchIndex.load(db)
        refs = index.citations("test", allowed={"test"})["messages"]
        self.assertEqual(refs[1]["reply_to_message_id"], "a")
        self.assertEqual(index.texts, {"test": self.text})
        self.assertIn("READ ONLY", db.execute.call_args_list[0].args[0])
        self.assertNotIn("AABBCCDD", str(index.citations("test", allowed={"test"})))

    def test_fail_closed(self):
        for column, value in [(0, "wrong"), (3, ["b", "a"]), (3, ["unknown"]),
                              (4, "other"), (5, "stale"), (6, False)]:
            chunk = list(self.chunk)
            chunk[column] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                reconstruct([chunk], self.messages, "v")
        with self.assertRaises(ValueError):
            reconstruct([], self.messages, "v")
        db = MagicMock()
        db.transaction.return_value = nullcontext()
        db.execute.return_value.fetchall.return_value = [("v",), ("other",)]
        with self.assertRaises(ValueError):
            SearchIndex.load(db)

    def test_reviewed_alias_restoration(self):
        from retrieval.snapshot import ALIASES
        idx = int.from_bytes(hashlib.sha256(b"test|a").digest()[:4], "big")
        alias = ALIASES[idx % len(ALIASES)]
        stamp = self.messages[0][4]
        self.messages[0] = ("test", "a", False, f"Hello {alias}", stamp, 1)
        expected = "customer: Hello [Name]\nstore: Ready"
        chunk = (*self.chunk[:5], hashlib.sha256(expected.encode()).hexdigest(), True)
        parts, _ = reconstruct([chunk], self.messages, "v")
        self.assertEqual(parts[0].text, expected)
