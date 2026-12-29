"""Weather from MET Norway (free, also for commercial products; CC BY 4.0, credited in README).

Their terms: identify the app, at most 4 decimals in positions, and outside the Nordic
countries reuse an answer for at least 3 hours, so answers are kept in logs/weather.json."""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from assistant.core.config import LOG_FILE
from assistant.core.places import Place, find_place
from assistant.core.schedules import ScheduleError, resolve_date
from assistant.skills.base import Result, Skill

API = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
CACHE = LOG_FILE.parent / "weather.json"
KEEP_SECONDS = 3 * 3600
_SKY = (("thunder", "thunderstorms"), ("snow", "snow"), ("sleet", "sleet"), ("heavyrain", "heavy rain"),
        ("lightrain", "light rain"), ("rain", "rain"), ("fog", "fog"), ("partlycloudy", "partly cloudy"),
        ("cloudy", "cloudy"), ("fair", "mostly clear"), ("clearsky", "clear"))


def _now() -> float:
    return time.time()


def _download(place: Place, contact: str) -> list[dict[str, Any]]:
    agent = "desktop-assistant/1.0" + (f" {contact}" if contact else "")
    response = httpx.get(API, params={"lat": f"{place.lat:.2f}", "lon": f"{place.lon:.2f}"},
                         headers={"User-Agent": agent}, timeout=15.0)
    response.raise_for_status()
    return response.json()["properties"]["timeseries"]


def forecast(place: Place, contact: str = "", cache: Path | None = None) -> list[dict[str, Any]]:
    cache = cache or CACHE
    key = f"{place.lat:.2f},{place.lon:.2f}"
    try:
        saved = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    fresh = {k: v for k, v in saved.items() if _now() - v.get("at", 0) < KEEP_SECONDS}
    if key not in fresh:
        fresh[key] = {"at": _now(), "series": _download(place, contact)}
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(fresh), encoding="utf-8")
        except OSError:
            pass
    return fresh[key]["series"]


def _sky(symbol: str) -> str:
    return next((words for part, words in _SKY if part in symbol), "mixed weather")


def summarize(series: list[dict[str, Any]], day: date, place: Place, now: datetime) -> str | None:
    """One sentence for that local day, or None if the forecast doesn't reach it."""
    zone = ZoneInfo(place.zone)
    hours = [(datetime.fromisoformat(s["time"].replace("Z", "+00:00")).astimezone(zone), s["data"]) for s in series]
    today = day == now.astimezone(zone).date()
    if today:                                          # a saved answer can start a few hours ago
        hours = [h for h in hours if h[0] > now - timedelta(hours=1)]
    of_day = [(at, d) for at, d in hours if at.date() == day]
    if not of_day:
        return None
    temps, rain, symbols, covered = [], 0.0, Counter(), None
    for at, data in of_day:
        temps.append(data["instant"]["details"]["air_temperature"])
        span = next((n for n in (1, 6) if f"next_{n}_hours" in data), None)
        if span is None or covered and at < covered:
            continue
        block = data[f"next_{span}_hours"]
        details = block.get("details", {})
        if span == 6:
            temps += [details[k] for k in ("air_temperature_max", "air_temperature_min") if k in details]
        rain += details.get("precipitation_amount", 0.0)
        if 6 <= at.hour < 21 or today:                 # what the sky does while people are up
            symbols[_sky(block["summary"]["symbol_code"])] += span
        covered = at + timedelta(hours=span)
    low, high = round(min(temps)), round(max(temps))
    span_text = f"{low} to {high}°C" if low != high else f"{low}°C"
    wet = f"about {rain:.0f} mm of rain or snow" if rain >= 1 else "a little rain possible" if rain >= 0.2 else "no rain expected"
    sky = symbols.most_common(1)[0][0] if symbols else "mixed weather"
    where = f"{place.name}, {place.country}"
    if today:
        current = round(of_day[0][1]["instant"]["details"]["air_temperature"])
        return f"{where}: {current}°C now, {span_text} for the rest of today, {sky}, {wet}."
    label = "tomorrow" if day == now.astimezone(zone).date() + timedelta(days=1) else f"on {day.strftime('%A')}"
    return f"{where} {label}: {span_text}, {sky}, {wet}."


def rain_ahead(config: Any, city: str | None = None, hours: int = 12) -> tuple[str, str] | None:
    """("Rain is expected in Lahore from about 4 PM...", that day), ("", "") if it stays dry, None if unknown."""
    settings = config.settings.get("weather", {})
    name = city or config.memory.get("city") or settings.get("city")
    place = find_place(name, None, settings.get("country")) if name else None
    if place is None:
        return None
    try:
        series = forecast(place, str(settings.get("contact") or ""))
        now, zone = datetime.now().astimezone(), ZoneInfo(place.zone)
        wet = []
        for s in series:
            at = datetime.fromisoformat(s["time"].replace("Z", "+00:00"))
            amount = s["data"].get("next_1_hours", {}).get("details", {}).get("precipitation_amount", 0.0)
            if now - timedelta(hours=1) < at < now + timedelta(hours=hours) and amount >= 0.2:
                wet.append((at.astimezone(zone), amount))
    except (httpx.HTTPError, KeyError, ValueError):
        return None
    if sum(a for _, a in wet) < 0.5:                   # a few drops aren't worth an alert
        return "", ""
    start = wet[0][0]
    when = "now" if start <= now else f"from about {start.strftime('%I %p').lstrip('0')}"
    return f"Rain is expected in {place.name} {when}, about {max(1, round(sum(a for _, a in wet)))} mm.", start.date().isoformat()


class Weather(Skill):
    name = "weather"
    description = "Weather, temperature or rain (mausam, garmi, barish) for a city, today or up to 9 days ahead."
    parameters = {
        "type": "object",
        "properties": {
            "city": {"type": ["string", "null"], "description": "In English; empty for the user's own city."},
            "country": {"type": ["string", "null"], "description": "Two-letter code, only if the user names a country."},
            "day": {"type": ["string", "null"], "description": "today, tomorrow, a weekday, or YYYY-MM-DD."},
        },
    }

    def _city(self, city: str | None) -> str | None:
        return city or self.config.memory.get("city") or self.config.settings.get("weather", {}).get("city")

    def check(self, city: str | None = None, **_) -> str | None:
        return None if self._city(city) else "Which city's weather do you want?"

    def describe(self, city: str | None = None, day: str | None = None, **_) -> str:
        return f"tell the weather{f' in {city}' if city else ''}"

    def run(self, city: str | None = None, country: str | None = None, day: str | None = None, **_) -> Result:
        settings = self.config.settings.get("weather", {})
        name = self._city(city)
        if not name:
            return Result(False, "Which city's weather do you want?")
        place = find_place(name, country, settings.get("country"))
        if place is None:
            return Result(False, f"I can't find a city called {name}.")
        now = datetime.now().astimezone()
        local = now.astimezone(ZoneInfo(place.zone))
        try:
            wanted = resolve_date(day or "today", local.time(), local.replace(tzinfo=None))
        except ScheduleError as e:
            return Result(False, str(e))
        try:
            reply = summarize(forecast(place, str(settings.get("contact") or "")), wanted, place, now)
        except (httpx.HTTPError, KeyError, ValueError):
            return Result(False, "I can't reach the weather service right now.")
        return Result(True, reply) if reply else Result(False, "I only have the weather for the next 9 days.")
