"""How the PC is doing: processor, memory, free disk space, battery, time since restart."""
from __future__ import annotations

from assistant.skills import _system
from assistant.skills.base import Result, Skill


class SystemStatus(Skill):
    name = "system_status"
    description = "Tell the PC's battery level, processor and memory use, free disk space, uptime, or why it may be slow."
    parameters = {
        "type": "object",
        "properties": {"about": {"type": ["string", "null"],
                                 "enum": ["battery", "cpu", "memory", "disk", "uptime", None],
                                 "description": "Only this one; leave empty for a full check."}},
    }

    def describe(self, about: str | None = None, **_) -> str:
        return f"check the {about or 'PC status'}"

    def run(self, about: str | None = None, **_) -> Result:
        if about == "battery":
            return Result(True, f"{_battery() or 'This PC has no battery'}.")
        if about == "cpu":
            return Result(True, f"The processor is at {_system.cpu_percent()}%.")
        if about == "memory":
            return Result(True, f"{_memory()}{_biggest()}.")
        if about == "disk":
            return Result(True, f"{_system.disk_free_gb()} GB is free on the main disk.")
        if about == "uptime":
            hours = _system.uptime_hours()
            text = f"{hours:.0f} hours" if hours < 48 else f"{hours / 24:.0f} days"
            return Result(True, f"The PC has been on for {text}.")
        parts = [f"Processor {_system.cpu_percent()}%", _memory()[0].lower() + _memory()[1:],
                 f"{_system.disk_free_gb()} GB free", (_battery() or "").lower()]
        return Result(True, ", ".join(p for p in parts if p) + _biggest() + ".")


def _memory() -> str:
    used, total = _system.memory()
    return f"Memory {used}% of {total:.0f} GB used"


def _biggest() -> str:
    top = _system.biggest_app()
    return f", most of it by {top[0]} ({top[1]:.1f} GB)" if top else ""


def _battery() -> str | None:
    state = _system.battery()
    return f"Battery {state[0]}%{', charging' if state[1] else ''}" if state else None
