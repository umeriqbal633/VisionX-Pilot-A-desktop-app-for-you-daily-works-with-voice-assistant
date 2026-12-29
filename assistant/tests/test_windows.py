from unittest.mock import patch

import pytest

from assistant.core.undo import history
from assistant.skills import _windows
from assistant.skills._windows import Window, find
from assistant.skills.base import Ask
from assistant.skills.close_app import CloseApp
from assistant.skills.undo import Undo
from assistant.skills.window_control import WindowControl

REAL_CLOSE = _windows.close       # conftest blocks it during tests
CHROME = Window(1, "Inbox - Google Chrome", "Google Chrome", "chrome", 10)
CHROME2 = Window(2, "News - Google Chrome", "Google Chrome", "chrome", 10)
WORD = Window(3, "Letter", "Microsoft Word", "winword", 11)
CODE = Window(4, "main.py", "Visual Studio Code", "code", 12)
STUDIO = Window(5, "App", "Visual Studio 2026", "devenv", 13)
TERMINAL = Window(6, "VisionX", "Windows Terminal", "windowsterminal", 99)
ALL = [CHROME, WORD, CHROME2, CODE, STUDIO, TERMINAL]


@pytest.fixture
def desktop():
    with patch.object(_windows, "list_windows", return_value=ALL), \
            patch.object(_windows, "own_pids", return_value={99}), \
            patch.object(_windows, "is_minimized", return_value=False), \
            patch.object(_windows, "placement", return_value="old"), \
            patch.object(_windows, "put_back", return_value=True) as put_back:
        yield put_back


@pytest.mark.parametrize("spoken, expected", [
    ("chrome", [CHROME, CHROME2]), ("browser", [CHROME, CHROME2]), ("word", [WORD]),
    ("visual studio code", [CODE]), ("code", [CODE]),
])
def test_find_by_what_people_say(config, spoken, expected):
    assert find(spoken, ALL, config.apps) == (expected, None)


def test_find_never_guesses(config):
    windows, question = find("visual", ALL, config.apps)
    assert windows == [] and question == "Which one do you mean: Visual Studio Code or Visual Studio 2026?"
    windows, question = find("microsoft wrd", [WORD], config.apps)
    assert windows == [] and question == Ask("Did you mean Microsoft Word?", {"app": "Microsoft Word"})
    assert find("photoshop", ALL, config.apps)[0] == []


@pytest.mark.parametrize("action, helper", [
    ("maximize", "maximize"), ("focus", "focus"), ("snap_left", "snap"), ("snap_right", "snap")])
def test_acts_on_the_front_window_of_the_app(config, desktop, action, helper):
    with patch.object(_windows, helper, return_value=True) as act:
        assert WindowControl(config).run(action=action, app="chrome").ok
    assert act.call_count == 1 and act.call_args.args[0] == CHROME


def test_minimize_takes_all_windows_of_the_app_and_undo_restores_them(config, desktop):
    with patch.object(_windows, "minimize", return_value=True) as act:
        WindowControl(config).run(action="minimize", app="chrome")
    assert [c.args[0] for c in act.call_args_list] == [CHROME, CHROME2]
    assert Undo(config).run().ok
    assert [c.args for c in desktop.call_args_list] == [(CHROME, "old"), (CHROME2, "old")]


def test_minimize_all_spares_visionx(config, desktop):
    with patch.object(_windows, "minimize", return_value=True) as act:
        WindowControl(config).run(action="minimize_all")
    assert TERMINAL not in [c.args[0] for c in act.call_args_list] and act.call_count == 5


def test_a_refused_change_is_reported(config, desktop):
    with patch.object(_windows, "maximize", return_value=False):
        result = WindowControl(config).run(action="maximize", app="word")
    assert not result.ok and "Microsoft Word" in result.reply and history.pop() is None


def test_no_app_means_the_front_window(config, desktop):
    with patch.object(_windows, "maximize", return_value=True) as act:
        WindowControl(config).run(action="maximize")
    act.assert_called_once_with(CHROME)


def test_next_monitor_needs_two(config, desktop):
    with patch.object(_windows, "monitor_count", return_value=1), patch.object(_windows, "next_monitor") as move:
        assert not WindowControl(config).run(action="next_monitor", app="word").ok
    move.assert_not_called()


def test_list(config, desktop):
    assert WindowControl(config).run(action="list").reply.startswith("Open now: Google Chrome, Microsoft Word")


def test_close_reads_back_and_closes_exactly_that(config, desktop):
    skill = CloseApp(config)
    assert skill.risk == "confirm" and skill.check(app="chrome") is None
    assert skill.confirm_prompt(app="chrome") == "Close Google Chrome (2 windows)?"
    # A window opened after the question is not part of the yes.
    with patch.object(_windows, "list_windows", return_value=[*ALL, Window(9, "New", "Google Chrome", "chrome", 10)]), \
            patch.object(_windows, "close", return_value=[]) as close:
        assert skill.run(app="chrome").reply == "Closed Google Chrome."
    close.assert_called_once_with([CHROME, CHROME2])
    assert Undo(config).run().reply == "I can't undo closing Google Chrome."


def test_close_everything_except(config, desktop):
    skill = CloseApp(config)
    assert skill.check(all_except=["chrome", "word"]) is None
    assert skill.confirm_prompt(all_except=["chrome", "word"]) == "Close Visual Studio Code and Visual Studio 2026?"
    with patch.object(_windows, "close", return_value=[]) as close:
        skill.run(all_except=["chrome", "word"])
    close.assert_called_once_with([CODE, STUDIO])


def test_close_nothing_when_the_app_to_keep_is_unknown(config, desktop):
    question = CloseApp(config).check(all_except=["photoshop"])
    assert question and not CloseApp(config).run(all_except=["photoshop"]).ok      # _windows.close is blocked


def test_a_misheard_app_to_keep_is_not_offered_as_a_yes(config, desktop):
    question = CloseApp(config).check(all_except=["microsoft wrd"])
    assert isinstance(question, str) and "Microsoft Word" in question


def test_close_needs_a_target_and_never_closes_visionx(config, desktop):
    assert CloseApp(config).check() == "Which app should I close?"
    assert "exit" in CloseApp(config).check(app="windows terminal")


def test_close_says_when_an_app_stays_open(config, desktop):
    with patch.object(_windows, "close", return_value=[WORD]):
        result = CloseApp(config).run(app="word")
    assert not result.ok and "unsaved" in result.reply


def test_front_window_skips_visionx_and_minimized():
    with patch.object(_windows, "list_windows", return_value=[TERMINAL, WORD, CODE]), \
            patch.object(_windows, "own_pids", return_value={99}), \
            patch.object(_windows, "is_minimized", side_effect=lambda w: w == WORD):
        assert _windows.front_window() == CODE


def test_closing_only_sends_the_polite_close_message():
    real_close = REAL_CLOSE
    with patch("win32gui.PostMessage") as post, patch("win32gui.IsWindow", return_value=False):
        assert real_close([WORD], seconds=0) == []
    post.assert_called_once_with(WORD.hwnd, _windows.WM_CLOSE, 0, 0)
