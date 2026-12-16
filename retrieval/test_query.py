"""Synthetic offline tests for query vector caching and request limits."""

import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from retrieval import query


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name)
        self.cache_patch = patch.object(query, "CACHE", self.cache)
        self.cache_patch.start()
        self.addCleanup(self.cache_patch.stop)
        self.vector = [1.0] + [0.0] * 767

    def test_offline_miss_never_sends(self):
        with patch.object(query, "embed") as embed:
            with self.assertRaises(RuntimeError):
                query.embed_queries(["sample question"])
            embed.assert_not_called()
        self.assertEqual(query.embed_queries([]), [])

    def test_synthetic_batch_replay_and_no_text_in_cache(self):
        def fake_embed(group, *, reserve_fn):
            reserve_fn()
            self.assertEqual(len(group), 2)
            self.assertTrue(all(text.startswith(query.PREFIX) for _, text in group))
            return [self.vector for _ in group]

        with patch.object(query, "embed", side_effect=fake_embed) as embed:
            first = query.embed_queries(["sample A", "sample B", "sample A"], allow_network=True)
            second = query.embed_queries(["sample A", "sample B", "sample A"])
            self.assertEqual(first, second)
            self.assertEqual(embed.call_count, 1)
        self.assertEqual(len(list(self.cache.glob("attempt-*"))), 1)
        self.assertFalse(any("sample" in p.read_text() for p in self.cache.glob("*.json")))

    def test_cap_and_invalid_queries(self):
        for i in range(query.CAP):
            (self.cache / f"attempt-{i:03}").touch()
        with patch.object(query, "embed") as embed:
            with self.assertRaises(RuntimeError):
                query.embed_queries(["sample"], allow_network=True)
            embed.assert_not_called()
        with self.assertRaises(ValueError):
            query.embed_queries([" "])

    def test_vector_validation_and_batch_limits(self):
        for vector in ([0.0] * 768, [float("nan")] * 768, [1.0]):
            with self.assertRaises(ValueError):
                query.validate(vector)
        groups = list(query.batches({str(i): "a" for i in range(query.BATCH + 1)}))
        self.assertEqual([len(group) for group in groups], [query.BATCH, 1])
        with self.assertRaises(ValueError):
            list(query.batches({"large": "a" * 7001}))


if __name__ == "__main__":
    unittest.main()
