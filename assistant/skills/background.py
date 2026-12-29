"""What VisionX is still working on beside the conversation, and stopping it."""
from __future__ import annotations

import time
from typing import Any

from assistant.core.jobs import jobs
from assistant.core.schedules import join_and
from assistant.skills.base import Result, Skill


class Background(Skill):
    name = "background"
    now_only = True
    description = "Say how far your own longer work is (a report, a program you are writing), or stop it ('kaam kahan tak pahuncha', 'woh kaam rok do')."
    parameters = {"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "stop"]}}, "required": ["action"]}

    def run(self, action: str = "status", **_: Any) -> Result:
        work = jobs.running()
        if not work:
            return Result(True, "I'm not working on anything in the background.")
        if action == "stop":
            jobs.stop_all()
            return Result(True, f"Okay, I've stopped working on {join_and([j.title for j in work])}.")
        return Result(True, "I'm still working on " + join_and([f"{j.title}, for {max(1, round(time.monotonic() - j.began))} seconds now" for j in work]) + ".")
