"""Reads the PC's state, open apps and coming tasks for the window, away from its thread."""
from __future__ import annotations

import logging
import queue
from datetime import datetime
from typing import Any

from PySide6.QtCore import QThread, Signal

from assistant.core import routines
from assistant.core.config import Config
from assistant.core.schedules import describe_when, load_tasks
from assistant.skills import _schedules, _system, _windows

log = logging.getLogger("visionx")


def open_apps() -> list[tuple[str, int]]:
    """(app name, its front window), without VisionX itself."""
    ours, seen = _windows.own_pids(), {}
    for w in _windows.list_windows():
        if w.pid not in ours:
            seen.setdefault(w.app, w.hwnd)
    return list(seen.items())


def coming_up(config: Config, now: datetime | None = None) -> list[tuple[str, str]]:
    """(when, what) of reminders and scheduled tasks, soonest time of day first."""
    now, rows = now or datetime.now(), []
    for t in load_tasks(_schedules.schedules_path(config)):
        if t.repeat == "once" and f"{t.date} {t.time}" < now.strftime("%Y-%m-%d %H:%M"):
            continue
        what = str(t.params.get("text") or t.description.partition(": ")[2] or t.skill.replace("_", " "))
        rows.append((t.repeat != "once", t.date or "", t.time, describe_when(t, now), what))
    todo = [(t.when(now.date()).capitalize() or "To do", t.text) for t in config.todo.open()]
    return todo[:3] + [(when, what) for *_, when, what in sorted(rows)] + todo[3:]


def read(config: Config) -> dict[str, Any]:
    news: dict[str, Any] = {}
    for name, get in (("cpu", _system.cpu_percent), ("memory", _system.memory), ("disk", disk), ("battery", _system.battery),
                      ("apps", open_apps), ("tasks", lambda: coming_up(config)),
                      ("routines", lambda: list(routines.load(routines.path_for(config))))):
        try:
            news[name] = get()
        except Exception:                              # one missing reading must not hide the others
            news[name] = None
    return news


def disk() -> tuple[int, int]:
    """(percent used, GB free) of the Windows disk."""
    import os
    import shutil
    usage = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
    return round(100 * usage.used / usage.total), usage.free // 2 ** 30


class Vitals(QThread):
    news = Signal(dict)
    EVERY = 2.5                                        # seconds, while the window is open

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self._jobs: queue.Queue = queue.Queue()
        self.watching = False

    def run(self) -> None:
        while True:
            try:
                job = self._jobs.get(timeout=self.EVERY if self.watching else None)
            except queue.Empty:
                job = "look"
            if job is None:
                return
            if isinstance(job, int):
                self._focus(job)
            elif self.watching:
                self.news.emit(read(self.config))

    def _focus(self, hwnd: int) -> None:
        try:
            window = next((w for w in _windows.list_windows() if w.hwnd == hwnd), None)
            if window:
                _windows.focus(window)
        except Exception:
            log.warning("could not bring a window forward")

    def watch(self, on: bool) -> None:
        self.watching = on
        self._jobs.put("look")

    def focus(self, hwnd: int) -> None:
        self._jobs.put(hwnd)

    def stop(self) -> None:
        self._jobs.put(None)
        self.wait(3000)
