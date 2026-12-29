"""Gemini Live: one open line that hears the user and answers with a natural voice, in Urdu, Punjabi,
English and about 70 other languages, and asks for our skills when something has to be done.

This file only moves messages. What a skill may do, and every yes/no question, is decided in
core/live_session.py, never by the model."""
from __future__ import annotations

import base64
import json
import logging
import queue
import threading
import time
from typing import Any, Callable

import numpy as np

from assistant.core.config import Config
from assistant.core.script import to_urdu_script

log = logging.getLogger("visionx")
URL = ("wss://generativelanguage.googleapis.com/ws/"
       "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent")
VOICE_RATE = 24000                               # what Gemini sends back
FEMALE = {"Zephyr", "Kore", "Leda", "Aoede", "Callirrhoe", "Autonoe", "Despina", "Erinome", "Laomedeia", "Achernar",
          "Gacrux", "Pulcherrima", "Vindemiatrix", "Sulafat"}
STAY_SILENT = {"name": "stay_silent", "description": (
    "Call this instead of answering when the words were clearly not meant for you (people talking to each other, a TV, "
    "noise), or when the user only says stop, be quiet, ok or thanks."), "parameters": {"type": "object", "properties": {}}}


def _slim(schema: Any) -> Any:
    """The same parameters in Google's shorter form. The list of skills is counted against the free limit for
    every answer, so its size matters."""
    if not isinstance(schema, dict):
        return schema
    short = {k: _slim(v) for k, v in schema.items()}
    if isinstance(short.get("type"), list):
        short["type"] = next(t for t in short["type"] if t != "null")
    if isinstance(short.get("enum"), list):
        short["enum"] = [v for v in short["enum"] if v is not None]
    return short


def _declare(tool: dict[str, Any]) -> dict[str, Any]:
    told = {"name": tool["name"], "description": tool["description"], "behavior": "BLOCKING"}
    return {**told, "parameters": _slim(tool["parameters"])} if tool["parameters"].get("properties") else told


class LiveError(Exception):
    """The live line failed; the older way of answering takes over."""


class Turn:
    """What comes back for one thing said: (kind, value) news, in order.
    sound = 24 kHz samples; heard / said = text; call = {id, name, args}; done; lost = the line broke."""

    def __init__(self) -> None:
        self._news: queue.Queue = queue.Queue()
        self.heard = self.said = ""
        self.touched = False                     # something was already spoken or done

    def put(self, kind: str, value: Any = None) -> None:
        self._news.put((kind, value))

    def clear(self) -> None:
        while self.news() is not None:
            pass

    def news(self) -> tuple[str, Any] | None:
        try:
            return self._news.get_nowait()
        except queue.Empty:
            return None


class Live:
    def __init__(self, api_key: str, model: str, voice: str, instructions: Callable[[], str],
                 tools: list[dict[str, Any]], languages: list[str] | None = None, connect: Any = None) -> None:
        self._key, self.model, self.voice, self.instructions = api_key, model, voice, instructions
        self.tools, self.languages, self._connect = tools, languages or [], connect
        self._lock = threading.RLock()
        self._ws: Any = None
        self._last = 0.0                         # when the last answer ended
        self._handle: str | None = None          # continues the same conversation after a reconnect
        self._turn: Turn | None = None
        self._busy = False                       # the server owes us the end of an answer
        self._started = False                    # and some of that answer has arrived
        self._old = False                        # what arrives now, up to its end, belongs to a dropped answer
        self._stale = False                      # the voice was changed: reconnect before the next sentence

    RESUME = 600.0                               # seconds: after a longer break it starts fresh, with our own record

    # --- the line ---
    def _setup(self) -> dict[str, Any]:
        heard = {"languageCodes": self.languages} if self.languages else {}
        return {"setup": {
            "model": f"models/{self.model}",
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self.voice}}}},
            "systemInstruction": {"parts": [{"text": self.instructions()}]},
            "tools": [{"functionDeclarations": [_declare(t) for t in [*self.tools, STAY_SILENT]]}],
            "inputAudioTranscription": heard, "outputAudioTranscription": heard,
            "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
            "contextWindowCompression": {"triggerTokens": "14000", "slidingWindow": {"targetTokens": "8000"}},
            "sessionResumption": {"handle": self._handle} if self._handle else {}}}

    def _open(self) -> None:
        connect = self._connect
        if connect is None:
            from websockets.sync.client import connect
        if self._last and time.monotonic() - self._last > self.RESUME:
            self._handle = None
        for _ in range(2):
            ws = None
            try:
                ws = connect(URL, additional_headers={"x-goog-api-key": self._key}, max_size=None, open_timeout=6)
                ws.send(json.dumps(self._setup()))
                while "setupComplete" not in json.loads(ws.recv(timeout=8)):
                    pass
            except Exception as e:                    # the key is in a header, so never in these messages
                log.warning("live line did not open: %s", str(e)[:300])
                if ws is not None:
                    ws.close()
                if not self._handle:
                    raise LiveError("Gemini's live voice isn't available right now.") from e
                self._handle = None                   # too old: start a fresh conversation
                continue
            self._ws, self._turn = ws, None
            self._busy = self._started = self._old = False
            threading.Thread(target=self._receive, args=(ws,), daemon=True, name="live").start()
            return

    def warm(self) -> None:
        """Connect in the background, while the user is still speaking."""
        def work() -> None:
            try:
                with self._lock:
                    if self._ws is None:
                        self._open()
            except LiveError:
                pass                                  # reported when it is really needed
        threading.Thread(target=work, daemon=True).start()

    def close(self) -> None:
        ws, self._ws = self._ws, None
        if ws is not None:
            threading.Thread(target=ws.close, daemon=True).start()     # don't wait for the goodbye

    def renew(self, voice: str) -> None:
        """Start over with another voice or language, from the next sentence."""
        with self._lock:
            self.voice, self._handle = voice, None
            if self._busy and self._ws is not None:
                self._stale = True                    # let it finish the answer it is giving
            else:
                self.close()

    def fresh(self) -> None:
        """A continued line keeps its first instructions (seen live 2026-12-29), so what VisionX has learned or forgotten
        since, and what was said without this line, only reaches it on a new one."""
        self.renew(self.voice)

    def _receive(self, ws: Any) -> None:
        try:
            while True:
                self._take(json.loads(ws.recv()))
        except Exception as e:
            with self._lock:
                if self._ws is ws:
                    self._ws = None                   # also after two quiet minutes; the next command reconnects
                    if self._turn and self._busy:
                        log.warning("live line broke: %s", str(e)[:300])
                        self._turn.put("lost")

    def _take(self, message: dict[str, Any]) -> None:
        with self._lock:
            update = message.get("sessionResumptionUpdate") or {}
            if update.get("newHandle"):
                self._handle = update["newHandle"]
            content = message.get("serverContent") or {}
            if content.get("interrupted") and not self._old:
                # An answer that had just begun when the user went on: forget what came of it.
                self._old = True
                if self._turn:
                    self._turn.clear()
            turn = None if self._old else self._turn
            if any(content.get(k) for k in ("modelTurn", "outputTranscription")) or message.get("toolCall"):
                self._started = True
            if turn:
                if text := (content.get("inputTranscription") or {}).get("text"):
                    turn.put("heard", to_urdu_script(text))
                for part in (content.get("modelTurn") or {}).get("parts", []):
                    if data := (part.get("inlineData") or {}).get("data"):
                        turn.put("sound", np.frombuffer(base64.b64decode(data), dtype="<i2"))
                if text := (content.get("outputTranscription") or {}).get("text"):
                    turn.put("said", to_urdu_script(text))
                for call in (message.get("toolCall") or {}).get("functionCalls", []):
                    turn.put("call", {"id": call.get("id"), "name": call.get("name"), "args": dict(call.get("args") or {})})
            if content.get("turnComplete"):
                if self._old:
                    self._old = self._started = False
                else:
                    self._busy = self._started = False
                    self._last = time.monotonic()
                    if turn:
                        turn.put("done")

    def _send(self, *messages: dict[str, Any]) -> None:
        for m in messages:
            self._ws.send(json.dumps(m))

    # --- talking ---
    def _begin(self, message: dict[str, Any]) -> Turn:
        """Start a turn. Whatever was still being answered is dropped.
        Seen live: an answer that has begun ends with its own "turnComplete"; if it hasn't begun, the server
        answers both messages together, with one."""
        with self._lock:
            if self._stale:
                self._stale, self._handle = False, None
                self.close()
            for _ in range(2):
                if self._ws is None:
                    self._open()
                self._old, self._turn, self._busy = self._busy and (self._started or self._old), Turn(), True
                try:
                    self._send(message)
                    return self._turn
                except Exception:                     # it had gone quiet and was closed: connect again
                    self._ws = None
        raise LiveError("Gemini's live voice stopped answering.")

    def start(self) -> Turn:
        """The user is speaking: feed() the sound as it comes, then end()."""
        return self._begin({"realtimeInput": {"activityStart": {}}})

    def feed(self, sound: np.ndarray) -> None:
        """16 kHz samples."""
        data = sound.astype("<i2").tobytes()
        with self._lock:
            try:
                self._send(*({"realtimeInput": {"audio": {"data": base64.b64encode(data[i:i + 6400]).decode(),
                                                          "mimeType": "audio/pcm;rate=16000"}}}
                             for i in range(0, len(data), 6400)))
            except Exception as e:
                raise LiveError("Gemini's live voice stopped answering.") from e

    def end(self) -> None:
        with self._lock:
            try:
                self._send({"realtimeInput": {"activityEnd": {}}})
            except Exception as e:
                raise LiveError("Gemini's live voice stopped answering.") from e

    def ask(self, what: "np.ndarray | str") -> Turn:
        """Send all of what the user said or typed."""
        if isinstance(what, str):
            return self._begin({"realtimeInput": {"text": what}})
        turn = self.start()
        self.feed(what)
        self.end()
        return turn

    def say(self, text: str) -> Turn:
        """Have VisionX's own words spoken, in the user's language."""
        return self.ask(f"[SAY] {text}")

    def answer(self, call: dict[str, Any], result: str) -> None:
        """The outcome of a skill the model asked for."""
        with self._lock:
            try:
                self._send({"toolResponse": {"functionResponses": [
                    {"id": call["id"], "name": call["name"], "response": {"result": result}}]}})
            except Exception as e:
                raise LiveError("Gemini's live voice stopped answering.") from e

    def drop(self) -> None:
        """Ignore the rest of the current answer."""
        with self._lock:
            self._turn = None


class Stream:
    """Sends speech while it is still being spoken, which saves about a second. Never holds up the microphone."""

    def __init__(self, live: Live) -> None:
        self.live, self._pieces = live, queue.Queue()
        self._turn: Turn | None = None
        self._error: Exception | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-send")
        self._thread.start()

    def _run(self) -> None:
        try:
            self._turn = self.live.start()
            while True:
                pieces = [self._pieces.get()]
                while not self._pieces.empty():
                    pieces.append(self._pieces.get())
                sound = [p for p in pieces if isinstance(p, np.ndarray)]
                if sound:
                    self.live.feed(np.concatenate(sound))
                if not isinstance(pieces[-1], np.ndarray):
                    self.live.end()
                    if pieces[-1] == "cancel":
                        self.live.drop()
                    return
        except Exception as e:
            self._error = e

    def put(self, frame: np.ndarray) -> None:
        self._pieces.put(frame)

    def cancel(self) -> None:
        self._pieces.put("cancel")
        self._thread.join(3)                              # or it could drop what comes next

    def finish(self) -> Turn:
        self._pieces.put("end")
        self._thread.join(15)
        if self._error or self._turn is None or self._thread.is_alive():
            raise LiveError(str(self._error or "Gemini's live voice stopped answering."))
        return self._turn


def create(config: Config, instructions: Callable[[], str], tools: list[dict[str, Any]]) -> Live | None:
    settings = config.settings.get("live", {})
    key = config.secret(settings.get("api_key_env", "GEMINI_API_KEY"))
    if not settings.get("enabled", False) or not key:
        return None
    return Live(key, settings.get("model", "gemini-4-live"), settings.get("voice", "Charon"), instructions, tools,
                settings.get("languages"))


def speak_once(config: Config, text: str, player: Any = None, wait: float = 30.0) -> bool:
    """Say one thing and hang up (scheduled tasks and reminders). False = the Windows voice should say it."""
    from assistant.core.live_session import instructions_for
    from assistant.interfaces.voice import Player
    live = create(config, instructions_for(config), [])
    if live is None:
        return False
    player, spoken, until = player or Player(), False, time.monotonic() + wait
    try:
        turn = live.say(text)
        player.begin()
        while time.monotonic() < until:
            news = turn.news()
            if news is None:
                time.sleep(0.02)
            elif news[0] == "sound":
                player.add(news[1])
                spoken = True
            elif news[0] in ("done", "lost"):
                break
        player.finish()
        while spoken and player.playing and time.monotonic() < until:
            time.sleep(0.05)
        return spoken
    except Exception:                                 # no internet, no loudspeaker
        return spoken
    finally:
        player.stop()
        live.close()
