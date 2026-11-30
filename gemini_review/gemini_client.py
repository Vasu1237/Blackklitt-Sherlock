"""Minimal Gemini API client for the Blacklitt review step.

Standalone on purpose: standard library only, no imports from blacklitt_data,
and no reads or writes of the existing case-pack code.

Authentication: the API key is never stored in this repository. Set
GEMINI_API_KEY in the environment for local use. When it is not set, the
client sends a placeholder header, and the network proxy injects the real key
for generativelanguage.googleapis.com.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3-flash-preview"
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}
PLACEHOLDER_KEY = "proxy-injected"


class GeminiError(RuntimeError):
    """Raised when the API returns an error that is not retried or retries run out."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.message = message


def _api_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or PLACEHOLDER_KEY


def _request(method: str, url: str, body: dict[str, Any] | None = None, timeout: float = 60.0) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json", "x-goog-api-key": _api_key()}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            error = json.loads(exc.read().decode("utf-8")).get("error", {})
        except (ValueError, AttributeError):
            error = {}
        raise GeminiError(exc.code, str(error.get("message") or exc.reason)) from exc


def _with_retries(call, retries: int, base_delay: float):
    attempt = 0
    while True:
        try:
            return call()
        except GeminiError as error:
            if error.status not in RETRYABLE_STATUSES or attempt >= retries:
                raise
            time.sleep(base_delay * (2 ** attempt))
            attempt += 1


def list_models() -> list[str]:
    """Return the names of models that support generateContent."""
    payload = _request("GET", f"{BASE_URL}/models?pageSize=100")
    return [
        model["name"].removeprefix("models/")
        for model in payload.get("models", [])
        if "generateContent" in model.get("supportedGenerationMethods", [])
    ]


def generate(prompt: str, model: str = DEFAULT_MODEL, retries: int = 3, base_delay: float = 5.0) -> str:
    """Send one prompt and return the text of the first candidate.

    Retries on 429 (quota) and 5xx (overload) with exponential backoff.
    """
    body = {"contents": [{"parts": [{"text": prompt}]}]}

    def call() -> str:
        payload = _request("POST", f"{BASE_URL}/models/{model}:generateContent", body)
        candidates = payload.get("candidates") or []
        if not candidates:
            raise GeminiError(200, f"no candidates returned: {json.dumps(payload)[:300]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(part.get("text", "") for part in parts).strip()

    return _with_retries(call, retries, base_delay)
