"""Tests for the Gemini client.

Run offline unit tests and the live connection test with:
    python -m unittest -v gemini_review.test_gemini_client
From inside gemini_review/:
    python -m unittest -v test_gemini_client
"""

from __future__ import annotations

import io
import json
import unittest
import urllib.error
from unittest import mock

try:
    from . import gemini_client as client
except ImportError:  # run directly from inside gemini_review/
    import gemini_client as client


def _http_error(code: int, message: str) -> urllib.error.HTTPError:
    body = json.dumps({"error": {"code": code, "message": message}}).encode("utf-8")
    return urllib.error.HTTPError("url", code, message, {}, io.BytesIO(body))


def _ok_response(text: str):
    payload = json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode("utf-8")
    response = mock.MagicMock()
    response.read.return_value = payload
    response.__enter__.return_value = response
    return response


class OfflineTests(unittest.TestCase):
    def test_generate_returns_text_from_first_candidate(self):
        with mock.patch.object(client.urllib.request, "urlopen", return_value=_ok_response("  OK  ")):
            self.assertEqual(client.generate("ping", retries=0), "OK")

    def test_retries_on_503_then_succeeds(self):
        side_effects = [_http_error(503, "busy"), _ok_response("OK")]
        with mock.patch.object(client.urllib.request, "urlopen", side_effect=side_effects), \
                mock.patch.object(client.time, "sleep"):
            self.assertEqual(client.generate("ping", retries=2, base_delay=0), "OK")

    def test_does_not_retry_on_404(self):
        with mock.patch.object(client.urllib.request, "urlopen", side_effect=_http_error(404, "gone")) as opened:
            with self.assertRaises(client.GeminiError) as ctx:
                client.generate("ping", retries=3, base_delay=0)
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(opened.call_count, 1)

    def test_gives_up_after_retries_on_429(self):
        with mock.patch.object(client.urllib.request, "urlopen", side_effect=_http_error(429, "quota")) as opened, \
                mock.patch.object(client.time, "sleep"):
            with self.assertRaises(client.GeminiError) as ctx:
                client.generate("ping", retries=2, base_delay=0)
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(opened.call_count, 3)

    def test_no_api_key_in_repo_uses_placeholder(self):
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual(client._api_key(), client.PLACEHOLDER_KEY)


class LiveTests(unittest.TestCase):
    """Calls the real API. Needs network access and a configured key."""

    def test_live_generate_ok(self):
        reply = client.generate("Reply with the single word: OK", model=client.DEFAULT_MODEL, retries=3)
        self.assertIn("OK", reply.upper())

    def test_live_default_model_is_listed(self):
        self.assertIn(client.DEFAULT_MODEL, client.list_models())


if __name__ == "__main__":
    unittest.main(verbosity=2)
