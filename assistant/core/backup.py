"""Ask the main service; if it fails or is slow, ask the backup too and take the first good answer."""
from __future__ import annotations

import queue
import threading
from typing import Any, Callable


def first_answer(main: Callable[[], Any], backup: Callable[[], Any], patience: float,
                 failure: type[Exception]) -> tuple[Any, bool]:
    """(answer, came from the backup). Raises the main service's error if neither answers.
    Exceptions that aren't a `failure` (or are marked `final`, such as a refusal) are raised at once."""
    results: queue.Queue = queue.Queue()

    def start(work: Callable[[], Any], is_backup: bool) -> None:
        def run() -> None:
            try:
                results.put((is_backup, work(), None))
            except Exception as e:
                results.put((is_backup, None, e))
        threading.Thread(target=run, daemon=True).start()

    start(main, False)
    errors: dict[bool, Exception] = {}
    backup_started = False
    while True:
        try:
            is_backup, answer, error = results.get(timeout=None if backup_started else patience)
        except queue.Empty:                       # slow: don't wait any longer for it alone
            start(backup, True)
            backup_started = True
            continue
        if error is None:
            return answer, is_backup
        if not isinstance(error, failure) or getattr(error, "final", False):
            raise error
        errors[is_backup] = error
        if len(errors) == 2:
            raise errors[False]
        if not backup_started:
            start(backup, True)
            backup_started = True
