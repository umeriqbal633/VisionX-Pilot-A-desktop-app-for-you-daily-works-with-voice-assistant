"""Close an app's windows, or every app except some. Asks each window politely, as its X button
does, so unsaved work still gets its "Save?" question. Nothing is ever force-closed."""
from __future__ import annotations

import json
from typing import Any

from assistant.core.undo import history
from assistant.skills import _windows
from assistant.skills.base import Ask, Result, Skill


def _and(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class CloseApp(Skill):
    name = "close_app"
    description = ("Close / quit an open app (band karo), or close every app except some. "
                   "Give exactly one of the two parameters.")
    parameters = {
        "type": "object",
        "properties": {
            "app": {"type": ["string", "null"], "description": "The app to close, in English."},
            "all_except": {"type": ["array", "null"], "items": {"type": "string"},
                           "description": "Close everything but these apps; an empty list closes all."},
        },
    }
    risk = "confirm"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._plans: dict[str, list[_windows.Window]] = {}   # what was read out is what gets closed

    @staticmethod
    def _key(app: Any, all_except: Any) -> str:
        return json.dumps([app, all_except], ensure_ascii=False, default=str)

    def _find(self, app: str | None, all_except: list[str] | None) -> tuple[list[_windows.Window], str | Ask | None]:
        windows, own = _windows.list_windows(), _windows.own_pids()
        if app:
            found, question = _windows.find(app, windows, self.config.apps)
            if found and all(w.pid in own for w in found):
                return [], "That's the window I'm running in, so say 'exit' to close me."
            return [w for w in found if w.pid not in own], question
        if not isinstance(all_except, list):
            return [], "Which app should I close?"
        keep: set[int] = set()
        for name in all_except:
            found, question = _windows.find(name, windows, self.config.apps)
            if question:                                      # never close things on a misheard name
                return [], (f"{question.text[:-1]}, as the app to keep open?" if isinstance(question, Ask) else question)
            keep |= {w.hwnd for w in found}
        rest = [w for w in windows if w.pid not in own and w.hwnd not in keep]
        return rest, None if rest else "Nothing else is open."

    def check(self, app: str | None = None, all_except: list[str] | None = None, **_) -> str | Ask | None:
        windows, question = self._find(app, all_except)
        if windows:
            self._plans[self._key(app, all_except)] = windows
        return question

    def confirm_prompt(self, app: str | None = None, all_except: list[str] | None = None, **_) -> str:
        windows = self._plans.get(self._key(app, all_except)) or self._find(app, all_except)[0]
        extra = f" ({len(windows)} windows)" if app and len(windows) > 1 else ""
        return f"Close {_and(_windows.app_names(windows)) if windows else app}{extra}?"

    def describe(self, app: str | None = None, all_except: list[str] | None = None, **_) -> str:
        if app:
            return f"close {app}"
        return "close every app" + (f" except {_and(all_except)}" if all_except else "")

    def run(self, app: str | None = None, all_except: list[str] | None = None, **_) -> Result:
        windows, question = self._plans.pop(self._key(app, all_except), None), None
        if windows is None:                                   # a scheduled run: look at what is open now
            windows, question = self._find(app, all_except)
        if not windows:
            return Result(False, getattr(question, "text", question) or "There is nothing to close.")
        still = _windows.close(windows)
        closed = [n for n in _windows.app_names(windows) if n not in _windows.app_names(still)]
        if closed:
            history.add(f"closing {_and(closed)}")            # can't be undone; "undo" will say so
        if still:
            start = f"Closed {_and(closed)}, but " if closed else ""
            return Result(False, f"{start}{_and(_windows.app_names(still))} is still open, "
                                 "maybe asking about unsaved work.")
        return Result(True, f"Closed {_and(closed)}.")
