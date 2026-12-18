"""Offline dispatcher tests using synthetic conversations."""
from dataclasses import replace
from datetime import date, datetime, timezone
import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from retrieval.database import connect
from retrieval.demo import FixtureDB
from retrieval.search import SearchIndex, chunk_id
from retrieval.snapshot import Passage
from tools import ToolContext, declarations, dispatch


class ConversationFixtureDB(FixtureDB):
    def execute(self, sql, params):
        if "FROM public.medicine_mentions" in sql and "conversation_id = ANY" in sql:
            rows = [("a", "mention-1", ["m1"], "Sample 10", "Sample 10", None)]
            return SimpleNamespace(fetchall=lambda: [row for row in rows if row[0] in params[0]])
        return super().execute(sql, params)


def synthetic_context():
    parts, metadata, order = [], {}, []
    for cid, day, body in [("a", 1, "Out of stock.\nTry tomorrow."),
                           ("b", 2, "Available."), ("private", 1, "Not in scope.")]:
        texts = ("Sample 10?", body, "What about one strip?")
        ids = ("m1", "m2", "m3")
        text = f"customer: {texts[0]}\nstore: {body}\ncustomer: {texts[2]}"
        parts.append(Passage(cid, 0, ids, text, "synthetic", texts))
        order.append((chunk_id("v", cid, 0), cid))
        for i, mid in enumerate(ids):
            stamp = datetime(2026, 8, day, 4, i, tzinfo=timezone.utc)
            metadata[cid, mid] = (i == 1, stamp, i, "m1" if i == 1 else None)
    return ToolContext(db=ConversationFixtureDB(order, []), analytics_db=MagicMock(), allowed={"a", "b"},
                       index=SearchIndex(parts, "v", "fixture", metadata),
                       embed=lambda q: [1.0] + [0.0] * 767)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.ctx = synthetic_context()

    def test_boundary(self):
        specs = declarations()[0]["functionDeclarations"]
        self.assertEqual({s["name"] for s in specs}, {"execute_sql", "retrieve_conversations"})
        for spec in specs:
            schema = spec["parametersJsonSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["required"], ["query"])
            self.assertFalse({"allowed", "start", "end", "exhaustive", "max_batches"} & schema["properties"].keys())
        json.dumps(specs)
        self.assertEqual(dispatch(self.ctx, "other", {})["error"], "unknown_tool")
        for args in ({"query": "  "}, {"query": "x", "exhaustive": True}, {"query": "x", "analyze": True},
                     {"query": "x", "allowed": ["private"]}, {"query": "x", "limit": True},
                     {"query": "x", "limit": 51}, {"query": "x", "limit": 0},
                     {"query": "x", "conversation_ids": ["a"] * 11}):
            self.assertEqual(dispatch(self.ctx, "retrieve_conversations", args)["error"], "invalid_arguments")

    def test_search(self):
        ctx = replace(self.ctx, end=date(2026, 8, 1))
        answer = dispatch(ctx, "retrieve_conversations", {"query": "Sample 10"})
        json.dumps(answer)
        self.assertEqual([e["conversation_id"] for e in answer["examples"]], ["a"])
        self.assertEqual(answer["examples"][0]["messages"][1]["text"], "Out of stock.\nTry tomorrow.")
        self.assertTrue(answer["examples"][0]["mentions"])
        self.assertIsNone(answer["examples"][0]["mentions"][0]["item_code"])
        empty = dispatch(replace(ctx, allowed=set()), "retrieve_conversations", {"query": "Sample"})
        self.assertEqual(empty["examples"], [])

    def test_safe_retrieval_failure(self):
        ctx = replace(self.ctx, embed=Mock(side_effect=RuntimeError("private info")))
        self.assertEqual(dispatch(ctx, "retrieve_conversations", {"query": "x"}),
                         {"error": "tool_unavailable"})

    def test_selected_conversation_keeps_all_dialogue(self):
        stamp = datetime(2026, 8, 1, tzinfo=timezone.utc)
        messages = [dict(message_id=f"m{i}", sent_at=stamp, text="a" * 400)
                    for i in range(1, 202)]
        with patch("tools.conversations._messages", return_value=messages):
            result = dispatch(self.ctx, "retrieve_conversations", {"query": "Sample", "limit": 1})
            example = result["examples"][0]
            self.assertEqual(len(example["messages"]), 201)
            self.assertEqual(example["messages"][-1]["message_id"], "m201")
            self.assertFalse(result["scope"]["evidence_truncated"])
            follow = dispatch(self.ctx, "retrieve_conversations",
                              {"query": "More context", "conversation_ids": [example["conversation_id"]]})
            self.assertEqual(follow["examples"], result["examples"])

    def test_targeted_follow_up_is_scoped_to_returned_examples(self):
        first = dispatch(self.ctx, "retrieve_conversations", {"query": "Sample", "limit": 1})
        cid = first["examples"][0]["conversation_id"]
        follow = dispatch(self.ctx, "retrieve_conversations",
                          {"query": "More context", "conversation_ids": [cid]})
        self.assertEqual([e["conversation_id"] for e in follow["examples"]], [cid])
        denied = dispatch(self.ctx, "retrieve_conversations",
                          {"query": "More context", "conversation_ids": ["private"]})
        self.assertFalse(denied.get("examples"))
        fresh = dispatch(replace(self.ctx), "retrieve_conversations",
                         {"query": "More context", "conversation_ids": [cid]})
        self.assertFalse(fresh.get("examples"))

    def test_live_loader_when_no_index_supplied(self):
        with patch.object(SearchIndex, "load", return_value=self.ctx.index) as load:
            ctx = replace(self.ctx, index=None)
            answer = dispatch(ctx, "retrieve_conversations", {"query": "Sample 10"})
            self.assertEqual(len(answer["examples"]), 2)
            load.assert_called_once_with(ctx.db)

    def test_sql_scope_and_bounds(self):
        db = MagicMock()
        cursor = db.execute.return_value
        cursor.description = [Mock()]
        cursor.description[0].name = "total"
        cursor.fetchall.return_value = [(n,) for n in range(101)]
        ctx = ToolContext(analytics_db=db, allowed={"a"}, start=date(2026, 8, 1))
        result = dispatch(ctx, "execute_sql", {"query": """
            SELECT p.code, SUM(s.qty) AS total FROM sales s LEFT JOIN products p
            ON s.item_code=p.code WHERE p.canonical_name ILIKE '%sample%'
            GROUP BY p.code ORDER BY total DESC"""})
        statement, params = db.execute.call_args.args
        self.assertIn("FROM public.rag_sales", statement)
        self.assertIn("%%sample%%", statement)
        self.assertNotIn("content", statement)
        self.assertEqual(params["allowed"], ["a"])
        self.assertEqual(params["start"], ctx.start)
        self.assertEqual(len(result["rows"]), 100)
        self.assertTrue(result["truncated"])
        db.transaction.assert_called_once()
        db.execute.assert_any_call("SET TRANSACTION READ ONLY")

    def test_sql_rejected_before_database_access(self):
        db = MagicMock()
        ctx = replace(self.ctx, analytics_db=db)
        for query in [
            "SELECT content FROM messages", "SELECT customer_token FROM messages",
            "SELECT raw_mention FROM medicine_mentions", "SELECT ledger_code FROM sales",
            "SELECT * FROM conversation_chunks", "SELECT * FROM public.messages",
            "SELECT * FROM pg_catalog.pg_tables", "SELECT * FROM ONLY messages",
            "DELETE FROM sales", "SELECT * FROM sales; SELECT * FROM products",
            "SELECT * INTO scratch FROM sales", "SELECT pg_sleep(1) FROM sales",
            "SELECT * FROM sales FOR UPDATE", "SELECT (SELECT content FROM messages) FROM sales",
            "WITH x AS (DELETE FROM sales RETURNING *) SELECT * FROM x",
            "SELECT * FROM generate_series(1, 10)", "SELECT qty::text FROM sales",
        ]:
            with self.subTest(query=query):
                self.assertEqual(dispatch(ctx, "execute_sql", {"query": query}), {"error": "query_rejected"})
        db.transaction.assert_not_called()

    def test_database_roles_are_separate(self):
        retrieval_db, analytics_db = MagicMock(), MagicMock()
        ctx = replace(self.ctx, db=retrieval_db, analytics_db=analytics_db)
        with patch("tools.execute_sql", return_value={"rows": []}) as sql:
            dispatch(ctx, "execute_sql", {"query": "SELECT 1"})
            self.assertIs(sql.call_args.args[0], analytics_db)
        retrieval_db.execute.assert_not_called()
        self.assertEqual(dispatch(replace(ctx, analytics_db=None), "execute_sql", {"query": "SELECT 1"}),
                         {"error": "analytics_unavailable"})
        self.assertEqual(dispatch(replace(ctx, db=None), "retrieve_conversations", {"query": "Sample"}),
                         {"error": "retrieval_unavailable"})

    @patch("retrieval.database.psycopg.connect")
    @patch("retrieval.database._database_url")
    def test_wrong_role_or_writable_session_fails_closed(self, url, open_db):
        url.return_value = "postgresql://rag_retrieval@test.aivencloud.com/db"
        with self.assertRaises(ValueError):
            connect("analytics")
        open_db.assert_not_called()
        url.assert_called_once_with("RAG_ANALYTICS_DATABASE_URL")

        db = open_db.return_value
        for login, mode in [("other", "on"), ("rag_retrieval", "off")]:
            db.execute.return_value.fetchone.return_value = (login, login, mode)
            with self.assertRaises(RuntimeError):
                connect()
            db.close.assert_called_once()
            db.reset_mock()
