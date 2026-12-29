"""The user's Steam and Epic games: list, start, and help to update them. Read from the launchers' own files; both launchers
update by themselves, so VisionX says which games wait for one and opens the right page."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from assistant.core.installed_apps import best_names
from assistant.core.matching import join_or
from assistant.core.schedules import join_and
from assistant.skills.base import Ask, Result, Skill

UPDATE_NEEDED = 2                                            # a bit in Steam's StateFlags
NOT_GAMES = re.compile(r"redistributable|steamworks|proton|runtime|unreal engine", re.I)


@dataclass(frozen=True)
class Game:
    name: str
    store: str                                               # "Steam" or "Epic"
    start: str                                               # the launcher's own link
    waiting: bool = False                                    # needs an update


def _steam_folder() -> Path | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def _values(text: str) -> dict[str, str]:
    """The simple "name" "value" pairs of a Steam file (the first of each name)."""
    out: dict[str, str] = {}
    for name, value in re.findall(r'"([^"]+)"\s+"((?:[^"\\]|\\.)*)"', text):
        out.setdefault(name.lower(), value.replace("\\\\", "\\"))
    return out


def steam_games(folder: Path | None) -> list[Game]:
    if folder is None:
        return []
    try:
        listed = (folder / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        listed = ""
    places = {folder, *(Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', listed))}
    games: dict[str, Game] = {}
    for place in places:
        for file in (place / "steamapps").glob("appmanifest_*.acf"):
            try:
                v = _values(file.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            number, name = v.get("appid", ""), v.get("name", "")
            if number.isdigit() and name and not NOT_GAMES.search(name):
                flags = int(v["stateflags"]) if v.get("stateflags", "").isdigit() else 4
                games[number] = Game(name, "Steam", f"steam://rungameid/{number}", bool(flags & UPDATE_NEEDED))
    return list(games.values())


def epic_games(folder: Path | None = None) -> list[Game]:
    folder = folder or Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    games = []
    for file in folder.glob("*.item"):
        try:
            v = json.loads(file.read_text(encoding="utf-8"))
            name, app = str(v["DisplayName"]), str(v["AppName"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if re.fullmatch(r"[\w.-]+", app) and not NOT_GAMES.search(name):
            games.append(Game(name, "Epic", f"com.epicgames.launcher://apps/{app}?action=launch&silent=true", bool(v.get("bNeedsUpdate"))))
    return games


def installed() -> list[Game]:
    return sorted([*steam_games(_steam_folder()), *epic_games()], key=lambda g: g.name.lower())


def _open(link: str) -> None:
    os.startfile(link)                                       # type: ignore[attr-defined]


class Games(Skill):
    name = "games"
    description = "The user's Steam and Epic games: list them, play one, or update them ('meri games batao', 'GTA chalao', 'games update karo')."
    parameters = {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["list", "play", "update"]},
        "name": {"type": ["string", "null"], "description": "play: the game's name."}}, "required": ["action"]}

    def _find(self, name: str | None) -> tuple[Game | None, str | Ask | None]:
        games = installed()
        if not games:
            return None, "I can't find any Steam or Epic games on this PC."
        names, sure = best_names(name or "", [g.name for g in games])
        if sure:
            return next(g for g in games if g.name == names[0]), None
        if len(names) == 1:
            return None, Ask(f"Did you mean {names[0]}?", {"name": names[0]})
        return None, f"Which game: {join_or(names[:4])}?" if names else f"I can't find a game called {name}." if name else "Which game?"

    def check(self, action: str = "list", name: str | None = None, **_: Any) -> str | Ask | None:
        return self._find(name)[1] if action == "play" else None

    def describe(self, action: str = "list", name: str | None = None, **_: Any) -> str:
        return f"{action} {name or 'games'}"

    def run(self, action: str = "list", name: str | None = None, **_: Any) -> Result:
        games = installed()
        if not games:
            return Result(True, "I can't find any Steam or Epic games on this PC.")
        if action == "play":
            game, question = self._find(name)
            if game is None:
                return Result(False, question.text if isinstance(question, Ask) else str(question))
            _open(game.start)
            return Result(True, f"Starting {game.name}.")
        waiting = [g.name for g in games if g.waiting]
        if action == "update":
            stores = sorted({g.store for g in games if g.waiting or not waiting})
            for store in stores:
                _open("steam://open/downloads" if store == "Steam" else "com.epicgames.launcher://library")
            what = f"{join_and(waiting[:5])} {'needs' if len(waiting) == 1 else 'need'} an update." if waiting else "No game is marked as needing an update."
            return Result(True, f"{what} I've opened {join_and(stores)}, which downloads updates there.")
        more = f" and {len(games) - 10} more" if len(games) > 10 else ""
        return Result(True, f"You have {len(games)} {'game' if len(games) == 1 else 'games'}: {', '.join(g.name for g in games[:10])}{more}."
                      + (f" {join_and(waiting[:5])} {'waits' if len(waiting) == 1 else 'wait'} for an update." if waiting else ""))
