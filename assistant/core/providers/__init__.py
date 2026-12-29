"""LLM providers. Add one by dropping <name>.py here with a `create(config)` function."""
from __future__ import annotations

import importlib
from typing import Any

from assistant.core.backup import first_answer
from assistant.core.config import Config
from assistant.core.providers.base import BrainError, Provider, ProviderResponse


class WithFallback(Provider):
    """Asks the second provider when the first fails (rate limit, outage) or takes too long."""

    def __init__(self, primary: Provider, fallback: Provider, patience: float = 2.5) -> None:
        self.primary, self.fallback, self.patience = primary, fallback, patience

    def choose(self, system: str, tools: list[dict[str, Any]], command: str) -> ProviderResponse:
        return first_answer(lambda: self.primary.choose(system, tools, command),
                            lambda: self.fallback.choose(system, tools, command), self.patience, BrainError)[0]


def get_provider(config: Config) -> Provider:
    """The provider from settings.yaml, backed by `brain.fallback` if that one is set up.
    If only one of the two has a key, that one is used alone."""
    name, backup = config.brain.get("provider", "anthropic"), config.brain.get("fallback")
    if not backup or backup == name:
        return _create(name, config)
    try:
        primary = _create(name, config)
    except BrainError as first:
        try:
            return _create(backup, config)
        except BrainError:
            raise first
    try:
        return WithFallback(primary, _create(backup, config), float(config.brain.get("backup_after", 2.5)))
    except BrainError:
        return primary


def _create(name: str, config: Config) -> Provider:
    try:
        module = importlib.import_module(f"{__name__}.{name}")
    except ModuleNotFoundError as e:
        raise BrainError(f"Unknown brain provider '{name}' in settings.yaml.") from e
    return module.create(config)
