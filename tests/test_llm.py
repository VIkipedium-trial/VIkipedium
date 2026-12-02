import pytest

from kb.llm import LLMUnavailable, from_env, gemini


def fake_post(answer_text=None, error=None):
    calls = []

    def post(url, headers, body, timeout):
        calls.append((url, headers, body))
        if error:
            raise error
        return {"candidates": [{"content": {"parts": [{"text": answer_text}]}}]}
    return post, calls


def test_gemini_request_shape():
    post, calls = fake_post('{"flags": []}')
    assert gemini("m-lite", "KEY", post)("SYS", "PROMPT", {"type": "OBJECT"}) == {"flags": []}
    url, headers, body = calls[0]
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/m-lite:generateContent"
    assert headers["x-goog-api-key"] == "KEY"
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS"
    assert body["contents"][0]["parts"][0]["text"] == "PROMPT"
    assert body["generationConfig"] == {"responseMimeType": "application/json",
                                        "responseSchema": {"type": "OBJECT"}, "temperature": 0}


@pytest.mark.parametrize("post", [
    fake_post(error=OSError("boom"))[0],
    fake_post("not json")[0],
    fake_post("[1, 2]")[0],                                   # JSON, but not an object
    lambda *a: {"promptFeedback": {"blockReason": "SAFETY"}},  # no candidates
])
def test_failures_raise_unavailable(post):
    with pytest.raises(LLMUnavailable):
        gemini("m", "KEY", post)("s", "p", {})


def test_key_never_in_url_or_error():
    post, calls = fake_post(error=OSError("HTTP 429 for KEY-123"))
    with pytest.raises(LLMUnavailable) as info:
        gemini("m", "KEY-123", post)("s", "p", {})
    assert "KEY-123" not in calls[0][0] and "KEY-123" not in str(info.value)


def test_from_env_defaults_and_missing_key():
    post, calls = fake_post("{}")
    from_env({"KB_LLM_API_KEY": "K"}, post)("s", "p", {})
    assert "/models/gemini-flash-lite-latest:" in calls[0][0]
    with pytest.raises(LLMUnavailable):
        from_env({}, post)("s", "p", {})                       # missing key: fails at call time
    with pytest.raises(LLMUnavailable):
        from_env({"KB_LLM_API_KEY": "K", "KB_LLM_PROVIDER": "other"}, post)("s", "p", {})
