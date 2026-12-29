from unittest.mock import patch

import pytest

from assistant.core import installed_apps
from assistant.core.installed_apps import InstalledApp, best_names
from assistant.skills.base import Ask
from assistant.skills.open_app import OpenApp

NAMES = ["Excel 2016", "Word 2016", "Microsoft Edge", "Git Bash", "Git GUI", "Kdenlive", "Settings", "WSL Settings"]
APPS = tuple(InstalledApp(n, f"id-{n}") for n in NAMES)


@pytest.mark.parametrize("spoken, name", [
    ("excel", "Excel 2016"), ("Microsoft Word", "Word 2016"), ("edge", "Microsoft Edge"),
    ("git bash", "Git Bash"), ("settings", "Settings")])
def test_one_clear_match(spoken, name):
    assert best_names(spoken, NAMES) == ([name], True)


def test_several_or_close_matches_are_only_suggestions():
    assert best_names("git", NAMES) == (["Git Bash", "Git GUI"], False)
    assert best_names("kdenliv", NAMES) == (["Kdenlive"], False)
    assert best_names("photoshop", NAMES) == ([], False)
    assert best_names("", NAMES) == ([], False)


def test_open_app_uses_the_start_menu(config):
    with patch.object(installed_apps, "installed", return_value=APPS), \
            patch.object(installed_apps, "launch") as launch:
        skill = OpenApp(config)
        assert skill.check(app="excel") is None
        assert skill.run(app="excel").reply == "Opening Excel 2016."
        launch.assert_called_once_with(APPS[0])
        assert skill.check(app="kdenliv") == Ask("Did you mean Kdenlive?", {"app": "Kdenlive"})
        assert not skill.run(app="git").ok
    assert launch.call_count == 1


def test_the_users_own_list_wins(config):
    with patch.object(installed_apps, "installed", return_value=(InstalledApp("Chrome", "other"),)), \
            patch("assistant.skills.open_app._launch") as launch:
        OpenApp(config).run(app="chrome")
    launch.assert_called_once_with(r"C:\chrome.exe")


def test_installed_names_are_not_sent_to_the_brain(config):
    with patch.object(installed_apps, "installed", return_value=APPS):
        assert "Kdenlive" not in OpenApp(config).description
