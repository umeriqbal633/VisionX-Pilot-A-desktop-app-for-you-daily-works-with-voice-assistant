"""Set, list and remove alerts: things VisionX tells the user about by itself."""
from __future__ import annotations

from typing import Any

from assistant.core import alerts
from assistant.core.alerts import KINDS, METALS, Alert, describe, number, thing
from assistant.core.matching import normalize, similarity
from assistant.core.places import find_place
from assistant.core.undo import history
from assistant.skills.base import Result, Skill

RANGES = {"battery_low": (3, 95), "battery_full": (20, 100), "disk_low": (1, 100_000), "memory_high": (30, 99)}
MAX_NEWS = 5                                      # each one is a web search a day


class AlertSkill(Skill):
    name = "alert"
    description = ("Tell the user by itself WHEN something happens: battery low or full, disk or memory full, internet lost, "
                   "rain coming, a currency or gold rate passing a number, or daily news about a topic. E.g. 'dollar "
                   "290 se upar jaye to batana'. Also list alerts, or remove one ('dollar wala alert hata do'). Not for a clock time (set_reminder), "
                   "nor for news, rates or weather asked for now (web_answer, weather).")
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "remove"]},
            "kind": {"type": ["string", "null"], "enum": [*KINDS, None]},
            "value": {"type": ["number", "null"], "description": "Percent, GB or rate, if the user gives one."},
            "direction": {"type": ["string", "null"], "enum": ["above", "below", None]},
            "base": {"type": ["string", "null"], "description": "For rate: currency code, or XAU for gold, XAG for silver."},
            "quote": {"type": ["string", "null"], "description": "For rate: priced in this currency code."},
            "unit": {"type": ["string", "null"], "enum": ["tola", "gram", "ounce", None]},
            "about": {"type": ["string", "null"], "description": "For news: the topic. For rain: the city, in English."},
            "which": {"type": ["string", "null"], "description": "For remove: its number in the list, or words."},
        },
        "required": ["action"],
    }

    def _all(self) -> list[Alert]:
        return alerts.load(alerts.path_for(self.config))

    def _build(self, kind: str | None = None, value: Any = None, direction: str | None = None, base: str | None = None,
               quote: str | None = None, unit: str | None = None, about: str | None = None, **_: Any,
               ) -> tuple[Alert | None, float | None, str | None]:
        """(alert, today's rate, question)."""
        if kind not in KINDS:
            return None, None, "What should I tell you about: battery, disk, internet, rain, a rate, or news?"
        try:
            value = float(value) if value is not None else KINDS[kind][1]
        except (TypeError, ValueError):
            value = KINDS[kind][1]
        if kind in RANGES:
            low, high = RANGES[kind]
            if not low <= value <= high:
                return None, None, f"Please give me a number from {low} to {high:,}."
            return Alert(kind, value), None, None
        if kind == "internet":
            return Alert(kind), None, None
        if kind == "news":
            if not (about or "").strip():
                return None, None, "Which topic should I follow?"
            if sum(a.kind == "news" for a in self._all()) >= MAX_NEWS:
                return None, None, f"I can follow {MAX_NEWS} topics, so please remove one first."
            return Alert(kind, about=about.strip()), None, None
        if kind == "rain":
            city = about or self.config.memory.get("city") or self.config.settings.get("weather", {}).get("city")
            if not city:
                return None, None, "Which city should I watch for rain?"
            place = find_place(city, None, self.config.settings.get("weather", {}).get("country"))
            return (Alert(kind, about=place.name), None, None) if place else (None, None, f"I can't find a city called {city}.")
        base = (base or "").upper()
        quote = (quote or self.config.settings.get("alerts", {}).get("currency", "PKR")).upper()
        if not base or value is None:
            return None, None, "Which rate, and at what number should I tell you?"
        unit = (unit or ("tola" if quote == "PKR" else "ounce")) if base in METALS else ""
        now = alerts.rate(base, quote, unit)
        if now is None:
            return None, None, f"I couldn't get the {base} to {quote} rate, so please check the currency or your internet."
        above = value > now if direction is None else direction == "above"
        alert = Alert(kind, value, above, base, quote, unit)
        if (now >= value) if above else (now <= value):
            side = "above" if above else "below"
            return None, now, f"{thing(alert).capitalize()} is already {side} that, at {number(now)} {quote}, so which number should I watch for?"
        return alert, now, None

    def _find(self, which: str | None, kind: str | None = None, **more: Any) -> tuple[Alert | None, str | None]:
        saved = self._all()
        if not saved:
            return None, "You have no alerts."
        w = normalize(which or "")
        if w.isdigit() and 1 <= int(w) <= len(saved):
            return saved[int(w) - 1], None
        hits = [a for a in saved if a.kind == kind and (not more.get("base") or a.base == str(more["base"]).upper())
                and (not more.get("about") or similarity(str(more["about"]), a.about) >= 0.6)] if kind else []
        if not hits and w:
            words = set(w.split())
            hits = [a for a in saved if words & set(normalize(describe(a)).split())]
        if len(hits) == 1:
            return hits[0], None
        return None, f"Which alert do you mean: {self._numbered(hits or saved, saved)}?"

    @staticmethod
    def _numbered(some: list[Alert], saved: list[Alert]) -> str:
        return "; ".join(f"{saved.index(a) + 1}) {describe(a)}" for a in some)

    def needs_confirm(self, action: str = "", **_: Any) -> bool:
        return action == "remove"

    def check(self, action: str = "", **params: Any) -> str | None:
        if action == "add":
            return self._build(**params)[2]
        return self._find(**{"which": None, **params})[1] if action == "remove" else None

    def confirm_prompt(self, action: str = "", **params: Any) -> str:
        found, question = self._find(**{"which": None, **params})
        return f"Remove the alert for {describe(found)}?" if found else question or ""

    def describe(self, action: str = "", kind: str | None = None, **_: Any) -> str:
        return f"{action} the {(kind or '').replace('_', ' ')} alert".replace("  ", " ")

    def run(self, action: str = "", **params: Any) -> Result:
        path, saved = alerts.path_for(self.config), self._all()
        if action == "list":
            return Result(True, f"I tell you about: {self._numbered(saved, saved)}." if saved else "You have no alerts.")
        if action == "remove":
            found, question = self._find(**{"which": None, **params})
            if found is None:
                return Result(False, question or "I can't find that alert.")
            alerts.save(path, [a for a in saved if a != found])
            history.add("removing that alert", lambda: alerts.save(path, saved) or True)
            return Result(True, f"Removed the alert for {describe(found)}.")
        alert, now, question = self._build(**params)
        if alert is None:
            return Result(False, question or "I couldn't set that alert.")
        # One of each kind is enough, except for rates, cities and topics.
        same = [a for a in saved if a.kind == alert.kind and (a.base, a.quote, a.about, a.above) == (alert.base, alert.quote, alert.about, alert.above)]
        alerts.save(path, [a for a in saved if a not in same] + [alert])
        history.add("that alert", lambda: alerts.save(path, saved) or True)
        if alert.kind == "news":
            return Result(True, f"I'll look for news about {alert.about} once a day.")
        today = f" (today's daily rate is {number(now)})" if now is not None else ""
        return Result(True, f"Alert set: {describe(alert)}{today}.")
