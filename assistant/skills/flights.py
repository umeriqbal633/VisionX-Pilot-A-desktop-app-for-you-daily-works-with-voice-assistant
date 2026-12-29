"""Open Google Flights with the route and dates filled in. Prices are shown on that page; there
is no free service VisionX could read them from."""
from __future__ import annotations

import webbrowser
from datetime import date, datetime
from urllib.parse import quote_plus

from assistant.core.schedules import ScheduleError, resolve_date
from assistant.skills.base import Result, Skill

SEARCH = "https://www.google.com/travel/flights?q="


def _open(url: str) -> None:
    webbrowser.open(url)


def _today() -> datetime:
    return datetime.now()


def _spoken(d: date) -> str:
    return f"{d.day} {d.strftime('%B')}"


class Flights(Skill):
    name = "flights"
    description = "Look up flights and ticket prices between two cities (opens Google Flights)."
    parameters = {
        "type": "object",
        "properties": {
            "origin": {"type": "string", "description": "City, in English."},
            "destination": {"type": "string", "description": "City, in English."},
            "date": {"type": ["string", "null"], "description": "YYYY-MM-DD, tomorrow, or a weekday."},
            "return_date": {"type": ["string", "null"], "description": "YYYY-MM-DD, only for a return trip."},
        },
        "required": ["origin", "destination"],
    }

    @staticmethod
    def _dates(go: str | None, back: str | None) -> tuple[date | None, date | None]:
        now = _today()
        dates = [resolve_date(d, now.time(), now) if d else None for d in (go, back)]
        if any(d and d < now.date() for d in dates):
            raise ScheduleError("That date has already passed, so which date do you want to fly?")
        if dates[0] and dates[1] and dates[1] < dates[0]:
            raise ScheduleError("The return is before the departure, so which dates do you want?")
        return dates[0], dates[1]

    def check(self, date: str | None = None, return_date: str | None = None, **_) -> str | None:
        try:
            self._dates(date, return_date)
        except ScheduleError as e:
            return str(e)
        return None

    def describe(self, origin: str = "", destination: str = "", **_) -> str:
        return f"show flights from {origin} to {destination}"

    def run(self, origin: str = "", destination: str = "", date: str | None = None,
            return_date: str | None = None, **_) -> Result:
        try:
            go, back = self._dates(date, return_date)
        except ScheduleError as e:
            return Result(False, str(e))
        text, say = f"Flights from {origin} to {destination}", ""
        if go:
            text += f" on {go.isoformat()}"
            say = f" on {_spoken(go)}"
        if back:
            text += f" through {back.isoformat()}"
            say += f", back on {_spoken(back)}"
        elif go:
            text += " one way"
        _open(SEARCH + quote_plus(text))
        return Result(True, f"Showing flights from {origin} to {destination}{say}.")
