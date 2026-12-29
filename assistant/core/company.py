"""Speaking first: the day at the first start of the day, and, if the user wants, a word after a long quiet spell."""
from __future__ import annotations

import ctypes
import logging
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from assistant.core.alerts import is_quiet
from assistant.core.config import LOG_FILE, Config

log = logging.getLogger("visionx")


def at_the_pc(minutes: float = 5) -> bool:
    """The mouse or keyboard was used lately, and no game, film or presentation fills the screen."""
    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("tick", ctypes.c_uint)]
    last, state = Last(ctypes.sizeof(Last)), ctypes.c_int(5)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    idle = (ctypes.windll.kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF
    return idle < minutes * 60_000 and state.value == 5        # 5 = notifications are welcome


def reminder(config: Config, today: date | None = None) -> str:
    """What is worth a word: a task that is due, else the first open one, else what was left open. "" = nothing."""
    today, tasks = today or date.today(), config.todo.open()
    due = [t for t in tasks if t.due and t.due <= today.isoformat()]
    if due:
        return f"A small reminder: {due[0].text} is {'due today' if due[0].due == today.isoformat() else 'late'}. How is it going?"
    if tasks:
        return f"You still have {tasks[0].text} on your list. Shall we do something about it?"
    return ""


class Company:
    LOOK = 60.0

    def __init__(self, config: Config, say: Callable[[str], None], state_file: Path | None = None,
                 here: Callable[[], bool] = at_the_pc, briefing: Callable[[], str] | None = None) -> None:
        self.config, self.say, self.here = config, say, here
        self.state_file = state_file or LOG_FILE.with_name("greeted.txt")
        self.briefing = briefing or self._briefing
        self._last = datetime.now()
        self._stop = threading.Event()

    def _briefing(self) -> str:
        from assistant.skills.briefing import Briefing
        return Briefing(self.config).run(news=False).reply

    def _quiet(self, now: datetime) -> bool:
        return is_quiet(self.config.settings.get("alerts", {}).get("quiet_hours"), now)

    def greet(self, now: datetime | None = None) -> bool:
        """The day, once a day."""
        now = now or datetime.now()
        if not self.config.settings.get("company", {}).get("day_at_start", True) or self._quiet(now):
            return False
        try:
            if self.state_file.read_text(encoding="utf-8").strip() == now.date().isoformat():
                return False
        except OSError:
            pass
        text = self.briefing()
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(now.date().isoformat(), encoding="utf-8")
        except OSError:
            return False                                      # better silent than the same words at every start
        self.say(text)
        return True

    def check_in(self, now: datetime | None = None) -> bool:
        now, minutes = now or datetime.now(), float(self.config.settings.get("company", {}).get("check_in_minutes", 0) or 0)
        lines = self.config.conversation.lines
        if lines:
            self._last = max(self._last, datetime.fromisoformat(lines[-1]["at"]))
        if not minutes or now - self._last < timedelta(minutes=minutes) or self._quiet(now) or not self.here():
            return False
        self._last = now
        text = reminder(self.config, now.date())
        if text:
            self.say(text)
        return bool(text)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="company").start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        if self._stop.wait(3):
            return
        for look in (self.greet,):
            self._safely(look)
        while not self._stop.wait(self.LOOK):
            self._safely(self.check_in)

    @staticmethod
    def _safely(look: Callable[[], bool]) -> None:
        try:
            look()
        except Exception as e:                                # speaking first must never disturb the rest
            log.warning("speaking first failed: %s", str(e)[:200])
