"""The only way VisionX touches the user's files: inside the approved folders from settings.yaml.

Hidden and dot files (such as .env), program folders and VisionX's own folder are never listed,
so no skill can open, move, delete or read them. Links that lead out of a folder are skipped.
"""
from __future__ import annotations

import os
import re
import stat
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from assistant.core.config import PROJECT_DIR, Config
from assistant.core.matching import join_or, normalize, similarity

KINDS: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "document": (".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".md"),
    "spreadsheet": (".xlsx", ".xls", ".csv", ".ods"),
    "presentation": (".pptx", ".ppt", ".odp"),
    "image": (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".heic", ".tif", ".tiff"),
    "video": (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".m4v"),
    "audio": (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus"),
    "archive": (".zip", ".rar", ".7z"),
}
KNOWN = {"desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
         "downloads": "{374DE290-123F-4565-9164-39C4925E467B}", "pictures": "{33E28130-4E1E-4676-835A-98395C3BC3BB}",
         "music": "{4BD8D571-6D19-48D3-BE97-422220080E43}", "videos": "{18989B1D-99B5-455B-841C-AB7C74E4DDFC}"}
DEFAULT_FOLDERS = ["Desktop", "Documents", "Downloads", "Pictures"]
_SKIP = {"node_modules", "__pycache__", "venv", "site-packages", "appdata", "$recycle.bin"}
MAX_DEPTH, MAX_SECONDS = 6, 2.5

# What a skill needs to know to pick a file; shared so the brain learns one shape.
FILE_PARAMS: dict[str, Any] = {
    "name": {"type": ["string", "null"], "description": "Words from the file name; empty for the file just found ('it')."},
    "kind": {"type": ["string", "null"], "enum": [*KINDS, "folder", None]},
    "when": {"type": ["string", "null"], "enum": ["today", "yesterday", "week", "month", None],
             "description": "When it was downloaded or changed."},
    "folder": {"type": ["string", "null"], "description": "Where to look, e.g. 'downloads'."},
    "newest": {"type": ["boolean", "null"], "description": "True for the latest matching one."},
}


@dataclass(frozen=True)
class Item:
    path: Path
    is_dir: bool
    changed: float
    size: int

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def where(self) -> str:
        return self.path.parent.name


class _Last:
    path: Path | None = None          # the file last found or used, for "open it"
    given: Path | None = None         # dropped on the window: may be read even outside the folders, never changed


last = _Last()


def _known_folder(name: str) -> Path | None:
    """The real place of Desktop etc., also when OneDrive has moved it."""
    try:
        from win32com.shell import shell
        return Path(shell.SHGetKnownFolderPath(KNOWN[name.lower()], 0, None))
    except Exception:
        return None


def roots(config: Config) -> dict[str, Path]:
    """Approved folders: {'Downloads': path}. Entries are known names or full paths."""
    found: dict[str, Path] = {}
    for entry in config.settings.get("files", {}).get("folders") or DEFAULT_FOLDERS:
        path = _known_folder(entry) if str(entry).lower() in KNOWN else Path(str(entry))
        if path and path.is_absolute() and path.is_dir():
            found[path.name] = path.resolve()
    return found


def _visible(name: str, attributes: int) -> bool:
    return not (name.startswith((".", "~$")) or name.lower() in _SKIP or name.lower() in ("desktop.ini", "thumbs.db")
                or attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM))


def allowed(config: Config, path: Path) -> bool:
    """Inside an approved folder (not the folder itself), and not hidden or VisionX's own."""
    try:
        real = path.resolve()
        if real == PROJECT_DIR or PROJECT_DIR in real.parents or real in PROJECT_DIR.parents:
            return False
        for root in roots(config).values():
            if root in real.parents:
                parts = [real, *[p for p in real.parents if root in p.parents]]
                return all(_visible(p.name, p.stat().st_file_attributes if p.exists() else 0) for p in parts)
    except OSError:
        pass
    return False


def scan(start: Path, depth: int = MAX_DEPTH, seconds: float = MAX_SECONDS) -> Iterator[Item]:
    """Files and folders below `start`, nearest first, for at most `seconds`."""
    end = time.monotonic() + seconds
    level = [start]
    for _ in range(depth):
        below: list[Path] = []
        for folder in level:
            if time.monotonic() > end:
                return
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            for e in entries:
                try:
                    info = e.stat(follow_symlinks=False)
                    if (not _visible(e.name, info.st_file_attributes) or e.is_symlink() or e.is_junction()
                            or Path(e.path) == PROJECT_DIR):
                        continue
                    is_dir = e.is_dir()
                    yield Item(Path(e.path), is_dir, max(info.st_mtime, info.st_ctime), info.st_size)
                    # A code project's insides are noise (and may hold secrets): list it, don't enter it.
                    if is_dir and not os.path.isdir(os.path.join(e.path, ".git")):
                        below.append(Path(e.path))
                except OSError:
                    continue
        level = below


def _words(text: str) -> str:
    return normalize(re.sub(r"[_\-.]+", " ", text))


def _since(when: str | None, today: date) -> tuple[float, float]:
    start = {"today": today, "yesterday": today - timedelta(days=1), "week": today - timedelta(days=7),
             "month": today - timedelta(days=31)}.get(when or "")
    if start is None:
        return 0.0, float("inf")
    stop = datetime.combine(today, datetime.min.time()).timestamp() if when == "yesterday" else float("inf")
    return datetime.combine(start, datetime.min.time()).timestamp(), stop


def find_folder(config: Config, spoken: str) -> tuple[Path | None, str | None]:
    """An approved folder, or a folder inside one: (path, None) or (None, question)."""
    wanted, known = _words(spoken), roots(config)
    for name, path in known.items():
        if _words(name) in (wanted, f"{wanted}s") or wanted == f"{_words(name)} folder":
            return path, None
    hits = [i for root in known.values() for i in scan(root, depth=4) if i.is_dir and _words(i.name) == wanted]
    if len(hits) == 1:
        return hits[0].path, None
    if hits:
        return None, f"Which {hits[0].name} folder: the one in {join_or(list(dict.fromkeys(h.where for h in hits))[:4])}?"
    return None, f"I can't find a folder called {spoken} in {join_or(list(known)) if known else 'your approved folders'}."


def find(config: Config, name: str | None = None, kind: str | None = None, when: str | None = None,
         folder: str | None = None, **_: Any) -> tuple[list[Item], bool, str | None]:
    """(matches best first, sure, question). sure=False: only similar names were found."""
    places = list(roots(config).values())
    if folder:
        place, question = find_folder(config, folder)
        if place is None:
            return [], False, question
        places = [place]
    start, stop = _since(when, date.today())
    endings = KINDS.get(kind or "")
    pool = {i.path: i for p in places for i in scan(p)
            if start <= i.changed < stop and (kind is None or (i.is_dir if kind == "folder" else not i.is_dir))
            and (endings is None or i.path.suffix.lower() in endings)}
    items = sorted(pool.values(), key=lambda i: -i.changed)
    wanted = _words(name or "")
    if not wanted:
        return ([i for i in items if kind == "folder" or not i.is_dir], True, None)

    def rank(i: Item) -> int | None:
        full, stem = _words(i.name), _words(i.path.stem)
        if wanted in (full, stem):
            return 0
        return 1 if set(wanted.split()) <= set(full.split()) else 2 if wanted.replace(" ", "") in full.replace(" ", "") else None

    ranked = [(r, i) for i in items if (r := rank(i)) is not None]
    if ranked:
        best = min(r for r, _ in ranked)
        return [i for r, i in ranked if r == best], True, None
    close = sorted(((similarity(wanted, _words(i.path.stem)), i) for i in items[:1500]), key=lambda x: -x[0])
    return [i for s, i in close if s >= 0.75], False, None


def pick(config: Config, name: str | None = None, kind: str | None = None, when: str | None = None,
         folder: str | None = None, newest: bool | None = None, **_: Any) -> tuple[Item | None, str | None]:
    """Exactly one file or folder, or a question. Never guesses between several."""
    if not any((name, kind, when, folder, newest)):
        if last.path and last.path.exists() and allowed(config, last.path):
            info = last.path.stat()
            return Item(last.path, last.path.is_dir(), info.st_mtime, info.st_size), None
        return None, "Which file do you mean?"
    items, sure, question = find(config, name, kind, when, folder)
    if question:
        return None, question
    if not items:
        return None, f"I can't find {describe(name, kind, when, folder)}."
    if sure and (len(items) == 1 or newest):
        return items[0], None
    names = [f"{i.name} in {i.where}" for i in items[:3]]
    if len(items) == 1:
        return None, f"Did you mean {names[0]}?"
    more = f" (and {len(items) - 3} more)" if len(items) > 3 else ""
    return None, f"Which one do you mean: {join_or(names)}{more}?"


def describe(name: str | None = None, kind: str | None = None, when: str | None = None, folder: str | None = None, **_: Any) -> str:
    text = f"a {kind or 'file'}" + (f" called {name}" if name else "")
    text += {"today": " from today", "yesterday": " from yesterday", "week": " from this week", "month": " from this month"}.get(when or "", "")
    return text + (f" in {folder}" if folder else "")


def free_name(path: Path) -> Path:
    """`path`, or 'name (2).ext' etc. if it is taken. Nothing is ever overwritten."""
    n, candidate = 2, path
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


def clean_name(text: str) -> str:
    """A legal Windows file name, or ''."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text or "")
    name = re.sub(r"\s+", " ", name).strip(" .")[:120]
    return "" if re.fullmatch(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name, re.I) else name


def recycle(path: Path) -> bool:
    """Move to the Recycle Bin. If the bin can't take it, Windows itself warns before losing it."""
    from win32com.shell import shell
    code, stopped = shell.SHFileOperation((0, 3, str(path), None, 0x40 | 0x10 | 0x4 | 0x4000, None, None))
    return code == 0 and not stopped and not path.exists()
