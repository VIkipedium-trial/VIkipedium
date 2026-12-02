"""Provider-neutral LLM client: `complete(system, prompt, schema) -> dict`.

Every failure surfaces as `LLMUnavailable`. The API key travels only in a header and never
appears in an exception message.
"""

import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping

Complete = Callable[[str, str, dict], dict]
Post = Callable[[str, dict, dict, float], dict]

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class LLMUnavailable(Exception):
    """The LLM could not give a usable answer (outage, misconfiguration or bad output)."""


def post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    """POST `body` as JSON and return the parsed JSON response."""
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers}, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def gemini(model: str, api_key: str, post: Post = post_json, timeout: float = 60.0) -> Complete:
    """A `Complete` backed by the Gemini generateContent API."""
    def complete(system: str, prompt: str, schema: dict) -> dict:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseSchema": schema, "temperature": 0},
        }
        try:
            response = post(GEMINI_URL.format(model=model), {"x-goog-api-key": api_key},
                            body, timeout)
            answer = json.loads(response["candidates"][0]["content"]["parts"][0]["text"])
        except urllib.error.HTTPError as exc:
            raise LLMUnavailable(f"HTTPError {exc.code}") from None
        except Exception as exc:  # never str(exc): it may echo the request
            raise LLMUnavailable(type(exc).__name__) from None
        if not isinstance(answer, dict):
            raise LLMUnavailable("answer is not a JSON object")
        return answer
    return complete


def from_env(env: Mapping[str, str] = os.environ, post: Post = post_json) -> Complete:
    """A `Complete` configured from KB_LLM_PROVIDER, KB_LLM_MODEL and KB_LLM_API_KEY."""
    provider = env.get("KB_LLM_PROVIDER") or "gemini"
    model = env.get("KB_LLM_MODEL") or "gemini-flash-lite-latest"
    api_key = env.get("KB_LLM_API_KEY") or ""
    if provider != "gemini" or not api_key:
        reason = f"unsupported provider {provider!r}" if provider != "gemini" else "missing API key"

        def unavailable(system: str, prompt: str, schema: dict) -> dict:
            raise LLMUnavailable(reason)
        return unavailable
    return gemini(model, api_key, post)
