"""Start with Windows: one entry in the user's own Run key, only while the switch is on."""
from __future__ import annotations

import sys
from pathlib import Path

from assistant.core.config import PROJECT_DIR

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "VisionX"


def command() -> str:
    python = Path(sys.executable).with_name("pythonw.exe")       # no console window
    return f'"{python}" "{PROJECT_DIR / "VisionX.pyw"}" --hidden'


def _registry():
    import winreg
    return winreg


def is_on() -> bool:
    reg = _registry()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, KEY) as key:
            return reg.QueryValueEx(key, NAME)[0] == command()
    except OSError:
        return False


def switch(on: bool) -> bool:
    """True if it worked."""
    reg = _registry()
    try:
        with reg.CreateKey(reg.HKEY_CURRENT_USER, KEY) as key:
            if on:
                reg.SetValueEx(key, NAME, 0, reg.REG_SZ, command())
            else:
                try:
                    reg.DeleteValue(key, NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
