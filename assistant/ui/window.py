"""The VisionX window: the PC on the left, the living logo in the middle, the conversation on the right.
Narrow windows keep only the logo and the conversation."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QKeySequence, QLinearGradient, QPainter, QRadialGradient, QShortcut
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from assistant import __version__
from assistant.core.script import has_arabic
from assistant.ui.pages import Look, MemoryPage, Phone, Setup, Sound
from assistant.ui.parts import DropBox, Gauge, Orb, Panel, Wave, faded, picture
from assistant.ui.theme import THEMES, style
from assistant.ui.video import VideoPage

TEXTS = {"starting": ("STARTING", ""),
         "waiting": ("READY", 'say "Hey VisionX", or hold {hotkey}'),
         "listening": ("LISTENING", "speak now"),
         "thinking": ("THINKING", "one moment"),
         "speaking": ("SPEAKING", "just talk to interrupt"),
         "muted": ("MICROPHONE OFF", "type, or hold {hotkey} to speak"),
         "failed": ("NOT RUNNING", "")}
STATE_COLOURS = {"listening": "#22D3FF", "thinking": "#FFB01F", "speaking": "#FF7A45", "waiting": "#55E8B2", "failed": "#FF5470"}
WIDE, MIDDLE = 1120, 800


class Window(QWidget):
    typed = Signal(str)
    listen_now = Signal()
    stop = Signal()
    quit_wanted = Signal()
    mic_switched = Signal(bool)
    startup_switched = Signal(bool)
    file_given = Signal(str)
    app_wanted = Signal(int)
    page_opened = Signal(str)
    closed_to_tray = Signal()
    seen = Signal(bool)                                # shown or hidden
    KEEP = 200                                         # messages kept on screen
    APPS, TASKS, ROUTINES = 6, 6, 4

    def __init__(self, hotkey: str = "Ctrl+Alt+Space", settings: dict[str, Any] | None = None, has_key: bool = True,
                 microphones: list[str] | None = None, speakers: list[str] | None = None) -> None:
        super().__init__(objectName="window")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.hotkey, self.settings = hotkey, settings if settings is not None else {}
        self.only_video = False                        # the video fills the screen
        self._growing: QLabel | None = None            # the message still being spoken
        self._apps: list | None = None
        self._coming: tuple | None = None
        self._back = None
        self.engine = lambda: "Starting"               # set by the app: which voice is in use
        self.setWindowTitle("VisionX")
        self.setWindowIcon(QIcon(picture(256)))
        room = self.screen().availableGeometry()
        self.resize(min(1360, room.width() * 9 // 10), min(820, room.height() * 9 // 10))
        self.setMinimumSize(380, 600)

        self.middle = self._middle()
        self.left = self._left()
        self.right = self._right()
        self.add_pages(has_key, microphones or [], speakers or [])
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(16)
        for part, stretch in ((self.left, 0), (self.middle, 1), (self.right, 0)):
            self.columns.addWidget(part, stretch)
        page = QVBoxLayout(self)
        page.setContentsMargins(18, 12, 18, 10)
        page.setSpacing(12)
        self.header = QWidget()
        self.header.setLayout(self._header())
        self.header.layout().setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.header)
        page.addLayout(self.columns, 1)
        self.footer = QWidget()
        self.footer.setLayout(self._footer())
        self.footer.layout().setContentsMargins(0, 0, 0, 0)
        page.addWidget(self.footer)
        self._keys()
        self._clock = QTimer(self, interval=1000)
        self._clock.timeout.connect(self._second)
        self.restyle()
        self.set_state("starting")
        self._second()
        self.box.setFocus()

    # --- building ---------------------------------------------------------------------------
    def _header(self) -> QHBoxLayout:
        logo, name = QLabel(), QLabel("VISIONX", objectName="name")
        logo.setPixmap(picture(44))
        self.tagline = QLabel("Your personal assistant", objectName="tagline")
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(name)
        words.addWidget(self.tagline)
        self.pill = QLabel(objectName="pill", alignment=Qt.AlignmentFlag.AlignCenter)
        self.clock, self.date = QLabel(objectName="clock"), QLabel(objectName="tagline")
        when = QVBoxLayout()
        when.setSpacing(0)
        for label in (self.clock, self.date):
            when.addWidget(label, alignment=Qt.AlignmentFlag.AlignRight)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(logo)
        row.addLayout(words)
        row.addStretch()
        row.addWidget(self.pill)
        row.addStretch()
        row.addLayout(when)
        return row

    def _left(self) -> QWidget:
        column = QWidget()
        column.setFixedWidth(296)
        page = QVBoxLayout(column)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(14)
        pc = Panel("THIS PC", "Live")
        grid = QGridLayout()
        self.gauges = {n: Gauge(t) for n, t in (("cpu", "Processor"), ("memory", "Memory"), ("disk", "Disk"), ("battery", "Battery"))}
        for i, gauge in enumerate(self.gauges.values()):
            gauge.setMinimumHeight(118)
            grid.addWidget(gauge, i // 2, i % 2)
        pc.body.addLayout(grid)
        page.addWidget(pc)
        self.apps_panel = Panel("OPEN APPS")
        self.apps_grid = QGridLayout()
        self.apps_grid.setSpacing(8)
        self.apps_panel.body.addLayout(self.apps_grid)
        page.addWidget(self.apps_panel)
        self.tasks_panel = Panel("COMING UP")
        self.tasks_list = QVBoxLayout()
        self.tasks_list.setSpacing(7)
        self.tasks_panel.body.addLayout(self.tasks_list)
        self.tasks_panel.body.addStretch()
        page.addWidget(self.tasks_panel, 1)
        self.show_news({"apps": [], "tasks": [], "routines": []})
        return column

    def _middle(self) -> QWidget:
        self.orb = Orb()
        self.orb.clicked.connect(self.listen_now)
        self.status = QLabel(objectName="status", alignment=Qt.AlignmentFlag.AlignCenter)
        self.hint = QLabel(objectName="hint", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        self.wave = Wave(self.orb)
        core = QWidget()
        page = QVBoxLayout(core)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(4)
        page.addWidget(self.orb, 1)
        page.addWidget(self.status)
        page.addWidget(self.hint)
        page.addWidget(self.wave)
        self.pages: dict[str, QWidget] = {}
        self.stack = QStackedWidget()
        self.stack.addWidget(core)

        dock = QHBoxLayout()
        dock.addStretch()
        self.dock: dict[str, QPushButton] = {}
        for name in ("Video", "Setup", "Sound", "Look", "Memory", "Phone"):
            b = QPushButton(name, objectName="dock", checkable=True)
            b.clicked.connect(lambda _=False, n=name: self.open_page(n))
            self.dock[name] = b
            dock.addWidget(b)
        self.dock["Video"].hide()                      # only while something is playing
        full = QPushButton("Full screen", objectName="dock")
        full.clicked.connect(self.full_screen)
        dock.addWidget(full)
        dock.addStretch()
        self.dock_row = QFrame(objectName="panel")
        self.dock_row.setLayout(dock)
        dock.setContentsMargins(8, 4, 8, 4)

        column = QWidget()
        page = QVBoxLayout(column)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(12)
        page.addWidget(self.stack, 1)
        page.addWidget(self.dock_row, alignment=Qt.AlignmentFlag.AlignHCenter)
        return column

    def add_pages(self, has_key: bool, microphones: list[str], speakers: list[str]) -> None:
        self.setup_page, self.sound_page = Setup(self.settings, has_key), Sound(self.settings, microphones, speakers)
        self.look_page, self.memory_page, self.phone_page = Look(self.settings), MemoryPage(), Phone()
        self.video_page = VideoPage()
        self.video_page.on_air.connect(self.dock["Video"].setVisible)
        self.video_page.full.connect(self.cinema)
        self.video_page.trouble.connect(lambda text: self.add_message("note", text))
        self.startup: QCheckBox = self.setup_page.startup
        self.startup.toggled.connect(self.startup_switched)
        for name, page in (("Setup", self.setup_page), ("Sound", self.sound_page), ("Look", self.look_page), ("Memory", self.memory_page),
                           ("Phone", self.phone_page), ("Video", self.video_page)):
            page.closed.connect(self.close_page)
            self.pages[name] = page
            self.stack.addWidget(page)

    def _right(self) -> QWidget:
        column = QWidget()
        page = QVBoxLayout(column)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(14)
        talk = Panel("CONVERSATION")
        clear = QPushButton("Clear", objectName="plain")
        clear.clicked.connect(self.clear)
        talk.head.addWidget(clear)
        self._list = QVBoxLayout()
        self._list.setSpacing(12)
        self._list.setContentsMargins(0, 0, 8, 0)
        self._list.addStretch()
        inside = QWidget(objectName="inside")
        inside.setLayout(self._list)
        self.scroll = QScrollArea(widgetResizable=True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(inside)
        bar = self.scroll.verticalScrollBar()
        self._at_end = True                                # stay put while the user reads further up
        bar.valueChanged.connect(lambda v: setattr(self, "_at_end", v >= bar.maximum() - 40))
        bar.rangeChanged.connect(lambda _, end: self._at_end and bar.setValue(end))
        talk.body.addWidget(self.scroll, 1)

        self.yes, self.no = QPushButton("Yes", objectName="main"), QPushButton("No")
        self.yes.clicked.connect(lambda: self._answer("yes"))
        self.no.clicked.connect(lambda: self._answer("no"))
        self.answers = QFrame()
        row = QHBoxLayout(self.answers)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.yes)
        row.addWidget(self.no)
        self.answers.hide()
        talk.body.addWidget(self.answers)
        page.addWidget(talk, 1)

        self.ask_panel = ask = Panel("COMMAND")
        ask.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.drop = DropBox()
        self.drop.chosen.connect(self.file_given)
        ask.body.addWidget(self.drop)
        self.box = QLineEdit(placeholderText="Type a command or question")
        self.box.setAccessibleName("Command or question")
        self.box.returnPressed.connect(self._send)
        send = QPushButton("Send", objectName="main")
        send.clicked.connect(self._send)
        row = QHBoxLayout()
        row.addWidget(self.box)
        row.addWidget(send)
        ask.body.addLayout(row)
        self.mic = QPushButton("Listening on", objectName="mic", checkable=True, checked=True)
        self.mic.setToolTip('Listen for "Hey VisionX" (F4)')
        self.mic.toggled.connect(self._mic_text)
        self.mic.toggled.connect(self.mic_switched)
        halt = QPushButton("Stop", objectName="stop")
        halt.setToolTip("Stop talking (Esc)")
        halt.clicked.connect(self.stop)
        row = QHBoxLayout()
        row.addWidget(self.mic, 1)
        row.addWidget(halt, 1)
        ask.body.addLayout(row)
        page.addWidget(ask)
        return column

    def _footer(self) -> QHBoxLayout:
        self.engine_label = QLabel(objectName="small")
        self.keys_label = QLabel("F4 microphone  ·  F11 full screen  ·  Esc stop", objectName="small")
        leave = QPushButton("Quit VisionX", objectName="plain")
        leave.setToolTip("Closing the window only hides it; this ends VisionX")
        leave.clicked.connect(self.quit_wanted)
        row = QHBoxLayout()
        row.addWidget(self.engine_label)
        row.addWidget(leave)
        row.addStretch()
        row.addWidget(self.keys_label)
        return row

    def _keys(self) -> None:
        for key, act in (("F4", self.mic.toggle), ("F11", self.full_screen), ("Esc", self._escape)):
            QShortcut(QKeySequence(key), self, activated=act)

    # --- what the user does ------------------------------------------------------------------
    def _send(self) -> None:
        text = self.box.text().strip()
        if text:
            self.box.clear()
            self.typed.emit(text)

    def _answer(self, answer: str) -> None:
        self.answers.hide()
        self.typed.emit(answer)

    def _escape(self) -> None:
        if self.only_video:
            self.video_page.do("small")
        elif self.stack.currentIndex():
            self.close_page()
        else:
            self.stop.emit()

    def _mic_text(self, on: bool) -> None:
        self.mic.setText("Listening on" if on else "Listening off")

    def open_page(self, name: str) -> None:
        if self.stack.currentWidget() is self.pages.get(name):
            return self.close_page()
        if name in self.pages:
            self.page_opened.emit(name)
            self.stack.setCurrentWidget(self.pages[name])
        self._show_dock()
        self._arrange()

    def close_page(self) -> None:
        """Back to the logo; a video goes on, like music."""
        if self.only_video:
            self.video_page.do("small")
        self.stack.setCurrentIndex(0)
        self._show_dock()
        self._arrange()
        self.box.setFocus()

    def _show_dock(self) -> None:
        for name, b in self.dock.items():
            b.setChecked(self.stack.currentWidget() is self.pages.get(name))

    def cinema(self, on: bool) -> None:
        """Only the video, on the whole screen, and back."""
        if on:
            self._was_full = self.isFullScreen()
            self.stack.setCurrentWidget(self.video_page)
        self.only_video = on
        self._arrange()
        if on:
            self.showFullScreen()
        elif not self._was_full:
            self.showNormal()

    def full_screen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    # --- what VisionX shows -------------------------------------------------------------------
    def set_state(self, state: str, detail: str = "") -> None:
        title, hint = TEXTS.get(state, TEXTS["waiting"])
        self.status.setText(title)
        self.hint.setText(detail or hint.format(hotkey=self.hotkey))
        self.pill.setText(f"<span style='color:{STATE_COLOURS.get(state, '#8D9AC0')}'>●</span>&nbsp; {title}")
        self.orb.set_state(state)

    def set_question(self, waiting: bool) -> None:
        self.answers.setVisible(waiting)

    def set_switch(self, box: Any, on: bool) -> None:
        """Show a switch's real position without reporting it as a click."""
        box.blockSignals(True)
        box.setChecked(on)
        box.blockSignals(False)
        if box is self.mic:
            self._mic_text(on)

    def add_message(self, who: str, text: str) -> None:
        """`who` is you, visionx, note, or "more": the last VisionX message goes on."""
        if who == "more":
            if self._growing is not None:
                self._growing.setText(self._growing.text() + text)
                self._side(self._growing)
                return
            who = "visionx"
        entry = QWidget()
        page = QVBoxLayout(entry)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(3)
        if who != "note":
            name = "YOU" if who == "you" else "VISIONX"
            page.addWidget(QLabel(f"{name}   {datetime.now():%I:%M %p}".replace("   0", "   "), objectName="who" if who == "you" else "whox"))
        words = QLabel(text, objectName=who, wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        words.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._side(words)
        page.addWidget(words)
        self._growing = words if who == "visionx" else None
        if who == "you":
            self._at_end = True
        self._list.addWidget(entry)
        if self._list.count() > self.KEEP:
            self._list.takeAt(1).widget().deleteLater()

    @staticmethod
    def _side(words: QLabel) -> None:
        """Urdu is read from the right."""
        right = has_arabic(words.text()[:40])
        words.setAlignment(Qt.AlignmentFlag.AlignAbsolute | (Qt.AlignmentFlag.AlignRight if right else Qt.AlignmentFlag.AlignLeft))

    def clear(self) -> None:
        self._growing = None
        while self._list.count() > 1:
            self._list.takeAt(1).widget().deleteLater()

    def show_news(self, news: dict[str, Any]) -> None:
        """New readings from ui/vitals.py; a missing one is left as it was."""
        g = self.gauges
        if (cpu := news.get("cpu")) is not None:
            g["cpu"].show_value(cpu, f"{cpu}%", cpu > 90)
        if memory := news.get("memory"):
            g["memory"].show_value(memory[0], f"{memory[0]}%", memory[0] > 90)
        if disk := news.get("disk"):
            g["disk"].show_value(disk[0], f"{disk[0]}%", disk[1] < 10)
            g["disk"].setToolTip(f"{disk[1]} GB free")
        if "battery" in news:
            level = news["battery"]
            g["battery"].show_value(level[0] if level else None, f"{level[0]}%" if level else "None", bool(level and level[0] <= 20 and not level[1]))
            if level:
                g["battery"].setToolTip("Charging" if level[1] else "On battery")
        if news.get("apps") is not None and news["apps"] != self._apps:
            self._apps = news["apps"]
            self._show_apps(self._apps)
        if news.get("tasks") is not None and news.get("routines") is not None and (news["tasks"], news["routines"]) != self._coming:
            self._coming = (news["tasks"], news["routines"])
            self._show_coming(*self._coming)

    @staticmethod
    def _empty(layout: Any) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().hide()                   # deleted later, but gone now
                item.widget().deleteLater()

    def _chip(self, text: str, width: int = 120) -> QPushButton:
        b = QPushButton(objectName="chip")
        b.setText(b.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, width - 22))
        b.setToolTip(text)
        b.setAccessibleName(text)
        return b

    def _show_apps(self, apps: list[tuple[str, int]]) -> None:
        self._empty(self.apps_grid)
        self.apps_panel.set_tag(str(len(apps)) if apps else "")
        for i, (name, hwnd) in enumerate(apps[:self.APPS]):
            b = self._chip(name)
            b.clicked.connect(lambda _=False, h=hwnd: self.app_wanted.emit(h))
            self.apps_grid.addWidget(b, i // 2, i % 2)
        if not apps:
            self.apps_grid.addWidget(QLabel("No other windows are open.", objectName="hint"), 0, 0)

    def _show_coming(self, tasks: list[tuple[str, str]], names: list[str]) -> None:
        self._empty(self.tasks_list)
        self.tasks_panel.set_tag(str(len(tasks)) if tasks else "")
        for when, what in tasks[:self.TASKS]:
            entry = QWidget()
            page = QVBoxLayout(entry)
            page.setContentsMargins(0, 0, 0, 0)
            page.setSpacing(0)
            page.addWidget(QLabel(f"{what[:70]}{'…' if len(what) > 70 else ''}", textFormat=Qt.TextFormat.PlainText, wordWrap=True))
            page.addWidget(QLabel(when, objectName="hint"))
            self.tasks_list.addWidget(entry)
        if not tasks:
            self.tasks_list.addWidget(QLabel('Nothing yet. Say "10 minute baad\nchai yaad dilana".', objectName="hint"))
        if names:
            self.tasks_list.addWidget(QLabel("ROUTINES", objectName="whox"))
        for name in names[:self.ROUTINES]:
            b = self._chip(name, 250)
            b.setToolTip(f"Run {name}")
            b.clicked.connect(lambda _=False, n=name: self.typed.emit(n))
            self.tasks_list.addWidget(b)

    def _second(self) -> None:
        now = datetime.now()
        self.clock.setText(f"{now:%I:%M:%S %p}".lstrip("0"))
        self.date.setText(f"{now:%a} {now.day} {now:%b %Y}")
        self.engine_label.setText(f"{self.engine()}  ·  version {__version__}")

    # --- look ----------------------------------------------------------------------------------
    def restyle(self) -> None:
        look = self.settings.get("look", {})
        self.theme = look.get("theme", "Aurora") if look.get("theme") in THEMES else "Aurora"
        self.setStyleSheet(style(self.theme, look.get("text", "Normal")))
        self.orb.restyle(self.theme, bool(look.get("calm", False)))
        for gauge in self.gauges.values():
            gauge.colours = THEMES[self.theme][2:4]
            gauge.update()
        self._back = None
        self.update()

    def _arrange(self) -> None:
        width = self.width()
        narrow = width < MIDDLE
        paging = bool(self.stack.currentIndex())
        for part in (self.header, self.footer, self.dock_row):
            part.setVisible(not self.only_video)
        self.left.setVisible(width >= WIDE and not self.only_video)
        self.columns.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)
        self.right.setMinimumWidth(0 if narrow else 330)
        self.right.setMaximumWidth(16777215 if narrow else 400)
        self.right.setVisible(not (narrow and paging) and not self.only_video)
        self.columns.setStretch(1, 1)
        self.columns.setStretch(2, 4 if narrow else 0)
        self.drop.setVisible(not narrow)
        for part in (self.date, self.tagline, self.keys_label, self.clock):
            part.setVisible(not narrow)
        self.pill.setVisible(width >= 640)
        self.wave.setVisible(not narrow)

    def resizeEvent(self, event) -> None:
        self._back = None
        self._arrange()

    def paintEvent(self, event) -> None:
        if self._back is None or self._back.size() != self.size():
            from PySide6.QtGui import QPixmap
            back, glow, cool, _, _, warm = THEMES[self.theme]
            self._back = QPixmap(self.size())
            self._back.fill(QColor(back))
            p = QPainter(self._back)
            for x, y, colour, strength in ((.45, .30, glow, 150), (.70, .98, warm, 34), (.05, .95, cool, 26)):
                light = QRadialGradient(QPoint(int(self.width() * x), int(self.height() * y)), max(self.width(), self.height()) * .5)
                light.setColorAt(0, faded(colour, strength))
                light.setColorAt(1, faded(colour, 0))
                p.fillRect(self._back.rect(), light)
            line = QLinearGradient(0, 0, self.width(), 0)
            for at, colour in ((0, THEMES[self.theme][2]), (.4, THEMES[self.theme][3]), (.7, THEMES[self.theme][4]), (1, warm)):
                line.setColorAt(at, faded(colour, 190))
            p.fillRect(0, 0, self.width(), 2, line)
            p.end()
        QPainter(self).drawPixmap(0, 0, self._back)

    # --- showing and hiding ----------------------------------------------------------------------
    def showEvent(self, event) -> None:
        self._clock.start()
        self.seen.emit(True)

    def hideEvent(self, event) -> None:
        self._clock.stop()
        self.seen.emit(False)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.seen.emit(not self.isMinimized())
        super().changeEvent(event)

    def closeEvent(self, event) -> None:
        """Closing hides the window; VisionX goes on in the tray until "Quit"."""
        event.ignore()
        self.hide()
        self.closed_to_tray.emit()
