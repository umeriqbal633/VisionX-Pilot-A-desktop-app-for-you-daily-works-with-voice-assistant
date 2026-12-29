"""Remind the user of something, once or repeatedly. Windows Task Scheduler runs it, so it
works when VisionX is closed. Listing and deleting use the scheduled-task skills."""
from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from assistant.core.schedules import ScheduleError, ScheduledTask, build_task, load_tasks, save_tasks
from assistant.skills import _schedules
from assistant.skills.base import Result, Skill


class SetReminder(Skill):
    name = "set_reminder"
    description = ("Remind the user of something at a time or after some minutes ('yaad dilana', 'remind me'). "
                   "To do an action at a time, use schedule_task.")
    parameters = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "What to remind, in the user's words, without the time."},
            "in_minutes": {"type": ["integer", "null"], "description": "For 'in 10 minutes' / 'ek ghante baad' (60)."},
            "time": {"type": ["string", "null"], "description": "24-hour HH:MM; empty with in_minutes."},
            "date": {"type": ["string", "null"], "description": "today, tomorrow, a weekday, or YYYY-MM-DD."},
            "repeat": {"type": ["string", "null"], "enum": ["once", "daily", "weekdays", "weekly", None]},
            "days": {"type": ["array", "null"], "items": {"type": "string"}, "description": "For weekly."},
        },
        "required": ["text"],
    }

    def _task(self, text: str = "", in_minutes: Any = None, time: str | None = None, date: str | None = None,
              repeat: str | None = None, days: list[str] | None = None, **_) -> ScheduledTask:
        now = _schedules.now()
        if in_minutes:
            try:
                minutes = math.ceil(float(in_minutes))
            except (TypeError, ValueError):
                raise ScheduleError("In how many minutes should I remind you?") from None
            if not 1 <= minutes <= 60 * 24 * 30:
                raise ScheduleError("I can set a reminder from 1 minute to 30 days ahead.")
            at = now + timedelta(minutes=minutes)
            if at.second or at.microsecond:                # Windows tasks start on whole minutes
                at += timedelta(minutes=1)
            time, date, repeat = at.strftime("%H:%M"), at.date().isoformat(), "once"
        if not time:
            raise ScheduleError("When should I remind you?")
        return build_task(repeat or "once", time, "say_reminder", {"text": text}, now, date_text=date,
                          days=days, action_text=f"remind you: {text}")

    def check(self, **params: Any) -> str | None:
        try:
            self._task(**params)
        except ScheduleError as e:
            return str(e)
        return None

    def describe(self, text: str = "", **_) -> str:
        return f"remind you: {text}"

    def run(self, **params: Any) -> Result:
        try:
            task = self._task(**params)
        except ScheduleError as e:
            return Result(False, str(e))
        path = _schedules.schedules_path(self.config)
        save_tasks(path, [*load_tasks(path), task])
        try:
            ok = _schedules.make_scheduler().create(task)
        except Exception:
            ok = False
        if not ok:
            save_tasks(path, [t for t in load_tasks(path) if t.id != task.id])
            return Result(False, "Windows Task Scheduler didn't accept it, so no reminder is set.")
        return Result(True, f"Reminder set. {task.description}.")
