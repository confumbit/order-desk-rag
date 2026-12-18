"""Regression checks for synthetic-v4 expectations and scorers."""

import importlib.util
import unittest
from collections import Counter

from evaluation.ragas_eval import ROUTES, bm25_predictions, dataset, evaluate, trace_scores


def sql_turn(columns, rows, *, response="5 packs [SQL]"):
    return dict(tools=["execute_sql"], mode="sql", response=response,
                trace=[dict(name="execute_sql", result=dict(columns=columns, rows=rows))])


class DatasetTests(unittest.TestCase):
    def test_fixture_and_routes(self):
        fixture, cases = dataset()
        self.assertEqual(fixture["version"], "synthetic-v4")
        self.assertEqual(list(cases), [f"Q{i:02}" for i in range(1, 31)])
        self.assertEqual(Counter(c["mode"] for c in cases.values()),
                         dict(sql=14, search=5, combined=5, unsupported=4, clarify=2))
        for case in cases.values():
            self.assertTrue(case["reference"].strip())
            self.assertTrue(case["answer_checks"])
            self.assertEqual(case["expected_tools"], ROUTES[case["mode"]])
            self.assertFalse(any(cid in case["user_input"] for cid in fixture["conversations"]))

    def test_sales_controls(self):
        fixture, cases = dataset()
        lines = fixture["sales"]
        packs = Counter()
        for _, _, product, qty, _ in lines:
            packs[product] += qty
        self.assertEqual(dict(packs.most_common(3)), cases["Q01"]["expected_groups"])
        expected = {
            "Q02": packs["Dolo 650"], "Q03": len({r[1] for r in lines if r[3] > 0}),
            "Q04": sum(r[4] for r in lines if r[0] == "2026-08-01"),
            "Q05": sum(r[3] for r in lines if r[0] == "2026-08-02"),
            "Q16": packs["Dolo 650"], "Q20": sum(r[4] for r in lines if r[2] == "Dolo 650"),
        }
        self.assertEqual(expected, {key: cases[key]["expected_value"] for key in expected})


class TraceTests(unittest.TestCase):
    def test_reversed_order(self):
        case = dict(mode="combined", expected_tools=ROUTES["combined"], reference_context_ids=[])
        turn = sql_turn(["n"], [[5]])
        turn.update(mode="combined", tools=ROUTES["combined"][::-1])
        self.assertFalse(trace_scores(turn, case, {})["tool_match"])
        turn["tools"] = ROUTES["combined"]
        self.assertTrue(trace_scores(turn, case, {})["tool_match"])

    def test_named_measures_and_final_answer(self):
        case = dict(mode="sql", expected_tools=ROUTES["sql"], reference_context_ids=[],
                    expected_metrics=dict(requests=5, sold=4),
                    metric_aliases=dict(requests=["request_count"], sold=["net_packs"]),
                    answer_checks=[r"\b5 requests\b", r"\b4 packs\b"])
        turn = sql_turn(["net_packs", "request_count"], [[4, 5]], response="5 requests and 2 packs [SQL]")
        scores = trace_scores(turn, case, {})
        self.assertTrue(scores["metrics_match"])
        self.assertFalse(scores["answer_checks_pass"])
        turn["response"] = "5 requests and 4 packs [SQL]"
        self.assertTrue(trace_scores(turn, case, {})["answer_checks_pass"])
        turn["trace"][0]["result"]["rows"].append([4, 5])
        self.assertFalse(trace_scores(turn, case, {})["metrics_match"])

    def test_rank_ties_and_duplicate_group(self):
        case = dict(mode="sql", expected_tools=ROUTES["sql"], reference_context_ids=[],
                    expected_groups={"A": 2, "B": 1, "C": 1}, rank=True)
        order = [["A", 2], ["C", 1], ["B", 1]]
        for groups, expected in ((order, True), (order[:2], False), (order[::-1], False),
                                 ([["A", 2], ["B", 1], ["B", 1]], False)):
            with self.subTest(groups=groups):
                turn = sql_turn(["product", "shortages"], groups)
                self.assertEqual(trace_scores(turn, case, {})["ranking_exact"], expected)

    def test_ratio_denominator(self):
        case = dict(mode="sql", expected_tools=ROUTES["sql"], reference_context_ids=[],
                    expected_ratio={"numerator": 1, "denominator": 18})
        for columns, row, expected in [
            (["percentage"], [5.56], False), (["share"], ["1/18"], True),
            (["offers", "total_requests", "share"], [1, 18, "5.56%"], True),
            (["offers", "total_requests", "share"], [1, 18, 5.62], False),
            (["share"], ["2/36"], False),
            (["numerator", "denominator"], [1, 17], False),
            (["denominator", "numerator"], [18, 1], True),
        ]:
            with self.subTest(row=row):
                self.assertEqual(trace_scores(sql_turn(columns, [row]), case, {})["ratio_match"], expected)

    def test_sqlite_dialect_gap_keeps_failed_score(self):
        case = dict(mode="sql", expected_tools=ROUTES["sql"], reference_context_ids=[],
                    expected_groups={"A": 2}, rank=True)
        turn = sql_turn([], [])
        base_query = "SELECT item_code, out_of_stock_count FROM requests_by_product ORDER BY out_of_stock_count DESC"
        turn["trace"] = [dict(name="execute_sql", result={"error": "query_rejected"},
                              args={"query": base_query + " FETCH FIRST 1 ROW WITH TIES"})]
        scores = trace_scores(turn, case, {})
        self.assertTrue(scores["sqlite_dialect_gap"])
        self.assertFalse(scores["sql_data_match"])
        turn["trace"][0]["args"]["query"] = base_query.replace("item_code", "unknown_field") + " FETCH FIRST 1 ROW WITH TIES"
        self.assertFalse(trace_scores(turn, case, {})["sqlite_dialect_gap"])

    def test_citation_alternatives_and_fabricated_source(self):
        corpus = {"C01": ["Customer: x", "Pharmacy: no stock"],
                  "C08": ["Customer: x", "Pharmacy: unavailable"]}
        case = dict(mode="search", expected_tools=ROUTES["search"], reference_context_ids=list(corpus),
                    reference_evidence=[["C01-M2", "C08-M2"]], start="2026-08-01", end="2026-08-01")
        message = dict(message_id="C08-M2", text="unavailable", is_from_me=True,
                       sent_at="2026-08-01T12:00:00+05:30")
        citation = dict(ref=1, conversation_id="C08", message_id="C08-M2", quote="unavailable")
        turn = dict(mode="search", tools=ROUTES["search"], retrieved_context_ids=["C08"],
                    response="Reported unavailable [1].", citations=[citation],
                    trace=[dict(name="retrieve_conversations",
                                result=dict(examples=[dict(conversation_id="C08", messages=[message])]))])
        self.assertTrue(trace_scores(turn, case, corpus)["citation_sufficient"])
        self.assertEqual(trace_scores(turn, case, corpus)["citation_recall"], .5)
        turn["response"] = "Reported unavailable [2]."
        self.assertFalse(trace_scores(turn, case, corpus)["citation_sufficient"])
        turn["response"] = "Reported unavailable [1]."
        message["sent_at"] = "2026-08-02T12:00:00+05:30"
        self.assertFalse(trace_scores(turn, case, corpus)["quotes_verified"])
        message["sent_at"] = "2026-08-01T12:00:00+05:30"
        message["is_from_me"] = False
        self.assertFalse(trace_scores(turn, case, corpus)["quotes_verified"])
        message["is_from_me"] = True
        citation["message_id"] = "C08-M9"
        self.assertFalse(trace_scores(turn, case, corpus)["quotes_verified"])


@unittest.skipUnless(importlib.util.find_spec("ragas"), "Install evaluation/requirements.txt")
class ScoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_bm25_against_set_arithmetic(self):
        _, cases = dataset()
        turns = list(bm25_predictions())
        report = await evaluate(turns, retrieval_only=True)
        self.assertEqual(report["submitted"], 10)
        self.assertFalse(report["missing"])
        for turn in turns:
            result = report["cases"][turn["id"]]
            gold = set(cases[turn["id"]]["reference_context_ids"])
            found = set(turn["retrieved_context_ids"])
            hits = len(gold & found)
            self.assertAlmostEqual(result["id_precision"], hits / max(1, len(found)))
            self.assertAlmostEqual(result["id_recall"], hits / len(gold))

    async def test_wrong_missing_and_duplicate(self):
        turn = dict(id="Q08", response="Unknown", retrieved_context_ids=[], tools=ROUTES["sql"], mode="sql")
        report = await evaluate([turn])
        self.assertFalse(report["cases"]["Q08"]["tool_match"])
        self.assertEqual(report["cases"]["Q08"]["id_recall"], 0)
        self.assertEqual(len(report["missing"]), 29)
        self.assertEqual(report["by_mode"]["search"]["faithfulness_eligible"], 0)
        with self.assertRaises(ValueError):
            await evaluate([turn, turn])
        with self.assertRaises(ValueError):
            await evaluate([dict(turn, id="Q99")])

    async def test_judge_and_saved_score(self):
        from evaluation.judge import faithfulness
        from tools.sql import CHAT_DEFINITIONS

        contexts = ["The store said it was ready for pickup."]
        claim = "The order was ready for pickup."

        def generate(prompt, schema):
            if "$defs" in schema:
                self.assertIn(contexts[0], prompt)
                self.assertIn(CHAT_DEFINITIONS, prompt)
                return {"statements": [{"statement": claim, "reason": "Supported", "verdict": 1}]}
            return {"statements": [claim]}

        score = await faithfulness(generate, "Was it ready?", claim, contexts)
        self.assertEqual(len(contexts), 1)
        self.assertEqual(score, 1.0)
        turn = dict(id="Q08", response=claim, retrieved_context_ids=["C02"],
                    tools=ROUTES["search"], mode="search", faithfulness=score)
        report = await evaluate([turn])
        self.assertEqual(report["cases"]["Q08"]["faithfulness"], 1.0)
