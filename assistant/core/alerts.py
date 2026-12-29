"""Alerts: VisionX watches something and speaks up by itself, once each time it happens.

The list is config/alerts.yaml (git-ignored); what has already been reported is in
logs/alerts_state.json, so restarting VisionX doesn't repeat it. Watching happens while the app runs."""
from __future__ import annotations

import json
import re
import secrets
import socket
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import httpx
import yaml

from assistant.core.config import CONFIG_DIR, LOG_FILE, Config

RATES = "https://api.frankfurter.dev/v2/rate/{}/{}"        # free, no key, allowed in paid products; daily rates
GRAMS_PER_OUNCE, GRAMS_PER_TOLA = 31.1034768, 11.6638038
METALS = {"XAU": "gold", "XAG": "silver"}
UNITS = {"ounce": 1.0, "tola": GRAMS_PER_TOLA / GRAMS_PER_OUNCE, "gram": 1 / GRAMS_PER_OUNCE}

# kind: (seconds between checks, the usual value)
KINDS: dict[str, tuple[int, float | None]] = {
    "battery_low": (60, 20), "battery_full": (60, 95), "disk_low": (600, 10), "memory_high": (60, 90),
    "internet": (30, None), "rain": (3600, None), "rate": (3 * 3600, None), "news": (24 * 3600, None)}


@dataclass
class Alert:
    kind: str
    value: float | None = None
    above: bool = True               # rate: tell when it goes above (or below) the value
    base: str = ""                   # rate: USD, XAU, ...
    quote: str = ""                  # rate: PKR, ...
    unit: str = ""                   # gold and silver: tola, gram, ounce
    about: str = ""                  # rain: the city; news: the topic
    id: str = ""


@dataclass(frozen=True)
class Reading:
    """on = it is happening. key = which occasion (a new one is reported again)."""
    on: bool | None                  # None = neither clearly on nor clearly off: change nothing
    text: str = ""
    key: str = "on"
    over: str = ""                   # said when it is over, if anything


def number(value: float) -> str:
    return f"{value:,.0f}" if value >= 1000 or value == int(value) else f"{value:,.2f}"


def thing(alert: Alert) -> str:
    if alert.base in METALS:
        return f"{METALS[alert.base]} per {alert.unit or 'ounce'}"
    return {"USD": "the dollar", "EUR": "the euro", "GBP": "the pound", "SAR": "the riyal", "AED": "the dirham"}.get(alert.base, alert.base)


def describe(alert: Alert) -> str:
    v = number(alert.value) if alert.value is not None else ""
    return {"battery_low": f"battery down to {v}%", "battery_full": f"battery charged to {v}%",
            "disk_low": f"less than {v} GB free on the disk", "memory_high": f"memory over {v}% full",
            "internet": "internet lost or back", "rain": f"rain coming{f' in {alert.about}' if alert.about else ''}",
            "rate": f"{thing(alert)} {'above' if alert.above else 'below'} {v} {alert.quote}",
            "news": f"news about {alert.about}"}.get(alert.kind, alert.kind)


# --- the list -------------------------------------------------------------------------------
def path_for(config: Config) -> Path:
    custom = config.settings.get("alerts", {}).get("file")
    return Path(custom) if custom else CONFIG_DIR / "alerts.yaml"


def load(path: Path) -> list[Alert]:
    """The saved alerts; before the user has changed anything: battery and disk."""
    if not path.exists():
        return [Alert("battery_low", 20, id="battery"), Alert("disk_low", 10, id="disk")]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        fields = Alert.__dataclass_fields__
        found = [Alert(**{k: v for k, v in a.items() if k in fields}) for a in data.get("alerts") or []]
        return [a for a in found if a.kind in KINDS]
    except (OSError, yaml.YAMLError, AttributeError, TypeError):
        return []


def save(path: Path, alerts: list[Alert]) -> None:
    for a in alerts:
        a.id = a.id or secrets.token_hex(3)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# What VisionX tells you by itself (git-ignored). Change it by voice or typing.\n"
                    + yaml.safe_dump({"alerts": [asdict(a) for a in alerts]}, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")


# --- looking --------------------------------------------------------------------------------
def rate(base: str, quote: str, unit: str = "") -> float | None:
    """The latest daily rate, or None. Gold and silver come per ounce and are converted to `unit`."""
    if not (re.fullmatch(r"[A-Za-z]{3}", base) and re.fullmatch(r"[A-Za-z]{3}", quote)):
        return None
    try:
        response = httpx.get(RATES.format(base.lower(), quote.lower()), timeout=10.0)
        if response.status_code != 200:
            return None
        return float(response.json()["rate"]) * (UNITS.get(unit, 1.0) if base.upper() in METALS else 1.0)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


def online() -> bool:
    for address in (("1.1.1.1", 443), ("8.8.8.8", 443)):
        try:
            with socket.create_connection(address, timeout=3):
                return True
        except OSError:
            continue
    return False


def _level(value: float, limit: float, back: float, text: str, high: bool) -> Reading:
    """On past the limit; off only once it is `back` away from it, so it can't flicker."""
    past = value >= limit if high else value <= limit
    clear = value <= limit - back if high else value >= limit + back
    return Reading(True if past else False if clear else None, text)


def look(alert: Alert, config: Config, last: str = "") -> Reading | None:
    """What is going on now, or None if it can't be told."""
    from assistant.skills import _system
    if alert.kind in ("battery_low", "battery_full"):
        state = _system.battery()
        if state is None:
            return None
        percent, charging = state
        if alert.kind == "battery_low":
            if charging:
                return Reading(False)
            return _level(percent, alert.value or 20, 5, f"Your battery is at {percent}%, so please plug in the charger.", False)
        if not charging and percent < (alert.value or 95):
            return Reading(False)
        return Reading(True, f"Your battery is at {percent}%, so you can unplug the charger.") if charging and percent >= (
            alert.value or 95) else Reading(None)
    if alert.kind == "disk_low":
        free = _system.disk_free_gb()
        return _level(free, alert.value or 10, 2, f"Only {free} GB is free on your main disk.", False)
    if alert.kind == "memory_high":
        used = _system.memory()[0]
        top = _system.biggest_app() if used >= (alert.value or 90) else None
        most = f"; {top[0]} uses the most" if top else ""
        return _level(used, alert.value or 90, 10, f"Memory is {used}% full{most}.", True)
    if alert.kind == "internet":
        return Reading(not online(), "The internet connection is lost.", over="The internet is back.")
    if alert.kind == "rate":
        now = rate(alert.base, alert.quote, alert.unit)
        if now is None or alert.value is None:
            return None
        text = (f"{thing(alert)[0].upper()}{thing(alert)[1:]} is now {number(now)} {alert.quote}, "
                f"{'above' if alert.above else 'below'} your {number(alert.value)}.")
        return _level(now, alert.value, alert.value * 0.005, text, alert.above)
    if alert.kind == "rain":
        from assistant.skills.weather import rain_ahead
        found = rain_ahead(config, alert.about or None)
        if found is None:
            return None
        text, day = found
        return Reading(bool(text), text, key=day)
    if alert.kind == "news":
        from assistant.skills.web_answer import WebAnswer
        told = f" The user already knows this: '{last}'. If there is nothing newer, reply only NOT FOUND." if last else ""
        if not online():
            return None
        text = WebAnswer(config)._ask(f"What is the most important news about {alert.about} from the last two days? One "
                                      f"sentence. If there is none that recent, reply only NOT FOUND.{told}")
        return Reading(True, text, key=text) if text else Reading(None)
    return None


# --- watching -------------------------------------------------------------------------------
def is_quiet(hours: str | None, now: datetime) -> bool:
    """'23:00-07:00' -> True at night: then alerts are only shown, not spoken."""
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*", hours or "")
    if not m:
        return False
    start, end = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
    t = now.hour * 60 + now.minute
    return start <= t < end if start <= end else t >= start or t < end


class Watcher:
    CONFIRM = {"internet": 2, "memory_high": 3}              # looks in a row before it counts

    def __init__(self, config: Config, tell: Callable[[str, bool], None], state_file: Path | None = None,
                 clock: Callable[[], float] = time.time, looker: Callable[..., Reading | None] = look) -> None:
        self.config, self.tell, self.clock, self.look = config, tell, clock, looker
        self.state_file = state_file or LOG_FILE.with_name("alerts_state.json")
        try:
            self.state: dict[str, dict[str, Any]] = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self._stop = threading.Event()
        self._seen: dict[str, int] = {}

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="alerts").start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(10):
            try:
                self.check()
            except Exception:                                 # watching must never stop VisionX
                continue

    def check(self) -> None:
        """Look at every alert that is due."""
        now = self.clock()
        alerts = load(path_for(self.config))
        known = {self._key(a) for a in alerts}
        changed = bool([self.state.pop(k) for k in list(self.state) if k not in known])
        for alert in alerts:
            key = self._key(alert)
            mine = self.state.setdefault(key, {})
            if now < mine.get("next", 0) and mine.get("next", 0) - now <= KINDS[alert.kind][0]:
                continue
            reading = self.look(alert, self.config, mine.get("told", ""))
            changed = True
            # Couldn't tell (often no internet): try again in five minutes at the latest.
            mine["next"] = now + (KINDS[alert.kind][0] if reading else min(300, KINDS[alert.kind][0]))
            if reading is None or reading.on is None:
                continue
            was_on = bool(mine.get("on"))
            if reading.on and not was_on and self._seen.get(key, 0) + 1 < self.CONFIRM.get(alert.kind, 1):
                self._seen[key] = self._seen.get(key, 0) + 1
                mine["next"] = now + min(20, KINDS[alert.kind][0])
                continue
            self._seen.pop(key, None)
            if reading.on and (not was_on or mine.get("key") != reading.key):
                mine.update(on=True, key=reading.key, told=reading.text)
                self._tell(reading.text)
            elif not reading.on and was_on:
                mine["on"] = False
                if reading.over:
                    self._tell(reading.over)
        if changed:
            try:
                self.state_file.parent.mkdir(parents=True, exist_ok=True)
                self.state_file.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    @staticmethod
    def _key(alert: Alert) -> str:
        return f"{alert.id}:{describe(alert)}"

    def _tell(self, text: str) -> None:
        quiet = is_quiet(self.config.settings.get("alerts", {}).get("quiet_hours"), datetime.fromtimestamp(self.clock()))
        self.tell(text, not quiet)
