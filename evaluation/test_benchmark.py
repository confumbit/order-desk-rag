"""Synthetic checks for benchmark labels and scoring."""

import unittest

from evaluation.benchmark import cases, metrics
from evaluation.run import METHODS, SCORE_KEYS, sku_cases, summarize


class BenchmarkTests(unittest.TestCase):
    def test_fixed_unique_probes(self):
        probes = cases()
        self.assertEqual(len(probes), 48)
        self.assertEqual(len({query for _, query, _ in probes}), 48)
        self.assertEqual({group for group, _, _ in probes},
                         {"medicine", "strength", "operational"})

    def test_strength_requires_matching_product_and_unit(self):
        predicate = next(p for _, q, p in cases() if q == "Find paracetamol 500 mg discussions.")
        self.assertTrue(predicate("customer: PCM 500mg please\nstore: Available"))
        self.assertFalse(predicate("customer: paracetamol 650 mg\nstore: 500 mg"))
        self.assertFalse(predicate("customer: paracetamol 1500 mg"))
        self.assertFalse(predicate("customer: paracetamol\nstore: 500 mg"))

    def test_role_and_placeholder(self):
        predicate = next(p for _, q, p in cases() if "staff saying a medicine" in q)
        self.assertTrue(predicate("customer: Is it available?\nstore: Not available today"))
        self.assertFalse(predicate("customer: Not available?\nstore: [content unavailable]"))
        self.assertFalse(predicate("store: [content unavailable]"))
        self.assertTrue(predicate("store: Sorry,\nnot available today"))

    def test_metrics(self):
        self.assertEqual(metrics(["a", "a", "b", "c", "d", "e"], {"b", "e", "z"}),
                         {"recall@5": 2 / 3, "recall@10": 2 / 3, "recall@20": 2 / 3,
                          "recall@50": 2 / 3, "hit@5": 1.0,
                          "mrr@5": 0.5, "precision@5": 0.4})
        self.assertIsNone(metrics([], set())["recall@5"])
        self.assertEqual(metrics([], {"x"})["recall@5"], 0)

    def test_recall_cutoffs(self):
        scores = metrics([str(i) for i in range(55)], {"5", "10", "20", "50"})
        self.assertEqual([scores[f"recall@{k}"] for k in (5, 10, 20, 50)],
                         [0, 0.25, 0.5, 0.75])
        self.assertEqual(scores["hit@5"], 0)
        self.assertIsNone(metrics([], set())["recall@50"])

    def test_paired_comparisons(self):
        empty = metrics([], {"x"})
        found = metrics(["x"], {"x"})
        scores = {method: dict(empty) for method in METHODS}
        scores["hybrid_sql"] = dict(found)
        result = summarize([{"relevant_count": 1, "scores": scores},
                            {"relevant_count": 0, "scores": {}}])
        self.assertEqual(result["scored"], 1)
        self.assertEqual(result["zero_positive"], 1)
        self.assertEqual(set(result["methods"]["dense"]), set(SCORE_KEYS))
        for cutoff in ("recall@5", "recall@20"):
            self.assertEqual(result["recall_comparisons"][cutoff]["dense_vs_hybrid_sql"],
                             {"wins": 0, "ties": 0, "losses": 1})

    def test_sku_codes_and_zero_positive_exclusion(self):
        tables = {"products": [("A", "DOLO 650MG TAB"), ("B", "DOLO 500MG TAB")],
                  "medicine_mentions": [("m", "episode1", [], "", "", "A"),
                                        ("n", "episode2", [], "", "", "B")]}
        self.assertEqual(sku_cases(tables)[0][2], {"episode1"})
        result = summarize([{"relevant_count": 0, "scores": {}}])
        self.assertEqual(result["zero_positive"], 1)
        self.assertIsNone(result["methods"]["dense"]["recall@5"])


if __name__ == "__main__":
    unittest.main()
