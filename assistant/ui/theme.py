"""Colours and style of the window. A theme is five colours; everything else follows from them."""
from __future__ import annotations

from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"
HEAD = "Bahnschrift, 'Segoe UI'"
TEXT = "'Segoe UI Variable Text', 'Segoe UI'"

# back, back2 (glow), cool pair, warm pair
THEMES = {"Aurora": ("#070B18", "#13265C", "#1E6BFF", "#22D3FF", "#FF5A2A", "#E6249A"),
          "Ocean": ("#04121A", "#0B4152", "#0FA3B1", "#5EF2D6", "#3E8BFF", "#7B6CFF"),
          "Sunset": ("#140A16", "#4A1B44", "#C2378F", "#FF7AA8", "#FF8A3D", "#FFC94D"),
          "Graphite": ("#0C0D10", "#262A33", "#6E8BB5", "#C9D6EA", "#B5835A", "#E2B98A")}
SIZES = {"Small": 13, "Normal": 14, "Large": 17}

_STYLE = """
* { font-family: @TEXT; }
QWidget { color: #E8ECF8; font-size: 14px; }
#window { background: @BACK; }
QLabel, QCheckBox { background: transparent; }
QToolTip { background: #182038; color: #E8ECF8; border: 1px solid @COOL; padding: 4px; }
#name { font-family: @HEAD; font-size: 24px; font-weight: 700; letter-spacing: 3px; }
#tagline, #small { color: #8D9AC0; font-size: 12px; }
#clock { font-family: @HEAD; font-size: 26px; }
#pill { border-radius: 17px; padding: 7px 22px; font-family: @HEAD; font-size: 15px; letter-spacing: 2px;
        background: rgba(255,255,255,14); border: 1px solid rgba(255,255,255,40); }
#panel { background: rgba(16, 24, 52, 165); border: 1px solid rgba(120, 150, 255, 45); border-radius: 18px; }
#title { font-family: @HEAD; font-size: 15px; letter-spacing: 2px; }
#tag { color: #A9B7DD; background: rgba(110, 145, 255, 32); border-radius: 9px; padding: 3px 9px; font-size: 11px; }
#status { font-family: @HEAD; font-size: 22px; letter-spacing: 3px; }
#hint, #note { color: #93A0C2; font-size: 13px; }
#you, #visionx { font-size: @SIZEpx; }
#who { color: #C6D0EE; font-family: @HEAD; font-size: 12px; letter-spacing: 1px; }
#whox { color: @COOL2; font-family: @HEAD; font-size: 12px; letter-spacing: 1px; }
QScrollArea, #inside { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(120,150,255,70); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: none; height: 0; }
QLineEdit, QComboBox { background: rgba(8, 12, 28, 190); border: 1px solid rgba(120,150,255,70); border-radius: 12px;
        padding: 11px 14px; selection-background-color: @COOL; }
QLineEdit:focus, QComboBox:focus { border-color: @COOL2; }
QComboBox::drop-down { border: none; width: 28px; }
QComboBox::down-arrow { image: url("@ASSETS/down.svg"); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: #101834; border: 1px solid @COOL; selection-background-color: @COOL; outline: none; }
QPushButton { background: rgba(40, 56, 110, 120); border: 1px solid rgba(120,150,255,70); border-radius: 12px;
        padding: 10px 14px; font-weight: 600; }
QPushButton:hover { background: rgba(60, 84, 160, 150); }
QPushButton:focus { border-color: @COOL2; }
QPushButton:disabled { color: #66719A; }
QPushButton#main { background: @COOL; border-color: @COOL; color: white; }
QPushButton#main:hover { border-color: @COOL2; }
QPushButton#mic:checked { background: rgba(31, 190, 130, 40); border-color: #22C98D; color: #55E8B2; }
QPushButton#stop { background: rgba(255, 60, 100, 26); border-color: rgba(255, 80, 120, 150); color: #FF7E9D; }
QPushButton#stop:hover { background: rgba(255, 60, 100, 60); }
QPushButton#chip { padding: 8px 10px; font-size: 13px; font-weight: 500; border-radius: 10px; }
QPushButton#dock { background: transparent; border: none; padding: 8px 14px; font-size: 12px; color: #B9C5E8; border-radius: 12px; }
QPushButton#dock:hover { background: rgba(110,145,255,40); }
QPushButton#dock:checked { background: rgba(110,145,255,60); color: white; }
QPushButton#plain { background: transparent; border: none; color: @COOL2; padding: 6px 8px; }
QPushButton#plain:hover { text-decoration: underline; }
#drop { background: rgba(8,12,28,140); border: 1px dashed rgba(120,150,255,110); border-radius: 12px; padding: 13px; color: #B9C5E8; }
#drop[over="true"] { border-color: @COOL2; background: rgba(30,107,255,60); }
QCheckBox { font-size: 14px; spacing: 10px; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 6px; border: 1px solid #4A5780; background: #0C1226; }
QCheckBox::indicator:checked { background: @COOL; border-color: @COOL; image: url("@ASSETS/check.svg"); }
QProgressBar { background: #0C1226; border: 1px solid #24305A; border-radius: 6px; min-height: 12px; max-height: 12px; }
QProgressBar::chunk { background: @COOL2; border-radius: 5px; }
QSlider::groove:horizontal { height: 6px; border-radius: 3px; background: #24305A; }
QSlider::sub-page:horizontal { background: @COOL; border-radius: 3px; }
QSlider::handle:horizontal { width: 18px; margin: -6px 0; border-radius: 9px; background: white; }
"""


def style(theme: str = "Aurora", size: str = "Normal") -> str:
    back, _, cool, cool2, _, _ = THEMES.get(theme, THEMES["Aurora"])
    text = _STYLE
    for name, value in (("@SIZE", str(SIZES.get(size, 14))), ("@ASSETS", ASSETS.as_posix()), ("@TEXT", TEXT), ("@HEAD", HEAD),
                        ("@BACK", back), ("@COOL2", cool2), ("@COOL", cool)):
        text = text.replace(name, value)
    return text
