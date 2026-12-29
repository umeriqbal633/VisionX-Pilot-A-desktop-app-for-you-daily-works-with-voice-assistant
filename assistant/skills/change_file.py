"""Move, copy or rename one file, or make a folder. Nothing is overwritten; "undo" reverses it."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from assistant.core import files
from assistant.core.undo import history
from assistant.skills.base import Result, Skill


def _move_back(now: Path, before: Path) -> bool:
    if not now.exists() or before.exists():
        return False
    shutil.move(str(now), str(before))
    return True


class ChangeFile(Skill):
    name = "change_file"
    description = "Move, copy or rename one file or folder, or make a new folder."
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["move", "copy", "rename", "new_folder"]},
            **files.FILE_PARAMS,
            "to_folder": {"type": ["string", "null"], "description": "Move/copy: where to. New folder: where to make it."},
            "new_name": {"type": ["string", "null"], "description": "For rename and new_folder."},
        },
        "required": ["action"],
    }

    def _plan(self, action: str = "", to_folder: str | None = None, new_name: str | None = None,
              **which: Any) -> tuple[files.Item | None, Path | None, str | None]:
        """(what, where to, question)."""
        if action == "new_folder":
            name = files.clean_name(new_name or which.get("name") or "")
            if not name:
                return None, None, "What should the new folder be called?"
            parent, question = files.find_folder(self.config, to_folder or which.get("folder") or "desktop")
            if parent and (parent / name).exists():
                return None, None, f"There is already a {name} in {parent.name}."
            return None, parent / name if parent else None, question
        if action not in ("move", "copy", "rename"):
            return None, None, "Should I move, copy or rename it?"
        item, question = files.pick(self.config, **which)
        if item is None:
            return None, None, question
        if action == "rename":
            name = files.clean_name(new_name or "")
            if not name:
                return None, None, f"What should I call {item.name}?"
            if not item.is_dir:                                # the ending decides what opens it: keep it
                name = name.removesuffix(item.path.suffix) + item.path.suffix
            target = item.path.with_name(name)
            if target.exists() and target != item.path and name.lower() != item.name.lower():
                return None, None, f"There is already a {name} there, so which other name should I use?"
            return item, target, None
        if not to_folder:
            return None, None, f"Which folder should {item.name} go to?"
        folder, question = files.find_folder(self.config, to_folder)
        if folder is None:
            return None, None, question
        if item.is_dir and (folder == item.path or item.path in folder.parents):
            return None, None, "I can't put a folder inside itself."
        if action == "move" and folder == item.path.parent:
            return None, None, f"{item.name} is already in {folder.name}."
        return item, files.free_name(folder / item.name), None

    def check(self, **params: Any) -> str | None:
        return self._plan(**params)[2]

    def describe(self, action: str = "", to_folder: str | None = None, new_name: str | None = None, **which) -> str:
        end = f" to {to_folder or new_name}" if to_folder or new_name else ""
        return f"{action.replace('_', ' ')} {files.describe(**which)}{end}"

    def run(self, action: str = "", **params: Any) -> Result:
        item, target, question = self._plan(action=action, **params)
        if target is None or not files.allowed(self.config, target) or (item and not files.allowed(self.config, item.path)):
            return Result(False, question or "I can't change that one: it's outside your approved folders, or it holds VisionX itself.")
        try:
            if item is None:
                target.mkdir()
                history.add(f"making {target.name}", lambda: target.rmdir())      # only while it is empty
                return Result(True, f"Made a folder called {target.name} in {target.parent.name}.")
            before = item.path
            if action == "copy":
                (shutil.copytree if item.is_dir else shutil.copy2)(before, target)
                history.add(f"copying {item.name}", lambda: files.recycle(target))
            else:
                shutil.move(str(before), str(target))
                history.add(f"{'renaming' if action == 'rename' else 'moving'} {item.name}",
                            lambda: _move_back(target, before))
        except (OSError, shutil.Error):
            return Result(False, f"I couldn't {action.replace('_', ' ')} that; it may be open in another program.")
        files.last.path = target
        if action == "rename":
            return Result(True, f"Renamed it to {target.name}.")
        note = f" as {target.name}, because that name was taken" if target.name != item.name else ""
        return Result(True, f"{'Copied' if action == 'copy' else 'Moved'} {item.name} to {target.parent.name}{note}.")
