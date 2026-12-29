"""The pages that open from the dock: Setup, Sound, Look, Memory and Phone. They only show and report;
the app (ui/app.py) saves the choices."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QScrollArea,
                               QSlider,                               QVBoxLayout, QWidget)

from assistant.ui.theme import SIZES, THEMES

VOICES = [("Charon", "Charon: calm man"), ("Puck", "Puck: lively man"), ("Fenrir", "Fenrir: strong man"),
          ("Orus", "Orus: firm man"), ("Kore", "Kore: clear woman"), ("Aoede", "Aoede: light woman"),
          ("Leda", "Leda: young woman"), ("Zephyr", "Zephyr: bright woman")]
LANGUAGES = [("Urdu", "Urdu"), ("Punjabi", "Punjabi"), ("English", "English"), ("Pashto", "Pashto"), ("Sindhi", "Sindhi"),
             ("Hindi", "Hindi"), ("Arabic", "Arabic"), ("Turkish", "Turkish"), ("Spanish", "Spanish"), ("French", "French"),
             ("German", "German")]
CHECK_INS = [(0, "Off"), (60, "After 1 quiet hour"), (120, "After 2 quiet hours"), (180, "After 3 quiet hours")]
FOLLOW = [(0, "Off"), (4, "4 seconds"), (6, "6 seconds"), (10, "10 seconds"), (15, "15 seconds")]
DEFAULT = "The one Windows uses"


class Page(QFrame):
    closed = Signal()

    def __init__(self, title: str, about: str = "") -> None:
        super().__init__(objectName="panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 18, 22, 20)
        head = QHBoxLayout()
        head.addWidget(QLabel(title, objectName="status"))
        head.addStretch()
        close = QPushButton("Close")
        close.clicked.connect(self.closed)
        head.addWidget(close)
        outer.addLayout(head)
        if about:
            outer.addWidget(self._words(about))
        inside = QWidget(objectName="inside")
        self.body = QVBoxLayout(inside)
        self.body.setContentsMargins(0, 8, 10, 0)
        self.body.setSpacing(8)
        area = QScrollArea(widgetResizable=True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inside)
        outer.addWidget(area, 1)

    @staticmethod
    def _words(text: str, name: str = "hint") -> QLabel:
        return QLabel(text, objectName=name, wordWrap=True, textFormat=Qt.TextFormat.PlainText)

    def add(self, label: str, widget: QWidget, about: str = "") -> QWidget:
        caption = QLabel(label)
        caption.setBuddy(widget)
        widget.setAccessibleName(label)
        self.body.addWidget(caption)
        self.body.addWidget(widget)
        if about:
            self.body.addWidget(self._words(about))
        self.body.addSpacing(8)
        return widget

    @staticmethod
    def pick(options: list[tuple[Any, str]], current: Any, changed: Any) -> QComboBox:
        box = QComboBox()
        if current is not None and current not in [v for v, _ in options]:
            options = [*options, (current, str(current))]
        for value, text in options:
            box.addItem(text, value)
        box.setCurrentIndex(max(0, box.findData(current)))
        box.activated.connect(lambda i: changed(box.itemData(i)))
        box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        box.wheelEvent = lambda event: event.ignore()        # scrolling the page must not change a choice
        return box


class Setup(Page):
    choice = Signal(str, str, object)                        # section, name, value
    key_entered = Signal(str)

    def __init__(self, settings: dict[str, Any], has_key: bool) -> None:
        super().__init__("Setup")
        live = settings.get("live", {})
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Saved. Paste a new one to change it." if has_key else "Paste your key here")
        self.save_key = QPushButton("Save", objectName="main")
        self.save_key.clicked.connect(self._save)
        self.key.returnPressed.connect(self._save)
        line.addWidget(self.key)
        line.addWidget(self.save_key)
        self.add("Google Gemini key", row, "Free at aistudio.google.com/apikey. It stays on this PC, in VisionX's .env file.")
        self.key.setAccessibleName("Google Gemini key")
        self.key_result = self._words("")
        self.key_result.hide()
        self.body.addWidget(self.key_result)
        self.voice = self.add("Voice", self.pick(VOICES, live.get("voice", "Charon"), lambda v: self.choice.emit("live", "voice", v)))
        self.language = self.add("First language", self.pick(
            LANGUAGES, live.get("language", "English"), lambda v: self.choice.emit("live", "language", v)),
            "Used for greetings and reminders. In a conversation VisionX answers in the language you speak.")
        self.follow = self.add('Go on without "Hey VisionX"', self.pick(
            FOLLOW, int(live.get("follow_seconds", 6)), lambda v: self.choice.emit("live", "follow_seconds", v)),
            "How long the microphone stays open after an answer.")
        company = settings.get("company", {})
        self.check_in = self.add("Ask about my tasks by itself", self.pick(
            CHECK_INS, int(company.get("check_in_minutes", 0) or 0), lambda v: self.choice.emit("company", "check_in_minutes", v)),
            "Only while you use the PC, never in quiet hours or over a game, film or presentation.")
        self.day = QCheckBox("Tell me about my day at the first start", checked=bool(company.get("day_at_start", True)))
        self.day.toggled.connect(lambda on: self.choice.emit("company", "day_at_start", on))
        self.body.addWidget(self.day)
        self.startup = QCheckBox("Start VisionX with Windows")
        self.body.addWidget(self.startup)
        self.body.addStretch()

    def _save(self) -> None:
        key = self.key.text().strip()
        if key:
            self.save_key.setEnabled(False)
            self.show_key_result("Checking the key…")
            self.key_entered.emit(key)

    def show_key_result(self, text: str, saved: bool | None = None) -> None:
        self.key_result.setText(text)
        self.key_result.show()
        if saved is not None:
            self.save_key.setEnabled(True)
        if saved:
            self.key.clear()
            self.key.setPlaceholderText("Saved. Paste a new one to change it.")


class Sound(Page):
    choice = Signal(str, str, object)
    volume_changed = Signal(int)
    test = Signal()

    def __init__(self, settings: dict[str, Any], microphones: list[str], speakers: list[str]) -> None:
        super().__init__("Sound")
        audio = settings.get("audio", {})

        def options(names: list[str]) -> list[tuple[Any, str]]:
            return [(None, DEFAULT), *((n, n) for n in names)]

        self.microphone = self.add("Microphone", self.pick(options(microphones), audio.get("microphone"),
                                                           lambda v: self.choice.emit("audio", "microphone", v)))
        self.heard = lambda: 0.0                             # set by the app: how loud the microphone is, 0-1
        self.meter = self.add("What the microphone hears", QProgressBar(textVisible=False, maximum=100),
                              "Speak: the bar should move. If it stays empty, choose another microphone or switch listening on.")
        self._look = QTimer(self, interval=60)
        self._look.timeout.connect(lambda: self.meter.setValue(int(100 * self.heard())))
        self.speaker = self.add("Loudspeaker", self.pick(options(speakers), audio.get("speaker"),
                                                         lambda v: self.choice.emit("audio", "speaker", v)))
        self.volume = QSlider(Qt.Orientation.Horizontal, maximum=100)
        self.volume.wheelEvent = lambda event: event.ignore()
        self.volume.sliderReleased.connect(lambda: self.volume_changed.emit(self.volume.value()))
        self.volume.actionTriggered.connect(lambda a: a != 7 and self.volume_changed.emit(self.volume.sliderPosition()))  # keys; 7 = drag
        self.add("PC volume", self.volume)
        self.beeps = QCheckBox("Short beep when VisionX starts listening", checked=bool(audio.get("beeps", True)))
        self.beeps.toggled.connect(lambda on: self.choice.emit("audio", "beeps", on))
        self.body.addWidget(self.beeps)
        self.interrupt = QCheckBox("Stop talking when I speak", checked=bool(settings.get("wake", {}).get("interrupt", True)))
        self.interrupt.toggled.connect(lambda on: self.choice.emit("wake", "interrupt", on))
        self.body.addWidget(self.interrupt)
        self.body.addSpacing(8)
        test = QPushButton("Hear VisionX's voice")
        test.clicked.connect(self.test)
        self.body.addWidget(test, alignment=Qt.AlignmentFlag.AlignLeft)
        self.body.addStretch()

    def showEvent(self, event: Any) -> None:
        self._look.start()

    def hideEvent(self, event: Any) -> None:
        self._look.stop()


class Look(Page):
    choice = Signal(str, str, object)

    def __init__(self, settings: dict[str, Any]) -> None:
        super().__init__("Look")
        look = settings.get("look", {})
        self.theme = self.add("Colours", self.pick([(t, t) for t in THEMES], look.get("theme", "Aurora"),
                                                   lambda v: self.choice.emit("look", "theme", v)))
        self.size = self.add("Conversation text", self.pick([(s, s) for s in SIZES], look.get("text", "Normal"),
                                                            lambda v: self.choice.emit("look", "text", v)))
        self.calm = QCheckBox("Calm: no movement while VisionX waits", checked=bool(look.get("calm", False)))
        self.calm.toggled.connect(lambda on: self.choice.emit("look", "calm", on))
        self.body.addWidget(self.calm)
        self.copied = QCheckBox("Offer help when I copy a longer text", checked=bool(look.get("copied_text", True)))
        self.copied.toggled.connect(lambda on: self.choice.emit("look", "copied_text", on))
        self.body.addWidget(self.copied)
        self.body.addStretch()


class MemoryPage(Page):
    forget = Signal(str)
    task_done = Signal(str)
    forget_talk = Signal(str)                               # the note's time, or "" = all conversations

    def __init__(self) -> None:
        super().__init__("Memory", "What VisionX remembers about you, your to-do list, and what you talked about. It is kept on this PC. "
                                   "The parts it needs go to Gemini (or Groq) with your commands.")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        self.body.addLayout(self.rows)
        self.body.addStretch()

    def show_all(self, facts: list[tuple[str, str, str]], tasks: list[str], talks: list[tuple[str, str, str]], saved: bool) -> None:
        """facts = (topic, fact, when learned); talks = (its time, when in words, what about); saved = there is something said."""
        while self.rows.count():
            self.rows.takeAt(0).widget().deleteLater()
        self._title("About you")
        for topic, fact, when in facts:
            self._row(f"{topic}: {fact}", when, "Forget", topic, self.forget)
        if not facts:
            self.rows.addWidget(self._words("Nothing yet. Say “yaad rakho ke…”, or just tell VisionX about yourself."))
        self._title("To do")
        for text in tasks:
            self._row(text, "", "Done", text, self.task_done)
        if not tasks:
            self.rows.addWidget(self._words("Nothing yet. Say “mujhe assignment karna hai, likh lo”."))
        self._title("Earlier conversations")
        for at, when, about in talks:
            self._row(about, when, "Forget", at, self.forget_talk)
        if not talks:
            self.rows.addWidget(self._words("A short note appears here a few minutes after a conversation."))
        if saved:
            everything = QPushButton("Forget all conversations", objectName="plain")

            def sure() -> None:                             # a second click, so one slip can't delete them
                if everything.text().startswith("Forget"):
                    everything.setText("Click again to delete them all")
                else:
                    self.forget_talk.emit("")
            everything.clicked.connect(sure)
            self.rows.addWidget(everything)

    def _title(self, text: str) -> None:
        self.rows.addWidget(QLabel(text, objectName="who"))

    def _row(self, text: str, small: str, action: str, value: str, signal: Any) -> None:
        row = QFrame(objectName="panel")
        line = QHBoxLayout(row)
        line.setContentsMargins(14, 8, 8, 8)
        words = QVBoxLayout()
        words.setSpacing(1)
        words.addWidget(self._words(text, "fact"))
        if small:
            words.addWidget(self._words(small))
        line.addLayout(words, 1)
        button = QPushButton(action, objectName="plain")
        button.setAccessibleName(f"{action} {text}")
        button.clicked.connect(lambda _=False: signal.emit(value))
        line.addWidget(button)
        self.rows.addWidget(row)


def qr_picture(text: str, size: int = 230) -> QPixmap:
    import segno
    rows = [list(r) for r in segno.make(text, error="m").matrix_iter(border=3)]
    image = QImage(len(rows), len(rows), QImage.Format.Format_RGB32)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            image.setPixelColor(x, y, QColor("#0A0E1C" if dark else "#FFFFFF"))
    scale = max(1, size // len(rows))                       # whole pixels, so that cameras read it easily
    return QPixmap.fromImage(image.scaled(len(rows) * scale, len(rows) * scale))


class Phone(Page):
    switched = Signal(bool)
    new_code = Signal()

    def __init__(self) -> None:
        super().__init__("Phone", "Control VisionX from your phone: type or dictate commands, answer yes or no, and read its "
                                  "replies. The phone must be on the same Wi-Fi as this PC.")
        self.on = QCheckBox("Let my phone control VisionX")
        self.on.toggled.connect(self.switched)
        self.body.addWidget(self.on)
        self.code = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.code.setAccessibleName("QR code for your phone")
        self.help = self._words("")
        self.again = QPushButton("Disconnect all phones")
        self.again.clicked.connect(self.new_code)
        self.body.addWidget(self.code)
        self.body.addWidget(self.help)
        self.body.addWidget(self.again, alignment=Qt.AlignmentFlag.AlignLeft)
        self.body.addStretch()
        self.show_link("")

    def show_link(self, link: str, problem: str = "") -> None:
        for part in (self.code, self.again):
            part.setVisible(bool(link))
        self.code.setPixmap(qr_picture(link) if link else QPixmap())
        self.help.setVisible(bool(link or problem))
        self.help.setText(problem or "1. Point your phone's camera at the code and open the link. You can add the page to your home "
                                     "screen.\n2. If Windows asks about the network, allow VisionX.\n3. Keep this code private: whoever "
                                     "scans it can control this PC. Switch this off on Wi-Fi you don't trust, because others there "
                                     "could read the conversation.")
