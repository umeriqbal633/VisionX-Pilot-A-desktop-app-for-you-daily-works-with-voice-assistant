"""The always-open microphone for hands-free mode, and telling speech from silence.

Audio stays in memory for a few seconds at most. Nothing here saves or sends it.
"""
from __future__ import annotations

import queue
import threading
import time
from collections import deque
from typing import Any

import numpy as np

from assistant.interfaces.stt.base import SAMPLE_RATE

FRAME = 320                       # 20 ms
PER_SECOND = SAMPLE_RATE // FRAME


class Mic:
    """Hands out 20 ms frames (int16). Closed = Windows shows the microphone as not in use."""

    def __init__(self, stream_factory: Any = None, device: str | None = None) -> None:
        self._factory, self.device = stream_factory, device
        self._stream: Any = None
        self._frames: queue.Queue = queue.Queue(maxsize=20 * PER_SECOND)
        self._lock = threading.Lock()
        self.heard_at = 0.0                    # when the last frame from get() was recorded

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def _callback(self, indata, frames, time_info, status) -> None:
        try:
            self._frames.put_nowait((time.perf_counter(), indata[:, 0].copy()))
        except queue.Full:                     # nobody is listening right now
            pass

    def open(self) -> bool:
        with self._lock:
            if self._stream is None:
                try:
                    factory = self._factory
                    if factory is None:
                        from assistant.interfaces.audio import open_stream
                        factory = open_stream("InputStream", self.device)
                    stream = factory(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME,
                                     callback=self._callback)
                    stream.start()
                    self._stream = stream
                except Exception:              # unplugged, or blocked in Windows' privacy settings
                    return False
            return True

    def close(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def works(self) -> bool:
        """False after the microphone was unplugged."""
        return self._stream is not None and bool(getattr(self._stream, "active", True))

    def get(self, timeout: float = 0.1) -> np.ndarray | None:
        try:
            self.heard_at, frame = self._frames.get(timeout=timeout)
            return frame
        except queue.Empty:
            return None

    def clear(self) -> None:
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return


def level(frame: np.ndarray) -> float:
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


class Room:
    """Knows how loud the room is, so that a fan isn't taken for speech."""

    def __init__(self, quietest: float = 90.0, over: float = 2.5) -> None:
        self.quietest, self.over = quietest, over
        self._levels: deque[float] = deque(maxlen=5 * PER_SECOND)

    def is_speech(self, frame: np.ndarray) -> bool:
        now = level(frame)
        self._levels.append(now)
        room = sorted(self._levels)[len(self._levels) // 10]
        return now > max(self.quietest, min(room, 800.0) * self.over)


class Utterance:
    """Collects one stretch of speech, from just before it starts until a pause."""

    def __init__(self, room: Room, pause: float = 0.7, longest: float = 15.0, lead: float = 0.3,
                 least: float = 0.24) -> None:
        self.room = room
        self.pause = round(pause * PER_SECOND)
        self.longest = round(longest * PER_SECOND)
        self.least = round(least * PER_SECOND)
        self._lead: deque[np.ndarray] = deque(maxlen=round(lead * PER_SECOND))
        self.reset()

    def reset(self) -> None:
        self.frames: list[np.ndarray] = []
        self.voiced = self.quiet = 0
        self._lead.clear()

    @property
    def started(self) -> bool:
        return bool(self.frames)

    def push(self, frame: np.ndarray) -> bool:
        """True when the speech has ended. A click or cough is forgotten, not reported."""
        speech = self.room.is_speech(frame)
        if not self.frames:
            self._lead.append(frame)
            if speech:
                self.frames, self.voiced, self.quiet = list(self._lead), 1, 0
            return False
        self.frames.append(frame)
        self.voiced += speech
        self.quiet = 0 if speech else self.quiet + 1
        if self.quiet >= self.pause or len(self.frames) >= self.longest:
            if self.voiced >= self.least:
                return True
            self.reset()
        return False

    def audio(self, last: int | None = None) -> np.ndarray:
        frames = self.frames[-last:] if last else self.frames
        return np.concatenate(frames) if frames else np.zeros(0, dtype=np.int16)
