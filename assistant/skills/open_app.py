"""Open a desktop app: one from config/apps.yaml, or any program in the Start menu."""
from __future__ import annotations

import os

from assistant.core import installed_apps
from assistant.core.matching import find_entry, join_or, suggest
from assistant.skills.base import Ask, Result, Skill


def _launch(target: str) -> None:
    os.startfile(target)  # Windows: works for .exe paths and URIs like "calculator:"


class OpenApp(Skill):
    name = "open_app"
    parameters = {
        "type": "object",
        "properties": {
            "app": {"type": "string", "description": "The app name in English, e.g. 'chrome'."}
        },
        "required": ["app"],
    }
    risk = "safe"

    def __init__(self, config) -> None:
        super().__init__(config)
        known = ", ".join(sorted(config.apps)) or "none yet"
        self.description = (
            "Open a desktop application on the user's PC. "
            f"Known apps: {known}. Any other program installed on the PC works too: "
            "pass its name in English and the tool looks it up."
        )

    @staticmethod
    def _installed(app: str) -> tuple[installed_apps.InstalledApp | None, list[str]]:
        """(the one clear match in the Start menu, or None; close names to ask about)."""
        found = {a.name: a for a in installed_apps.installed()}
        names, sure = installed_apps.best_names(app, list(found))
        return (found[names[0]], []) if sure else (None, names)

    def check(self, app: str = "", **_) -> str | Ask | None:
        """Unknown app: suggest a close name as a question (answered via follow-up), never open it."""
        if find_entry(self.config.apps, app) is not None:
            return None
        program, others = self._installed(app)
        if program:
            return None
        close = suggest(app, [(k, (v or {}).get("aliases") or []) for k, v in self.config.apps.items()])
        close = list(dict.fromkeys([*close, *others]))
        if len(close) == 1:
            return Ask(f"Did you mean {close[0]}?", {"app": close[0]})
        if close:
            return f"Did you mean {join_or(close[:4])}?"
        return f"I can't find '{app}' on this PC, so if it's installed please add it to apps.yaml."

    def describe(self, app: str = "", **_) -> str:
        match = find_entry(self.config.apps, app)
        return f"open {match[0] if match else app}"

    def run(self, app: str = "", **_) -> Result:
        match = find_entry(self.config.apps, app)
        if match is None:
            program, _others = self._installed(app)
            if program:
                try:
                    installed_apps.launch(program)
                except OSError:
                    return Result(False, f"Windows couldn't open {program.name}.")
                return Result(True, f"Opening {program.name}.")
            question = self.check(app=app)
            return Result(False, getattr(question, "text", question) or "I couldn't find that app.")
        key, entry = match
        target = str(entry.get("target", "")).strip()
        if not target:
            return Result(False, f"{key} has no target in apps.yaml.")
        try:
            _launch(target)
        except OSError:
            return Result(False, f"I couldn't open {key}; it may not be installed.")
        return Result(True, f"Opening {key}.")
