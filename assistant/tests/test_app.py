"""The window, tray and start-up switch, drawn off screen."""
import os
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QLabel

from assistant.core import startup
from assistant.main import Session
from assistant.ui.window import TEXTS, Window


@pytest.fixture
def window():
    qt = QApplication.instance() or QApplication([])
    w = Window()
    yield w
    w.deleteLater()
    qt.processEvents()


def test_typing_and_answer_buttons(window):
    sent = []
    window.typed.connect(sent.append)
    window.box.setText("  chrome kholo ")
    window._send()
    window._send()                                     # empty: nothing is sent
    window.set_question(True)
    assert not window.answers.isHidden()
    window.yes.click()
    assert sent == ["chrome kholo", "yes"] and window.answers.isHidden()


def test_messages_are_plain_text_and_limited(window):
    window.add_message("visionx", "<b>hi</b>")
    bubble = [b for b in window.findChildren(QLabel) if b.text() == "<b>hi</b>"][0]
    from PySide6.QtCore import Qt
    assert bubble.textFormat() == Qt.TextFormat.PlainText
    for i in range(window.KEEP + 20):
        window.add_message("you", str(i))
    assert window._list.count() <= window.KEEP


def test_every_state_can_be_drawn(window):
    for state in TEXTS:
        window.set_state(state)
        assert not window.grab().isNull() and window.status.text()


def test_closing_hides_and_keeps_running(window):
    told = []
    window.closed_to_tray.connect(lambda: told.append(1))
    window.show()
    window.close()
    assert window.isHidden() and told == [1]


def test_switches_only_report_clicks(window):
    seen = []
    window.startup_switched.connect(seen.append)
    window.set_switch(window.startup, True)
    assert seen == []
    window.startup.click()
    assert seen == [False]


def test_start_with_windows():
    saved = {}
    reg = MagicMock()
    reg.SetValueEx.side_effect = lambda k, name, r, kind, value: saved.__setitem__(name, value)
    reg.DeleteValue.side_effect = lambda k, name: saved.pop(name)
    reg.QueryValueEx.side_effect = lambda k, name: (saved[name], 1) if name in saved else (_ for _ in ()).throw(OSError())
    with patch.object(startup, "_registry", return_value=reg):
        assert not startup.is_on()
        assert startup.switch(True) and startup.is_on()
        assert saved["VisionX"].endswith('VisionX.pyw" --hidden') and "pythonw.exe" in saved["VisionX"]
        assert startup.switch(False) and not startup.is_on()


def test_an_unanswered_question_is_forgotten():
    io = MagicMock(question_expired=True)
    io.listen.side_effect = ["", None]
    session = Session(io, MagicMock(), MagicMock(), MagicMock())
    session.pending = ("move notes", "Which folder?", None)
    session.run()
    assert session.pending is None


def test_quit_really_ends_it(window):
    asked = []
    window.quit_wanted.connect(lambda: asked.append(1))
    from PySide6.QtWidgets import QPushButton
    next(b for b in window.findChildren(QPushButton) if b.text() == "Quit VisionX").click()
    assert asked == [1]
