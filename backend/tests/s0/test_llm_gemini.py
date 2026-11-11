import json

import httpx
import pytest

from app.core.config import Settings
from app.core.llm import AnthropicLLMClient, GeminiLLMClient, LLMError, LLMTimeoutError, build_llm_client

PROMPT = "PROMPT_SENTINEL_履歷內容"


def _client(handler, **kw):
    http = httpx.Client(base_url="https://generativelanguage.googleapis.com", transport=httpx.MockTransport(handler))
    return GeminiLLMClient("test-gemini-key", "gemini-2.5-flash", 90, 123, http=http, sleep=lambda s: None, **kw)


def _ok(text="hello"):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


def test_request_shape_key_in_header_not_url():
    seen = {}

    def h(req):
        seen["url"], seen["key"], seen["body"] = str(req.url), req.headers.get("x-goog-api-key"), json.loads(req.content)
        return _ok("hi")

    assert _client(h).complete("SYS", "USR") == "hi"
    assert seen["url"].endswith("/v1beta/models/gemini-2.5-flash:generateContent")
    assert "test-gemini-key" not in seen["url"] and seen["key"] == "test-gemini-key"
    b = seen["body"]
    assert b["systemInstruction"]["parts"][0]["text"] == "SYS"
    assert b["contents"] == [{"role": "user", "parts": [{"text": "USR"}]}]
    assert b["generationConfig"] == {"maxOutputTokens": 123}


def test_thinking_budget_sent_only_when_set():
    bodies = []

    def h(req):
        bodies.append(json.loads(req.content))
        return _ok()

    _client(h, thinking_budget=0).complete("s", "u")
    assert bodies[0]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}


def test_joins_text_parts_and_skips_thought_parts():
    resp = httpx.Response(200, json={"candidates": [{"content": {"parts": [
        {"text": "secret reasoning", "thought": True}, {"text": "a"}, {"text": "b"}]}}]})
    assert _client(lambda r: resp).complete("s", "u") == "ab"


def test_transient_status_retried_once_then_succeeds():
    codes = iter([429, 200])
    calls = []

    def h(req):
        calls.append(1)
        return _ok("ok") if next(codes) == 200 else httpx.Response(429, json={"error": PROMPT})

    assert _client(h).complete("s", "u") == "ok" and len(calls) == 2


def test_persistent_failure_is_llm_error_after_one_retry():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(503)

    with pytest.raises(LLMError):
        _client(h).complete("s", "u")
    assert len(calls) == 2


def test_network_error_retried_then_llm_error():
    def h(req):
        raise httpx.ConnectError("down")

    with pytest.raises(LLMError):
        _client(h).complete("s", PROMPT)


def test_timeout_maps_to_timeout_error_without_retry():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ReadTimeout("slow")

    with pytest.raises(LLMTimeoutError) as e:
        _client(h).complete("s", PROMPT)
    assert len(calls) == 1 and e.value.code.value == "LLM_ERROR"


def test_client_error_not_retried_and_body_not_leaked():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(400, json={"error": {"message": PROMPT}})

    with pytest.raises(LLMError) as e:
        _client(h).complete("s", PROMPT)
    assert len(calls) == 1 and PROMPT not in str(e.value) and PROMPT not in e.value.message


@pytest.mark.parametrize("payload", [{}, {"candidates": []}, {"candidates": [{"finishReason": "SAFETY"}]},
                                     {"candidates": [{"content": {"parts": [{"text": "  "}]}}]}])
def test_blocked_or_empty_responses_are_llm_error(payload):
    with pytest.raises(LLMError):
        _client(lambda r: httpx.Response(200, json=payload)).complete("s", "u")


def test_does_not_log_inputs_or_outputs(caplog):
    with caplog.at_level("DEBUG"):
        _client(lambda r: _ok(PROMPT)).complete(PROMPT, PROMPT)
    assert PROMPT not in caplog.text


def test_build_llm_client_selects_provider():
    base = dict(supabase_url="https://x.supabase.co", supabase_anon_key="a", supabase_service_key="b")
    g = build_llm_client(Settings(**base, gemini_api_key="k", gemini_model="m"))
    assert isinstance(g, GeminiLLMClient)
    a = build_llm_client(Settings(**base, llm_provider="anthropic", anthropic_api_key="k", claude_model="m"))
    assert isinstance(a, AnthropicLLMClient)
