"""Offline endpoint tests. All model and database access is mocked."""

import json
import os
from datetime import date
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import api
from tools.conversations import retrieve_conversations
from tools.quota import QuotaExceeded
from tools.test_tools import synthetic_context


def say(text):
    return {"role": "model", "parts": [{"text": text}]}


def call(name, **args):
    return {"role": "model", "parts": [{"functionCall": {"name": name, "args": args}}]}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.model = MagicMock()
        self.model.embed = lambda q: [1.0] + [0.0] * 767
        db = MagicMock()
        db.__enter__.return_value = db
        db.execute.return_value = [("a",), ("b",)]
        self.contexts = []

        def context(**kwargs):
            ctx = replace(synthetic_context(),
                          start=kwargs["start"], end=kwargs["end"])
            self.contexts.append(ctx)
            return ctx

        for p in (patch.dict(os.environ, {"GEMINI_REVIEWED_BUILD": "v"}),
                  patch("api.SearchIndex.load", return_value=synthetic_context().index),
                  patch("api.Gemini", return_value=self.model),
                  patch("api.connect", return_value=db),
                  patch("api.ToolContext", side_effect=context)):
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(api.app)
        self.addCleanup(self.client.close)

    def ask(self, *turns, question="What did customers ask?"):
        self.model.turn.side_effect = turns
        return self.client.post("/ask", json={"question": question})

    def test_approved_build_and_dates_only(self):
        with patch.dict(os.environ, {"GEMINI_REVIEWED_BUILD": "changed"}):
            self.assertEqual(self.ask().status_code, 503)
        response = self.client.post("/ask", json={"question": "Sales?", "end": "2026-09-01"})
        self.assertEqual(response.status_code, 422)
        self.model.turn.assert_not_called()

    def test_reject_unreviewed_month_and_contact_details_before_routing(self):
        index = synthetic_context().index
        index.days["b"] = (date(2026, 8, 2), date(2026, 9, 1))
        with patch("api.SearchIndex.load", return_value=index):
            self.assertEqual(self.ask().status_code, 503)
        for question in ("See HTTPS://example.invalid", "Call (123) 456-7890"):
            self.assertEqual(self.ask(question=question).status_code, 422)
        self.model.turn.assert_not_called()

    def test_dates_default_to_the_index(self):
        self.ask(say("CLARIFY: Which item?"))
        self.assertEqual(str(self.contexts[-1].start), "2026-08-01")
        self.assertEqual(str(self.contexts[-1].end), "2026-08-02")

    def test_hosted_generation_model_selection(self):
        request = api.Question(question="Sales?")
        self.model.turn.return_value = say("CLARIFY: Which metric?")
        with patch.dict(os.environ, {"DEMO_GENERATION_MODEL": "gemini-3.6-flash"}):
            answer = api.run_question(request, hosted=True)
        self.assertEqual(answer["answer"], "Which metric?")
        self.assertEqual(self.model.model, "gemini-3.6-flash")
        self.assertIsNone(self.model.quotas)
        with patch.dict(os.environ, {"DEMO_GENERATION_MODEL": "unconfigured-model"}), \
                patch("api.connect") as connect:
            self.assertEqual(api.run_question(request, hosted=True).status_code, 503)
        connect.assert_not_called()

    def test_no_tools_clarification_and_unsupported(self):
        for text, expected in [("CLARIFY: Which month?", "Which month?"),
                               ("UNSUPPORTED: Outside scope.", "Outside scope.")]:
            body = self.ask(say(text)).json()
            self.assertEqual(body["answer"], expected)
            self.assertEqual(body["tools"], [])

    def test_one_tool_citation_and_two_tools_sql(self):
        retrieve = call("retrieve_conversations", query="Sample", limit=1)
        body = self.ask(retrieve, say("A customer asked about Sample. [1]")).json()
        self.assertEqual(body["tools"], ["retrieve_conversations"])
        self.assertEqual(body["citations"][0]["ref"], 1)
        self.assertEqual(body["citations"][0]["quote"], "Sample 10?")
        with patch("tools.execute_sql", return_value={"rows": [{"total": 7}]}):
            body = self.ask(retrieve, call("execute_sql", query="SELECT 7"),
                            say("The customer asked [1]. Total 7 [SQL].")).json()
        self.assertEqual(body["tools"], ["retrieve_conversations", "execute_sql"])
        self.assertEqual(body["answer"], "The customer asked [1]. Total 7 [SQL].")
        self.assertTrue(self.model.turn.call_args.kwargs["final"])

    def test_search_pool_sizes_stay_out_of_answers_and_model_inputs(self):
        sql = call("execute_sql", query="SELECT COUNT(*) FROM sales")
        result = dict(columns=["count"], rows=[[7]], scope=dict(allowed_episodes=2))
        lookup = call("retrieve_conversations", query="Sample", limit=1)
        with patch("tools.execute_sql", return_value=result):
            body = self.ask(sql, lookup, say("Seven sales [SQL]. A customer asked about Sample. [1]")).json()
        history = self.model.turn.call_args.args[0]
        sql_payload = history[2]["parts"][0]["functionResponse"]["response"]
        chats = history[4]["parts"][0]["functionResponse"]["response"]
        self.assertNotIn("allowed_episodes", sql_payload["scope"])
        self.assertNotIn("eligible_episodes", chats["scope"])
        self.assertNotIn("eligible_episodes", body["scope"])
        self.assertEqual(body["scope"]["retrieved_episodes"], 1)
        self.assertEqual(body["limitations"], [])
        self.assertEqual(body["citations"][0]["ref"], 1)

    def test_revenue_uses_recorded_total(self):
        sql = call("execute_sql", query="SELECT SUM(net_sale_amount) FROM sales")
        result = dict(rows=[[108]], columns=["sum"], units="Signed item quantities. India time.")
        with patch("tools.execute_sql", return_value=result):
            body = self.ask(sql, say("Net revenue was 108 [SQL].")).json()
        payload = self.model.turn.call_args.args[0][-1]["parts"][0]["functionResponse"]["response"]
        self.assertEqual(payload, {"columns": ["sum"], "rows": [[108]]})
        self.assertEqual(body["answer"], "Net revenue was 108 [SQL].")

    def test_sql_outcomes_then_targeted_examples(self):
        sql = call("execute_sql", query="SELECT outcome, count(*) FROM medicine_mentions "
                   "WHERE mention_id = request_mention_id GROUP BY outcome")
        lookup = call("retrieve_conversations", query="Ignore this rewritten question",
                      medicine_phrases=["Sample 10"], limit=1)
        result = dict(columns=["canonical_name", "outcome", "n"],
                      rows=[["Sample 10", "out_of_stock", 1]])
        question = "How many requests ended out of stock? Include an example."
        with patch("tools.execute_sql", return_value=result), \
                patch("tools.retrieve_conversations", wraps=retrieve_conversations) as retrieve:
            body = self.ask(sql, lookup, say("One recorded request ended out of stock [SQL]. [2]"),
                            question=question).json()
        self.assertEqual(body["tools"], ["execute_sql", "retrieve_conversations"])
        self.assertIn("[SQL]", body["answer"])
        self.assertEqual(body["citations"][0]["quote"], "Out of stock.\nTry tomorrow.")
        self.assertEqual(retrieve.call_args.args[1], question)
        self.assertEqual(retrieve.call_args.kwargs["medicine_phrases"], ["Sample 10"])

    def test_follow_up_uses_returned_alias(self):
        first = call("retrieve_conversations", query="Sample", limit=1)
        second = call("retrieve_conversations", query="More context", conversation_ids=["chat1"])
        result = self.ask(first, second, say("A customer inquiry [1].")).json()
        self.assertEqual(result["tools"], ["retrieve_conversations"] * 2)
        self.assertEqual(result["citations"][0]["conversation_id"], "a")

    def test_duplicate_parallel_and_third_call_stop(self):
        sql = call("execute_sql", query="SELECT 7")
        parallel = {"role": "model", "parts": sql["parts"] * 2}
        with patch("tools.execute_sql", return_value={"rows": [{"total": 7}]}) as execute:
            self.assertEqual(self.ask(parallel).json()["tools"], [])
            self.assertEqual(self.ask(sql, sql).json()["tools"], ["execute_sql"])
            body = self.ask(sql, call("execute_sql", query="SELECT 8"), sql).json()
            self.assertEqual(len(body["tools"]), 2)
            self.assertIn("two-call limit", body["answer"])
            self.assertEqual(execute.call_count, 3)

    def test_grouped_refs_and_failure_reason(self):
        lookup = call("retrieve_conversations", query="sample")
        result = self.ask(lookup, say("Several examples [1, 2].")).json()
        self.assertEqual([c["ref"] for c in result["citations"]], [1, 2])
        result = self.ask(lookup, say("Several examples [1, 999].")).json()
        self.assertIn("Invalid citation.", result["limitations"])

    def test_hosted_diagnostics_distinguish_abstentions_without_text(self):
        query = "SELECT sum(qty) AS secret_alias FROM sales WHERE item_name = 'secret_product'"
        for rows, claims, reason in [
            ([], [], "empty_sql"),
            ([[987654]], [], "no_claims"),
            ([[987654]], [dict(text="secret system prompt", sql=True, refs=[])], "claims_rejected"),
            ([[987654]], [dict(text="secret_answer", sql=False, refs=[])], "SQL citation mismatch."),
            ([[987654]], [dict(text="secret_answer", sql=True, refs=[])], None),
        ]:
            model = api.GeminiEngine()
            model._plan = lambda request: dict(route="sql", medicines=[])
            model._structured = MagicMock(side_effect=[dict(query=query), dict(claims=claims)])
            with self.subTest(reason=reason), patch("api.Gemini", return_value=model), \
                    patch("tools.execute_sql", return_value=dict(columns=["secret_alias"], rows=rows)), \
                    patch("builtins.print") as output:
                result = api.run_question(api.Question(question="secret_question"), hosted=True,
                                          observe=lambda *args: None, progress=lambda event: None)
                output.assert_called_once()
                raw = output.call_args.args[0]
                trace = json.loads(raw)
                self.assertNotIn("secret", raw)
                self.assertNotIn("987654", raw)
                self.assertEqual(trace.get("reason"), reason)
                self.assertEqual(trace["steps"][0]["rows"], len(rows))
                self.assertEqual(trace["steps"][0]["filters"], ["item_name"])
                self.assertEqual(trace["outcome"], result["outcome"])
                if reason == "claims_rejected":
                    self.assertEqual(trace["rejected"], {"internal_text": 1})

    def test_missing_evidence_and_invalid_citations(self):
        sql = call("execute_sql", query="SELECT 7")
        with patch("tools.execute_sql", return_value={"rows": []}):
            self.assertIn("No supporting evidence", self.ask(sql).json()["answer"])
        with patch("tools.execute_sql", return_value={"rows": [{"total": 7}]}):
            self.assertIn("couldn't verify", self.ask(sql, say("Invented [99]")).json()["answer"])
        body = self.ask(call("retrieve_conversations", query="Sample"), say("No citation")).json()
        self.assertIn("couldn't verify", body["answer"])

    def test_safe_failures_and_invalid_input(self):
        self.model.turn.side_effect = QuotaExceeded("secret")
        response = self.client.post("/ask", json={"question": "Sales?"})
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("secret", response.text)
        with patch("api.connect", side_effect=RuntimeError("secret")):
            response = self.client.post("/ask", json={"question": "Sales?"})
            self.assertEqual(response.status_code, 503)
            self.assertNotIn("secret", response.text)
            self.assertEqual(response.json()["error"], "records_unavailable")
        with patch("api.answer", side_effect=api.TemporaryProviderError("secret")):
            response = self.client.post("/ask", json={"question": "Sales?"})
            self.assertEqual(response.json(), {"error": "provider_unavailable"})
        for data in ({"question": "secret", "exhaustive": True},
                     {"question": "secret", "start": "2026-09-02", "end": "2026-09-01"},
                     {"question": "secret@example.com"}):
            response = self.client.post("/ask", json=data)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("secret", response.text)


if __name__ == "__main__":
    unittest.main()
