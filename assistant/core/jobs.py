"""Longer work that goes on beside the conversation. VisionX says when it is finished.

Without the app (typed mode, scheduled tasks) nobody could be told later, so the work is simply done at once."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger("visionx")
MOST = 3                                          # at the same time


class Stopped(Exception):
    """The user no longer wants it."""


@dataclass
class Job:
    title: str                                    # e.g. "the calculator"
    began: float = field(default_factory=time.monotonic)
    stopped: threading.Event = field(default_factory=threading.Event)

    def go_on(self) -> None:
        """Work calls this before anything that lasts: it ends here if the user has stopped it."""
        if self.stopped.is_set():
            raise Stopped


class Jobs:
    def __init__(self) -> None:
        self.tell: Callable[[str], None] | None = None      # set by the app: says it when nothing else is being said
        self._lock = threading.Lock()
        self._running: list[Job] = []

    def running(self) -> list[Job]:
        with self._lock:
            return list(self._running)

    def run(self, title: str, work: Callable[[Job], str], meanwhile: str) -> str:
        """Start `work` and return `meanwhile`; or, without the app, do it now and return its answer."""
        job, tell = Job(title), self.tell
        if tell is None:
            return work(job)
        with self._lock:
            if len(self._running) >= MOST:
                return "I'm already busy with three things, so please ask me again when one is finished."
            self._running.append(job)

        def go() -> None:
            try:
                answer = work(job)
            except Stopped:
                answer = ""
            except Exception:
                log.exception("background work failed")
                answer = f"Something went wrong with {title}, so it isn't finished."
            finally:
                with self._lock:
                    self._running.remove(job)
            if answer and not job.stopped.is_set():
                tell(answer)
        threading.Thread(target=go, daemon=True, name="job").start()
        return meanwhile

    def stop_all(self) -> int:
        jobs = self.running()
        for job in jobs:
            job.stopped.set()
        return len(jobs)


jobs = Jobs()
