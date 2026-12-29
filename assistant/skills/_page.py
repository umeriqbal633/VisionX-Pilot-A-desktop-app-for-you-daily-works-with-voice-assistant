"""The web page in the browser window in front, through Windows UI Automation. (Leading "_": not a skill.)"""
from __future__ import annotations

import ctypes
import time
from dataclasses import dataclass
from typing import Any

from assistant.skills import _windows

BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi"}
CONTROL_TYPE, NAME = 30003, 30005
BUTTON, HYPERLINK, DOCUMENT = 50000, 50005, 50030
INVOKE, TEXT = 10000, 10014
CTRL, SHIFT, ALT = 0x11, 0x10, 0x12
MAX_ITEMS = 2000


@dataclass(frozen=True)
class Item:
    name: str
    kind: str                 # "link" or "button"
    element: Any = None


def browser() -> _windows.Window | None:
    """The browser window in front of all others (VisionX's own window doesn't count)."""
    front = _windows.front_window()
    return front if front and front.exe in BROWSERS else None


def keys(window: _windows.Window, *codes: int) -> bool:
    """Press a key combination, only once that browser window is really in front."""
    user32 = ctypes.windll.user32
    if user32.GetForegroundWindow() != window.hwnd and not _windows.focus(window):
        return False
    for code in codes:
        user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        user32.keybd_event(code, 0, 2, 0)
    return True


def _automation() -> tuple[Any, Any]:
    import comtypes
    import comtypes.client
    try:
        comtypes.CoInitialize()
    except OSError:
        pass
    uia = comtypes.client.GetModule("UIAutomationCore.dll")
    return uia, comtypes.client.CreateObject("{ff48dba4-60ef-4201-aa87-54103eef594e}", interface=uia.IUIAutomation)


def _area(element: Any) -> int:
    box = element.CurrentBoundingRectangle
    return (box.right - box.left) * (box.bottom - box.top)


def _document(uia: Any, auto: Any, window: _windows.Window, seconds: float = 3.0) -> Any:
    """The page itself: the largest document, as a browser's own pop-ups are documents too. A browser builds this only
    when first asked, so wait a moment for it."""
    root = auto.ElementFromHandle(window.hwnd)
    is_page = auto.CreatePropertyCondition(CONTROL_TYPE, DOCUMENT)
    until = time.monotonic() + seconds
    while True:
        found = root.FindAll(uia.TreeScope_Descendants, is_page)
        pages = [found.GetElement(i) for i in range(found.Length)]
        if pages or time.monotonic() > until:
            return max(pages, key=_area, default=None)
        time.sleep(.2)


def text(window: _windows.Window, longest: int = 40_000) -> str:
    """What the page says. Password fields show only dots here."""
    uia, auto = _automation()
    page = _document(uia, auto, window)
    pattern = page.GetCurrentPattern(TEXT) if page else None
    if not pattern:
        return ""
    return pattern.QueryInterface(uia.IUIAutomationTextPattern).DocumentRange.GetText(longest).strip()


def items(window: _windows.Window) -> list[Item]:
    """The page's links and buttons, in order."""
    uia, auto = _automation()
    page = _document(uia, auto, window)
    if not page:
        return []
    wanted = auto.CreateOrCondition(auto.CreatePropertyCondition(CONTROL_TYPE, HYPERLINK), auto.CreatePropertyCondition(CONTROL_TYPE, BUTTON))
    cache = auto.CreateCacheRequest()
    cache.AddProperty(NAME)
    cache.AddProperty(CONTROL_TYPE)
    found = page.FindAllBuildCache(uia.TreeScope_Descendants, wanted, cache)
    out = []
    for i in range(min(found.Length, MAX_ITEMS)):
        element = found.GetElement(i)
        if name := " ".join((element.CachedName or "").split()):
            out.append(Item(name, "link" if element.CachedControlType == HYPERLINK else "button", element))
    return out


def press(item: Item) -> bool:
    uia, _ = _automation()
    try:
        item.element.GetCurrentPattern(INVOKE).QueryInterface(uia.IUIAutomationInvokePattern).Invoke()
        return True
    except Exception:
        return False
