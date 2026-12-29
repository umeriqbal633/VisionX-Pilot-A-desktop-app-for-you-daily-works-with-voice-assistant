"""Arrange an app's open windows: minimize, maximize, snap, bring to front, move to another screen."""
from __future__ import annotations

from assistant.core.matching import join_or
from assistant.core.undo import history
from assistant.skills import _windows
from assistant.skills.base import Ask, Result, Skill

DONE = {"minimize": "Minimized {}.", "maximize": "Maximized {}.", "restore": "Restored {}.",
        "focus": "{} is in front.", "snap_left": "{} is on the left half.",
        "snap_right": "{} is on the right half.", "next_monitor": "Moved {} to the next screen."}


class WindowControl(Skill):
    name = "window_control"
    description = (
        "Arrange open windows: minimize, maximize, restore, bring to front (focus), snap to the left or "
        "right half, move to the next monitor, minimize everything, or list what is open. "
        "Not for closing (close_app) or starting an app (open_app)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": [*DONE, "minimize_all", "list"]},
            "app": {"type": ["string", "null"],
                    "description": "App name in English; leave empty for the window in front ('this', 'yeh')."},
        },
        "required": ["action"],
    }

    def _targets(self, app: str | None) -> tuple[list[_windows.Window], str | Ask | None]:
        if app:
            return _windows.find(app, _windows.list_windows(), self.config.apps)
        front = _windows.front_window()
        return ([front], None) if front else ([], "I can't see a window in front, so which app do you mean?")

    def check(self, action: str = "", app: str | None = None, **_) -> str | Ask | None:
        return None if action in ("list", "minimize_all") else self._targets(app)[1]

    def describe(self, action: str = "", app: str | None = None, **_) -> str:
        return f"{action.replace('_', ' ')} {app or 'windows'}"

    def run(self, action: str = "", app: str | None = None, **_) -> Result:
        if action == "list":
            names = _windows.app_names(_windows.list_windows())
            return Result(True, f"Open now: {', '.join(names)}." if names else "No windows are open.")
        if action == "minimize_all":
            own = _windows.own_pids()
            targets = [w for w in _windows.list_windows() if w.pid not in own and not _windows.is_minimized(w)]
            question, label = None if targets else "No other windows are open.", "everything"
            step, done = "minimize", "Minimized everything."
        elif action in DONE:
            targets, question = self._targets(app)
            step, label = action, targets[0].app if targets else ""
            done = DONE[action].format(label)
        else:
            return Result(False, "I can't do that with a window.")
        if question:
            return Result(False, getattr(question, "text", question))
        if step == "next_monitor" and _windows.monitor_count() < 2:
            return Result(False, "Only one screen is connected.")
        if step not in ("minimize", "restore"):
            targets = targets[:1]                      # one window fits a half screen or the front

        act = {"minimize": _windows.minimize, "maximize": _windows.maximize, "restore": _windows.restore,
               "focus": _windows.focus, "snap_left": lambda w: _windows.snap(w, "left"),
               "snap_right": lambda w: _windows.snap(w, "right"), "next_monitor": _windows.next_monitor}[step]
        before = [(w, _windows.placement(w)) for w in targets]
        failed = [w for w in targets if not act(w)]
        if step != "focus" and len(failed) < len(targets):
            history.add(f"moving {label}", lambda: all([_windows.put_back(w, p) for w, p in before]))
        if failed:
            return Result(False, f"Windows didn't let me {step.replace('_', ' ')} "
                                 f"{join_or(_windows.app_names(failed))}.")
        return Result(True, done)
