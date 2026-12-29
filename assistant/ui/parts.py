"""The drawn pieces of the window: the living logo in the middle, gauges, panels and the file box."""
from __future__ import annotations

import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from assistant.ui.theme import ASSETS, THEMES

LOGO = ASSETS / "logo.svg"
ACTIVE = ("listening", "thinking", "speaking")


def picture(size: int, dot: str | None = None) -> QPixmap:
    """The logo, optionally with a coloured dot for the tray."""
    image = QPixmap(size, size)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(LOGO)).render(p, QRectF(0, 0, size, size))
    if dot:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(dot))
        p.drawEllipse(QRectF(size * .62, size * .62, size * .38, size * .38))
    p.end()
    return image


def faded(colour: str, alpha: int) -> QColor:
    c = QColor(colour)
    c.setAlpha(alpha)
    return c


class Orb(QWidget):
    """The logo inside a ring of petals that move with the voice. Click = speak now."""
    clicked = Signal()
    PETALS = 84

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(150, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click and speak")
        self.setAccessibleName("Speak now")
        self.theme, self.calm = "Aurora", False
        self.loudness = lambda: 0.0                      # set by the app: 0-1
        self._logo = QSvgRenderer(str(LOGO))
        self._state, self._t, self._loud, self._back = "starting", 0.0, 0.0, None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_state(self, state: str) -> None:
        self._state = state
        self._pace()
        self.update()

    def restyle(self, theme: str, calm: bool) -> None:
        self.theme, self.calm, self._back = theme, calm, None
        self._pace()
        self.update()

    def _pace(self) -> None:
        """30 pictures a second while something happens, 8 while waiting, none when nobody sees it."""
        if not self.isVisible() or self._state in ("muted", "failed", "starting") or (self.calm and self._state not in ACTIVE):
            self._timer.stop()
        else:
            self._timer.start(33 if self._state in ACTIVE else 125)

    def showEvent(self, event) -> None:
        self._pace()

    def hideEvent(self, event) -> None:
        self._timer.stop()

    def resizeEvent(self, event) -> None:
        self._back = None

    def _tick(self) -> None:
        self._t += self._timer.interval() / 1000
        target = float(self.loudness()) if self._state in ("listening", "speaking") else 0.0
        self._loud += (target - self._loud) * (.5 if target > self._loud else .18)      # quick up, slow down
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        self.clicked.emit()

    def _petal(self, i: int) -> float:
        """How far petal i reaches out, 0-1."""
        t, a = self._t, i / self.PETALS * math.tau
        if self._state == "thinking":                    # a wave that runs round the ring
            return .12 + .75 * max(0.0, math.cos((a - t * 3.2) % math.tau - math.pi)) ** 6
        wave = .5 + .5 * math.sin(3 * a + 1.7 * t) * math.cos(5 * a - 2.3 * t)
        if self._state in ("listening", "speaking"):
            quick = abs(math.sin(i * 12.9898 + t * 7) * math.cos(i * 4.1 - t * 5))
            return .1 + .12 * wave + self._loud * (.35 * wave + .55 * quick)
        return .07 + .07 * wave

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _, glow, cool, cool2, warm, warm2 = THEMES.get(self.theme, THEMES["Aurora"])
        middle, r = QPointF(self.width() / 2, self.height() / 2), min(self.width(), self.height()) / 2 - 4
        dull = self._state in ("muted", "failed", "starting")
        light = QRadialGradient(middle, r * 1.05)
        light.setColorAt(0, faded(glow, 150 + int(80 * self._loud) if not dull else 70))
        light.setColorAt(1, faded(glow, 0))
        p.fillRect(self.rect(), light)

        ring = QConicalGradient(middle, 90)
        for at, colour in ((0, cool2), (.2, cool), (.38, warm), (.5, warm2), (.62, warm), (.8, cool), (1, cool2)):
            ring.setColorAt(at, QColor("#46517A") if dull else QColor(colour))
        inner = r * .66
        p.setPen(QPen(ring, max(2.0, r * .017), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for i in range(self.PETALS):
            a = i / self.PETALS * math.tau - math.pi / 2
            out = inner + r * .30 * min(1.0, self._petal(i))
            x, y = math.cos(a), math.sin(a)
            p.drawLine(QPointF(middle.x() + x * inner, middle.y() + y * inner), QPointF(middle.x() + x * out, middle.y() + y * out))

        p.setBrush(faded("#050918", 110))
        p.setPen(QPen(ring, 1.4))
        p.drawEllipse(middle, inner * .93, inner * .93)
        p.setBrush(Qt.BrushStyle.NoBrush)
        turn = self._t * (90 if self._state == "thinking" else 14)
        p.setPen(QPen(ring, max(2.0, r * .012), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for start, span, size, way in ((20, 70, .99, 1), (200, 70, .99, 1), (110, 24, .99, 1), (290, 24, .99, 1)):
            box = QRectF(middle.x() - r * size, middle.y() - r * size, 2 * r * size, 2 * r * size)
            p.setOpacity(.55)
            p.drawArc(box, int((start + way * turn) * 16), span * 16)
        p.setOpacity(.4 if dull else 1)
        half = inner * (.62 + .035 * self._loud)
        self._logo.render(p, QRectF(middle.x() - half, middle.y() - half, 2 * half, 2 * half))
        p.end()


class Wave(QWidget):
    """A line under the status that moves with the sound."""

    def __init__(self, orb: Orb) -> None:
        super().__init__()
        self.orb = orb
        self.setFixedHeight(44)
        orb._timer.timeout.connect(self.update)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _, _, cool, cool2, warm, _ = THEMES.get(self.orb.theme, THEMES["Aurora"])
        loud, t, wide, mid = self.orb._loud, self.orb._t, self.width(), self.height() / 2
        path = QPainterPath(QPointF(0, mid))
        for x in range(0, wide + 1, 4):
            edge = math.sin(math.pi * x / max(1, wide)) ** 2
            path.lineTo(x, mid + edge * (1 + 19 * loud) * math.sin(x / 23 + t * 6) * math.cos(x / 61 - t * 2.1))
        p.setPen(QPen(faded(warm if self.orb._state == "speaking" else cool2, 200 if self.orb._state in ACTIVE else 80), 2))
        p.drawPath(path)
        p.end()


class Gauge(QWidget):
    """One round reading of the PC."""

    def __init__(self, label: str) -> None:
        super().__init__()
        self.label, self.value, self.text, self.colours, self.alarm = label, None, "…", ("#1E6BFF", "#22D3FF"), False
        self.setMinimumSize(96, 92)
        self.setAccessibleName(label)

    def show_value(self, value: float | None, text: str, alarm: bool = False) -> None:
        self.value, self.text, self.alarm = value, text, alarm
        self.setToolTip(f"{self.label}: {text}")
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(self.width() - 14, self.height() - 22, 104)
        box = QRectF((self.width() - size) / 2, 5, size, size)
        p.setPen(QPen(faded("#7896FF", 45), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(box, 225 * 16, -270 * 16)
        if self.value:
            sweep = QConicalGradient(box.center(), 270)
            sweep.setColorAt(0, QColor(self.colours[1]))
            sweep.setColorAt(1, QColor(self.colours[0]))
            p.setPen(QPen(QColor("#FF5470") if self.alarm else sweep, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(box, 225 * 16, int(-270 * 16 * min(1.0, self.value / 100)))
        font = p.font()
        font.setFamily("Bahnschrift")
        font.setPixelSize(17)
        p.setFont(font)
        p.setPen(QColor("#F2F5FF"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.text)
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(QColor("#A9B7DD"))
        p.drawText(QRectF(0, box.bottom() - 8, self.width(), 18), Qt.AlignmentFlag.AlignCenter, self.label)
        p.end()


class Panel(QFrame):
    """A titled box with a small tag on the right."""

    def __init__(self, title: str, tag: str = "") -> None:
        super().__init__(objectName="panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 13, 16, 14)
        self.body.setSpacing(9)
        self.tag = QLabel(tag, objectName="tag")
        self.tag.setVisible(bool(tag))
        self.head = QHBoxLayout()
        self.head.addWidget(QLabel(title, objectName="title"))
        self.head.addStretch()
        self.head.addWidget(self.tag)
        self.body.addLayout(self.head)

    def set_tag(self, text: str) -> None:
        self.tag.setText(text)
        self.tag.setVisible(bool(text))


class DropBox(QPushButton):
    """Drop a file here, or click to choose one, and then ask about it."""
    chosen = Signal(str)
    IDLE = "Drop a file here, or click to choose"

    def __init__(self) -> None:
        super().__init__(self.IDLE, objectName="drop")
        self.setAcceptDrops(True)
        self.clicked.connect(self._choose)

    def _choose(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a file to ask about")
        if path:
            self.chosen.emit(path)

    def show_file(self, path: str) -> None:
        name = Path(path).name
        self.setText(self.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, max(120, self.width() - 40)) or self.IDLE)
        self.setToolTip(name)

    def _over(self, on: bool) -> None:
        self.setProperty("over", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event) -> None:
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            self._over(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._over(False)

    def dropEvent(self, event) -> None:
        self._over(False)
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if files:
            event.acceptProposedAction()
            self.chosen.emit(files[0])
