"""Runs the conversation next to the window, so the window never freezes."""
from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from assistant.interfaces.hands_free import HandsFree

log = logging.getLogger("visionx")


class Worker(QThread):
    state = Signal(str)
    message = Signal(str, str)               # who ("you", "visionx", "note"), text
    question = Signal(bool)                  # a yes/no question is waiting
    goodbye = Signal()                       # "bye" was said: hide the window
    failed = Signal(str)

    def __init__(self, build: Callable[..., tuple[HandsFree, Any]]) -> None:
        super().__init__()
        self._build = build
        self.io: HandsFree | None = None
        self._muted = False
        self._stopping = False

    def run(self) -> None:
        import pythoncom
        self._stopping = False
        pythoncom.CoInitialize()             # speech and window control need this in every thread
        try:
            self.io, session = self._build(on_state=self.state.emit, on_message=self._message,
                                           on_question=self.question.emit)
            self.io.set_muted(self._muted)
            while not self._stopping:
                try:
                    session.run()
                    if not self._stopping:
                        self.goodbye.emit()
                except Exception:            # one bad command must not end the conversation
                    log.exception("the conversation stopped")
                    self.message.emit("note", "Something went wrong, but I'm still here.")
        except Exception as e:
            log.exception("VisionX could not start")
            self.failed.emit(str(e) if isinstance(e, RuntimeError) else "VisionX couldn't start; see assistant/logs/app.log.")
        finally:
            io, self.io = self.io, None
            if io:
                io.shut()
            pythoncom.CoUninitialize()

    def _message(self, who: str, text: str) -> None:
        if not self._stopping:                       # no "Bye!" when only restarting or quitting
            self.message.emit(who, text)

    def hush(self) -> None:
        if self.io:
            self.io.hush()

    def loudness(self) -> float:
        io = self.io
        return io.loudness() if io else 0.0

    def heard(self) -> float:
        """0-1: how loud the microphone is right now."""
        io = self.io
        return min(1.0, io.level / 6000) ** 0.6 if io and io.mic.is_open else 0.0

    def engine(self) -> str:
        """Which voice answers right now."""
        io = self.io
        if io is None:
            return "Not connected"
        if io.talk and io.talk.ready:
            return "Live conversation"
        return "Natural voice, one answer at a time" if io.natural and io.natural.ready else "Windows voice"

    def fresh(self) -> None:
        """The memory was changed in the window: the conversation starts again from it."""
        io = self.io
        if io and io.talk:
            io.talk.live.fresh()

    def announce(self, text: str) -> None:
        if self.io:
            self.io.announce(text)

    def apply(self, config: Any, section: str, name: str, value: Any) -> None:
        """Use a choice from the window at once."""
        io = self.io
        if io is None:
            return
        if section == "live":
            from assistant.interfaces import natural
            io.natural = natural.create(config)
            if name == "follow_seconds":
                io.follow_seconds = float(value)
            elif io.talk:
                io.talk.live.renew(voice=config.settings["live"].get("voice", "Charon"))
        elif name == "microphone":
            io.mic.device = value
            io.mic.close()                           # opened again with the new one when needed
        elif name == "speaker":
            io.player.device = value
        elif name in ("beeps", "interrupt"):
            setattr(io, name, bool(value))

    def type(self, text: str) -> None:
        if self.io:
            self.io.type(text)

    def listen_now(self) -> None:
        if self.io:
            self.io.listen_now()

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        if self.io:
            self.io.set_muted(muted)

    def stop(self) -> None:
        self._stopping = True
        if self.io:
            self.io.close()
