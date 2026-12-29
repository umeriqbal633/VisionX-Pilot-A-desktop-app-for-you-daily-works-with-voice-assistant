"""Remembers how to reverse the last few changes VisionX made while it is running.

Skills call `history.add("the volume change", restore)` after a change that worked. A change
that can't be reversed is added with no restore function, so "undo" says so instead of quietly
reversing something older.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Change:
    what: str                                  # e.g. "the volume change"
    restore: Callable[[], bool | None] | None  # False or an exception = it didn't work


class History:
    def __init__(self, limit: int = 20) -> None:
        self._changes: deque[Change] = deque(maxlen=limit)

    def add(self, what: str, restore: Callable[[], bool | None] | None = None) -> None:
        self._changes.append(Change(what, restore))

    def pop(self) -> Change | None:
        return self._changes.pop() if self._changes else None

    def clear(self) -> None:
        self._changes.clear()


history = History()
