"""Turn Wi-Fi or Bluetooth on or off. Asks first: without internet VisionX can't understand
commands, so it can't be asked to turn Wi-Fi back on."""
from __future__ import annotations

from assistant.skills import _system
from assistant.skills.base import Result, Skill

NAMES = {"wifi": "Wi-Fi", "bluetooth": "Bluetooth"}


class Wireless(Skill):
    name = "wireless"
    description = "Turn the PC's Wi-Fi or Bluetooth on or off."
    parameters = {
        "type": "object",
        "properties": {"radio": {"type": "string", "enum": list(NAMES)},
                       "state": {"type": "string", "enum": ["on", "off"]}},
        "required": ["radio", "state"],
    }
    risk = "confirm"

    def check(self, radio: str = "", state: str = "", **_) -> str | None:
        return None if radio in NAMES and state in ("on", "off") else "Should I turn Wi-Fi or Bluetooth on or off?"

    def confirm_prompt(self, radio: str = "", state: str = "", **_) -> str:
        if (radio, state) == ("wifi", "off"):
            return "Without internet I can't hear commands, so you'd turn it back on yourself. Turn Wi-Fi off?"
        if (radio, state) == ("bluetooth", "off"):
            return "This disconnects any Bluetooth headphones, mouse or keyboard. Turn Bluetooth off?"
        return f"Turn {NAMES[radio]} {state}?"

    def describe(self, radio: str = "", state: str = "", **_) -> str:
        return f"turn {NAMES.get(radio, radio)} {state}"

    def run(self, radio: str = "", state: str = "", **_) -> Result:
        if self.check(radio, state):
            return Result(False, "I can only turn Wi-Fi or Bluetooth on or off.")
        name = NAMES[radio]
        outcome = _system.set_radio(radio, state == "on")
        if outcome == "missing":
            return Result(False, f"I can't find {name} on this PC.")
        return Result(True, f"{name} is {state}.") if outcome == "ok" else Result(False, f"Windows didn't let me turn {name} {state}.")
