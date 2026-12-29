"""Hands-free conversation: "Hey VisionX", speaking over a reply to stop it, the hotkey, and typing.

Works like the other interfaces (listen / say / ask / note). Sound is only sent to speech-to-text
after the wake phrase, after a question from VisionX, when the user speaks over a reply, or while
the hotkey is held. Everything else is heard on this PC only and forgotten.
"""
from __future__ import annotations

import queue
import threading
import time
from difflib import SequenceMatcher
from typing import Any, Callable

import numpy as np

from assistant.core.confirm import VOICE_YES_WORDS
from assistant.core.ears import SILENT, SPOKE, STOPPED
from assistant.core.matching import compact, normalize
from assistant.core.script import speakable
from assistant.core.timing import Timings
from assistant.interfaces.audio import beep
from assistant.interfaces.live import LiveError, Stream
from assistant.interfaces.mic import PER_SECOND, SAMPLE_RATE, Mic, Room, Utterance, level as loud
from assistant.interfaces.voice import Listener, Player, Voice
from assistant.interfaces.wake import WakeError, WakeWord

# Said over a reply, these only mean "be quiet".
HUSH = {"stop", "ruko", "ruk jao", "bas", "bas karo", "chup", "chup karo", "chup ho jao", "khamosh", "quiet", "wait",
        "be quiet", "shut up", "enough", "ok", "okay", "acha", "theek hai", "رکو", "بس", "چپ", "خاموش", "ٹھیک ہے"}

WAITING, LISTENING, THINKING, SPEAKING, MUTED = "waiting", "listening", "thinking", "speaking", "muted"


class _Input(Exception):
    """Something other than hands-free speech arrived: typed text, a hotkey recording, or None = quit."""

    def __init__(self, value: Any) -> None:
        self.value = value


class HandsFree:
    extra_yes = VOICE_YES_WORDS
    confirm_hint = "(say yes or ji)"
    WAKE_WINDOW = 110                        # frames (2.2 s) the wake phrase is looked for in

    def __init__(self, mic: Mic, wake: WakeWord | None, transcriber: Any, voice: Voice, player: Player,
                 ptt: Any = None, assistant_name: str = "VisionX", interrupt: bool = True, beeps: bool = True,
                 answer_seconds: float = 8.0, min_seconds: float = 0.3, follow_seconds: float = 6.0,
                 on_state: Callable[[str], None] = lambda s: None,
                 on_message: Callable[[str, str], None] = lambda who, text: None,
                 on_question: Callable[[bool], None] = lambda waiting: None,
                 beeper: Callable[[str], None] = beep) -> None:
        self.mic, self.wake, self.transcriber = mic, wake, transcriber
        self.voice, self.player, self.ptt = voice, player, ptt
        self.name, self.interrupt, self.beeps, self.beep = assistant_name, interrupt, beeps, beeper
        self.answer_seconds, self.min_seconds, self.follow_seconds = answer_seconds, min_seconds, follow_seconds
        self.on_state, self.on_question, self._show = on_state, on_question, on_message
        self.room, self.echo = Room(), Listener()
        self.muted = False
        self.question_expired = False        # VisionX asked something and nobody answered
        self.natural: Any = None             # Gemini's voice for single replies (interfaces/natural), or None
        self._last_heard = ""                # the user's last words: replies are spoken in that language
        self.watcher: Any = None             # alerts; stopped together with this
        self.conversation: Any = None        # what was said, kept on this PC (core/conversation.py)
        self.company: Any = None             # speaking first; stopped together with this
        self.notes: Any = None               # writes the notes about it; stopped together with this
        self.talk: Any = None                # the natural voice (core/live_session.LiveTalk), or None
        self._streams = False                # hear(): send speech while it is spoken
        self._stream: Stream | None = None
        self.following = False               # just answered: the user may go on without the wake phrase
        self._typed: queue.Queue = queue.Queue()
        self._news: queue.Queue = queue.Queue()         # alerts waiting for a quiet moment
        self._closing = False
        self._hush = threading.Event()       # the Stop button
        self.level = 0.0                     # how loud the microphone is, for the window
        self._expecting = False              # the last thing said was a question: no wake phrase needed
        self._over: list[np.ndarray] | None = None      # what was said over the last reply
        self._last_said = ""

    def on_message(self, who: str, text: str) -> None:
        if who == "you":
            self._last_heard = text
        if self.conversation is not None:
            self.conversation.hear(who, text)
        self._show(who, text)

    def remember_now(self) -> None:
        """The answer is complete: save it."""
        if self.conversation is not None:
            self.conversation.flush()

    # --- called from the window (any thread) ---------------------------------------------
    def type(self, text: str) -> None:
        if text.strip():
            self._typed.put(text.strip())

    def announce(self, text: str, aloud: bool = True) -> None:
        """Say something unasked, but never in the middle of a command or a question."""
        self._news.put((text, aloud))

    def listen_now(self) -> None:
        """The microphone button."""
        self._typed.put(True)

    def hush(self) -> None:
        """The Stop button: end what is being said or listened to."""
        self._hush.set()

    def loudness(self) -> float:
        """0-1: the loudspeaker while VisionX speaks, else the microphone."""
        sound = getattr(self.player, "level", 0.0) or (0.0 if self.muted else self.level)
        return min(1.0, sound / 6000) ** 0.6

    def set_muted(self, muted: bool) -> None:
        self.muted = muted

    def close(self) -> None:
        self._closing = True

    def shut(self) -> None:
        if self.watcher:
            self.watcher.stop()
        for beside in (self.notes, self.company):
            if beside:
                beside.stop()
        self.remember_now()
        self.player.stop()
        if self.talk:
            self.talk.live.close()
        self.mic.close()
        if self.wake:
            self.wake.close()
        if self.ptt:
            self.ptt.stop()

    # --- hearing --------------------------------------------------------------------------
    def _waiting_input(self) -> bool:
        return self._closing or self._hush.is_set() or not self._typed.empty() or bool(self.ptt and self.ptt.active)

    def _check_input(self) -> None:
        self._hush.clear()
        if self._closing:
            raise _Input(None)
        try:
            typed = self._typed.get_nowait()
        except queue.Empty:
            pass
        else:
            raise _Input(typed if isinstance(typed, str) else self._command())
        if self.ptt and self.ptt.active:
            raise _Input(self._held())

    def _frame(self) -> np.ndarray | None:
        """The next 20 ms, or None. Opens or closes the microphone as needed."""
        if not self.mic.works():
            self.mic.close()
            if not self.mic.open():
                time.sleep(0.5)
                return None
        frame = self.mic.get(0.1)
        if frame is not None:
            self.level = loud(frame)
        return frame

    def _start_beep(self, kind: str) -> None:
        if self.beeps:
            self.beep(kind)

    def _held(self) -> np.ndarray | None:
        """Record while the hotkey is held."""
        self.on_state(LISTENING)
        self._start_beep("start")
        self.mic.clear()
        frames = []
        while self.ptt.active and not self._closing and len(frames) < 60 * PER_SECOND:
            frame = self._frame()
            if frame is not None:
                frames.append(frame)
        self._start_beep("stop")
        if len(frames) < self.min_seconds * PER_SECOND:
            return np.zeros(0, dtype=np.int16)
        return np.concatenate(frames)

    def _command(self, start: list[np.ndarray] | None = None, only_called: bool = False,
                 following: bool = False) -> np.ndarray | None:
        """One stretch of speech, or None if nobody speaks. `start` = what was already heard of it;
        `only_called` = that was just "Hey VisionX", so a pause now means: beep and wait for the command;
        `following` = the user may go on after an answer, so no beep and a shorter wait."""
        if self.talk and not following:
            self.talk.live.warm()
        self.on_state(LISTENING)
        said = Utterance(self.room, pause=0.7)
        if start:
            said.frames, said.voiced = list(start), len(start)
        else:
            if not following:
                self._start_beep("start")
            self.mic.clear()
        until = time.monotonic() + (self.follow_seconds if following else self.answer_seconds)
        sent, before = 0, len(start or []) if only_called else 0
        while said.started or time.monotonic() < until:
            if self._closing or (self.ptt and self.ptt.active) or not self._typed.empty():
                if stream := self.take_stream():
                    stream.cancel()
                self._check_input()
            if self._hush.is_set():
                self._hush.clear()
                if stream := self.take_stream():
                    stream.cancel()
                return None
            frame = self._frame()
            if frame is None:
                if not self.mic.is_open:
                    return None
                continue
            ended = said.push(frame)
            if self._streams and self._stream is None and said.voiced - before >= (0.4 * PER_SECOND if before else said.least):
                self._stream, sent = Stream(self.talk.live), 0        # surely speech, not a cough
            if self._stream is not None:
                for piece in said.frames[sent:]:
                    self._stream.put(piece)
                sent = len(said.frames)
            if ended:
                return said.audio()
            if only_called and said.quiet >= 0.3 * PER_SECOND and said.voiced - len(start or []) < 0.4 * PER_SECOND:
                return self._command()
        return None

    def until_quiet(self, pause: float = 2.0, longest: float = 300.0, wait: float = 10.0) -> str:
        """While the user speaks a voice message into another program: returns when they have finished. Nothing is kept or sent."""
        self.on_state(LISTENING)
        self.mic.clear()
        said, until = Utterance(self.room, pause=pause, longest=longest), time.monotonic() + wait
        try:
            while said.started or time.monotonic() < until:
                if self._closing or self._hush.is_set() or not self._typed.empty():
                    self._hush.clear()
                    return STOPPED
                frame = self._frame()
                if frame is not None and said.push(frame):
                    return SPOKE
            return SILENT
        finally:
            self.on_state(THINKING)

    def _wait_for_call(self) -> np.ndarray | None:
        """Wait for "Hey VisionX" (or other input) and return the command that came with or after it."""
        self.mic.clear()
        said = Utterance(self.room, pause=0.4, longest=10 * 60)
        state = None
        while True:
            self._check_input()
            if not said.started and not self._news.empty():
                text, aloud = self._news.get_nowait()
                if aloud:
                    self.say(text)
                    if self._over is not None:         # the user spoke over it: that is a command
                        return None
                else:
                    self.on_message("visionx", text)
                self._expecting, state = False, None
                self.mic.clear()
            deaf = self.muted or self.wake is None
            if state != (MUTED if self.muted else WAITING):
                state = MUTED if self.muted else WAITING
                self.on_state(state)
            if deaf:
                self.mic.close()                       # Windows then shows the microphone as not in use
                time.sleep(0.05)
                continue
            frame = self._frame()
            if frame is None:
                continue
            ended = said.push(frame)
            if not said.started:
                self.echo.room(frame)
                continue
            n = len(said.frames)
            if not (ended or (n >= 50 and (n - 50) % 25 == 0 and (n <= 125 or n % 50 == 0))):
                continue
            recent = said.frames[-self.WAKE_WINDOW:]
            try:
                call = self.wake.heard(said.audio(self.WAKE_WINDOW))
            except WakeError as e:
                self.wake = None
                self.note(str(e))
                continue
            if call:
                if ended and call.alone:
                    return self._command()
                return self._command(start=recent, only_called=call.alone)
            if ended:
                said.reset()
            elif n > 2 * self.WAKE_WINDOW:             # a long talk or the TV: keep only the last part
                said.frames = recent

    def _only_the_phrase(self, text: str) -> bool:
        said = compact(text)
        return any(SequenceMatcher(None, said, compact(p + self.name)).ratio() >= 0.75 for p in ("", "hey ", "hi "))

    def _to_text(self, audio: np.ndarray, timings: Timings | None) -> Any:
        self.on_state(THINKING)
        sound = audio.astype(np.float32) / 32768
        if timings is None:
            return self.transcriber.transcribe(sound)
        with timings.step("stt"):
            return self.transcriber.transcribe(sound)

    def listen(self, timings: Timings | None = None) -> str | None:
        """The next command or answer; None = quit. "" only when nobody answered a question."""
        self.question_expired = False
        try:
            while True:
                text = self._listen_once(timings)
                if text is not False:
                    return text
        finally:
            self.on_question(False)

    def take_stream(self) -> Stream | None:
        """What is already being sent of the last speech, or None."""
        stream, self._stream = self._stream, None
        return stream

    def hear(self) -> "np.ndarray | str | None":
        """For the live conversation: the next sound or typed text, untranscribed; None = quit."""
        self._streams = bool(self.talk and self.talk.ready)
        try:
            return self._hear()
        finally:
            self._streams = False

    def _hear(self) -> "np.ndarray | str | None":
        while True:
            over, self._over = self._over, None
            following, self.following = (self.following or self._expecting) and not self.muted, False
            self._expecting = False
            try:
                if over is not None:
                    heard = self._command(start=over)
                elif following:
                    heard = self._command(following=True)
                else:
                    heard = self._wait_for_call()
            except _Input as e:
                heard = e.value
                if heard is None and self._closing:
                    return None
            if isinstance(heard, str):
                self.on_message("you", heard)
                return heard
            if heard is not None and len(heard):
                return heard
            if stream := self.take_stream():               # the microphone was unplugged in the middle
                stream.cancel()

    @property
    def last_said(self) -> str:
        return self._last_said

    def to_text(self, sound: np.ndarray) -> str:
        """The older way: write down what was said."""
        text = self._to_text(sound, None).text
        self.on_message("you" if text else "note", text or "Sorry, I didn't catch that.")
        return text

    def answer(self) -> str:
        """The user's answer to a question that was just asked, as text."""
        self._expecting = True
        return self.listen() or ""

    def _listen_once(self, timings: Timings | None) -> str | None | bool:
        """As `listen`, or False = nothing usable yet, go on listening."""
        over, self._over = self._over, None
        answering = self._expecting                    # stays true until there is a usable answer
        try:
            if over is not None:
                heard = self._command(start=over)
            elif answering:
                heard = self._wait_muted() if self.muted else self._command()
                if heard is None:
                    self._expecting, self.question_expired = False, True
                    return ""
            else:
                heard = self._wait_for_call()
        except _Input as e:
            heard, over = e.value, None
            if heard is None and self._closing:
                return None
        if isinstance(heard, str):
            self._expecting = False
            self.on_message("you", heard)
            return heard
        if heard is None or not len(heard):
            return False
        result = self._to_text(heard, timings)
        text = result.text
        if over is not None:
            if self._is_our_voice(text):
                self.echo.was_us()
                return False
            if not text or (normalize(text) in HUSH and not answering):
                return False
        if text and self._only_the_phrase(text):
            self._expecting = True                     # "Hey VisionX" and then a pause
            return False
        for notice in result.notices:
            self.note(notice)
        if not text:
            self.say("Sorry, I didn't catch that.")
            self._expecting = answering
            return False
        self._expecting = False
        self.on_message("you", text)
        return text

    def _wait_muted(self) -> np.ndarray | None:
        until = time.monotonic() + 60
        while time.monotonic() < until:
            self._check_input()
            time.sleep(0.05)
        return None

    def _is_our_voice(self, text: str) -> bool:
        said, ours = normalize(text), normalize(self._last_said)
        if not said or len(said) < 4:
            return False
        match = SequenceMatcher(None, said, ours, autojunk=False)
        return sum(b.size for b in match.get_matching_blocks() if b.size >= 4) >= 0.7 * len(said)

    # --- speaking -------------------------------------------------------------------------
    def note(self, text: str) -> None:
        self.on_message("note", text)

    def say(self, text: str) -> None:
        self.on_message("visionx", text)
        self._expecting = text.rstrip().endswith("?")
        self._last_said = text
        if self._closing or (self.talk and self.talk.say(text)):
            return
        self._speak(text)

    def say_simply(self, text: str) -> None:
        self.on_message("visionx", text)
        self.speak_simply(text)

    def speak_simply(self, text: str) -> None:
        """Without the live line."""
        self._last_said = text
        self._speak(text)

    def ask(self, question: str) -> str:
        self.on_question(True)
        self.say(question)
        return self.answer()

    def _speak(self, text: str) -> None:
        if not text or self._closing or (self.natural and self.natural.ready and self._speak_naturally(text)):
            return
        try:
            sound = self.voice.make(speakable(text))
            self.on_state(SPEAKING)
            self._start_playing()
            self.player.add(sound)
            self.player.finish()
        except Exception:                              # no loudspeaker: the text is on screen
            return
        try:
            while self.player.playing:
                if self._stopped():
                    return
            self._spoke_to_the_end()
        finally:
            self.player.stop()

    def _speak_naturally(self, text: str) -> bool:
        """With Gemini's voice, playing while it still arrives. False = nothing was heard of it."""
        pieces: queue.Queue = queue.Queue()
        unwanted = threading.Event()

        def fetch() -> None:
            try:
                for piece in self.natural.sound(text, self._last_heard):
                    if unwanted.is_set():
                        return
                    pieces.put(piece)
            except Exception:                          # logged there; what did arrive is played
                pass
            pieces.put(None)

        threading.Thread(target=fetch, daemon=True, name="natural-voice").start()
        speaking = finished = False
        self._start_playing()
        self.on_state(THINKING)
        try:
            while not finished or self.player.playing:
                while not finished and not pieces.empty():
                    piece = pieces.get()
                    if piece is None:
                        finished = True
                        if not speaking:
                            return False
                        self.player.finish()
                    else:
                        try:
                            self.player.add(piece)
                        except Exception:              # no loudspeaker: the text is on screen
                            return True
                        if not speaking:
                            speaking = True
                            self.on_state(SPEAKING)
                if speaking:
                    stop = self._stopped()
                else:
                    stop = self._waiting_input()
                    time.sleep(0.01)
                if stop:
                    return True
            self._spoke_to_the_end()
            return True
        finally:
            unwanted.set()
            self.player.stop()

    def _start_playing(self) -> None:
        self.mic.clear()
        self.player.begin()
        self._heard_lately: list[np.ndarray] = []
        self._watching = self.interrupt and self.mic.works() and not self.muted
        if self._watching:
            self.echo.begin()

    def _stopped(self) -> bool:
        """While playing: take one step, and say whether the user wants it to stop."""
        if self._waiting_input():                      # typing or the hotkey also stops it
            return True
        if not self._watching:
            time.sleep(0.02)
            return False
        frame = self.mic.get(0.1)
        if frame is None:
            return False
        self.echo.extend(self.player.played())
        self._heard_lately = (self._heard_lately + [frame])[-25:]       # 0.5 s: the start of what the user said
        if self.echo.is_user(frame, self.player.position_at(self.mic.heard_at)):
            self._over = self._heard_lately
            return True
        return False

    def _spoke_to_the_end(self) -> None:
        if self._watching:
            self.echo.end()
            quiet = time.monotonic() + 0.25            # let the room's echo die away
            while time.monotonic() < quiet:
                self.mic.get(0.05)

    def converse(self, turn: Any, on_call: Callable[[Any, dict], bool] = lambda t, c: False, show: bool = True,
                 show_heard: bool = False, patience: float = 12.0) -> None:
        """Play one live answer while it arrives, running the skills it asks for (`on_call` returns True when
        that ended the turn). Raises LiveError if the line fails before the answer is complete."""
        if self._closing:
            return
        if not self.player.playing:                    # a question in the middle of an answer goes on playing
            self._start_playing()
        speaking = finished = shown = False
        self.on_state(THINKING)
        last = time.monotonic()
        try:
            while True:
                while (news := turn.news()) is not None:
                    kind, value = news
                    last = time.monotonic()
                    if kind == "heard":
                        turn.heard += value
                        continue
                    if show_heard and not shown and turn.heard.strip():
                        self.on_message("you", turn.heard.strip())
                        shown = True
                    if kind == "sound":
                        turn.touched = True
                        try:
                            self.player.add(value)
                        except Exception:              # no loudspeaker: the text is on screen
                            pass
                        if not speaking:
                            speaking = True
                            self.on_state(SPEAKING)
                    elif kind == "said":
                        if show:
                            self.on_message("visionx" if not turn.said else "more", value)
                        turn.said += value
                        self._last_said = turn.said
                    elif kind == "call":
                        turn.touched = True
                        if not speaking:
                            self.on_state(THINKING)
                        if on_call(turn, value):
                            return
                        last = time.monotonic()
                    elif kind == "done":
                        finished = True
                        self.player.finish()
                    elif kind == "lost":
                        raise LiveError("the line broke")
                if finished and not self.player.playing:
                    break
                if not finished and time.monotonic() - last > patience:
                    raise LiveError("no answer came")
                if speaking:
                    stop = self._stopped()
                else:                                  # nothing to talk over yet
                    stop = self._waiting_input()
                    time.sleep(0.01)
                if stop:
                    self.talk.live.drop()
                    return
            self._spoke_to_the_end()
            self.following = True
        finally:
            self.player.stop()
