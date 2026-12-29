"""A small panel after the user copies a longer text: translate, explain, sum up or correct it with one click.

Nothing is sent anywhere until a button is clicked. Passwords, and what a password manager marks as private, are ignored."""
from __future__ import annotations

import re

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from assistant.core.memory import looks_secret
from assistant.skills import _windows
from assistant.skills.youtube import clipboard_text
from assistant.ui.theme import style

SHORTEST, LONGEST, SECONDS = 40, 20_000, 8
PRIVATE = ("ExcludeClipboardContentFromMonitorProcessing", "Clipboard Viewer Ignore")
ACTIONS = (("Translate", "Translate the text I copied into {language}, or into English if it is already {language}, and tell me what it says"),
           ("Explain", "Explain the text I copied, in {language}"), ("Sum up", "Sum up the text I copied, in {language}"),
           ("Correct", "Correct the grammar and spelling of the text I copied, keep its language, and copy the corrected text"))


def wanted(text: str) -> bool:
    """Longer writing only: no links, code words, passwords or numbers."""
    text = text.strip()
    return (SHORTEST <= len(text) <= LONGEST and len(text.split()) >= 6 and not looks_secret(text)
            and sum(c.isalpha() or c.isspace() for c in text) > .7 * len(text) and not re.fullmatch(r"\S+://\S+", text))


def from_others() -> bool:
    """Copied in another program, and not marked as private."""
    try:
        import win32clipboard
        import win32process
        if any(win32clipboard.IsClipboardFormatAvailable(win32clipboard.RegisterClipboardFormat(n)) for n in PRIVATE):
            return False
        owner = win32clipboard.GetClipboardOwner()
        return not owner or win32process.GetWindowThreadProcessId(owner)[1] not in _windows.own_pids()
    except Exception:
        return False


class ClipPanel(QFrame):
    asked = Signal(str)

    def __init__(self, theme: str, language: str) -> None:
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus, objectName="window")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(style(theme))
        self.setWindowTitle("VisionX")
        page = QVBoxLayout(self)
        page.setContentsMargins(16, 12, 16, 14)
        head = QHBoxLayout()
        head.addWidget(QLabel("Do something with the copied text?", objectName="title"))
        head.addStretch()
        close = QPushButton("Close", objectName="plain", clicked=self.hide)
        head.addWidget(close)
        page.addLayout(head)
        row = QHBoxLayout()
        self.buttons = {}
        for name, command in ACTIONS:
            b = self.buttons[name] = QPushButton(name, objectName="chip")
            b.clicked.connect(lambda _=False, c=command: self._ask(c.format(language=language)))
            row.addWidget(b)
        page.addLayout(row)
        self.timer = QTimer(self, singleShot=True, interval=SECONDS * 1000)
        self.timer.timeout.connect(self._leave)

    def _ask(self, command: str) -> None:
        self.hide()
        self.asked.emit(command)

    def _leave(self) -> None:
        self.timer.start(1500) if self.underMouse() else self.hide()

    def pop(self) -> None:
        self.adjustSize()
        room = QGuiApplication.primaryScreen().availableGeometry()
        self.move(room.right() - self.width() - 16, room.bottom() - self.height() - 16)
        self.show()
        self.timer.start()


class ClipWatcher(QObject):
    """Shows the panel. `on` says whether the user wants it right now."""
    asked = Signal(str)

    def __init__(self, on, settings: dict) -> None:
        super().__init__()
        self.on, self.settings, self._last = on, settings, ""
        self.panel: ClipPanel | None = None
        self._soon = QTimer(self, singleShot=True, interval=250)       # programs copy in several steps
        self._soon.timeout.connect(self.look)
        QGuiApplication.clipboard().dataChanged.connect(lambda: self.on() and self._soon.start())

    def look(self) -> None:
        if not self.on() or not from_others():
            return
        text = clipboard_text()
        if text == self._last or not wanted(text):
            return
        self._last = text
        if self.panel:
            self.panel.hide()
            self.panel.deleteLater()
        self.panel = ClipPanel(self.settings.get("look", {}).get("theme", "Aurora"), self.settings.get("live", {}).get("language", "English"))
        self.panel.asked.connect(self.asked)
        self.panel.pop()

    def stop(self) -> None:
        self._soon.stop()
        if self.panel:
            self.panel.hide()
