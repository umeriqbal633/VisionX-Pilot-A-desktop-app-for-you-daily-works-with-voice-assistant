"""The dashboard: panels, pages, saved choices, the key, dropped files and the Stop button."""
import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from assistant.core import files
from assistant.core.config import load_config, load_yaml, merged, save_choice, save_secret
from assistant.core.schedules import ScheduledTask, save_tasks
from assistant.interfaces.hands_free import HandsFree
from assistant.skills.read_file import ReadFile
from assistant.tests.test_hands_free import FakeMic, FakePlayer, FakeText, FakeVoice, FakeWake, quiet
from assistant.ui import app as app_module
from assistant.ui import vitals
from assistant.ui.theme import THEMES, style
from assistant.ui.window import Window


@pytest.fixture
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt):
    w = Window(settings={}, microphones=["Desk mic"], speakers=["Desk speaker"])
    yield w
    w.deleteLater()
    qt.processEvents()


def texts(widget):
    return [c.text() for c in widget.findChildren(QLabel) + widget.findChildren(QPushButton) if not c.isHidden()]


def test_panels_show_real_readings_and_click_through(window):
    opened, typed = [], []
    window.app_wanted.connect(opened.append)
    window.typed.connect(typed.append)
    window.show_news({"cpu": 12, "memory": (95, 16.0), "disk": (81, 90), "battery": (15, False), "apps": [("Chrome", 7), ("Excel", 8)],
                      "tasks": [("Today at 5:00 PM", "chai")], "routines": ["good morning"]})
    assert window.gauges["cpu"].text == "12%" and window.gauges["memory"].alarm and window.gauges["battery"].alarm
    assert "chai" in texts(window.tasks_panel) and "Today at 5:00 PM" in texts(window.tasks_panel)
    [b for b in window.apps_panel.findChildren(QPushButton) if b.text() == "Excel"][0].click()
    [b for b in window.tasks_panel.findChildren(QPushButton) if b.text() == "good morning"][0].click()
    assert opened == [8] and typed == ["good morning"]
    window.show_news({"cpu": None, "apps": None})                     # a failed reading changes nothing
    assert window.gauges["cpu"].text == "12%" and "Excel" in texts(window.apps_panel)
    window.show_news({"battery": None, "apps": []})
    assert window.gauges["battery"].text == "None" and "Excel" not in texts(window.apps_panel)


@pytest.mark.parametrize("width, left, drop", [(1300, True, True), (900, False, True), (420, False, False)])
def test_narrow_windows_keep_the_conversation(window, width, left, drop):
    window.resize(width, 760)
    window._arrange()
    assert (not window.left.isHidden(), not window.drop.isHidden()) == (left, drop)
    assert not window.right.isHidden() and not window.grab().isNull()
    window.open_page("Setup")
    assert window.right.isHidden() == (width < 800)
    window._escape()
    assert window.stack.currentIndex() == 0 and not window.right.isHidden()


def test_pages_report_only_what_the_user_picks(window):
    seen = []
    for page in (window.setup_page, window.sound_page, window.look_page):
        page.choice.connect(lambda *c: seen.append(c))
    voice = window.setup_page.voice
    voice.activated.emit(voice.findData("Kore"))
    mic = window.sound_page.microphone
    mic.activated.emit(mic.findData("Desk mic"))
    mic.activated.emit(0)
    window.look_page.calm.click()
    assert seen == [("live", "voice", "Kore"), ("audio", "microphone", "Desk mic"), ("audio", "microphone", None), ("look", "calm", True)]


def test_escape_stops_speech_only_when_no_page_is_open(window):
    stops = []
    window.stop.connect(lambda: stops.append(1))
    window.open_page("Look")
    window._escape()
    assert stops == []
    window._escape()
    assert stops == [1]


def test_urdu_is_right_aligned_and_growing_messages_stay_one(window):
    from PySide6.QtCore import Qt
    window.add_message("visionx", "کروم")
    window.add_message("more", " کھول دیا")
    label = window._growing
    assert label.text() == "کروم کھول دیا" and label.alignment() & Qt.AlignmentFlag.AlignRight
    window.clear()
    assert window._list.count() == 1


def test_every_theme_gives_a_complete_style():
    for theme in THEMES:
        assert "@" not in style(theme)
    assert style("no such theme") == style("Aurora")


# --- choices and the key ----------------------------------------------------------------------
def test_choices_go_over_the_settings_and_leave_them_alone(tmp_path):
    (tmp_path / "settings.yaml").write_text("live:\n  voice: Charon\n  model: m\n", encoding="utf-8")
    config = load_config(tmp_path, tmp_path / ".env")
    save_choice(config.settings, "live", "voice", "Kore", tmp_path / "choices.yaml")
    save_choice(config.settings, "look", "theme", "Ocean", tmp_path / "choices.yaml")
    assert config.settings["live"]["voice"] == "Kore"
    again = load_config(tmp_path, tmp_path / ".env").settings
    assert again == {"live": {"voice": "Kore", "model": "m"}, "look": {"theme": "Ocean"}}
    assert load_yaml(tmp_path / "settings.yaml")["live"]["voice"] == "Charon"
    (tmp_path / "choices.yaml").write_text("live: [broken", encoding="utf-8")
    assert load_config(tmp_path, tmp_path / ".env").settings["live"]["voice"] == "Charon"
    assert merged({"a": {"b": 1}}, {"a": 2}) == {"a": 2}


def test_a_key_replaces_only_its_own_line(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# mine\nGROQ_API_KEY=old\nGEMINI_API_KEY=old\n", encoding="utf-8")
    save_secret("GEMINI_API_KEY", "new-key-123", env)
    assert env.read_text(encoding="utf-8") == "# mine\nGROQ_API_KEY=old\nGEMINI_API_KEY=new-key-123\n"
    for bad in ("two words here", "x\nGROQ_API_KEY=stolen", "short", 'quote"quote'):
        with pytest.raises(ValueError):
            save_secret("GEMINI_API_KEY", bad, env)


@pytest.fixture
def app(qt, config, monkeypatch, tmp_path):
    config.settings["scheduler"] = {"file": str(tmp_path / "schedules.yaml")}
    monkeypatch.setattr(app_module, "CHANNEL", "VisionX-unit-test")
    monkeypatch.setattr(app_module, "devices", lambda kind: [])
    monkeypatch.setattr(app_module.startup, "is_on", lambda: False)
    monkeypatch.setattr(app_module, "save_choice", lambda *a: save_choice(*a, tmp_path / "choices.yaml"))
    monkeypatch.setattr(app_module, "save_secret", lambda n, v: save_secret(n, v, tmp_path / ".env"))
    a = app_module.App(qt, MagicMock(), "Ctrl+Alt+Space", config)
    yield a
    a.server.close()
    a.window.deleteLater()


def test_a_good_key_is_saved_and_the_conversation_starts_again(app, tmp_path):
    app.worker.start = MagicMock()
    app.use_key("bad-key-000", "Google didn't accept that key.")
    assert not (tmp_path / ".env").exists() and app.window.setup_page.save_key.isEnabled()
    app.use_key("good-key-111", "")
    assert "GEMINI_API_KEY=good-key-111" in (tmp_path / ".env").read_text(encoding="utf-8")
    assert app.config.secret("GEMINI_API_KEY") == "good-key-111"
    app.worker.start.assert_called_once()


def test_without_a_key_the_setup_page_opens(app, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(app, "show", lambda: None)
    app.fail("Please add a key.")
    assert app.window.stack.currentWidget() is app.window.setup_page


def test_choices_are_used_at_once(app):
    io = app.worker.io = MagicMock()
    app.config.settings["live"] = {"enabled": False}
    app.choose("live", "voice", "Kore")
    io.talk.live.renew.assert_called_once_with(voice="Kore")
    app.choose("live", "follow_seconds", 10)
    app.choose("audio", "microphone", "Desk mic")
    app.choose("audio", "beeps", False)
    assert io.follow_seconds == 10 and io.mic.device == "Desk mic" and io.beeps is False
    app.choose("look", "theme", "Ocean")
    assert app.window.theme == "Ocean"


def test_facts_can_be_forgotten_from_the_window(app):
    app.config.memory.save({"city": "Lahore", "name": "Saad"})
    app.prepare_page("Memory")
    assert "city: Lahore" in texts(app.window.memory_page)
    app.window.memory_page.forget.emit("city")
    assert app.config.memory.all() == {"name": "Saad"}


# --- a dropped file ------------------------------------------------------------------------------
def test_a_dropped_file_can_be_read_but_not_changed(app, tmp_path, monkeypatch):
    monkeypatch.setattr(files.last, "path", None)
    monkeypatch.setattr(files.last, "given", None)
    outside = tmp_path / "elsewhere" / "bill.txt"
    outside.parent.mkdir()
    outside.write_text("Total 500", encoding="utf-8")
    app.config.settings["files"] = {"folders": [str(tmp_path / "docs")]}
    (tmp_path / "docs").mkdir()
    app.take_file(str(outside.parent))
    assert files.last.given is None
    app.take_file(str(outside))
    with patch("assistant.skills.read_file._gemini.ask", return_value="500 rupees") as ask:
        skill = ReadFile(app.config)
        assert skill.check(question="total?") is None and skill.run(question="total?").reply == "500 rupees"
    assert "Total 500" in ask.call_args.args[1][0]["text"]
    from assistant.skills.delete_file import DeleteFile
    assert DeleteFile(app.config).check()                               # still outside the folders


# --- readings --------------------------------------------------------------------------------------
def test_coming_up_is_sorted_and_skips_the_past(config, tmp_path):
    path = tmp_path / "schedules.yaml"
    config.settings["scheduler"] = {"file": str(path)}
    save_tasks(path, [ScheduledTask("a", "daily", "08:00", "open_website", {"target": "x"}, "2026-12-01", description="Every day: YouTube kholo"),
                      ScheduledTask("b", "once", "17:00", "say_reminder", {"text": "chai"}, "2026-12-29"),
                      ScheduledTask("c", "once", "07:00", "say_reminder", {"text": "old"}, "2026-12-29")])
    assert vitals.coming_up(config, datetime(2026, 12, 29, 12, 0)) == [("Today at 5:00 PM", "chai"), ("Every day at 8:00 AM", "YouTube kholo")]


def test_one_failed_reading_does_not_hide_the_others(config, tmp_path, monkeypatch):
    config.settings["scheduler"] = {"file": str(tmp_path / "none.yaml")}
    monkeypatch.setattr(vitals._system, "cpu_percent", lambda: 5)
    monkeypatch.setattr(vitals._system, "memory", MagicMock(side_effect=OSError))
    news = vitals.read(config)
    assert news["cpu"] == 5 and news["memory"] is None and news["apps"] == [] and news["tasks"] == []


# --- the Stop button --------------------------------------------------------------------------------
def test_stop_ends_speech_and_is_not_a_command():
    states = []
    io = HandsFree(FakeMic(quiet(1), lambda: io.close()), FakeWake(), FakeText(), FakeVoice(), FakePlayer(10 ** 6), beeps=False,
                   on_state=states.append)
    io.hush()
    io.say("A long story.")                                              # returns although the player never ends
    assert io.hear() is None and not io._hush.is_set()                  # (None = closed by the test, nothing was heard)


def test_stop_ends_listening():
    from assistant.tests.test_hands_free import speech
    io = HandsFree(FakeMic(speech(9), lambda: None), FakeWake(), FakeText(), FakeVoice(), FakePlayer(1), beeps=False)
    io.mic.open()
    io.hush()
    assert io._command() is None and io.mic.frames
