"""Small, packaged Gemini client used only for confidence-gated review work."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Callable


BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3-flash-preview"
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class GeminiError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


def _api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is required when --ai-review is enabled")
    return key


def _request(url: str, body: dict[str, Any], timeout: float = 60.0) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": _api_key()},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8")).get("error", {})
            message = str(payload.get("message") or exc.reason)
        except (ValueError, AttributeError):
            message = str(exc.reason)
        raise GeminiError(exc.code, message) from exc


def generate(prompt: str, *, model: str = DEFAULT_MODEL, retries: int = 2, base_delay: float = 2.0) -> str:
    body = {"contents": [{"parts": [{"text": prompt}]}]}
    for attempt in range(retries + 1):
        try:
            payload = _request(f"{BASE_URL}/models/{model}:generateContent", body)
            candidates = payload.get("candidates") or []
            if not candidates:
                raise GeminiError(200, f"no candidates returned: {json.dumps(payload)[:300]}")
            return "".join(
                part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])
            ).strip()
        except GeminiError as error:
            # A daily/request quota will not recover during this run.  Retrying it
            # only burns time and can delay the rest of the investigation.
            if error.status == 429 and "quota" in error.message.casefold():
                raise
            if error.status not in RETRYABLE_STATUSES or attempt == retries:
                raise
            time.sleep(base_delay * (2 ** attempt))
    raise AssertionError("unreachable")
