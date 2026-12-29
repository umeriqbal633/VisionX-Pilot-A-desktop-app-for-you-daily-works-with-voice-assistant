"""Loads YAML config files and secrets.

Secrets are read from .env with dotenv_values(), which returns a dict and does NOT
copy anything into os.environ. That keeps VisionX's key out of the environment
that child processes (like Claude Code in Phase 4) inherit.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

from assistant.core.contacts import Contact, load_contacts
from assistant.core.corrections import load_corrections
from assistant.core.groups import Group, load_groups
from assistant.core.conversation import Conversation
from assistant.core.memory import Memory
from assistant.core.todo import Todo

PACKAGE_DIR = Path(__file__).resolve().parent.parent  # .../assistant
PROJECT_DIR = PACKAGE_DIR.parent                      # repo root
CONFIG_DIR = PACKAGE_DIR / "config"
LOG_FILE = PACKAGE_DIR / "logs" / "actions.jsonl"
ENV_FILE = PROJECT_DIR / ".env"
CHOICES_FILE = CONFIG_DIR / "choices.yaml"            # what the user picked in the window (git-ignored)


def load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return data or {}


def merged(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        both = isinstance(value, dict) and isinstance(out.get(key), dict)
        out[key] = merged(out[key], value) if both else value
    return out


def save_choice(settings: dict[str, Any], section: str, name: str, value: Any, path: Path = CHOICES_FILE) -> None:
    """Remember one choice over settings.yaml, and use it now."""
    try:
        saved = load_yaml(path)
    except yaml.YAMLError:
        saved = {}
    for where in (saved, settings):
        if not isinstance(where.get(section), dict):
            where[section] = {}
        where[section][name] = value
    path.write_text("# What you chose in VisionX's window; it goes over settings.yaml.\n"
                    + yaml.safe_dump(saved, allow_unicode=True, sort_keys=False), encoding="utf-8")


def save_secret(name: str, value: str, path: Path = ENV_FILE) -> None:
    """Put one key in .env, leaving every other line as it is."""
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", name) or not re.fullmatch(r"[\x21-\x7e]{8,300}", value) or set(value) & set("'\"#"):
        raise ValueError("That doesn't look like a key.")
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    kept = [line for line in lines if not re.match(rf"\s*(export\s+)?{name}\s*=", line)]
    path.write_text("\n".join([*kept, f"{name}={value}"]) + "\n", encoding="utf-8")


@dataclass
class Config:
    settings: dict[str, Any] = field(default_factory=dict)
    apps: dict[str, Any] = field(default_factory=dict)
    websites: dict[str, Any] = field(default_factory=dict)
    secrets: dict[str, str] = field(default_factory=dict)
    contacts: list[Contact] | None = None   # None = contacts.yaml doesn't exist yet
    corrections: dict[str, str] = field(default_factory=dict)
    groups: list[Group] | None = None       # None = groups.yaml doesn't exist yet
    memory: Memory = field(default_factory=lambda: Memory(CONFIG_DIR / "memory.yaml"))
    todo: Todo = None                       # type: ignore[assignment]   # these two sit next to the memory file
    conversation: Conversation = None       # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.todo = self.todo or Todo(self.memory.path.with_name("tasks.yaml"))
        folder = self.memory.path.parent
        self.conversation = self.conversation or Conversation(folder, LOG_FILE if folder == CONFIG_DIR else None)

    @property
    def assistant_name(self) -> str:
        return self.settings.get("assistant", {}).get("name", "VisionX")

    @property
    def company(self) -> str:
        return self.settings.get("assistant", {}).get("company", "")

    @property
    def brain(self) -> dict[str, Any]:
        return self.settings.get("brain", {})

    def secret(self, name: str) -> str | None:
        """Value from .env first, then the real environment as a fallback."""
        value = self.secrets.get(name) or os.environ.get(name)
        return value or None


def _choices(path: Path) -> dict[str, Any]:
    try:
        chosen = load_yaml(path)
        return chosen if isinstance(chosen, dict) else {}
    except (OSError, yaml.YAMLError):                    # damaged: the normal settings still work
        return {}


def load_config(config_dir: Path = CONFIG_DIR, env_file: Path = ENV_FILE) -> Config:
    secrets = {k: v for k, v in dotenv_values(env_file).items() if v} if env_file.exists() else {}
    return Config(
        settings=merged(load_yaml(config_dir / "settings.yaml"), _choices(config_dir / CHOICES_FILE.name)),
        apps=load_yaml(config_dir / "apps.yaml"),
        websites=load_yaml(config_dir / "websites.yaml"),
        secrets=secrets,
        contacts=load_contacts(config_dir / "contacts.yaml"),
        corrections=load_corrections(config_dir / "corrections.yaml"),
        groups=load_groups(config_dir / "groups.yaml"),
        memory=Memory(config_dir / "memory.yaml"),
    )
