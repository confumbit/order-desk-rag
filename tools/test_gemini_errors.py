import json
import unittest
from unittest.mock import MagicMock, patch

from tools.gemini import Gemini, _error_body
from tools.quota import QuotaExceeded


class GeminiErrorTests(unittest.TestCase):
    def test_error_keeps_diagnostics_and_redacts_credentials(self):
        body = json.dumps({"error": {"code": 503, "status": "UNAVAILABLE",
                                    "message": "secret-key and private question"}}).encode()
        result = _error_body(body, "secret-key")
        self.assertIn("UNAVAILABLE", result)
        self.assertNotIn("secret-key", result)
        self.assertIn("private question", result)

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
        self.assertIn("RESOURCE_EXHAUSTED", logs.output[0])
        self.assertIn("429", logs.output[0])
        connection.close.assert_called_once()
