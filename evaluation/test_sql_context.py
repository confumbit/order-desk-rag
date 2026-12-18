"""SQL evidence sent to the judge uses the actual projection and answer scope."""
import json
import unittest

from evaluation.sql_context import sql_context
from tools.sql import REQUEST_DEFINITIONS, sql_definitions


class ContextTests(unittest.TestCase):
    def test_definition_scope_uses_relations_and_ignores_literals(self):
        for query, requests, sales in [
            ("SELECT COUNT(*) FROM sales WHERE item_name = 'medicine_mentions'", False, True),
            ("SELECT SUM(request_count) FROM requests_by_product", True, False),
            ("SELECT COUNT(*) FROM messages", False, False),
            ("SELECT SUM(s.qty), SUM(r.request_count) FROM sales_by_product s "
             "JOIN requests_by_product r ON r.item_code=s.item_code", True, True),
        ]:
            with self.subTest(query=query):
                result = {"rows": [[123]]}
                evidence = json.loads(sql_context(query, result, None, None).removeprefix("[SQL] "))
                definitions = evidence["definitions"]
                self.assertEqual(definitions, sql_definitions(query))
                self.assertEqual(REQUEST_DEFINITIONS in definitions, requests)
                self.assertEqual("INR" in definitions, sales)
                self.assertNotIn("123", definitions)
                self.assertEqual(result, evidence["result"])

    def test_sql_semantics_and_observed_rows(self):
        query = "SELECT SUM(net_sale_amount) FROM sales"
        context = sql_context(query, {"columns": ["sum"], "rows": [[12.25]]},
                              "2026-08-04", "2026-08-06")
        for field in [query, "12.25", "INR", "item_unit", "2026-08-04", "2026-08-06"]:
            self.assertIn(field, context)

    def test_no_unverified_query(self):
        with self.assertRaises(ValueError):
            sql_context("SELECT 1", {"error": "query_rejected"}, None, None)
