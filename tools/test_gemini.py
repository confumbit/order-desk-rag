import json
import unittest
from unittest.mock import patch

from tools import gemini, quota


class GeminiTests(unittest.TestCase):
    def test_unresolved_decision_blocks_lookup_before_sql_or_search(self):
        question = "Which response time threshold should I use?"
        for route in ("combined", "search", "sql", "unsupported"):
            plan = dict(clarification=question, route=route, medicines=[], no_staff_reply=True)
            history = [{"parts": [{"text": '{"question":"Show slow handoffs"}'}]}]
            with self.subTest(route=route), patch.object(self.client, "_structured",
                                                         return_value=plan) as generate:
                self.assertEqual(self.client.turn(history)["parts"][0]["text"], "CLARIFY: " + question)
                generate.assert_called_once()
                self.assertIn("clarification", generate.call_args.args[3])

    def test_router_gets_scoped_metadata_before_any_lookup(self):
        from tools.sql import routing_schema, sql_description, _SCHEMA
        request = dict(question="Which items are underperforming?", start="2025-03-04", end="2025-03-08")
        plan = dict(route="clarify", reply="What should we measure?", medicines=[])
        with patch.object(self.client, "_structured", return_value=plan) as generate:
            self.client._plan(request)
        generate.assert_called_once()
        payload, rules = generate.call_args.args[:2]
        self.assertEqual(payload, dict(request, schema=routing_schema()))
        self.assertNotIn("schema", request)
        self.assertEqual(payload["schema"]["messages"], ["conversation_id", "sent_at", "is_from_me"])
        for relation, columns in payload["schema"].items():
            grain, fields = _SCHEMA[relation]
            self.assertEqual(columns, list(fields))
            self.assertIn(f"{relation} ({grain}): ", sql_description())
            for column in columns:
                self.assertIn(f"{column} {fields[column]}", sql_description())
        self.assertIn("inclusive reporting bounds", rules)
        self.assertLess(rules.index("choose clarify"), rules.index("Use unsupported only"))
        self.assertNotIn("SELECT ", rules)
        self.assertEqual(generate.call_args.kwargs["model"], gemini.ROUTER_MODEL)

    def test_routing_rules_do_not_depend_on_ranking_phrasing(self):
        plan = dict(route="clarify", reply="Which measure?", medicines=[])
        with patch.object(self.client, "_structured", return_value=plan) as generate:
            for question in ("Best selling supplies?", "Rank our categories", "Kaunsa item aage hai?"):
                self.client._plan(dict(question=question))
        self.assertEqual(len({call.args[1] for call in generate.call_args_list}), 1)

    def test_answer_definitions_follow_query_not_buyer_wording(self):
        from tools.sql import REQUEST_DEFINITIONS
        for query, include_requests in [
            ("SELECT AVG(qty) AS request_count FROM sales", False),
            ("SELECT SUM(unknown_count) FROM requests_by_product", True),
            ("SELECT COUNT(*) FROM medicine_mentions WHERE mention_id=request_mention_id", True),
        ]:
            history = [{"parts": [{"text": '{"question":"Explain product requests and quantities"}'}]},
                       {"parts": [{"functionCall": dict(name="execute_sql", args=dict(query=query))}]},
                       {"parts": [{"functionResponse": dict(name="execute_sql", response=dict(rows=[[4]]))}]}]
            with self.subTest(query=query), patch.object(self.client, "_structured",
                                                         return_value=dict(claims=[])) as generate:
                self.client.turn(history, final=True)
                payload, instructions = generate.call_args.args[:2]
                self.assertEqual(REQUEST_DEFINITIONS in payload["definitions"], include_requests)
                self.assertNotIn("several product requests", gemini.SYSTEM + instructions)

    def test_copied_instructions_are_not_replies(self):
        history = [{"parts": [{"text": '{"question":"What qualifies?"}'}]}]
        plan = dict(route="clarify", medicines=[], reply="Choose route BEFORE any SQL is written.")
        with patch.object(self.client, "_structured", return_value=plan):
            text = self.client.turn(history)["parts"][0]["text"]
            self.assertTrue(text.startswith("CLARIFY:"))
            self.assertNotIn("SQL", text)

    def test_preserve_data_limitations_while_removing_routing_instructions(self):
        fact = gemini.DATA_LIMITS.split(".")[0] + "."
        plan = dict(route="unsupported", medicines=[], reply=fact + " Use execute_sql next.")
        with patch.object(self.client, "_structured", return_value=plan):
            self.assertEqual(self.client._plan({"question": "Which channel?"})["reply"], fact)

    def test_filter_internal_prose_before_adding_trusted_citations(self):
        history = [{"parts": [{"text": '{"question":"Report totals"}'}]},
                   {"parts": [{"functionResponse": dict(name="execute_sql", response={"rows": [[2]]})}]}]
        claims = [dict(text="Do not fill gaps WITH assumptions!", sql=True, refs=[]),
                  dict(text="Use execute_sql next.", sql=True, refs=[]),
                  dict(text="Two orders.", sql=True, refs=[])]
        with patch.object(self.client, "_structured", return_value=dict(claims=claims)):
            self.assertEqual(self.client.turn(history, final=True)["parts"][0]["text"], "Two orders. [SQL]")
            claims.pop()
            self.assertEqual(self.client.turn(history, final=True)["parts"][0]["text"], "NO_EVIDENCE")

    def setUp(self):
        self.key = self.mock("api_key", return_value="synthetic-key")
        self.reserve = self.mock("quota.reserve")
        self.connection = self.mock("http.client.HTTPSConnection")
        self.conn = self.connection.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.client = gemini.Gemini()

    def mock(self, name, **kwargs):
        patcher = patch("tools.gemini." + name, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def test_rate_limit_cools_down_without_retry(self):
        cooldown = self.mock("quota.cooldown")
        self.response.status = 429
        self.response.read.return_value = b'{"error":{"status":"RESOURCE_EXHAUSTED"}}'
        with self.assertRaises(quota.QuotaExceeded):
            self.client._post("model:generateContent", {})
        cooldown.assert_called_once()
        self.connection.assert_called_once()
        self.reserve.assert_called_once()
        self.conn.close.assert_called_once()

    def test_question_call_and_time_caps(self):
        self.client.calls = 5
        with self.assertRaises(quota.QuotaExceeded):
            self.client._post("model:generateContent", {})
        self.client.calls = 0
        self.client.deadline = 0
        with self.assertRaises(quota.QuotaExceeded):
            self.client._post("model:generateContent", {})
        self.connection.assert_not_called()

    def test_cached_vector(self):
        local = self.mock("embed_queries", return_value=[[1.0]])
        self.assertEqual(self.client.embed("synthetic"), [1.0])
        self.assertEqual(self.client.embed("synthetic"), [1.0])
        local.assert_called_once_with(["synthetic"], allow_network=False)
        self.connection.assert_not_called()

    def test_offline_failure_uses_guarded_embedding(self):
        self.mock("embed_queries", side_effect=RuntimeError("cache miss"))
        validate = self.mock("validate", return_value=[1.0])
        self.response.read.return_value = json.dumps({"embedding": {"values": [1]}}).encode()
        self.assertEqual(self.client.embed("synthetic"), [1.0])
        validate.assert_called_once_with([1])
        self.reserve.assert_called_once()
        self.assertIn(":embedContent", self.conn.request.call_args.args[1])

    def test_generation_payload_boundaries(self):
        history = [{"role": "user", "parts": [{"text": '{"question":"Synthetic question"}'}]}]
        plan = dict(route="clarify", medicines=[], no_staff_reply=False, expansions=[], reply="Which unit?")
        response = {"candidates": [{"finishReason": "STOP", "content": {
            "parts": [{"text": json.dumps(plan)}]}}]}
        with patch.object(self.client, "_post", return_value=response) as post:
            self.assertEqual(self.client.turn(history)["parts"][0]["text"], "CLARIFY: Which unit?")
            post.assert_called_once()
            router = post.call_args.args[1]
        self.assertNotIn("tools", router)
        schema = router["generationConfig"]["responseSchema"]
        self.assertEqual(set(schema["properties"]["route"]["enum"]),
                         {"sql", "search", "combined", "unsupported", "clarify"})
        self.assertNotIn("query", schema["properties"])
        self.assertIn("expansions", schema["required"])
        self.assertNotRegex(json.dumps(router).lower(), r"agents\.md|codex|admin privileges")

    def test_sql_selection_follow_up(self):
        from tools.sql import _validated_select
        history = [{"parts": [{"text": '{"question":"What did we never reply to?"}'}]}]
        plan = dict(route="combined", no_staff_reply=True, medicines=[], expansions=[])
        with patch.object(self.client, "_structured", return_value=plan) as generate:
            first = self.client.turn(history)
            query = first["parts"][0]["functionCall"]["args"]["query"]
            self.assertTrue(_validated_select(query, assistant=True)[2])
            self.assertIn("HAVING SUM", query)
            history.extend([first, {"parts": [{"functionResponse": dict(name="execute_sql",
                response=dict(columns=["matching_chats"], rows=[[2]]))}]}])
            second = self.client.turn(history)
            self.assertEqual(second["parts"][0]["functionCall"]["name"], "retrieve_conversations")
            generate.assert_called_once()

    def test_sql_catalogue_excludes_invented_names_and_other_strengths(self):
        from retrieval.medicine import MedicineResolver
        self.client.medicine = MedicineResolver([("1", "Sample 4MG", ""), ("2", "Sample 8MG", "")], [])
        plan = dict(route="sql", no_staff_reply=False, medicines=["Sample 4 mg", "Sample 8 mg"], expansions=[])
        history = [{"parts": [{"text": '{"question":"Sales of Sample 4 mg?"}'}]}]
        with patch.object(self.client, "_structured", side_effect=[plan, dict(query="SELECT 1")]) as gen:
            self.client.turn(history)
            self.assertEqual(gen.call_args.args[0]["catalogue"], {"Sample 4 mg": {"1": "Sample 4MG"}})

    def test_no_reply_scope_precedes_chat_ranking(self):
        for question, expected in (("Show chats we never answered", "combined"),
                                   ("Examples from conversations with no staff reply", "combined"),
                                   ("Why did customers never reply?", "search")):
            with self.subTest(question=question):
                plan = dict(route="search", no_staff_reply=False, medicines=[], expansions=[])
                with patch.object(self.client, "_structured", return_value=plan):
                    self.assertEqual(self.client._plan({"question": question})["route"], expected)

    def test_ambiguous_ranking_and_sql_grain(self):
        with patch.object(self.client, "_structured", return_value=dict(
                route="clarify", reply="CLARIFY: What metric and how many?", medicines=[])) as gen:
            result = self.client.turn([{"parts": [{"text": '{"question":"Best sellers?"}'}]}])
            self.assertIn("how many", gen.call_args.args[1])
            self.assertEqual(result["parts"][0]["text"], "CLARIFY: What metric and how many?")
        self.client.plan = dict(route="sql", medicines=[])
        with patch.object(self.client, "_structured", return_value=dict(query="SELECT 1")) as gen:
            self.client._sql({"question":"Top products by sales"})
            self.assertIn("Group by item_code and item_name", gen.call_args.args[1])
            self.client._sql({"question":"Count delayed requests"})
            self.assertIn("WHERE mention_id = request_mention_id", gen.call_args.args[1])
            self.client._sql({"question": "Kaunsi cheez sabse zyada biki?"})
            self.assertEqual(len({call.args[1] for call in gen.call_args_list}), 1)
            self.assertIn("'S/Re'", gen.call_args.args[1])

    def test_missing_alternative_is_part_of_cited_example(self):
        history = [{"parts": [{"text": '{"question":"How did customers react?"}'}]},
                   {"parts": [{"functionResponse": dict(name="retrieve_conversations",
                        response=dict(examples=[dict(messages=[dict(text="Another brand available")])]))}]}]
        claim = dict(text="Staff offered another brand.", refs=[1], sql=False,
                     missing_detail="The brand was unnamed.")
        with patch.object(self.client, "_structured", return_value=dict(claims=[claim])) as generate:
            text = self.client.turn(history, final=True)["parts"][0]["text"]
        self.assertIn("missing_detail", generate.call_args.args[2]["claims"]["items"]["required"])
        self.assertEqual(text, "Staff offered another brand. The brand was unnamed. [1]")

    def test_no_reply_summary_uses_observed_scope(self):
        history = [{"parts": [{"text": '{"question":"What did people ask in chats we never answered?"}'}]},
                   {"parts": [{"functionCall": dict(name="execute_sql", args=dict(query=gemini.NO_STAFF_REPLY))}]},
                   {"parts": [{"functionResponse": dict(name="execute_sql", response=dict(rows=[[12]]))}]},
                   {"parts": [{"functionResponse": dict(name="retrieve_conversations",
                                                        response=dict(scope=dict(retrieved_episodes=3)))}]}]
        claims = [dict(text="Customers frequently asked about delivery.", refs=[2], sql=False)]
        with patch.object(self.client, "_structured", return_value=dict(claims=claims)):
            text = self.client.turn(history, final=True)["parts"][0]["text"]
        self.assertIn("12 conversations", text)
        self.assertIn("3 of those chats. [SQL]", text)
        self.assertIn("Customers asked about delivery. [2]", text)
