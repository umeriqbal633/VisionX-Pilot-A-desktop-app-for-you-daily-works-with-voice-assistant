"""Routines: one phrase that runs several commands, kept in config/routines.yaml (git-ignored).

Like scheduled tasks, a routine stores exact skill calls that were worked out and approved when
it was made. Running it needs no brain, so it starts at once and always does the same thing."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from assistant.core.config import CONFIG_DIR, Config
from assistant.core.matching import normalize, suggest

MAX_STEPS = 8
_AROUND = re.compile(r"^(?:run|start|do|play) (?:the |my )?|^(?:my|the) |(?: wala| wali)?(?: routine)?"
                     r"(?: chalao| chala do| shuru karo| start karo| run karo| karo)?$")


@dataclass
class Step:
    skill: str
    params: dict[str, Any] = field(default_factory=dict)
    text: str = ""                       # what it does, for the read-back


def path_for(config: Config) -> Path:
    custom = config.settings.get("routines", {}).get("file")
    return Path(custom) if custom else CONFIG_DIR / "routines.yaml"


def load(path: Path) -> dict[str, list[Step]]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return {str(name): [Step(str(s["skill"]), dict(s.get("params") or {}), str(s.get("text", ""))) for s in steps]
                for name, steps in (data.get("routines") or {}).items()}
    except (OSError, yaml.YAMLError, AttributeError, KeyError, TypeError, ValueError):
        return {}


def save(path: Path, routines: dict[str, list[Step]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = {"routines": {name: [asdict(s) for s in steps] for name, steps in routines.items()}}
    path.write_text("# VisionX routines (git-ignored). Change them by voice or typing.\n"
                    + yaml.safe_dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")


def core_name(text: str) -> str:
    """'run my good morning routine' / 'good morning routine chalao' -> 'good morning'."""
    words = normalize(text)
    for _ in range(2):
        words = _AROUND.sub("", words).strip()
    return words


def find(routines: dict[str, list[Step]], spoken: str) -> list[str]:
    wanted = core_name(spoken)
    exact = [n for n in routines if core_name(n) == wanted]
    return exact or (suggest(wanted, [(n, []) for n in routines]) if wanted else [])


def called_by(routines: dict[str, list[Step]], command: str) -> str | None:
    """The routine whose name is the whole command: then the brain isn't needed."""
    wanted = core_name(command)
    return next((n for n in routines if wanted and core_name(n) == wanted), None)
