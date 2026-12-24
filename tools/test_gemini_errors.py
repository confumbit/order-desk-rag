import unittest
from unittest.mock import MagicMock, patch

from tools.gemini import Gemini, MODEL, RERANK_MODEL, TemporaryProviderError, _model_quota
from tools.quota import QuotaExceeded


class GeminiErrorTests(unittest.TestCase):
    def test_model_quota_requires_explicit_scope(self):
        body = b'{"error":{"details":[{"@type":"type.googleapis.com/google.rpc.QuotaFailure","violations":[{"quotaDimensions":{"model":"sample"}}]}]}}'
        self.assertTrue(_model_quota(body, "sample"))
        self.assertFalse(_model_quota(body, "other"))
        self.assertFalse(_model_quota(b'{"error":{}}', "sample"))

    def test_model_fallback_and_transient_backup(self):
        method = MODEL + ":generateContent"
        fallback = RERANK_MODEL + ":generateContent"
        client = Gemini()
        with patch("tools.gemini.api_key", return_value="primary"), \
             patch("tools.gemini.configured_key", return_value="backup") as backup, \
             patch.dict("os.environ", {"GEMINI_TRANSIENT_BACKUP_ENABLED": "1"}), \
             patch.object(client, "_attempt") as send:
            send.side_effect = [QuotaExceeded(model_scoped=True), {"ok": True}]
            self.assertEqual(client._post(method, {}), {"ok": True})
            self.assertEqual([call.args for call in send.call_args_list],
                             [(method, {}, "primary"), (fallback, {}, "primary")])
            backup.assert_not_called()
            client.unavailable_models.clear()
            send.reset_mock()
            send.side_effect = [TemporaryProviderError(), TemporaryProviderError(), {"ok": True}]
            self.assertEqual(client._post(method, {}), {"ok": True})
            self.assertEqual(send.call_args.args, (method, {}, "backup"))
            send.reset_mock()
            send.side_effect = QuotaExceeded(reason="provider_limit")
            with self.assertRaises(QuotaExceeded):
                client._post(method, {})
            send.assert_called_once_with(method, {}, "primary")

    def test_hosted_model_limits_use_flash_reserves_and_remember_rejections(self):
        client = Gemini()
        client.quotas = None
        with patch("tools.gemini.api_key", return_value="primary"), \
                patch("tools.gemini.configured_key", return_value=""), \
                patch.object(client, "_attempt") as send:
            send.side_effect = [QuotaExceeded(model_scoped=True) for _ in range(3)] + [{"ok": True}, {"ok": True}]
            for model in (MODEL, RERANK_MODEL):
                self.assertEqual(client._post(model + ":generateContent", {}), {"ok": True})
            self.assertEqual([c.args[0].split(":")[0] for c in send.call_args_list],
                             [MODEL, RERANK_MODEL, "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.6-flash"])

    def test_first_reserve_outage_still_allows_second_after_lite_limits(self):
        client = Gemini()
        client.quotas = None
        client.unavailable_models.update((MODEL, RERANK_MODEL))
        with patch("tools.gemini.api_key", return_value="primary"), \
                patch("tools.gemini.configured_key", return_value=""), \
                patch.object(client, "_attempt", side_effect=[TemporaryProviderError(), {"ok": True}]) as send:
            self.assertEqual(client._post(MODEL + ":generateContent", {}), {"ok": True})
            self.assertEqual([c.args[0] for c in send.call_args_list],
                             ["gemini-3.8-flash:generateContent", "gemini-3.6-flash:generateContent"])

    def test_reserve_adapts_thinking_without_changing_the_next_attempt(self):
        payload = {"generationConfig": {"thinkingConfig": {"thinkingLevel": "minimal"}}}
        client = Gemini()
        client.quotas = None
        with patch("tools.gemini.http.client.HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{}'
            for model in ("gemini-3.8-flash", "gemini-3.6-flash"):
                client._attempt(model + ":generateContent", payload, "synthetic")
            import json
            levels = [json.loads(c.args[2])["generationConfig"]["thinkingConfig"]["thinkingLevel"]
                      for c in conn.return_value.request.call_args_list]
            self.assertEqual(levels, ["low", "minimal"])

    def test_logs_provider_errors_before_handling_rate_limit(self):
        response = MagicMock(status=429)
        response.read.return_value = b'{"error":{"status":"RESOURCE_EXHAUSTED"}}'
        response.getheader.return_value = None
        connection = MagicMock()
        connection.getresponse.return_value = response
        client = Gemini()
        client.quotas = MagicMock()
        with patch("tools.gemini.api_key", return_value="secret-key"), \
             patch("tools.gemini.http.client.HTTPSConnection", return_value=connection), \
             self.assertLogs("tools.gemini", level="ERROR") as logs:
            with self.assertRaises(QuotaExceeded):
                client._post("test:generateContent", {"text": "private question"})
        self.assertIn("429", logs.output[0])
        self.assertNotIn("private question", logs.output[0])
        connection.close.assert_called_once()
