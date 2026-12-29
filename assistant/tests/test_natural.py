"""The natural voice for single replies, with a pretend Gemini and loudspeaker."""
import base64
import json

import httpx
import numpy as np
import pytest

from assistant.core.script import plain_english
from assistant.interfaces import natural
from assistant.interfaces.hands_free import HandsFree
from assistant.interfaces.natural import Natural, VoiceError
from assistant.tests.test_hands_free import FakeMic, FakePlayer, FakeText, FakeVoice, FakeWake, quiet


def gemini(words="موسم صاف ہے", pieces=(b"\x01\x00\x02", b"\x00\x03\x00"), speech=200, writing=200):
    """A client whose requests are kept in .asked."""
    asked = []

    def reply(request):
        body = json.loads(request.content)
        asked.append((request.url.path, body))
        if "streamGenerateContent" not in request.url.path:
            return httpx.Response(writing, json={"candidates": [{"content": {"parts": [{"text": words}]}}]})
        lines = [json.dumps({"candidates": [{"content": {"parts": [
            {"inlineData": {"mimeType": "audio/l16", "data": base64.b64encode(p).decode()}}]}}]}) for p in pieces]
        return httpx.Response(speech, text="".join(f"data: {line}\n\n" for line in [*lines, '{"candidates": []}']))

    client = httpx.Client(transport=httpx.MockTransport(reply))
    client.asked = asked
    return client


def test_a_reply_is_spoken_in_the_users_language_and_split_samples_are_joined():
    client = gemini()
    sound = np.concatenate(list(Natural("k", client=client).sound("It's clear (+92 300 1234567).", "mausam kaisa hai")))
    assert list(sound) == [1, 2, 3]
    (_, asked), (path, speech) = client.asked
    assert json.loads(asked["contents"][0]["parts"][0]["text"]) == {"last_message": "mausam kaisa hai", "reply": "It's clear."}
    assert "gemini-3.8-flash-lite-tts" in path and speech["contents"][0]["parts"][0]["text"] == "موسم صاف ہے"


@pytest.mark.parametrize("text, english", [
    ("what's my battery", True), ("open chrome", True), ("play some music", True), ("remind me at 5 to drink water", True),
    ("chrome kholo", False), ("battery kinni ae", False), ("volume 50 kar do", False), ("ali ko message bhejo", False),
    ("cuánta batería queda", False), ("کل موسم", False), ("Lahore", False), ("", False)])
def test_plain_english_is_recognised(text, english):
    assert plain_english(text) is english


def test_an_english_message_needs_no_translation():
    client = gemini()
    list(Natural("k", client=client).sound("Opened Chrome.", "open chrome"))
    assert [b["contents"][0]["parts"][0]["text"] for _, b in client.asked] == ["Opened Chrome."]


def test_without_a_translation_the_reply_itself_is_spoken():
    client = gemini(writing=503)
    assert list(Natural("k", client=client).sound("Done."))
    assert client.asked[-1][1]["contents"][0]["parts"][0]["text"] == "Done."


@pytest.mark.parametrize("trouble", [{"speech": 429}, {"pieces": ()}])
def test_a_model_that_fails_rests_longer_each_time_and_the_next_one_is_tried(trouble):
    client = gemini(**trouble)
    voice = Natural("k", ["a", "b"], client=client)
    for rest in (60, 120):
        with pytest.raises(VoiceError):
            list(voice.sound("Done."))
        assert not voice.ready and voice._rest == {"a": 2 * rest, "b": 2 * rest}
        voice._until = {}
    assert [p.split("/")[-1].split(":")[0] for p, _ in client.asked if "stream" in p] == ["a", "b", "a", "b"]


def make(voice, player=None):
    said = []
    io = HandsFree(FakeMic(quiet(1), lambda: None), FakeWake(), FakeText(), FakeVoice(), player or FakePlayer(3), beeps=False,
                   on_message=lambda who, text: said.append((who, text)))
    io.natural = voice
    return io, said


class Fake:
    ready = True

    def __init__(self, pieces=2, fail=False):
        self.pieces, self.fail, self.asked = pieces, fail, []

    def sound(self, text, last=""):
        self.asked.append((text, last))
        for _ in range(self.pieces):
            yield np.ones(480, np.int16)
        if self.fail:
            raise VoiceError("no")


def test_replies_use_the_natural_voice_and_show_the_exact_text():
    io, said = make(Fake())
    io.on_message("you", "time kya hua hai")
    io.say("It's 5:30 PM.")
    assert io.natural.asked == [("It's 5:30 PM.", "time kya hua hai")]
    assert said[-1] == ("visionx", "It's 5:30 PM.") and io.voice.said == []


def test_the_windows_voice_speaks_when_the_natural_one_fails_or_rests():
    io, _ = make(Fake(pieces=0, fail=True))
    io.say("Done.")
    io.natural.ready = False
    io.say("Done again.")
    assert io.voice.said == ["Done.", "Done again."] and len(io.natural.asked) == 1


def test_a_break_in_the_middle_is_not_said_twice():
    io, _ = make(Fake(pieces=1, fail=True))
    io.say("Done.")
    assert io.voice.said == []


def test_typing_stops_it():
    io, _ = make(Fake(), FakePlayer(10 ** 6))
    io.type("ruko")
    io.say("A long story.")
    assert io.voice.said == []


def test_one_spoken_reminder(config, monkeypatch):
    config.settings["live"] = {"enabled": True}
    monkeypatch.setattr(natural, "create", lambda c: Fake())
    assert natural.speak_once(config, "Reminder: tea.", FakePlayer(2))
    monkeypatch.setattr(natural, "create", lambda c: Fake(pieces=0, fail=True))
    assert not natural.speak_once(config, "Reminder: tea.", FakePlayer(2))
    monkeypatch.setattr(natural, "create", lambda c: None)
    assert not natural.speak_once(config, "Reminder: tea.", FakePlayer(2))
