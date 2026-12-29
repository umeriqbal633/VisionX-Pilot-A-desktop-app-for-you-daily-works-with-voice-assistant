"""Google Gemini provider (function calling over its REST API).

- The API key goes in a request header; it is read from .env and never put into os.environ,
  a URL or an error message.
- Every API failure becomes a one-sentence BrainError instead of a crash.
- Settings live under `brain.gemini` in settings.yaml.
"""
from __future__ import annotations

from typing import Any

import httpx

from assistant.core.backup import first_answer
from assistant.core.config import Config
from assistant.core.providers.base import BrainError, BrainRefusal, Provider, ProviderResponse

API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"


class GeminiError(Exception):
    """A failed call, already phrased as one short sentence."""


class GeminiBusy(GeminiError):
    """A second try is usually quick."""


class GeminiSlow(GeminiBusy):
    """No answer in time."""


def generate(client: httpx.Client, api_key: str, model: str, body: dict[str, Any]) -> list[dict[str, Any]]:
    """One generateContent call; returns the answer's parts (without the model's thoughts)."""
    try:
        response = client.post(API.format(model), json=body, headers={"x-goog-api-key": api_key})
    except httpx.ReadTimeout as e:
        raise GeminiSlow("Gemini is taking too long, so please try again.") from e
    except httpx.HTTPError as e:
        raise GeminiError("I can't reach Gemini, so please check your internet connection.") from e
    code = response.status_code
    if code == 400 and "API_KEY" in response.text or code in (401, 403):
        raise GeminiError("My Gemini key was rejected, so please check GEMINI_API_KEY in .env.")
    if code == 404:
        raise GeminiError(f"The Gemini model '{model}' wasn't found, so please check settings.yaml.")
    if code == 429:
        raise GeminiError("Gemini's free limit is used up for now, so please try again later.")
    if code >= 500:
        raise GeminiBusy("Gemini is busy right now, so please try again shortly.")
    if code != 200:
        raise GeminiError(f"Gemini returned an error ({code}), so please try again.")
    try:
        data = response.json()
    except ValueError as e:
        raise GeminiError("Gemini gave me a garbled answer, so please try again.") from e
    if data.get("promptFeedback", {}).get("blockReason"):
        raise BrainRefusal("Sorry, I can't help with that one.")
    candidate = (data.get("candidates") or [{}])[0]
    return [p for p in candidate.get("content", {}).get("parts", []) if not p.get("thought")]


def connection(timeout: float) -> httpx.Client:
    """Stays connected between commands, which saves about a third of a second on each."""
    return httpx.Client(timeout=timeout, limits=httpx.Limits(keepalive_expiry=120))


class GeminiProvider(Provider):
    def __init__(self, api_key: str, model: str, max_tokens: int = 1024, temperature: float = 0.2,
                 thinking_level: str | None = None, client: Any = None, timeout: float = 20.0,
                 again_after: float | None = None) -> None:
        self._key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.thinking_level = thinking_level
        self.client = client or connection(timeout)
        self._spare = client or connection(timeout)
        self.again_after = again_after

    def choose(self, system: str, tools: list[dict[str, Any]], command: str) -> ProviderResponse:
        generation: dict[str, Any] = {"temperature": self.temperature, "maxOutputTokens": self.max_tokens}
        if self.thinking_level:
            generation["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": command}]}],
            "generationConfig": generation,
        }
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["name"], "description": t["description"], "parametersJsonSchema": t["parameters"]}
                for t in tools]}]
        try:
            def ask(client: httpx.Client) -> list[dict[str, Any]]:
                return generate(client, self._key, self.model, body)
            # Some calls hang while the next one answers in a second, so a slow one is asked again over another connection.
            parts = (first_answer(lambda: ask(self.client), lambda: ask(self._spare), self.again_after, GeminiBusy)[0]
                     if self.again_after else ask(self.client))
        except GeminiError as e:
            raise BrainError(str(e)) from e
        for part in parts:
            if call := part.get("functionCall"):
                return ProviderResponse(tool_name=call.get("name"), tool_input=dict(call.get("args") or {}))
        text = " ".join(p.get("text", "") for p in parts).strip()
        if not text:
            raise BrainError("I didn't get an answer, so please try again.")
        return ProviderResponse(text=text)


def create(config: Config) -> GeminiProvider:
    settings = config.brain.get("gemini", {})
    key_name = settings.get("api_key_env", "GEMINI_API_KEY")
    api_key = config.secret(key_name)
    if not api_key:
        raise BrainError(f"No Gemini key found, so please add {key_name} to the .env file.")
    model = settings.get("model")
    if not model:
        raise BrainError("No Gemini model is set, so please add brain.gemini.model to settings.yaml.")
    return GeminiProvider(api_key=api_key, model=model, max_tokens=int(settings.get("max_tokens", 1024)),
                          temperature=float(settings.get("temperature", 0.2)),
                          thinking_level=settings.get("thinking_level"),
                          timeout=float(settings.get("timeout", 20.0)),
                          again_after=float(settings.get("again_after", 1.6)))
