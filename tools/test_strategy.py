"""Strategy C tests using synthetic chats and local provider doubles."""
from dataclasses import replace
from datetime import date, datetime, timezone
import json
import unittest
from unittest.mock import Mock, patch

import api
from retrieval.search import fuse_queries
from tools import dispatch
from tools.gemini import Gemini
from tools.quota import QuotaExceeded
from tools.test_tools import synthetic_context

QUERY = "What did customers say about delays?"
PROBES = ["late delivery", "my order is late", "pls hurry", "still waiting"]
VECTOR = [1.0] + [0.0] * 767


def generation(part):
    return {"candidates": [{"finishReason": "STOP", "content": {"role": "model", "parts": [part]}}]}


class StrategyTests(unittest.TestCase):
    def test_sql_first_through_synthesis(self):
        model = Gemini()
        ctx = replace(synthetic_context(), search_vectors=model.search_vectors, rerank=model.rerank)
        requests = []

        def provider(method, payload):
            model.calls += 1
            requests.append(payload)
            if len(requests) in (1, 4):
                self.assertEqual(method, "gemini-3.1-flash-lite:generateContent")
            if len(requests) in (2, 5):
                self.assertEqual(method, "gemini-3.5-flash-lite:generateContent")
            if len(requests) == 1:
                return generation(dict(text=json.dumps(dict(route="combined", medicines=[],
                    no_staff_reply=False, expansions=PROBES, limit=1))))
            if len(requests) == 2:
                return generation(dict(text=json.dumps(dict(query="SELECT COUNT(*) AS n FROM messages"))))
            if len(requests) == 3:
                self.assertTrue(method.endswith(":batchEmbedContents"))
                self.assertEqual(len(payload["requests"]), 5)
                return {"embeddings": [{"values": VECTOR}] * 5}
            if len(requests) == 4:
                text = payload["contents"][0]["parts"][0]["text"]
                body = json.loads(text)
                self.assertEqual(body["question"], QUERY)
                self.assertEqual(len(body["conversations"]), 2)
                self.assertNotRegex(text, "Not in scope|mention-1|message_id|late delivery|rewritten")
                scores = {str(i): int("Available." in str(lines))*100 for i, lines in body["conversations"]}
                return generation(dict(text=json.dumps({"scores": scores, "k": 2})))
            self.assertNotIn("tools", payload)
            return generation(dict(text=json.dumps(dict(claims=[dict(text="Available [2].", sql=True, refs=[2, 2])]))))

        with patch.object(model, "_post", side_effect=provider), \
                patch("tools.gemini.embed_queries", side_effect=RuntimeError), \
                patch("tools.execute_sql", return_value={"columns": ["n"], "rows": [[1]]}):
            result = api.answer(api.Question(question=QUERY), ctx, model)
        self.assertEqual(result["answer"], "Available. [SQL] [2]")
        self.assertEqual(model.calls, 5)
        self.assertEqual(result["scope"]["recommended_k"], 2)
        self.assertEqual(result["scope"]["retrieved_episodes"], 1)
        self.assertEqual(result["citations"][0]["conversation_id"], "b")
        self.assertEqual(ctx.examples, {"b"})

    def test_fusion_depth_and_tie_break(self):
        ids = [str(i) for i in range(60)]
        self.assertEqual(fuse_queries([ids]), ids[:50])
        self.assertEqual(fuse_queries([["b", "a"], ["a", "b"]]), ["a", "b"])
        self.assertEqual(fuse_queries([["a", "b"], ["b"], ["b"]]), ["b", "a"])

    def test_cached_request_and_unsafe_expansions(self):
        for bad in ([], PROBES[:3], PROBES[:3]+["PLS HURRY"], PROBES[:3]+["x@example.invalid"]):
            model = Gemini()
            model.vectors = {QUERY: VECTOR}
            with patch.object(model, "_post") as send:
                self.assertEqual(model.search_vectors(QUERY, bad), [(QUERY, VECTOR)])
                send.assert_not_called()
        model = Gemini()
        model.vectors = {QUERY: VECTOR}
        with patch("tools.gemini.embed_queries", side_effect=RuntimeError), \
                patch.object(model, "_post", return_value={"embeddings": [{"values": VECTOR}]*4}) as send:
            first = model.search_vectors(QUERY, PROBES)
            self.assertEqual(first, model.search_vectors(QUERY, ()))
            self.assertEqual(len(first), 5)
            send.assert_called_once()
            self.assertEqual(len(send.call_args.args[1]["requests"]), 4)

    def test_malformed_scores_timeout_and_budget(self):
        model = Gemini()
        invalid = [dict(scores={"1": 95, "2": 80}, k=k) for k in (True, 0, -1, 3, "2", 1.5)]
        invalid += [dict(k=1, scores=s) for s in ({"1": 10}, {"1": True, "2": 0}, {"1": 101, "2": 0})]
        for value in [{}, [1, 2], *invalid]:
            with patch.object(model, "_generate", return_value={"parts": [{"text": json.dumps(value)}]}):
                self.assertIsNone(model.rerank(QUERY, [1, 2]))
        with patch.object(model, "_generate", side_effect=TimeoutError):
            self.assertIsNone(model.rerank(QUERY, [1, 2]))
        with patch.object(model, "_generate", side_effect=QuotaExceeded):
            with self.assertRaises(QuotaExceeded):
                model.rerank(QUERY, [1, 2])
        with patch.object(model, "_generate") as send:
            self.assertIsNone(model.rerank(QUERY, ["x"*64000]))
            model.calls = 4
            self.assertIsNone(model.rerank(QUERY, [1, 2]))
            send.assert_not_called()

    def test_date_scope_and_tied_scores(self):
        model = Gemini()
        model.vectors = {t: VECTOR for t in [QUERY, *PROBES]}
        score = Mock(return_value=([5, 5], 2))
        ctx = replace(synthetic_context(), search_vectors=model.search_vectors, rerank=score,
                      start=date(2026, 8, 2), end=date(2026, 8, 2))
        ctx.index.days["a"] = (date(2026, 8, 1), ctx.end)
        ctx.index.messages["a", "m3"] = (False, datetime(2026, 8, 2, tzinfo=timezone.utc), 3)
        args = dict(query=QUERY, limit=1)
        first = dispatch(ctx, "retrieve_conversations", args, expansions=PROBES)
        self.assertNotIn("Out of stock", str(score.call_args))
        score.return_value = None
        fallback = dispatch(ctx, "retrieve_conversations", args, expansions=PROBES)
        self.assertEqual(first["examples"], fallback["examples"])
        self.assertIsNone(fallback["scope"]["recommended_k"])
        cid = first["examples"][0]["conversation_id"]
        dispatch(ctx, "retrieve_conversations", dict(query=QUERY, conversation_ids=[cid]))
        self.assertEqual(score.call_count, 2)

    def test_adaptive_depth_and_fallback_from_same_pool(self):
        model = Gemini()
        base = synthetic_context()
        ids = [f"example-{i}" for i in range(50)]
        ctx = replace(base, allowed=set(ids), index=Mock(), rerank=model.rerank,
                      search_vectors=Mock(return_value=[(QUERY, VECTOR)]))
        ctx.index._scope.return_value = set(ids)
        ctx.index.candidates.return_value = ids
        ctx.index.version = "fixture"
        ctx.index.citations.side_effect = lambda cid, allowed: {"messages": [
            dict(message_id="m1", text="Request " + cid.split("-")[1], is_from_me=False,
                 sent_at=datetime(2026, 8, 1, tzinfo=timezone.utc))]}
        for k, expected in ((1, 1), (12, 12), (50, 50), (51, 5)):
            def generate(contents, **opts):
                schema = opts["generationConfig"]["responseSchema"]
                self.assertEqual(schema["properties"]["k"]["maximum"], 50)
                chats = json.loads(contents[0]["parts"][0]["text"])["conversations"]
                scores = {str(n): int(lines[0][1].split()[-1]) for n, lines in chats}
                return {"parts": [{"text": json.dumps(dict(scores=scores, k=k))}]}
            with self.subTest(k=k), patch.object(model, "_generate", side_effect=generate) as send:
                result = dispatch(replace(ctx), "retrieve_conversations", dict(query=QUERY))
                send.assert_called_once()
                self.assertEqual(result["scope"]["retrieved_episodes"], expected)
                self.assertEqual(result["scope"]["candidate_episodes"], 50)
                order = ids[::-1] if k <= 50 else ids
                self.assertEqual([e["conversation_id"] for e in result["examples"]], order[:expected])
