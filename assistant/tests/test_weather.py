from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import httpx
import pytest

from assistant.core.places import find_place
from assistant.skills import weather
from assistant.skills.weather import Weather, forecast, summarize

LAHORE = find_place("lahore")
START = datetime(2026, 12, 27, 19, tzinfo=timezone.utc)            # midnight on the 28th in Lahore


def series(days=3, rain_day=1):
    out = []
    for h in range(days * 24):
        at = START + timedelta(hours=h)
        wet = h // 24 == rain_day
        out.append({"time": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "data": {
            "instant": {"details": {"air_temperature": 10 + (h % 24) / 2}},
            "next_1_hours": {"summary": {"symbol_code": "rain" if wet else "clearsky_day"},
                             "details": {"precipitation_amount": 0.5 if wet else 0.0}},
            "next_6_hours": {"summary": {"symbol_code": "snow"}, "details": {"precipitation_amount": 99}}}})
    return out


@pytest.mark.parametrize("spoken, country, home, expected", [
    ("Lahore", None, None, ("Lahore", "PK")), ("لاہور", None, None, ("Lahore", "PK")),
    ("attock", None, None, ("Attock City", "PK")), ("hyderabad", None, "PK", ("Hyderabad", "PK")),
    ("hyderabad", "in", "PK", ("Hyderabad", "IN")), ("london", None, "PK", ("London", "GB"))])
def test_places(spoken, country, home, expected):
    place = find_place(spoken, country, home)
    assert (place.name, place.country) == expected


def test_unknown_place():
    assert find_place("qwertyville") is None and find_place("") is None


def test_today_and_tomorrow():
    now = START + timedelta(hours=12)                             # noon in Lahore
    assert summarize(series(), date(2026, 12, 28), LAHORE, now) == \
        "Lahore, PK: 16°C now, 16 to 22°C for the rest of today, clear, no rain expected."
    assert summarize(series(), date(2026, 12, 29), LAHORE, now) == \
        "Lahore, PK tomorrow: 10 to 22°C, rain, about 12 mm of rain or snow."     # hourly amounts, counted once
    assert summarize(series(), date(2027, 1, 20), LAHORE, now) is None


def test_answers_are_reused_for_three_hours(tmp_path):
    cache = tmp_path / "w.json"
    with patch.object(weather, "_download", return_value=series()) as get, patch.object(weather, "_now") as clock:
        for clock.return_value in (1000, 1000 + 3 * 3600 - 1, 1000 + 3 * 3600 + 1):
            forecast(LAHORE, cache=cache)
    assert get.call_count == 2


def test_request_follows_the_services_rules():
    reply = httpx.Response(200, json={"properties": {"timeseries": []}}, request=httpx.Request("GET", weather.API))
    with patch.object(weather.httpx, "get", return_value=reply) as get:
        weather._download(LAHORE, "example.com")
    assert get.call_args.kwargs["params"] == {"lat": "31.56", "lon": "74.35"}
    assert get.call_args.kwargs["headers"]["User-Agent"].endswith(" example.com")


def test_city_comes_from_the_command_then_memory(config):
    skill = Weather(config)
    assert skill.check() == "Which city's weather do you want?"
    config.memory.save({"city": "Karachi"})
    with patch.object(weather, "forecast", return_value=[]) as get:
        skill.run()
        skill.run(city="Multan")
    assert [c.args[0].name for c in get.call_args_list] == ["Karachi", "Multan"]


def test_service_down_and_unknown_city(config):
    with patch.object(weather, "forecast", side_effect=httpx.ConnectError("x")):
        assert "can't reach" in Weather(config).run(city="Lahore").reply
    assert "can't find" in Weather(config).run(city="Qwertyville").reply
