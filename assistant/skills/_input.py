"""Typing and pressing things in the app in front, through Windows. (Leading "_": not a skill.)"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

from assistant.skills import _page, _windows

# Text sent to these would be a command for the PC, which only the user may give.
COMMAND_LINES = {"windowsterminal", "cmd", "powershell", "pwsh", "conhost", "openconsole", "wt", "mintty", "bash", "wsl", "wslhost", "putty",
                 "powershell_ise", "regedit", "mmc", "taskmgr", "python", "pythonw", "alacritty", "wezterm-gui", "hyper", "kitty"}
EDIT, FOCUS_TYPES = 50004, {50004, 50030, 50003}             # edit box, document, combo box
PRESSABLE = {50000: "button", 50005: "link", 50011: "menu item", 50019: "tab", 50002: "tick box", 50013: "option", 50007: "list item"}


@dataclass(frozen=True)
class Focus:
    writable: bool
    secret: bool
    name: str = ""


def focused() -> Focus:
    """Where the typing would go."""
    _, auto = _page._automation()
    e = auto.GetFocusedElement()
    return Focus(e.CurrentControlType in FOCUS_TYPES, bool(e.CurrentIsPassword), " ".join((e.CurrentName or "").split()))


class _Key(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class _Event(ctypes.Structure):
    class _Union(ctypes.Union):
        _fields_ = [("key", _Key), ("room", ctypes.c_byte * 32)]
    _fields_ = [("kind", wintypes.DWORD), ("u", _Union)]


def in_front(window: _windows.Window) -> bool:
    return ctypes.windll.user32.GetForegroundWindow() == window.hwnd


def write(window: _windows.Window, text: str) -> int:
    """Type letters as they are, in any script; stops if another window comes to the front. Returns how many were typed."""
    units, typed = text.encode("utf-16-le"), 0
    for i in range(0, len(units), 40):                        # 20 letters at a time
        if not in_front(window):
            break
        part = units[i:i + 40]
        events = (_Event * len(part))()
        for n in range(len(part) // 2):
            code = int.from_bytes(part[2 * n:2 * n + 2], "little")
            for up in (0, 1):
                events[2 * n + up].kind = 1
                events[2 * n + up].u.key = _Key(0, code, 4 | 2 * up, 0, 0)       # KEYEVENTF_UNICODE, and key up
        sent = ctypes.windll.user32.SendInput(len(events), events, ctypes.sizeof(_Event))
        typed += sent // 2
        if sent != len(events):
            break
        time.sleep(.01)
    return typed


def things(window: _windows.Window) -> list[_page.Item]:
    """Buttons, links, menus and so on that can be seen in the window."""
    uia, auto = _page._automation()
    wanted = None
    for kind in PRESSABLE:
        one = auto.CreatePropertyCondition(_page.CONTROL_TYPE, kind)
        wanted = one if wanted is None else auto.CreateOrCondition(wanted, one)
    cache = auto.CreateCacheRequest()
    cache.AddProperty(_page.NAME)
    cache.AddProperty(_page.CONTROL_TYPE)
    found = auto.ElementFromHandle(window.hwnd).FindAllBuildCache(uia.TreeScope_Descendants, wanted, cache)
    out = []
    for i in range(min(found.Length, _page.MAX_ITEMS)):
        e = found.GetElement(i)
        if name := " ".join((e.CachedName or "").split()):
            out.append(_page.Item(name, PRESSABLE.get(e.CachedControlType, "button"), e))
    return out


def press(item: _page.Item) -> bool:
    """Invoke it, or select or tick it, whichever it understands."""
    if _page.press(item):
        return True
    uia, _ = _page._automation()
    for pattern, interface, do in ((10010, "IUIAutomationSelectionItemPattern", "Select"), (10015, "IUIAutomationTogglePattern", "Toggle"),
                                   (10005, "IUIAutomationExpandCollapsePattern", "Expand")):
        try:
            getattr(item.element.GetCurrentPattern(pattern).QueryInterface(getattr(uia, interface)), do)()
            return True
        except Exception:
            continue
    return False
