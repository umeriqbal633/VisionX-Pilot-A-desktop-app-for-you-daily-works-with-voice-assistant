"""The day at a glance: date, weather, what is planned today, the PC's battery and, if wanted, the news."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from assistant.core.schedules import clock_text, load_tasks
from assistant.skills import _schedules, _system
from assistant.skills.base import Result, Skill
from assistant.skills.news import headlines
from assistant.skills.weather import Weather

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class Briefing(Skill):
    name = "briefing"
    description = "Tell the user their day: weather, today's reminders and tasks, battery and top news ('aaj ka din kaisa hai', 'daily briefing')."
    parameters = {"type": "object", "properties": {
        "news": {"type": ["boolean", "null"], "description": "False if the user doesn't want news."}}}

    def describe(self, **_: Any) -> str:
        return "tell the daily briefing"

    def _plans(self, now: datetime) -> str:
        rows = []
        for t in load_tasks(_schedules.schedules_path(self.config)):
            on = {"once": t.date == now.date().isoformat(), "daily": True, "weekdays": now.weekday() < 5,
                  "weekly": DAYS[now.weekday()] in t.days}.get(t.repeat, False)
            if on and t.time >= now.strftime("%H:%M") and (t.date or "") <= now.date().isoformat():
                rows.append((t.time, str(t.params.get("text") or t.description.partition(": ")[2] or t.skill.replace("_", " "))))
        if not rows:
            return "Nothing more is planned today."
        rows.sort()
        more = f", and {len(rows) - 4} more" if len(rows) > 4 else ""
        return "Today: " + ", ".join(f"{what} at {clock_text(at)}" for at, what in rows[:4]) + more + "."

    def run(self, news: bool | None = None, **_: Any) -> Result:
        now = datetime.now()
        parts = [f"It's {now:%A}, {now.day} {now:%B}."]
        weather = Weather(self.config)
        if weather.check() is None and (today := weather.run(day="today")).ok:
            parts.append(today.reply)
        parts.append(self._plans(now))
        if todo := self.config.todo.open():
            parts.append("On your to-do list: " + ", ".join(str(t) for t in todo[:4]) + (f", and {len(todo) - 4} more" if len(todo) > 4 else "") + ".")
        power = _system.battery()
        if power and power[0] <= 30 and not power[1]:
            parts.append(f"The battery is at {power[0]}%, so plug it in.")
        if news is not False and (found := headlines(self.config)):
            parts.append("In the news: " + ". ".join(found) + ".")
        return Result(True, " ".join(parts))
