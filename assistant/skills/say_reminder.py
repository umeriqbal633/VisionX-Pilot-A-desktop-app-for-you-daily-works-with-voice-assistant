"""What a reminder does at its time: a Windows notification (run_task then speaks the reply).
Internal: Windows Task Scheduler runs it; the brain is never offered it."""
from __future__ import annotations

from assistant.skills import _system
from assistant.skills.base import Result, Skill


class SayReminder(Skill):
    name = "say_reminder"
    description = "Show and speak a reminder that is due."
    parameters = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}
    internal = True

    def describe(self, text: str = "", **_) -> str:
        return f"remind you: {text}"

    def run(self, text: str = "", **_) -> Result:
        _system.notify(self.config.assistant_name, text)
        return Result(True, f"Reminder: {text}")
