from unittest.mock import patch

import pytest

from assistant.skills import _system
from assistant.skills._windows import Window
from assistant.skills.system_control import SystemControl
from assistant.skills.undo import Undo

SPOTIFY = Window(1, "Song", "Spotify", "spotify", 10)


@pytest.fixture
def pc():
    """A pretend PC: settings live in this dict."""
    state = {"volume": 50, "brightness": 40, "muted": False, "theme": (1, 1), "spotify": 80}
    fakes = {
        "get_volume": lambda: state["volume"], "set_volume": lambda v: state.update(volume=v),
        "get_brightness": lambda: state["brightness"], "set_brightness": lambda v: state.update(brightness=v),
        "is_muted": lambda: state["muted"], "set_muted": lambda v: state.update(muted=v),
        "get_theme": lambda: state["theme"], "set_theme": lambda a, b: state.update(theme=(a, b)),
        "get_app_volume": lambda exe: state.get(exe), "set_app_volume": lambda exe, v: state.update({exe: v}),
    }
    with patch.multiple(_system, **fakes):
        yield state


@pytest.mark.parametrize("action, value, volume", [
    ("volume_set", 30, 30), ("volume_up", None, 60), ("volume_down", None, 40), ("volume_down", 25, 25),
    ("volume_up", 90, 100), ("volume_set", 0, 0), ("volume_set", "70%", 70),
])
def test_volume(config, pc, action, value, volume):
    result = SystemControl(config).run(action=action, value=value)
    assert pc["volume"] == volume
    assert result.ok and result.reply == f"Volume is now {volume}%."


def test_volume_change_mentions_mute(config, pc):
    pc["muted"] = True
    assert "muted" in SystemControl(config).run(action="volume_up").reply


@pytest.mark.parametrize("params", [
    {"action": "volume_set", "value": 5}, {"action": "brightness_up"}, {"action": "mute"},
    {"action": "dark_mode_on"}, {"action": "volume_down", "app": "spotify"},
])
def test_every_setting_can_be_undone(config, pc, params):
    before = dict(pc)
    with patch("assistant.skills._windows.list_windows", return_value=[SPOTIFY]):
        assert SystemControl(config).run(**params).ok
    assert pc != before
    assert Undo(config).run().ok
    assert pc == before


def test_one_apps_volume_leaves_the_pc_alone(config, pc):
    with patch("assistant.skills._windows.list_windows", return_value=[SPOTIFY]):
        result = SystemControl(config).run(action="volume_set", value=20, app="spotify")
    assert pc["spotify"] == 20 and pc["volume"] == 50 and result.reply == "Spotify volume is now 20%."


def test_app_without_sound(config, pc):
    pc["spotify"] = None
    with patch("assistant.skills._windows.list_windows", return_value=[SPOTIFY]):
        result = SystemControl(config).run(action="volume_up", app="spotify")
    assert not result.ok and "isn't playing" in result.reply


def test_screen_that_cannot_be_dimmed(config, pc):
    pc["brightness"] = None
    result = SystemControl(config).run(action="brightness_down")
    assert not result.ok and "can't change" in result.reply


def test_set_without_a_level_asks(config, pc):
    assert SystemControl(config).check(action="volume_set").endswith("?")
    assert SystemControl(config).check(action="volume_up") is None


def test_media_keys_and_lock(config):
    with patch.object(_system, "press_media_key") as press, patch.object(_system, "lock", return_value=True) as lock:
        SystemControl(config).run(action="next_track")
        assert SystemControl(config).run(action="lock").ok
    press.assert_called_once_with("next_track")
    lock.assert_called_once()


def test_unknown_action_does_nothing(config, pc):
    before = dict(pc)
    assert not SystemControl(config).run(action="format_disk").ok
    assert pc == before


def test_undo_with_nothing_to_undo(config):
    assert Undo(config).run().reply == "There's nothing to undo."
