"""Checks for the isolated synthetic evaluation suite."""

import importlib.util
import unittest
from unittest.mock import AsyncMock
from types import SimpleNamespace

from evaluation.ragas_eval import HERE, bm25_predictions, dataset, evaluate, rows


class DatasetTests(unittest.TestCase):
    def test_fixture_and_routes(self):
        fixture, cases = dataset()
        self.assertEqual(len(rows(HERE / "golden_dataset.jsonl")), 30)
        self.assertEqual(list(cases), [f"Q{i:02}" for i in range(1, 31)])
        self.assertEqual(len({c["user_input"] for c in cases.values()}), 30)
        tools = dict(sql="run_sql_analytics", search="hybrid_search_conversations",
                     candidate="analyze_conversations", exhaustive="analyze_conversations",
                     unsupported="none")
        for c in cases.values():
            self.assertTrue(c["reference"].strip())
            self.assertEqual(c["expected_tool"], tools[c["mode"]])
            ids = c["reference_context_ids"]
            self.assertEqual(bool(ids), c["mode"] not in ("sql", "unsupported"))
            self.assertEqual(len(set(ids)), len(ids))
            self.assertTrue(set(ids) <= fixture["conversations"].keys())
            self.assertFalse(any(i in c["user_input"] for i in fixture["conversations"]))

    def test_sales_answers(self):
        fixture, cases = dataset()
        lines = fixture["sales"]
        expected = [sum(r[3] for r in lines if r[2] == name) for name in ("Dolo 650", "Telma 40")]
        expected.extend([sum(r[4] for r in lines),
                         sum(r[4] for r in lines if r[0] == "2026-08-01"),
                         sum(r[3] for r in lines if r[0] == "2026-08-02"),
                         len({r[1] for r in lines if r[3] > 0})])
        self.assertEqual(expected, [c["expected_value"] for c in cases.values() if c["mode"] == "sql"])


@unittest.skipUnless(importlib.util.find_spec("ragas"), "Install evaluation/requirements.txt")
class ScoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_bm25_against_set_arithmetic(self):
        _, cases = dataset()
        turns = list(bm25_predictions())
        report = await evaluate(turns, retrieval_only=True)
        self.assertEqual(report["submitted"], 20)
        self.assertFalse(report["missing"])
        for turn in turns:
            key = turn["id"]
            gold = set(cases[key]["reference_context_ids"])
            found = set(turn["retrieved_context_ids"])
            hits = len(gold & found)
            result = report["cases"][key]
            self.assertAlmostEqual(result["id_precision"], hits / max(1, len(found)))
            self.assertAlmostEqual(result["id_recall"], hits / len(gold))

    async def test_wrong_missing_and_duplicate(self):
        turn = dict(id="Q08", response="Unknown", retrieved_context_ids=["C01"],
                    tool="run_sql_analytics", mode="sql")
        report = await evaluate([turn, dict(turn, id="Q09", retrieved_context_ids=[]),
                                 dict(turn, id="Q01", value=55), dict(turn, id="Q23")])
        for metric in ("tool_match", "mode_match", "id_recall", "id_precision"):
            self.assertFalse(report["cases"]["Q08"][metric])
        self.assertEqual(report["cases"]["Q09"]["id_recall"], 0)
        self.assertFalse(report["cases"]["Q01"]["numeric_match"])
        self.assertFalse(report["cases"]["Q23"]["coverage_match"])
        self.assertEqual(len(report["missing"]), 26)
        with self.assertRaises(ValueError):
            await evaluate([turn, turn])

    async def test_judge_receives_only_supplied_evidence(self):
        fixture, _ = dataset()
        judge = SimpleNamespace(ascore=AsyncMock(return_value=SimpleNamespace(value=0.25)))
        turn = dict(id="Q08", response="Available", retrieved_context_ids=["C01"],
                    retrieved_contexts=["\n".join(fixture["conversations"]["C01"])],
                    tool="hybrid_search_conversations", mode="search")
        result = await evaluate([turn], judge=judge)
        self.assertEqual(result["cases"]["Q08"]["faithfulness"], 0.25)
        self.assertEqual(judge.ascore.call_args.kwargs["retrieved_contexts"], turn["retrieved_contexts"])
