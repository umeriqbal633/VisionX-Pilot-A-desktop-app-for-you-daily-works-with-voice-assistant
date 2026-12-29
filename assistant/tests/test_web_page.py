"""The web page in front: no test touches a real browser."""
from unittest.mock import MagicMock, patch

import pytest

from assistant.core.brain import Decision
from assistant.skills import _gemini, _page, routine
from assistant.skills._page import Item
from assistant.skills._windows import Window
from assistant.skills.base import Result
from assistant.skills.web_page import KEYS, NO_BROWSER, WebPage

CHROME = Window(1, "Shop - Google Chrome", "Google Chrome", "chrome", 5)
THINGS = [Item("Home", "link"), Item("Buy now", "button"), Item("Contact us", "link"), Item("Help", "link"), Item("Help", "button"),
          Item("Red lamp", "link"), Item("Blue lamp", "link"), Item("Home", "link")]


@pytest.fixture
def page(config):
    with patch.object(_page, "browser", return_value=CHROME), patch.object(_page, "items", return_value=THINGS), \
            patch.object(_page, "press", return_value=True) as press:
        yield WebPage(config), press


def test_only_a_browser_in_front_counts(config):
    with patch.object(_page._windows, "front_window", return_value=Window(2, "x", "Notepad", "notepad", 3)):
        assert _page.browser() is None and WebPage(config).check(action="reload") == NO_BROWSER
        assert WebPage(config).run(action="close_tab") == Result(False, NO_BROWSER)


def test_every_key_action(page):
    skill, _ = page
    assert set(skill.parameters["properties"]["action"]["enum"]) == {"ask", "click", *KEYS}
    with patch.object(_page, "keys", return_value=True) as keys:
        for action, (codes, done) in KEYS.items():
            assert skill.check(action=action) is None and not skill.needs_confirm(action=action)
            assert skill.run(action=action) == Result(True, done) and keys.call_args.args == (CHROME, *codes)
        keys.return_value = False
        assert not skill.run(action="new_tab").ok and not skill.run(action="format").ok


def test_a_link_is_followed_and_a_button_waits_for_a_yes(page):
    skill, press = page
    assert skill.check(action="click", text="contact") is None and not skill.needs_confirm(action="click", text="contact")
    assert skill.run(action="click", text="contact").ok and press.call_args.args[0].name == "Contact us"
    assert skill.check(action="click", text="buy now") is None and skill.needs_confirm(action="click", text="buy now")
    assert "Buy now" in skill.confirm_prompt(action="click", text="buy")
    assert skill.check(action="click", text="help") is None and skill.needs_confirm(action="click")     # both kinds: the careful one


def test_nothing_is_guessed_or_pressed_twice(page):
    skill, press = page
    assert skill.check(action="click", text="lamp") == "Which one: Red lamp or Blue lamp?"
    assert "can't see" in skill.check(action="click", text="delete") and skill.check(action="click", text="").endswith("?")
    assert skill.needs_confirm(action="click", text="delete") and not skill.run(action="click", text="delete").ok
    press.assert_not_called()
    skill.check(action="click", text="home")
    assert skill.run(action="click", text="home").ok and not skill.run(action="click", text="home").ok
    with patch.object(_page, "items", side_effect=OSError):
        assert "couldn't read" in skill.check(action="click", text="home")


def test_a_question_sends_the_page_without_secret_lines(page):
    skill, _ = page
    with patch.object(_page, "text", return_value="Lamp 1200\nCard 4111 1111 1111 1111\nShips Friday"), \
            patch.object(_gemini, "ask", return_value="It costs 1200.") as ask:
        assert skill.run(action="ask", text="price?").reply == "It costs 1200."
    sent = ask.call_args.args[1][0]["text"]
    assert "Ships Friday" in sent and "4111" not in sent
    with patch.object(_page, "text", return_value=""), patch.object(_gemini, "ask") as ask:
        assert not skill.run(action="ask").ok
    ask.assert_not_called()


def test_not_part_of_a_routine(config):
    skill = routine.Routine(config)
    skill.brain = MagicMock(decide=lambda c: Decision("web_page", {"action": "reload"}))
    skill.registry = {"web_page": WebPage(config)}
    assert "can't be part of a routine" in skill._work_out("reload")[1]
