import base64
import re

import httpx
import numpy as np
import pytest

from assistant.core.providers import WithFallback, get_provider
from assistant.core.providers.base import BrainError, BrainRefusal, Provider, ProviderResponse
from assistant.core.providers.gemini import GeminiProvider
from assistant.interfaces.stt.base import STTError
from assistant.interfaces.stt.gemini import GeminiSTT

TOOLS = [{"name": "open_app", "description": "Open an app.",
          "parameters": {"type": "object", "properties": {"app": {"type": ["string", "null"]}}}}]


def client(reply=None, status=200, seen=None):
    def handler(request):
        if seen is not None:
            seen.append(request)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(status, json=reply if reply is not None else {})
    return httpx.Client(transport=httpx.MockTransport(handler))


def answer(*parts):
    return {"candidates": [{"content": {"parts": list(parts)}}]}


def brain(http):
    return GeminiProvider(api_key="secret-key", model="m", client=http)


def test_request_and_tool_call():
    import json
    seen = []
    r = brain(client(answer({"text": "hmm", "thought": True},
                            {"functionCall": {"name": "open_app", "args": {"app": "کروم"}}}), seen=seen)
              ).choose("SYSTEM", TOOLS, "chrome kholo")
    assert r.tool_name == "open_app" and r.tool_input == {"app": "کروم"}
    body = json.loads(seen[0].content)
    assert body["systemInstruction"]["parts"][0]["text"] == "SYSTEM"
    assert body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"] == TOOLS[0]["parameters"]
    assert seen[0].headers["x-goog-api-key"] == "secret-key" and "secret-key" not in str(seen[0].url)


def test_text_reply_without_thoughts():
    r = brain(client(answer({"text": "thinking", "thought": True}, {"text": "Kaunsi app?"}))).choose("S", TOOLS, "x")
    assert r.tool_name is None and r.text == "Kaunsi app?"


@pytest.mark.parametrize("reply, status, phrase", [
    ({}, 429, "limit"), ({}, 403, "GEMINI_API_KEY"), ({}, 404, "wasn't found"), ({}, 503, "busy"),
    ({"error": {"details": [{"reason": "API_KEY_INVALID"}]}}, 400, "GEMINI_API_KEY"), ({}, 400, "400"),
    (httpx.ConnectError("x"), 200, "internet"), ({}, 200, "answer")])
def test_errors_become_one_sentence(reply, status, phrase):
    with pytest.raises(BrainError, match=phrase) as info:
        brain(client(reply, status)).choose("S", TOOLS, "x")
    assert str(info.value).endswith(".") and not re.search(r"[.!?]\s", str(info.value))
    assert "secret-key" not in str(info.value)


def test_blocked_prompt_is_a_refusal():
    with pytest.raises(BrainRefusal):
        brain(client({"promptFeedback": {"blockReason": "SAFETY"}})).choose("S", TOOLS, "x")


class Fake(Provider):
    def __init__(self, result):
        self.result, self.calls = result, 0

    def choose(self, system, tools, command):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return ProviderResponse(text=self.result)


def test_backup_brain_is_used_only_when_the_first_fails():
    second = Fake("two")
    assert WithFallback(Fake("one"), second).choose("S", [], "x").text == "one" and second.calls == 0
    assert WithFallback(Fake(BrainError("busy.")), second).choose("S", [], "x").text == "two"


def test_both_fail_reports_the_first_and_refusals_are_not_retried():
    with pytest.raises(BrainError, match="first"):
        WithFallback(Fake(BrainError("first.")), Fake(BrainError("second."))).choose("S", [], "x")
    second = Fake("two")
    with pytest.raises(BrainRefusal):
        WithFallback(Fake(BrainRefusal("no.")), second).choose("S", [], "x")
    assert second.calls == 0


@pytest.mark.parametrize("keys, kind", [
    ({"GROQ_API_KEY": "a", "GEMINI_API_KEY": "b"}, "WithFallback"), ({"GROQ_API_KEY": "a"}, "GroqProvider"),
    ({"GEMINI_API_KEY": "b"}, "GeminiProvider")])
def test_works_with_either_key(config, monkeypatch, keys, kind):
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    config.secrets = keys
    config.settings["brain"] = {"provider": "groq", "fallback": "gemini", "groq": {"model": "g"}, "gemini": {"model": "m"}}
    provider = get_provider(config)
    assert type(provider).__name__ == kind
    if kind == "WithFallback":
        assert provider.primary.client.max_retries == 0        # the backup answers instead of waiting


def test_no_key_at_all_names_the_first(config, monkeypatch):
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    config.secrets = {}
    config.settings["brain"] = {"provider": "groq", "fallback": "gemini", "groq": {"model": "g"}, "gemini": {"model": "m"}}
    with pytest.raises(BrainError, match="GROQ_API_KEY"):
        get_provider(config)


AUDIO = np.zeros(1600, np.float32)


def test_speech_sends_wav_and_script_rule():
    import json
    seen = []
    stt = GeminiSTT("k", "m", client=client(answer({"text": " Chrome kholo "}), seen=seen))
    assert stt.transcribe(AUDIO, "en", "Chrome kholo") == "Chrome kholo"
    stt.transcribe(AUDIO, "ur", None)
    first, second = (json.loads(r.content)["contents"][0]["parts"] for r in seen)
    assert base64.b64decode(first[1]["inlineData"]["data"])[:4] == b"RIFF"
    assert "Latin letters" in first[0]["text"] and "Urdu (Arabic) script" in second[0]["text"]


def test_silence_and_failure():
    assert GeminiSTT("k", "m", client=client(answer({"text": "[silence]"}))).transcribe(AUDIO, None, None) == ""
    with pytest.raises(STTError, match="limit"):
        GeminiSTT("k", "m", client=client({}, 429)).transcribe(AUDIO, None, None)


def test_a_hanging_or_busy_call_is_asked_again_but_a_used_up_limit_is_not():
    import threading
    hang, calls = threading.Event(), []

    def handler(first):
        def answer(request):
            calls.append(1)
            if len(calls) == 1:
                return first()
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "second"}]}}]})
        return httpx.Client(transport=httpx.MockTransport(answer))

    def ask(first):
        calls.clear()
        return GeminiProvider("k", "m", client=handler(first), again_after=0.05).choose("S", [], "x").text
    assert ask(lambda: hang.wait(5) and httpx.Response(500)) == "second"
    hang.set()
    assert ask(lambda: httpx.Response(503)) == "second"
    with pytest.raises(BrainError, match="free limit"):
        ask(lambda: httpx.Response(429))
    assert len(calls) == 1
