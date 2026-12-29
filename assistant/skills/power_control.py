"""Sleep, restart, shut down or sign out. Always asks first."""
from __future__ import annotations

from assistant.skills import _system
from assistant.skills.base import Result, Skill

SAY = {"sleep": ("Put the PC to sleep?", "Going to sleep."),
       "restart": ("Restart the PC?", "Restarting."),
       "shutdown": ("Shut down the PC?", "Shutting down."),
       "sign_out": ("Sign out of Windows?", "Signing out.")}


class PowerControl(Skill):
    name = "power_control"
    description = "Put the PC to sleep, restart it, shut it down (PC / computer band karo), or sign out of Windows."
    parameters = {
        "type": "object",
        "properties": {"action": {"type": "string", "enum": list(SAY)}},
        "required": ["action"],
    }
    risk = "confirm"

    def check(self, action: str = "", **_) -> str | None:
        return None if action in SAY else "Should I sleep, restart, shut down or sign out?"

    def confirm_prompt(self, action: str = "", **_) -> str:
        return SAY[action][0]

    def describe(self, action: str = "", **_) -> str:
        return {"sleep": "put the PC to sleep", "restart": "restart the PC", "shutdown": "shut down the PC",
                "sign_out": "sign out of Windows"}.get(action, action)

    def run(self, action: str = "", **_) -> Result:
        if action not in SAY:
            return Result(False, "I can't do that with the PC.")
        return Result(True, SAY[action][1]) if _system.power(action) else Result(False, "Windows refused to do that.")
