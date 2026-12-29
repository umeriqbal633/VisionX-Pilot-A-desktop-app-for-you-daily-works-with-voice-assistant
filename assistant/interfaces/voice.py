"""Speech that can be stopped in the middle, and noticing when the user speaks over it.

On speakers the microphone hears VisionX too, so "the microphone is loud" doesn't mean that
somebody spoke. `Listener` knows exactly what is being played, learns how much of it reaches the
microphone in each pitch range, and reports only sound that is clearly more than that.
"""
from __future__ import annotations

import math
import threading
import time
from typing import Any

import numpy as np

from assistant.interfaces.mic import FRAME, level as mic_level
from assistant.interfaces.stt.base import SAMPLE_RATE

BANDS = 16
PLAY_RATE = 24000                                # Gemini's voice and the Windows voice both use it
_FFT = 512
_EDGES = np.geomspace(200, 6500, BANDS + 1)
_BIN = np.digitize(np.fft.rfftfreq(_FFT, 1 / SAMPLE_RATE), _EDGES) - 1
_WINDOW = np.hanning(_FFT)


def band_power(sound: np.ndarray) -> np.ndarray:
    """Power in 16 pitch ranges of the last 32 ms."""
    piece = np.zeros(_FFT)
    tail = sound[-_FFT:]
    piece[_FFT - len(tail):] = tail
    power = np.abs(np.fft.rfft(piece * _WINDOW)) ** 2 / _FFT
    keep = (_BIN >= 0) & (_BIN < BANDS)
    return np.bincount(_BIN[keep], power[keep], BANDS)


class Voice:
    """Turns text into sound with the free voices built into Windows."""

    def __init__(self, voice: str | None = None, words_per_minute: int | None = None) -> None:
        self.voice, self.rate = voice, words_per_minute

    def make(self, text: str) -> np.ndarray:
        import win32com.client
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        for v in speaker.GetVoices():
            if self.voice and self.voice.lower() in v.GetDescription().lower():
                speaker.Voice = v
                break
        if self.rate:                                # SAPI counts -10..10; 0 is about 157 words a minute
            speaker.Rate = max(-10, min(10, round(math.log(self.rate / 157, 1.1))))
        memory = win32com.client.Dispatch("SAPI.SpMemoryStream")
        memory.Format.Type = 26                      # 24 kHz, 16 bit, mono
        speaker.AudioOutputStream = memory
        speaker.Speak(text, 16)                      # 16 = plain text, never XML commands
        return np.frombuffer(bytes(memory.GetData()), dtype=np.int16)


def to_mic_rate(sound: np.ndarray) -> np.ndarray:
    """24 kHz to the microphone's 16 kHz (only used to compare loudness)."""
    n = len(sound) * 2 // 3
    return np.interp(np.arange(n) * 1.5, np.arange(len(sound)), sound).astype(np.int16) if n else np.zeros(0, np.int16)


class Player:
    """Plays 24 kHz sound, also while it is still arriving: begin, add..., finish."""
    AHEAD = PLAY_RATE // 8                           # wait for this much before starting, so it doesn't stutter

    def __init__(self, stream_factory: Any = None, device: str | None = None) -> None:
        self._factory, self.device = stream_factory, device
        self.level = 0.0                             # how loud it is right now, for the window
        self._stream: Any = None
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._reset()

    def _reset(self) -> None:
        self._waiting: list[np.ndarray] = []         # not yet played
        self._went_out: list[np.ndarray] = []        # played, gaps included, for played()
        self._finished, self._tail, self._began = False, 0, 0.0
        self._done.clear()

    def position_at(self, moment: float) -> int:
        """How far playing was by then, in microphone samples. By the clock, so that a busy PC can't blur it."""
        return max(0, int((moment - self._began) * SAMPLE_RATE)) if self._began else 0

    def played(self) -> np.ndarray:
        """What went to the loudspeaker since the last call, in microphone samples."""
        with self._lock:
            pieces, whole = self._went_out, sum(map(len, self._went_out)) // 480 * 480      # whole 20 ms frames
            sound = np.concatenate(pieces) if pieces else np.zeros(0, np.int16)
            self._went_out = [sound[whole:]] if len(sound) > whole else []
        return to_mic_rate(sound[:whole])

    def _callback(self, out, frames, time_info, status) -> None:
        if not self._began:
            self._began = time.perf_counter()
        filled = 0
        with self._lock:
            while filled < frames and self._waiting:
                piece = self._waiting[0][:frames - filled]
                out[filled:filled + len(piece), 0] = piece
                filled += len(piece)
                if len(piece) == len(self._waiting[0]):
                    self._waiting.pop(0)
                else:
                    self._waiting[0] = self._waiting[0][len(piece):]
            out[filled:, 0] = 0
            self._went_out.append(out[:frames, 0].copy())
            self.level = mic_level(out[:frames, 0]) if frames else 0.0
            if self._finished and not self._waiting:
                self._tail += frames - filled
                if self._tail >= PLAY_RATE // 10:
                    self._done.set()

    def begin(self) -> None:
        self.stop()
        self._reset()

    def add(self, sound: np.ndarray) -> None:
        with self._lock:
            self._waiting.append(np.asarray(sound, dtype=np.int16))
            ready = sum(map(len, self._waiting)) >= self.AHEAD
        if ready:
            self._open()

    def finish(self) -> None:
        """Nothing more is coming: `playing` ends when the rest is played."""
        with self._lock:
            self._finished = True
            waiting = bool(self._waiting)
        if waiting:
            self._open()

    def _open(self) -> None:
        if self._stream is None:
            factory = self._factory
            if factory is None:
                from assistant.interfaces.audio import open_stream
                factory = open_stream("OutputStream", self.device)
            self._stream = factory(samplerate=PLAY_RATE, channels=1, dtype="int16", callback=self._callback)
            self._stream.start()

    @property
    def playing(self) -> bool:
        return self._stream is not None and not self._done.is_set() and bool(getattr(self._stream, "active", True))

    def stop(self) -> None:
        stream, self._stream, self.level = self._stream, None, 0.0
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass


class Listener:
    LAGS = 22                                        # 0.44 s: delay from loudspeaker to microphone, plus room echo
    LEARN = 200                                      # frames (4 s): the first reply is only learned from, unless it is long
    CLEARLY = 2.0                                    # times louder (6 dB) than our own voice can explain
    MIN_BANDS = 5
    # Many laptops cancel their own loudspeaker in the driver and let short, odd leftovers through.
    # Measured on a Realtek array: leftovers 150 (at most 350), the user's voice 2,000-3,000.
    MIN_LEVEL = 300.0
    NEED, OUT_OF = 10, 16                            # frames: about a fifth of a second of speech

    def __init__(self) -> None:
        self.echo: np.ndarray | None = None          # (LAGS, BANDS): how our voice comes back over time
        self.noise = np.full(BANDS, 8.0)
        self._matrix = np.zeros((BANDS, self.LAGS, self.LAGS))
        self._vector = np.zeros((BANDS, self.LAGS))
        self._before = np.zeros(FRAME, dtype=np.int16)
        self._played = np.zeros((self.LAGS, BANDS))
        self._recent = np.zeros(FRAME, dtype=np.int16)
        self._seen: list[tuple[np.ndarray, np.ndarray]] = []
        self._hits: list[bool] = []

    def _loudness(self, frame: np.ndarray) -> np.ndarray:
        both, self._before = np.concatenate([self._before, frame]), frame
        return np.sqrt(band_power(both))

    def room(self, frame: np.ndarray) -> None:
        """While nothing is playing: learn the room's own noise."""
        now = self._loudness(frame)
        self.noise += np.where(now < self.noise, 0.2, 0.01) * (np.minimum(now, self.noise * 5) - self.noise)

    def begin(self, sound: np.ndarray | None = None) -> None:
        self._played = np.zeros((self.LAGS, BANDS))
        self._recent = np.zeros(FRAME, dtype=np.int16)
        self._seen, self._hits = [], []
        if sound is not None:
            self.extend(sound)

    def extend(self, sound: np.ndarray) -> None:
        """More of what is being played (whole 20 ms frames, 16 kHz)."""
        if len(sound) < FRAME:
            return
        pad = np.concatenate([self._recent, sound])
        frames = [np.sqrt(band_power(pad[max(0, (i + 2) * FRAME - _FFT):(i + 2) * FRAME])) for i in range(len(sound) // FRAME)]
        self._played = np.vstack([self._played, *frames])
        self._recent = pad[-FRAME:]

    def _learn(self, forget: float = 0.6) -> None:
        """Fit the echo to what was just played and heard (least squares, per band)."""
        if len(self._seen) < 20:
            return
        ours = np.array([s[0] for s in self._seen])                      # (frames, LAGS, BANDS)
        heard = np.maximum(np.array([s[1] for s in self._seen]) - self.noise, 0)
        self._matrix = forget * self._matrix + np.einsum("tib,tjb->bij", ours, ours)
        self._vector = forget * self._vector + np.einsum("tib,tb->bi", ours, heard)
        size = np.trace(self._matrix, axis1=1, axis2=2)[:, None, None] / self.LAGS
        weights = np.linalg.solve(self._matrix + (0.02 * size + 1e-3) * np.eye(self.LAGS), self._vector[..., None])[..., 0]
        self.echo = np.maximum(weights, 0).T
        self._seen = []

    def end(self) -> None:
        """A reply played to its end, so everything heard was our own voice: learn from it."""
        if sum(self._hits) < self.NEED // 2:
            self._learn()

    def was_us(self) -> None:
        """It stopped for its own voice (someone turned the volume up): learn that right away."""
        self._learn(forget=0.1)

    def is_user(self, frame: np.ndarray, position: int) -> bool:
        """True once somebody has clearly been speaking over VisionX."""
        heard = self._loudness(frame)
        now = min(position // FRAME + self.LAGS, len(self._played))
        ours = self._played[max(0, now - self.LAGS):now][::-1]
        if len(ours) < self.LAGS:
            return False
        self._seen.append((ours, heard))
        if self.echo is None:
            if len(self._seen) >= self.LEARN:
                self._learn()
            return False
        last = self._seen[-3:]                       # 60 ms, to even out single frames
        level = np.mean([h for _, h in last], axis=0)
        expected = np.mean([(o * self.echo).sum(axis=0) for o, _ in last], axis=0)
        over = level > self.CLEARLY * expected + 2.5 * self.noise + 10
        self._hits = (self._hits + [int(over.sum()) >= self.MIN_BANDS and mic_level(frame) > self.MIN_LEVEL])[-self.OUT_OF:]
        return sum(self._hits) >= self.NEED
