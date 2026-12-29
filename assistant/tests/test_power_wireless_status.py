from types import SimpleNamespace
from unittest.mock import patch

import pytest

from assistant.skills import _system
from assistant.skills.power_control import SAY, PowerControl
from assistant.skills.system_status import SystemStatus
from assistant.skills.wireless import Wireless


def test_power_and_wireless_always_ask_first(config):
    assert PowerControl(config).risk == "confirm" and Wireless(config).risk == "confirm"
    for action in SAY:
        assert PowerControl(config).confirm_prompt(action=action).endswith("?")


@pytest.mark.parametrize("action, flag", [("restart", "/r"), ("shutdown", "/s"), ("sign_out", "/l")])
def test_power_commands_never_force_apps_shut(config, action, flag):
    with patch.object(_system, "_run", return_value=SimpleNamespace(returncode=0)) as run:
        assert PowerControl(config).run(action=action).ok
    args = run.call_args.args[0]
    assert args[0].endswith("shutdown.exe") and flag in args
    assert "/f" not in args and (flag == "/l" or args[args.index("/t") + 1] == "0")   # a delay implies /f


def test_power_refused_and_unknown(config):
    with patch.object(_system, "power", return_value=False):
        assert not PowerControl(config).run(action="restart").ok
    assert not PowerControl(config).run(action="format").ok                 # _run is blocked
    assert PowerControl(config).check(action="format").endswith("?")


def test_wifi_off_warns_that_voice_stops(config):
    assert "can't hear" in Wireless(config).confirm_prompt(radio="wifi", state="off")
    assert Wireless(config).confirm_prompt(radio="bluetooth", state="on") == "Turn Bluetooth on?"


@pytest.mark.parametrize("output, ok, words", [
    ("Allowed\n", True, "Wi-Fi is off."), ("Missing\n", False, "can't find Wi-Fi"),
    ("DeniedByUser\n", False, "didn't let me"), ("", False, "didn't let me")])
def test_wireless_results(config, output, ok, words):
    with patch.object(_system, "_run", return_value=SimpleNamespace(stdout=output)):
        result = Wireless(config).run(radio="wifi", state="off")
    assert result.ok is ok and words in result.reply


def test_only_known_words_reach_the_radio_script(config):
    assert not Wireless(config).run(radio="wifi'; calc; '", state="off").ok          # _run is blocked
    assert not Wireless(config).run(radio="wifi", state="off'; calc").ok


@pytest.fixture
def readings():
    with patch.multiple(_system, cpu_percent=lambda: 12, memory=lambda: (75, 15.7), disk_free_gb=lambda: 35,
                        battery=lambda: (82, True), uptime_hours=lambda: 216.0,
                        biggest_app=lambda: ("Google Chrome", 4.94)):
        yield


@pytest.mark.parametrize("about, reply", [
    ("battery", "Battery 82%, charging."), ("cpu", "The processor is at 12%."),
    ("memory", "Memory 75% of 16 GB used, most of it by Google Chrome (4.9 GB)."),
    ("disk", "35 GB is free on the main disk."), ("uptime", "The PC has been on for 9 days."),
    (None, "Processor 12%, memory 75% of 16 GB used, 35 GB free, battery 82%, charging, "
           "most of it by Google Chrome (4.9 GB)."),
])
def test_status(config, readings, about, reply):
    assert SystemStatus(config).run(about=about).reply == reply


def test_status_without_a_battery(config, readings):
    with patch.object(_system, "battery", return_value=None):
        assert SystemStatus(config).run(about="battery").reply == "This PC has no battery."
        assert "attery" not in SystemStatus(config).run().reply
