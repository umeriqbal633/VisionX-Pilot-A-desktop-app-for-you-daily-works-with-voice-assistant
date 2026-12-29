"""Find a file in the approved folders, open it, or show it in its folder."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from assistant.core import files
from assistant.skills.base import Result, Skill

# Only documents and media open directly. Programs, scripts and shortcuts are shown, never started.
OPENS = {ending for endings in files.KINDS.values() for ending in endings}


def _open(path: Path) -> None:
    os.startfile(str(path))


def _show(path: Path) -> None:
    explorer = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "explorer.exe")
    subprocess.Popen(f'"{explorer}" /select,"{path}"')     # a file name can't contain a quote mark


class FindFile(Skill):
    name = "find_file"
    description = ("Find, open or show in its folder a file or folder on the PC, e.g. 'kal wali PDF dhoondo', "
                   "'resume kholo'. For questions about what a file says, use read_file.")
    parameters = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": ["find", "open", "show"]}, **files.FILE_PARAMS},
        "required": ["action"],
    }

    def check(self, action: str = "", **which) -> str | None:
        return None if action == "find" and any(which.values()) else files.pick(self.config, **which)[1]

    def describe(self, action: str = "", **which) -> str:
        return f"{action} {files.describe(**which)}"

    def run(self, action: str = "", **which) -> Result:
        if action == "find" and any(which.values()):
            items, sure, question = files.find(self.config, **which)
            if not items:
                return Result(False, question or f"I can't find {files.describe(**which)}.")
            files.last.path = items[0].path
            names = [f"{i.name} in {i.where}" for i in items[:3]]
            if len(items) == 1:
                return Result(True, f"{'Found' if sure else 'The closest I found is'} {names[0]}.")
            count = f"{len(items)} matches, newest first" if sure else "nothing exact, but these are close"
            return Result(True, f"I found {count}: {', '.join(names)}.")
        item, question = files.pick(self.config, **which)
        if item is None:
            return Result(False, question or "I can't find that file.")
        files.last.path = item.path
        try:
            if action == "open" and (item.is_dir or item.path.suffix.lower() in OPENS):
                _open(item.path)
                return Result(True, f"Opening {item.name}.")
            _show(item.path)
        except OSError:
            return Result(False, f"Windows couldn't open {item.name}.")
        why = ", because I don't start programs or scripts from your files" if action == "open" else ""
        return Result(True, f"Here is {item.name} in its folder{why}.")
