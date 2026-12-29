"""Volume (the PC's or one app's), brightness, media keys, dark mode and locking the screen."""
from __future__ import annotations

from typing import Any, Callable

from assistant.core.undo import history
from assistant.skills import _system, _windows
from assistant.skills.base import Ask, Result, Skill

STEP = 10
MEDIA = {"play_pause": "Play/pause pressed.", "next_track": "Next track.", "previous_track": "Previous track."}
LEVELS = ("volume_set", "volume_up", "volume_down", "brightness_set", "brightness_up", "brightness_down")


class SystemControl(Skill):
    name = "system_control"
    description = (
        "Change a PC setting: volume (awaz / sound) of the PC or of one app, mute, screen brightness, "
        "play/pause or skip media, dark mode, lock the screen."
    )
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": [*LEVELS, "mute", "unmute", *MEDIA,
                                                  "dark_mode_on", "dark_mode_off", "lock"]},
            "value": {"type": ["integer", "null"],
                      "description": "0-100 for *_set; for *_up / *_down only if the user says by how much."},
            "app": {"type": ["string", "null"], "description": "Volume of this app only, e.g. 'spotify'."},
        },
        "required": ["action"],
    }

    def _find_app(self, app: str) -> tuple[_windows.Window | None, Any]:
        windows, question = _windows.find(app, _windows.list_windows(), self.config.apps)
        return (windows[0] if windows else None), question

    def check(self, action: str = "", value: Any = None, app: str | None = None, **_) -> str | Ask | None:
        if action.endswith("_set") and _number(value) is None:
            return f"What {action.split('_')[0]} level should I set, from 0 to 100?"
        if app and action.startswith("volume"):
            return self._find_app(app)[1]
        return None

    def describe(self, action: str = "", value: Any = None, app: str | None = None, **_) -> str:
        words = action.replace("_", " ").replace(" set", "")
        amount = f" {'to' if action.endswith('_set') else 'by'} {value}%" if _number(value) is not None else ""
        return f"{words}{amount}" + (f" for {app}" if app else "")

    def run(self, action: str = "", value: Any = None, app: str | None = None, **_) -> Result:
        if action in LEVELS:
            return self._level(action, _number(value), app)
        if action in MEDIA:
            _system.press_media_key(action)
            return Result(True, MEDIA[action])
        if action in ("mute", "unmute"):
            before = _system.is_muted()
            _system.set_muted(action == "mute")
            history.add("the mute change", lambda: _system.set_muted(before))
            return Result(True, "Muted." if action == "mute" else "Sound is back on.")
        if action in ("dark_mode_on", "dark_mode_off"):
            old, light = _system.get_theme(), int(action == "dark_mode_off")
            _system.set_theme(light, light)
            history.add("the dark mode change", lambda: _system.set_theme(*old))
            return Result(True, f"Dark mode is {'off' if light else 'on'}.")
        if action == "lock":
            return Result(True, "Locking the screen.") if _system.lock() else Result(False, "Windows didn't lock the screen.")
        return Result(False, "I don't know that setting.")

    def _level(self, action: str, value: int | None, app: str | None) -> Result:
        kind, how = action.rsplit("_", 1)
        read: Callable[[], int | None]
        if kind == "brightness":
            read, write, label = _system.get_brightness, _system.set_brightness, "Brightness"
            problem = "Windows can't change this screen's brightness."
        elif app:
            window, question = self._find_app(app)
            if window is None:
                return Result(False, getattr(question, "text", question))
            read = lambda: _system.get_app_volume(window.exe)
            write = lambda level: _system.set_app_volume(window.exe, level)
            label, problem = f"{window.app} volume", f"{window.app} isn't playing any sound right now."
        else:
            read, write, label = _system.get_volume, _system.set_volume, "Volume"
            problem = "I couldn't read the volume."
        before = read()
        if before is None:
            return Result(False, problem)
        step = STEP if value is None else value
        wanted = {"set": step, "up": before + step, "down": before - step}[how]
        write(max(0, min(100, wanted)))
        history.add(f"the {label if app else label.lower()} change", lambda: write(before))
        note = ", but the sound is muted" if kind == "volume" and not app and _system.is_muted() else ""
        return Result(True, f"{label} is now {read()}%{note}.")


def _number(value: Any) -> int | None:
    try:
        return max(0, min(100, int(float(str(value).strip().rstrip("%")))))
    except (TypeError, ValueError, OverflowError):
        return None
