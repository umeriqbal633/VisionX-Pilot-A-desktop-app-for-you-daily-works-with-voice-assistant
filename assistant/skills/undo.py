"""Reverse the last change VisionX made to the PC."""
from __future__ import annotations

from assistant.core.undo import history
from assistant.skills.base import Result, Skill


class Undo(Skill):
    name = "undo"
    description = "Reverse the last thing you changed on the PC (undo / wapas karo / pehle jaisa karo)."

    def describe(self, **_) -> str:
        return "undo the last change"

    def run(self, **_) -> Result:
        change = history.pop()
        if change is None:
            return Result(False, "There's nothing to undo.")
        if change.restore is None:
            return Result(False, f"I can't undo {change.what}.")
        try:
            worked = change.restore() is not False
        except Exception:
            worked = False
        return Result(worked, f"Undid {change.what}." if worked else f"I couldn't undo {change.what}.")
