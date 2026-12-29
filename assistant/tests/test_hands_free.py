"""Wake phrase, interrupting and the hands-free loop, with a pretend microphone and loudspeaker."""
import numpy as np
import pytest

from assistant.core.confirm import confirm
from assistant.interfaces.hands_free import HandsFree
from assistant.interfaces.mic import FRAME, Mic, Room, Utterance
from assistant.interfaces.stt import Transcript
from assistant.interfaces.voice import Listener
from assistant.interfaces.wake import Call, WakeError, WakeWord, understand

rng = np.random.default_rng(0)


def quiet(seconds):
    return [rng.normal(0, 10, FRAME).astype(np.int16) for _ in range(round(seconds * 50))]


def speech(seconds):
    return [rng.normal(0, 3000, FRAME).astype(np.int16) for _ in range(round(seconds * 50))]


class FakeMic:
    """Plays a script. When it runs out, `after` is called (usually: quit)."""
    def __init__(self, frames, after):
        self.frames, self.after, self.is_open, self.opened = list(frames), after, False, 0
        self.heard_at = 0.0

    def open(self):
        self.heard_at = 0.0
        self.is_open, self.opened = True, self.opened + 1
        return True

    def close(self):
        self.is_open = False

    def works(self):
        return self.is_open

    def clear(self):
        pass

    def get(self, timeout=0):
        if self.frames:
            return self.frames.pop(0)
        self.after()
        return None


class FakeWake:
    def __init__(self, *calls):
        self.calls, self.asked = list(calls), 0

    def heard(self, audio):
        self.asked += 1
        call = self.calls.pop(0) if self.calls else None
        if isinstance(call, Exception):
            raise call
        return call

    def close(self):
        pass


class FakeText:
    def __init__(self, *texts):
        self.texts, self.lengths = list(texts), []

    def transcribe(self, sound):
        self.lengths.append(len(sound) / 16000)
        return Transcript(self.texts.pop(0) if self.texts else "")


class FakeVoice:
    def __init__(self):
        self.said = []

    def make(self, text):
        self.said.append(text)
        return np.zeros(FRAME * 20, dtype=np.int16)


class FakePlayer:
    """`playing` for a number of checks."""
    def __init__(self, length=20):
        self.length, self.left, self.position, self.stops = length, 0, 0, 0

    def begin(self):
        self.left, self.position = 0, 0

    def add(self, sound):
        self.left = self.length

    def finish(self):
        pass

    def played(self):
        return np.zeros(0, dtype=np.int16)

    @property
    def playing(self):
        self.left -= 1
        self.position += FRAME
        return self.left > 0

    def position_at(self, moment):
        return self.position

    def stop(self):
        self.stops += 1


def make(frames=(), calls=(), texts=(), **more):
    log = {"messages": [], "states": [], "questions": [], "beeps": []}
    mic = FakeMic(frames, lambda: io.close())
    io = HandsFree(mic, FakeWake(*calls), FakeText(*texts), FakeVoice(), FakePlayer(),
                   on_state=log["states"].append, on_message=lambda w, t: log["messages"].append((w, t)),
                   on_question=log["questions"].append, beeper=log["beeps"].append, **{"answer_seconds": 0.5, **more})
    return io, log


# --- the wake phrase ---

@pytest.mark.parametrize("answer, expected", [
    ("bare|0.9|hey vision x", (True,)), ("more|0.34|hey vision x chrome", (False,)),
    ("other|0.95|hey vision", (True,)), ("other|0.99|K listen X", (True,)),
    ("other|0.8|hay vision ex what time", (False,)),
    ("other|0.6|hey vision", None), ("other|0.99|a vision", None), ("other|0.99|the vision x team", None),
    ("other|0.99|television", None), ("bare|0.1|hey vision x", None), ("none|0|", None), ("", None), ("bare|x|", None)])
def test_understand(answer, expected):
    call = understand(answer, 0.2)
    assert (call and (call.alone,)) == expected


def test_helper_that_dies_is_restarted_then_given_up():
    class Helper:
        def __init__(self):
            self.lines = ["ready\n"]
            self.stdin = self.stdout = self

        def write(self, text): pass
        def flush(self): pass
        def kill(self): pass
        def readline(self): return self.lines.pop(0) if self.lines else ""

    started = []
    wake = WakeWord(start=lambda: started.append(1) or Helper())
    wake.open()
    sound = np.zeros(10, dtype=np.int16)
    assert [wake.heard(sound) for _ in range(3)] == [None] * 3 and len(started) == 3
    with pytest.raises(WakeError):
        wake.heard(sound)


# --- telling speech from silence ---

def test_utterance_ends_after_a_pause_and_ignores_clicks():
    u = Utterance(Room(), pause=0.4)
    assert not any(u.push(f) for f in quiet(1) + speech(0.06) + quiet(1)) and not u.started
    ends = [i for i, f in enumerate(speech(1) + quiet(1)) if u.push(f)]
    assert ends and 68 <= ends[0] <= 72


def test_mic_reports_a_missing_microphone():
    def broken(**kwargs):
        raise OSError("no device")
    assert Mic(broken).open() is False


# --- the loop ---

def test_call_and_command_in_one_breath():
    io, log = make(quiet(1) + speech(2) + quiet(1), [Call(.9, False)], ["chrome kholo"])
    assert io.listen() == "chrome kholo"
    assert io.transcriber.lengths[0] > 2                # the command wasn't cut off
    assert ("you", "chrome kholo") in log["messages"] and "listening" in log["states"]


def test_call_then_pause_then_command():
    io, log = make(quiet(1) + speech(.8) + quiet(.6) + speech(1) + quiet(1), [Call(.9, True)], ["time kya hua hai"])
    assert io.listen() == "time kya hua hai" and log["beeps"] == ["start"]
    assert 0.8 < io.transcriber.lengths[0] < 2.2


def test_other_talk_is_never_sent():
    io, _ = make(quiet(1) + speech(6) + quiet(1) + speech(1) + quiet(1))
    assert io.listen() is None                          # the script ran out
    assert io.wake.asked > 3 and io.transcriber.lengths == []


def test_only_the_phrase_keeps_listening():
    io, _ = make(quiet(1) + speech(1.2) + quiet(1) + speech(1) + quiet(1), [Call(.5, False)], ["Hey VisionX.", "volume 40"])
    assert io.listen() == "volume 40"


def test_typing_and_quitting():
    io, log = make()
    io.type("  chrome kholo ")
    assert io.listen() == "chrome kholo"
    io.close()
    assert io.listen() is None
    io.say("Bye!")
    assert io.voice.said == []                          # no speech while quitting


def test_muted_closes_the_microphone():
    io, log = make(speech(2), [Call(.9, False)], ["never"])
    io.mic.open()
    io.set_muted(True)
    io.on_state = lambda s: (log["states"].append(s), io.type("time"))
    assert io.listen() == "time" and not io.mic.is_open
    assert log["states"] == ["muted"] and io.wake.asked == 0


def test_a_question_needs_no_wake_phrase():
    io, log = make(speech(.6) + quiet(1), texts=["Ji."])
    io.interrupt = False
    assert confirm("Delete it?", io.ask, io.extra_yes, io.confirm_hint) is True
    assert io.wake.asked == 0 and log["questions"] == [True, False]


def test_unclear_answer_is_asked_again_without_the_phrase():
    io, _ = make(speech(.6) + quiet(1) + speech(.6) + quiet(1), texts=["", "yes"])
    io.interrupt = False
    assert io.ask("Delete it?") == "yes" and io.wake.asked == 0


def test_no_answer_means_no(monkeypatch):
    io, _ = make(answer_seconds=0.05)
    io.mic.after = lambda: None
    io.interrupt = False
    assert confirm("Delete it?", io.ask, io.extra_yes) is False and io.question_expired


def test_wake_failure_leaves_typing():
    io, log = make(quiet(1) + speech(1) + quiet(1), [WakeError("The wake phrase stopped working.")])
    io.note = lambda text: (log["messages"].append(("note", text)), io.type("time"))
    assert io.listen() == "time" and io.wake is None


# --- speaking over it ---

class Always:
    def __init__(self, at=5): self.at, self.calls, self.learned = at, 0, 0
    def begin(self, sound=None): self.calls = 0
    def extend(self, sound): pass
    def room(self, frame): pass
    def end(self): pass
    def was_us(self): self.learned += 1
    def is_user(self, frame, position):
        self.calls += 1
        return self.calls >= self.at


def test_speaking_over_a_reply_stops_it_and_is_the_next_command():
    io, _ = make(speech(1) + quiet(1), texts=["volume kam karo"])
    io.echo = Always()
    io.mic.open()
    io.say("Tomorrow it will be sunny in Lahore.")
    assert io.player.stops == 1 and io.player.left > 0
    assert io.listen() == "volume kam karo" and io.wake.asked == 0


@pytest.mark.parametrize("said, learned", [("ruko", 0), ("Bas.", 0), ("", 0), ("it will be sunny in Lahore", 1)])
def test_hush_and_our_own_voice_are_not_commands(said, learned):
    io, _ = make(speech(1) + quiet(1), texts=[said])
    io.echo = Always()
    io.mic.open()
    io.say("Tomorrow it will be sunny in Lahore.")
    assert io.listen() is None and io.echo.learned == learned


def test_listener_tells_the_user_from_its_own_echo():
    t = np.arange(16000 * 3)
    ours = (rng.normal(0, 4000, len(t)) * (np.sin(t / 2500) > -0.3)).astype(np.int16)
    echo = np.concatenate([np.zeros(1600), ours])[:len(ours)] * 0.2 + rng.normal(0, 10, len(ours))
    listener = Listener()
    for f in quiet(1):
        listener.room(f)

    def play(mic):
        listener.begin(ours)
        return next((i for i in range(len(ours) // FRAME)
                     if listener.is_user(mic[i * FRAME:(i + 1) * FRAME].astype(np.int16), (i + 1) * FRAME)), None)
    for _ in range(3):
        assert play(echo) is None
        listener.end()
    over = echo.copy()
    over[24000:] += rng.normal(0, 2500, len(over) - 24000)
    assert 75 <= play(over) <= 95                      # within 0.4 s of the user starting
