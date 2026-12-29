"""Sort the loose files of a folder into subfolders by type (asks first; "undo" puts them back)."""
from __future__ import annotations

import shutil
from pathlib import Path

from assistant.core import files
from assistant.core.undo import history
from assistant.skills.base import Result, Skill

GROUPS = {"Images": files.KINDS["image"], "Videos": files.KINDS["video"], "Audio": files.KINDS["audio"],
          "Documents": files.KINDS["document"] + files.KINDS["spreadsheet"] + files.KINDS["presentation"],
          "Archives": files.KINDS["archive"], "Installers": (".exe", ".msi", ".msix")}


def _group(path: Path) -> str | None:
    """None = leave it (shortcuts, unfinished downloads, unknown types)."""
    return next((g for g, endings in GROUPS.items() if path.suffix.lower() in endings), None)


class TidyFolder(Skill):
    name = "tidy_folder"
    description = "Tidy a messy folder (saaf / organize karo) by sorting its loose files into subfolders by type."
    parameters = {"type": "object",
                  "properties": {"folder": {"type": "string", "description": "e.g. 'downloads' or 'desktop'."}},
                  "required": ["folder"]}
    risk = "confirm"

    def _plan(self, folder: str) -> tuple[Path | None, list[Path], str | None]:
        place, question = files.find_folder(self.config, folder)
        if place is None:
            return None, [], question
        if (place / ".git").exists():
            return None, [], f"{place.name} is a code project, so I won't move its files."
        loose = [i.path for i in files.scan(place, depth=1) if not i.is_dir and _group(i.path)]
        return place, loose, None if loose else f"{place.name} is already tidy."

    def check(self, folder: str = "", **_) -> str | None:
        return self._plan(folder)[2]

    def confirm_prompt(self, folder: str = "", **_) -> str:
        place, loose, question = self._plan(folder)
        if question or place is None:
            return question or ""
        groups = list(dict.fromkeys(sorted(_group(p) or "" for p in loose)))
        return f"Sort {len(loose)} loose files in {place.name} into folders by type ({', '.join(groups)})?"

    def describe(self, folder: str = "", **_) -> str:
        return f"tidy the {folder} folder"

    def run(self, folder: str = "", **_) -> Result:
        place, loose, question = self._plan(folder)
        if question or place is None:
            return Result(False, question or "I can't find that folder.")
        moved: list[tuple[Path, Path]] = []
        made: list[Path] = []
        for path in loose:
            target_dir = place / (_group(path) or "")
            try:
                if not target_dir.exists():
                    target_dir.mkdir()
                    made.append(target_dir)
                target = files.free_name(target_dir / path.name)
                shutil.move(str(path), str(target))
                moved.append((path, target))
            except (OSError, shutil.Error):
                continue                                  # open in another program: leave it where it is

        def put_back() -> bool:
            ok = True
            for before, now in moved:
                if now.exists() and not before.exists():
                    shutil.move(str(now), str(before))
                else:
                    ok = False
            for d in made:
                if d.exists() and not any(d.iterdir()):
                    d.rmdir()
            return ok

        if moved:
            history.add(f"tidying {place.name}", put_back)
        left = f", but {len(loose) - len(moved)} were in use" if len(moved) < len(loose) else ""
        return Result(bool(moved), f"Sorted {len(moved)} files in {place.name}{left}.")
