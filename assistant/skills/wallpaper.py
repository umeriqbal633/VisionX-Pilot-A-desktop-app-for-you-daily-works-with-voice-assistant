"""Set a picture from the approved folders as the desktop wallpaper."""
from __future__ import annotations

import ctypes
from typing import Any

from assistant.core import files
from assistant.core.undo import history
from assistant.skills.base import Result, Skill

WORKS = {".jpg", ".jpeg", ".png", ".bmp"}


def _current() -> str:
    buffer = ctypes.create_unicode_buffer(1024)
    ctypes.windll.user32.SystemParametersInfoW(0x73, 1024, buffer, 0)
    return buffer.value


def _set(path: str) -> bool:
    return bool(ctypes.windll.user32.SystemParametersInfoW(0x14, 0, path, 3))


class Wallpaper(Skill):
    name = "wallpaper"
    description = "Set one of the user's own pictures as the desktop wallpaper."
    parameters = {"type": "object", "properties": {k: v for k, v in files.FILE_PARAMS.items() if k != "kind"}}

    def _pick(self, which: dict[str, Any]) -> tuple[files.Item | None, str | None]:
        which = {**which, "kind": "image"} if any(which.values()) else {}
        item, question = files.pick(self.config, **which)
        if item and item.path.suffix.lower() not in WORKS:
            return None, f"{item.name} can't be a wallpaper, so which JPG or PNG picture should I use?"
        return item, question

    def check(self, **which: Any) -> str | None:
        return self._pick(which)[1]

    def describe(self, **which: Any) -> str:
        return f"set {files.describe(**{**which, 'kind': 'image'})} as the wallpaper"

    def run(self, **which: Any) -> Result:
        item, question = self._pick(which)
        if item is None:
            return Result(False, question or "Which picture should I use?")
        before = _current()
        if not _set(str(item.path)):
            return Result(False, "Windows didn't accept that picture.")
        files.last.path = item.path
        history.add("the wallpaper change", lambda: _set(before))
        return Result(True, f"{item.name} is your wallpaper now.")
