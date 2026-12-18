"""Offline synthetic adapter tests."""
from dataclasses import replace
from datetime import date, timedelta
import unittest
from unittest.mock import patch

from evaluation.fixture import SyntheticDialectError, synthetic_context, synthetic_sql
from tools import dispatch
from evaluation.ragas_eval import dataset


def vectors():
    return {cid: [float(j == i) for j in range(768)]
            for i, cid in enumerate(dataset()[0]["conversations"], 1)}


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.v = vectors()
        self.context = synthetic_context(self.v)

    def test_sql_then_strategy_c_never_widens_the_chat_set(self):
        query = ("SELECT conversation_id FROM messages GROUP BY conversation_id "
                 "HAVING SUM(CASE WHEN is_from_me THEN 1 ELSE 0 END) = 0")
        calls = []

        def score(question, chats):
            calls.append(chats)
            return [50] * len(chats), len(chats)

        # All vectors prefer an ineligible chat with a staff reply.
        ctx = replace(self.context, allowed={"C01", "C09", "C18"},
                      search_vectors=lambda q, terms: [(s, self.v["C01"]) for s in [q, *terms]],
                      rerank=score)
        with patch("tools.execute_sql", synthetic_sql):
            sql = dispatch(ctx, "execute_sql", {"query": query})
        self.assertEqual(sql["rows"], [[2]])
        self.assertEqual(ctx.selected_chats, {"C09", "C18"})
        result = dispatch(ctx, "retrieve_conversations", {"query": "What did they need?"},
                          expansions=["orders", "inquiries", "pls send", "any update"])
        self.assertEqual({e["conversation_id"] for e in result["examples"]}, {"C09", "C18"})
        self.assertEqual(len(calls[0]), 2)
        self.assertTrue(all(role == "customer" for _, lines in calls[0] for role, _ in lines))
        self.assertEqual(replace(ctx).selected_chats, ctx.allowed)

    def test_empty_sql_selection_never_falls_back_to_all_chats(self):
        ctx = replace(self.context, allowed={"C01"}, search_vectors=lambda *_: self.fail("embedded"))
        with patch("tools.execute_sql", synthetic_sql):
            result = dispatch(ctx, "execute_sql", {"query":
                "SELECT DISTINCT conversation_id FROM medicine_mentions WHERE outcome='unanswered'"})
        self.assertEqual(result["rows"], [[0]])
        self.assertEqual(dispatch(ctx, "retrieve_conversations", {"query": "What?"})["examples"], [])

    def test_review_arguments_rejected(self):
        for args in ({"query": "Review every chat", "analyze": True},
                     {"query": "Review every chat", "mode": "exhaustive"}):
            self.assertEqual(dispatch(self.context, "retrieve_conversations", args)["error"],
                             "invalid_arguments")

    def test_rank_and_enrich(self):
        context = replace(self.context, embed=lambda _: self.v["C01"])
        result = dispatch(context, "retrieve_conversations",
                          {"query": "Dolo 650", "limit": 3})
        self.assertTrue(result["examples"])
        self.assertTrue(any(e["mentions"] for e in result["examples"]))
        self.assertEqual(context.index.rank(context.db, "unknown", self.v["C01"],
                                            allowed=context.allowed)["dense"][0], "C01")
        self.assertEqual(context.index.medicine_matches(context.db, "Telma 20",
                                                        allowed={"C03"})[0]["item_code"], "Telma 20")

    def test_sql_totals_scope_and_returns(self):
        result = synthetic_sql(self.context.db, "SELECT sum(qty), sum(net_sale_amount) FROM sales",
                               allowed=self.context.allowed)
        self.assertEqual(result["rows"], [[12, 168]])
        result = synthetic_sql(self.context.db, "SELECT sum(qty) FROM sales",
                               allowed=self.context.allowed, start=date(2026, 8, 2))
        self.assertEqual(result["rows"], [[4]])
        result = synthetic_sql(self.context.db, "SELECT count(*) FROM messages",
                               allowed={"C09"})
        self.assertEqual(result["rows"], [[1]])

    def test_request_outcomes_count_anchors_and_keep_unknowns(self):
        query = """SELECT count(*), count(DISTINCT conversation_id), count(item_code)
                   FROM medicine_mentions WHERE mention_id = request_mention_id"""
        result = synthetic_sql(self.context.db, query, allowed=self.context.allowed)
        self.assertEqual(result["rows"], [[18, 16, 14]])
        result = synthetic_sql(
            self.context.db,
            """SELECT coalesce(item_code, normalized_name) AS product_name, outcome, substitute_offered
               FROM medicine_mentions
               WHERE mention_id = request_mention_id AND outcome IN ('unknown', 'out_of_stock')
               ORDER BY lower(product_name)""",
            allowed={"C03", "C04"},
        )
        self.assertEqual(result["rows"], [["samplemix 5 mg", "unknown", False],
                                          ["Telma 20", "out_of_stock", True]])

    def test_final_outcomes_and_incidental_mentions(self):
        result = synthetic_sql(
            self.context.db,
            """SELECT outcome, count(*) FROM medicine_mentions
               WHERE mention_id = request_mention_id GROUP BY outcome""",
            allowed=self.context.allowed,
        )
        self.assertEqual(dict(result["rows"]), {
            "available": 2, "billed": 1, "cancelled": 1, "delayed": 1, "fulfilled": 2,
            "out_of_stock": 4, "partially_fulfilled": 1, "ready": 2, "unanswered": 2, "unknown": 2,
        })
        result = synthetic_sql(
            self.context.db,
            """SELECT conversation_id, item_code, outcome, quantity, quantity_unit
               FROM medicine_mentions WHERE mention_id = request_mention_id
               ORDER BY conversation_id, mention_id""",
            allowed={"C03", "C19", "C20", "C21", "C22"},
        )
        self.assertEqual(result["rows"], [
            ["C03", "Telma 20", "out_of_stock", None, None],
            ["C19", "Dolo 500", "fulfilled", 2, "strip"],
            ["C20", "Telma 40", "billed", None, None],
            ["C21", "Dolo 650", "partially_fulfilled", 3, "strip"],
            ["C22", "Telma 40", "fulfilled", None, None],
            ["C22", "Telma 40", "ready", None, None],
        ])

    def test_request_date_and_message_date_use_separate_sources(self):
        query = """SELECT outcome FROM medicine_mentions WHERE mention_id = request_mention_id"""
        db = self.context.db
        aug1, aug2 = date(2026, 8, 1), date(2026, 8, 2)
        self.assertEqual(synthetic_sql(db, query, allowed={"C19"}, start=aug1, end=aug1)["rows"],
                         [["fulfilled"]])
        self.assertEqual(synthetic_sql(db, query, allowed={"C19"}, start=aug2, end=aug2)["rows"], [])
        context = replace(self.context, embed=lambda _: self.v["C19"],
                          allowed={"C19"}, start=aug2, end=aug2)
        result = dispatch(context, "retrieve_conversations", {"query": "Did the customer get it?"})
        example, = result["examples"]
        self.assertEqual([message["message_id"] for message in example["messages"]], ["C19-M3"])

    def test_followup_uses_request_date(self):
        db = self.context.db
        key = ("C18", "C18-M2")
        direction, stamp, order = db.messages[key]
        db.messages[key] = direction, stamp + timedelta(days=1), order
        query = """SELECT count(*), sum(CASE WHEN mention_id = request_mention_id THEN 1 ELSE 0 END)
                   FROM medicine_mentions"""
        result = synthetic_sql(db, query, allowed={"C18"}, start=date(2026, 8, 1), end=date(2026, 8, 1))
        self.assertEqual(result["rows"], [[2, 1]])
        result = synthetic_sql(db, query, allowed={"C18"}, start=date(2026, 8, 2))
        self.assertEqual(result["rows"], [[0, None]])

    def test_preaggregated_sales_and_requests_join(self):
        result = synthetic_sql(
            self.context.db,
            """SELECT s.qty, r.request_count, r.out_of_stock_count
               FROM sales_by_product s JOIN requests_by_product r ON s.item_code = r.item_code
               WHERE s.item_code = 'Dolo 500'""",
            allowed=self.context.allowed,
        )
        self.assertEqual(result["rows"], [[1, 3, 0]])

    def test_fetch_with_ties_reports_sqlite_gap(self):
        with self.assertRaises(SyntheticDialectError):
            synthetic_sql(self.context.db,
                          """SELECT item_code, out_of_stock_count FROM requests_by_product
                             ORDER BY out_of_stock_count DESC FETCH FIRST 2 ROWS WITH TIES""",
                          allowed=self.context.allowed)

    def test_dispatch_and_rejected_sql(self):
        with self.assertRaises(ValueError):
            synthetic_sql(self.context.db, "SELECT count(*) FROM findings", allowed={"C01"})
        with self.assertRaises(ValueError):
            synthetic_sql(self.context.db, "DELETE FROM sales", allowed=self.context.allowed)
        with patch("tools.execute_sql", synthetic_sql):
            result = dispatch(self.context, "execute_sql", {"query": "SELECT count(*) FROM sales"})
        self.assertEqual(result["rows"], [[7]])


if __name__ == "__main__":
    unittest.main()
