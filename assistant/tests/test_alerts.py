from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import httpx
import pytest

from assistant.core import alerts
from assistant.core.alerts import Alert, Reading, Watcher, is_quiet, look
from assistant.core.undo import history
from assistant.skills import _system, weather
from assistant.skills.alert import AlertSkill
from assistant.tests.test_hands_free import Always, make, quiet, speech

real_rate = alerts.rate


def watcher(config, tmp_path, readings, alert):
    alerts.save(alerts.path_for(config), [alert])
    now, told = [datetime(2026, 12, 28, 12).timestamp()], []
    w = Watcher(config, lambda text, aloud: told.append((text, aloud)), tmp_path / "state.json", lambda: now[0],
                lambda a, c, last: readings.pop(0))
    return w, told, now


def test_told_once_then_again_after_it_was_over(config, tmp_path):
    on, off, maybe = Reading(True, "low!"), Reading(False), Reading(None)
    w, told, now = watcher(config, tmp_path, [on, on, maybe, on, off, on], Alert("battery_low", 20))
    for _ in range(6):
        w.check()
        now[0] += 61
    assert [t for t, _ in told] == ["low!", "low!"]


def test_not_due_yet_is_not_looked_at_and_restart_does_not_repeat(config, tmp_path):
    on = Reading(True, "low!")
    w, told, now = watcher(config, tmp_path, [on, on], Alert("battery_low", 20))
    w.check()
    w.check()                                          # same moment: the second reading isn't used
    again = Watcher(config, lambda *a: told.append(a), tmp_path / "state.json", lambda: now[0] + 61, lambda *a: on)
    again.check()
    assert len(told) == 1


def test_internet_needs_two_looks_and_says_when_it_is_back(config, tmp_path):
    lost, fine = Reading(True, "lost", over="back"), Reading(False, over="back")
    w, told, now = watcher(config, tmp_path, [lost, fine, lost, lost, lost, fine], Alert("internet"))
    for _ in range(6):
        w.check()
        now[0] += 31
    assert [t for t, _ in told] == ["lost", "back"]


def test_new_occasion_is_told_and_unknown_is_retried_soon(config, tmp_path):
    w, told, now = watcher(config, tmp_path, [Reading(True, "a", "mon"), None, Reading(True, "b", "tue")], Alert("rain"))
    w.check()
    now[0] += 3601
    w.check()
    now[0] += 301
    w.check()
    assert [t for t, _ in told] == ["a", "b"]


def test_quiet_hours(config, tmp_path):
    at = lambda h, m=0: datetime(2026, 12, 28, h, m)
    assert is_quiet("23:00-07:00", at(23)) and is_quiet("23:00-07:00", at(3)) and not is_quiet("23:00-07:00", at(7))
    assert is_quiet("13:00-14:00", at(13, 59)) and not is_quiet(None, at(3)) and not is_quiet("night", at(3))
    config.settings["alerts"]["quiet_hours"] = "11:00-13:00"
    w, told, _ = watcher(config, tmp_path, [Reading(True, "x")], Alert("battery_low", 20))
    w.check()
    assert told == [("x", False)]


@pytest.mark.parametrize("kind, state, on", [
    ("battery_low", (20, False), True), ("battery_low", (22, False), None), ("battery_low", (30, False), False),
    ("battery_low", (10, True), False), ("battery_full", (96, True), True), ("battery_full", (96, False), None),
    ("battery_full", (80, False), False)])
def test_battery(config, kind, state, on):
    with patch.object(_system, "battery", return_value=state):
        assert look(Alert(kind, 20 if kind == "battery_low" else 95), config).on is on
    with patch.object(_system, "battery", return_value=None):
        assert look(Alert(kind, 20), config) is None


def test_rate_alert_and_gold_units(config):
    with patch.object(alerts, "rate", return_value=290.4):
        reading = look(Alert("rate", 290, True, "USD", "PKR"), config)
        assert reading.on and reading.text == "The dollar is now 290.40 PKR, above your 290."
        assert look(Alert("rate", 291, True, "USD", "PKR"), config).on is None        # too close to call it over
        assert look(Alert("rate", 280, False, "USD", "PKR"), config).on is False
    response = MagicMock(status_code=200)
    response.json.return_value = {"rate": 311034.768}
    with patch.object(alerts.httpx, "get", return_value=response) as get:
        assert real_rate("XAU", "PKR", "gram") == pytest.approx(10000)
        assert real_rate("XAU", "PKR", "tola") == pytest.approx(116638.038)
        assert real_rate("USD/../x", "PKR") is None and get.call_count == 2
    with patch.object(alerts.httpx, "get", side_effect=httpx.ConnectError("x")):
        assert real_rate("USD", "PKR") is None


def test_rain(config):
    config.settings["weather"] = {"country": "PK"}
    start = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    hour = lambda i, mm: {"time": (start + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                          "data": {"next_1_hours": {"details": {"precipitation_amount": mm}}}}
    with patch.object(weather, "forecast", return_value=[hour(1, 0), hour(3, 2.0), hour(4, 1.0), hour(20, 9)]):
        text, day = weather.rain_ahead(config, "Lahore")
        assert "Lahore from about" in text and "3 mm" in text and day
    with patch.object(weather, "forecast", return_value=[hour(1, 0), hour(20, 9)]):
        assert weather.rain_ahead(config, "Lahore") == ("", "")
    assert weather.rain_ahead(config, None) is None


# --- the skill ---

def test_add_list_remove(config):
    skill = AlertSkill(config)
    assert "battery down to 20%" in skill.run(action="list").reply                     # on from the start
    with patch.object(alerts, "rate", return_value=276.8):
        rate = dict(action="add", kind="rate", base="usd", value=290)
        assert skill.check(**rate) is None and not skill.needs_confirm(**rate)
        assert skill.run(**rate).reply == "Alert set: the dollar above 290 PKR (today's daily rate is 276.80)."
        assert "already above" in skill.check(**{**rate, "value": 270, "direction": "above"})
        assert skill.run(**{**rate, "value": 250}).reply.startswith("Alert set: the dollar below 250")
    skill.run(action="add", kind="battery_low", value=30)
    assert "battery down to 30%" in skill.run(action="list").reply and "20%" not in skill.run(action="list").reply
    assert skill.needs_confirm(action="remove")
    assert "Which alert" in skill.check(action="remove", which="dollar")
    assert skill.confirm_prompt(action="remove", which="290") == "Remove the alert for the dollar above 290 PKR?"
    skill.run(action="remove", which="290")
    assert "290" not in skill.run(action="list").reply
    history.pop().restore()
    assert "290" in skill.run(action="list").reply


@pytest.mark.parametrize("params, part", [
    ({}, "What should I tell"), ({"kind": "battery_low", "value": 500}, "from 3 to 95"), ({"kind": "news"}, "Which topic"),
    ({"kind": "rain"}, "Which city"), ({"kind": "rain", "about": "Zzqqville"}, "can't find"), ({"kind": "rate"}, "Which rate")])
def test_add_questions(config, params, part):
    assert part in AlertSkill(config).check(action="add", **params)


# --- saying it ---

def test_announced_when_idle_and_can_be_spoken_over():
    io, log = make(quiet(.5))
    io.interrupt = False
    io.announce("The internet is back.")
    io.announce("Battery low.", aloud=False)
    assert io.listen() is None
    assert ("visionx", "The internet is back.") in log["messages"] and ("visionx", "Battery low.") in log["messages"]
    assert io.voice.said == ["The internet is back."]
    io, _ = make(speech(1) + quiet(1), texts=["volume kam karo"])
    io.echo = Always()
    io.mic.open()
    io.announce("Your battery is at 20%, so please plug in the charger.")
    assert io.listen() == "volume kam karo" and io.wake.asked == 0
