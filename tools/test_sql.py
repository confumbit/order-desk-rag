"""Offline tests for scoped SQL."""
from datetime import date
from decimal import Decimal
from unittest import TestCase
from unittest.mock import MagicMock

from tools.sql import (_OUTCOME_CHECK, _PROJECTIONS, _SCHEMA, _SQL_EXAMPLES, _scoped_report,
                       _select, _validated_select, execute_sql, sql_description)


class SqlTests(TestCase):
    def test_dictionary_matches_scoped_projection_columns(self):
        from pglast import parse_sql
        self.assertEqual(set(_SCHEMA), set(_PROJECTIONS))
        for name, projection in _PROJECTIONS.items():
            with self.subTest(table=name):
                sql = projection.replace("%(start)s", "NULL").replace("%(end)s", "NULL").replace("%(allowed)s", "NULL")
                stmt = parse_sql(f"WITH {sql} SELECT 1")[0].stmt.withClause.ctes[0].ctequery
                targets = [t.name or t.val.fields[-1].sval for t in stmt.targetList]
                grain, fields = _SCHEMA[name]
                self.assertEqual(targets, list(fields))
                self.assertTrue(grain)
                for description in fields.values():
                    self.assertIn(description.split()[0].rstrip("?"),
                                  {"text", "numeric", "date", "time", "timestamptz", "boolean", "bigint"})

    def test_sql_examples_are_valid_independent_assistant_queries(self):
        for example in _SQL_EXAMPLES:
            with self.subTest(query=example):
                self.assertIn(example, sql_description())
                _, tables, selection, _ = _validated_select(example, assistant=True)
                self.assertTrue(tables)
                self.assertFalse(selection)

    def test_assistant_formats_only_projected_rupees_after_aggregation(self):
        db = MagicMock()
        query = """SELECT SUM(net_sale_amount) AS total,
            AVG(CASE WHEN qty > 0 THEN net_sale_amount ELSE 0 END),
            COALESCE(MAX(net_sale_amount), 0), MIN(net_sale_amount),
            SUM(qty) AS net_sale_amount, COUNT(net_sale_amount),
            SUM(net_sale_amount) / MAX(net_sale_amount),
            SUM(CASE WHEN net_sale_amount > 0 THEN qty ELSE 0 END)
            FROM sales"""
        db.execute.return_value.fetchall.return_value = [(
            Decimal("8.995"), Decimal("-1.025"), Decimal("-0.004"), None,
            Decimal("1.234"), 7, Decimal("0.123"), Decimal("5.432"))]
        report = execute_sql(db, query, allowed=set(), selected_chats=set())
        self.assertEqual(report["rows"], [["INR 9.00", "INR -1.03", "INR 0.00", None,
                                           1.234, 7, 0.123, 5.432]])
        self.assertEqual(execute_sql(db, query, allowed=set())["rows"][0][0], 8.995)

    def test_chat_selection_keeps_identifiers_local_and_exceeds_display_limit(self):
        db = MagicMock()
        query = ("SELECT conversation_id FROM messages GROUP BY conversation_id "
                 "HAVING SUM(CASE WHEN is_from_me THEN 1 ELSE 0 END) = 0")
        allowed = {f"chat-{i}" for i in range(240)}
        selected = allowed.copy()
        rows = [(f"chat-{i}",) for i in range(233)]
        db.execute.return_value.fetchall.return_value = rows
        result = execute_sql(db, query, allowed=allowed, selected_chats=selected)
        self.assertEqual(selected, {row[0] for row in rows})
        self.assertEqual(result["columns"], ["matching_chats"])
        self.assertEqual(result["rows"], [[233]])
        self.assertTrue(result["scope"]["examples_restricted"])
        self.assertNotIn("chat-", str(result))
        for bad in ([("outside",)], rows * 5):
            db.execute.return_value.fetchall.return_value = bad
            with self.assertRaises(ValueError):
                execute_sql(db, query, allowed=allowed, selected_chats=selected)

    def test_internal_key_projection_and_partial_selections_rejected(self):
        db = MagicMock()
        for query in ("SELECT conversation_id FROM messages LIMIT 10",
                      "SELECT conversation_id AS product_name FROM messages",
                      "SELECT mention_id, outcome FROM medicine_mentions",
                      "SELECT bill_key FROM sales", "SELECT * FROM messages"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                execute_sql(db, query, allowed={"a"}, selected_chats={"a"})
        db.transaction.assert_not_called()

    def test_request_projection(self):
        _select("SELECT outcome, count(*) AS n FROM medicine_mentions WHERE mention_id = request_mention_id GROUP BY outcome")
        self.assertIn("requested_at", sql_description())
        self.assertNotIn("findings", sql_description())
        scoped = _scoped_report("SELECT outcome FROM medicine_mentions", {"medicine_mentions"})
        self.assertIn("public.rag_mentions", scoped)
        self.assertIn("n.request_mention_id IS NULL OR NOT m.is_from_me", scoped)
        self.assertIn("evidence.sent_at::date BETWEEN", scoped)
        self.assertIn("anchor.mention_id = n.request_mention_id", scoped)
        self.assertNotIn("public.rag_sales", scoped)

    def test_preaggregated_join(self):
        statement = _select("""SELECT s.item_code, s.item_unit, s.qty, r.request_count, r.out_of_stock_count
                   FROM sales_by_product s JOIN requests_by_product r ON s.item_code=r.item_code
                   ORDER BY r.out_of_stock_count DESC FETCH FIRST 2 ROWS WITH TIES""")
        scoped = _scoped_report(statement, {"sales_by_product", "requests_by_product"})
        self.assertIn("count(DISTINCT conversation_id) AS request_chat_count", scoped)
        self.assertIn("GROUP BY item_code, normalized_name", scoped)
        self.assertIn("GROUP BY item_code, item_unit", scoped)

    def test_incomplete_outcomes_withheld_before_report(self):
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = (True,)
        query = "SELECT count(*) FROM requests_by_product"
        with self.assertRaisesRegex(ValueError, "SQL unavailable or rejected"):
            execute_sql(db, query, allowed={"a"}, start=date(2026, 8, 1), end=date(2026, 8, 1))
        params = dict(start=date(2026, 8, 1), end=date(2026, 8, 1), allowed=["a"])
        db.execute.assert_called_with(_OUTCOME_CHECK, params)
        self.assertIn("n.outcome IS NULL", _OUTCOME_CHECK)
        self.assertIn("a.request_mention_id = a.mention_id", _OUTCOME_CHECK)

    def test_injection_and_bounds(self):
        for query in ("SELECT * FROM public.messages", "SELECT pg_sleep(1) FROM sales",
                      "SELECT * FROM findings; DELETE FROM sales", "SELECT * FROM sales FOR UPDATE",
                      "SELECT content FROM messages", "SELECT * FROM public.rag_mentions"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                _select(query)
        db = MagicMock()
        cursor = db.execute.return_value
        cursor.description = [MagicMock()]
        cursor.description[0].name = "value"
        cursor.fetchall.return_value = [("x" * 70000,)] * 101
        result = execute_sql(db, "SELECT qty FROM sales", allowed={"a"}, start=date(2026, 8, 1))
        self.assertTrue(result["truncated"])
        self.assertEqual(result["rows"], [])
        self.assertIn("SET TRANSACTION READ ONLY", str(db.execute.call_args_list))
        self.assertNotIn("public.rag_mentions", db.execute.call_args.args[0])
        self.assertEqual(db.execute.call_args.args[1]["allowed"], ["a"])
