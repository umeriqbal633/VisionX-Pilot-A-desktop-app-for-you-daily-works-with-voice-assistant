"""Move one file or folder to the Recycle Bin (always asks first)."""
from __future__ import annotations

import json
from typing import Any

from assistant.core import files
from assistant.core.undo import history
from assistant.skills.base import Result, Skill


class DeleteFile(Skill):
    name = "delete_file"
    description = "Delete one file or folder (it goes to the Recycle Bin)."
    parameters = {"type": "object", "properties": files.FILE_PARAMS}
    risk = "confirm"

    def __init__(self, config) -> None:
        super().__init__(config)
        self._plans: dict[str, files.Item] = {}       # the file that was read out is the one deleted

    @staticmethod
    def _key(which: dict[str, Any]) -> str:
        return json.dumps(which, sort_keys=True, default=str)

    def check(self, **which: Any) -> str | None:
        item, question = files.pick(self.config, **which)
        if item:
            self._plans[self._key(which)] = item
        return question

    def confirm_prompt(self, **which: Any) -> str:
        item = self._plans.get(self._key(which)) or files.pick(self.config, **which)[0]
        if item is None:
            return "Delete that file?"
        inside = sum(1 for i in files.scan(item.path) if not i.is_dir) if item.is_dir else 0
        extra = f" and the {inside} files I can see in it" if inside else ""
        return f"Delete {'the folder ' if item.is_dir else ''}{item.name}{extra} from {item.where}?"

    def describe(self, **which: Any) -> str:
        return f"delete {files.describe(**which)}"

    def run(self, **which: Any) -> Result:
        item, question = self._plans.pop(self._key(which), None), None
        if item is None:
            item, question = files.pick(self.config, **which)
        if item is None:
            return Result(False, question or "I can't find that file.")
        if not files.allowed(self.config, item.path) or not item.path.exists():
            return Result(False, f"{item.name} isn't there any more, so I deleted nothing.")
        try:
            gone = files.recycle(item.path)
        except Exception:
            gone = False
        if not gone:
            return Result(False, f"I couldn't delete {item.name}; it may be open in another program.")
        history.add(f"deleting {item.name}, but you can restore it from the Recycle Bin")
        return Result(True, f"{item.name} is in the Recycle Bin.")
