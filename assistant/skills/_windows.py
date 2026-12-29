"""Open windows: list, match by app name, arrange, close. (Leading "_": not a skill.)

Every arranging function reads the window back afterwards and returns whether it really
changed, so a reply never claims something Windows refused (e.g. for an app run as admin).
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass
from functools import lru_cache, wraps
from typing import Any, Callable, Iterable

from assistant.core.installed_apps import best_names
from assistant.core.matching import find_entry, join_or, normalize
from assistant.skills.base import Ask

SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9
WM_CLOSE = 0x0010
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}


@dataclass(frozen=True)
class Window:
    hwnd: int
    title: str
    app: str    # friendly name, e.g. "Google Chrome"
    exe: str    # file name without .exe, lower case, e.g. "chrome"
    pid: int


def _true_pixels(fn: Callable) -> Callable:
    """Run with per-monitor DPI awareness, so positions are real pixels on scaled screens."""
    @wraps(fn)
    def inner(*args: Any, **kwargs: Any) -> Any:
        set_context = ctypes.windll.user32.SetThreadDpiAwarenessContext
        set_context.restype, set_context.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
        old = set_context(ctypes.c_void_p(-4))
        try:
            return fn(*args, **kwargs)
        finally:
            if old:
                set_context(ctypes.c_void_p(old))
    return inner


# --- which windows are open -------------------------------------------------------------------
_BETTER_NAMES = {"explorer": "File Explorer", "windowsterminal": "Windows Terminal", "whatsapp.root": "WhatsApp"}


@lru_cache(maxsize=256)
def _friendly(path: str) -> str:
    """The program's own description ('Google Chrome'), else its file name."""
    better = _BETTER_NAMES.get(os.path.splitext(os.path.basename(path))[0].lower())
    if better:
        return better
    try:
        import win32api
        lang, page = win32api.GetFileVersionInfo(path, "\\VarFileInfo\\Translation")[0]
        text = win32api.GetFileVersionInfo(path, f"\\StringFileInfo\\{lang:04x}{page:04x}\\FileDescription")
        if text and text.strip():
            return text.strip()
    except Exception:
        pass
    return os.path.splitext(os.path.basename(path))[0]


def process_path(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def _cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), 4)
    return bool(value.value)


def list_windows() -> list[Window]:
    """Normal app windows on this desktop, front to back."""
    import win32con
    import win32gui
    import win32process
    found: list[Window] = []

    def visit(hwnd: int, _: Any) -> bool:
        try:
            title = win32gui.GetWindowText(hwnd).strip()
            if (not title or not win32gui.IsWindowVisible(hwnd) or win32gui.GetWindow(hwnd, 4)
                    or win32gui.GetClassName(hwnd) in _SHELL_CLASSES or _cloaked(hwnd)
                    or win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOOLWINDOW):
                return True
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            path = process_path(pid)
            exe = os.path.splitext(os.path.basename(path))[0].lower()
            # Store apps share one host program, so the window title is the app's name.
            app = title if exe in ("applicationframehost", "") else _friendly(path)
            found.append(Window(hwnd, title, app, exe, pid))
        except Exception:
            pass                                               # the window closed while we looked
        return True

    win32gui.EnumWindows(visit, None)
    return found


def _process_table() -> dict[int, tuple[int, str]]:
    """pid -> (parent pid, exe name)."""
    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD),
                    ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG),
                    ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = wintypes.HANDLE(kernel32.CreateToolhelp32Snapshot(2, 0))
    table: dict[int, tuple[int, str]] = {}
    entry = Entry(dwSize=ctypes.sizeof(Entry))
    try:
        more = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            table[entry.pid] = (entry.parent, entry.name)
            more = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    return table


def own_pids() -> set[int]:
    """VisionX's process, whatever started it (up to Explorer), and the terminal showing it."""
    pids, table, pid = set(), _process_table(), os.getpid()
    while pid in table and pid not in pids and table[pid][1].lower() != "explorer.exe":
        pids.add(pid)
        pid = table[pid][0]
    console = ctypes.windll.kernel32.GetConsoleWindow()
    if console:
        root = ctypes.windll.user32.GetAncestor(wintypes.HWND(console), 3)   # Windows Terminal's window
        owner = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(root or console), ctypes.byref(owner))
        if owner.value:
            pids.add(owner.value)
    return pids


def front_window() -> Window | None:
    """The frontmost window that isn't VisionX's own or minimized."""
    own = own_pids()
    return next((w for w in list_windows() if w.pid not in own and not is_minimized(w)), None)


# --- matching a spoken app name ---------------------------------------------------------------
def find(spoken: str, windows: list[Window], apps: dict[str, Any]) -> tuple[list[Window], str | Ask | None]:
    """(windows of that app, None) or ([], a question or explanation). Never guesses."""
    entry = find_entry(apps, spoken)
    if entry:
        target = str((entry[1] or {}).get("target", ""))
        exe = os.path.splitext(os.path.basename(target.replace("/", "\\")))[0].lower() if "\\" in target else ""
        hits = [w for w in windows if exe and w.exe == exe]
        if hits:
            return hits, None
        spoken = entry[0]
    hits = [w for w in windows if w.exe == normalize(spoken).replace(" ", "")]
    if hits:
        return hits, None
    names = [w.app for w in windows]
    matches, sure = best_names(spoken, names)
    if sure:
        return [w for w in windows if w.app == matches[0]], None
    if len(matches) == 1:
        return [], Ask(f"Did you mean {matches[0]}?", {"app": matches[0]})
    if matches:
        return [], f"Which one do you mean: {join_or(matches[:4])}?"
    return [], f"I can't see an open window for {spoken}."


def app_names(windows: Iterable[Window]) -> list[str]:
    return list(dict.fromkeys(w.app for w in windows))


# --- changing windows -------------------------------------------------------------------------
def _wait(condition: Callable[[], bool], seconds: float = 1.5) -> bool:
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def is_minimized(w: Window) -> bool:
    return bool(ctypes.windll.user32.IsIconic(wintypes.HWND(w.hwnd)))


def is_maximized(w: Window) -> bool:
    return bool(ctypes.windll.user32.IsZoomed(wintypes.HWND(w.hwnd)))


def _show(w: Window, how: int) -> None:
    ctypes.windll.user32.ShowWindowAsync(wintypes.HWND(w.hwnd), how)


def minimize(w: Window) -> bool:
    _show(w, SW_MINIMIZE)
    return _wait(lambda: is_minimized(w))


def maximize(w: Window) -> bool:
    _show(w, SW_MAXIMIZE)
    return _wait(lambda: is_maximized(w))


def restore(w: Window) -> bool:
    _show(w, SW_RESTORE)
    return _wait(lambda: not is_minimized(w))


def focus(w: Window) -> bool:
    user32 = ctypes.windll.user32
    if is_minimized(w):
        restore(w)
    user32.keybd_event(0x12, 0, 0, 0)          # tapping Alt lets a background app change the front window
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(wintypes.HWND(w.hwnd))
    return _wait(lambda: user32.GetForegroundWindow() == w.hwnd)


def _visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    """The window as you see it, without Windows' invisible resize border."""
    r = wintypes.RECT()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r))
    return r.left, r.top, r.right, r.bottom


def _place(w: Window, left: int, top: int, right: int, bottom: int, slack: int = 12) -> bool:
    import win32gui
    if is_maximized(w) or is_minimized(w):
        _show(w, SW_RESTORE)
        _wait(lambda: not is_maximized(w) and not is_minimized(w))
        time.sleep(0.25)                       # let the restore animation finish before measuring

    def there() -> bool:
        v = _visible_rect(w.hwnd)
        return abs(v[0] - left) <= slack and abs(v[1] - top) <= slack and abs(v[2] - right) <= slack

    for _ in range(2):                         # crossing to a screen with another scale resizes once
        outer, seen = win32gui.GetWindowRect(w.hwnd), _visible_rect(w.hwnd)
        l, t = left - (seen[0] - outer[0]), top - (seen[1] - outer[1])
        r, b = right + (outer[2] - seen[2]), bottom + (outer[3] - seen[3])
        try:
            win32gui.SetWindowPos(w.hwnd, 0, l, t, r - l, b - t, 0x0004 | 0x0010)   # no z-order, no activate
        except Exception:
            return False
        if _wait(there, 0.8):
            return True
    return False


def _work_area(monitor: Any) -> tuple[int, int, int, int]:
    import win32api
    return win32api.GetMonitorInfo(monitor)["Work"]


@_true_pixels
def snap(w: Window, side: str) -> bool:
    import win32api
    left, top, right, bottom = _work_area(win32api.MonitorFromWindow(w.hwnd, 2))
    middle = (left + right) // 2
    return _place(w, left, top, middle, bottom) if side == "left" else _place(w, middle, top, right, bottom)


@_true_pixels
def monitor_count() -> int:
    import win32api
    return len(win32api.EnumDisplayMonitors())


@_true_pixels
def next_monitor(w: Window) -> bool:
    import win32api
    screens = sorted((_work_area(m[0]) for m in win32api.EnumDisplayMonitors()), key=lambda a: (a[0], a[1]))
    here = _work_area(win32api.MonitorFromWindow(w.hwnd, 2))
    if len(screens) < 2:
        return False
    there = screens[(screens.index(here) + 1) % len(screens)]
    was_max = is_maximized(w)
    if was_max:
        _show(w, SW_RESTORE)
        _wait(lambda: not is_maximized(w))
        time.sleep(0.25)
    l, t, r, b = _visible_rect(w.hwnd)
    width, height = min(r - l, there[2] - there[0]), min(b - t, there[3] - there[1])
    x = min(max(there[0] + l - here[0], there[0]), there[2] - width)
    y = min(max(there[1] + t - here[1], there[1]), there[3] - height)
    ok = _place(w, x, y, x + width, y + height)
    return maximize(w) and ok if was_max else ok


@_true_pixels
def placement(w: Window) -> Any:
    import win32gui
    return win32gui.GetWindowPlacement(w.hwnd), win32gui.GetWindowRect(w.hwnd)


@_true_pixels
def put_back(w: Window, saved: Any) -> bool:
    """Return a window to a saved placement(). False if it has been closed since."""
    import win32gui
    if not win32gui.IsWindow(w.hwnd):
        return False
    place, (l, t, r, b) = saved
    win32gui.SetWindowPlacement(w.hwnd, place)
    if place[1] not in (2, 3):                 # not minimized/maximized: snapped windows need the exact spot
        win32gui.SetWindowPos(w.hwnd, 0, l, t, r - l, b - t, 0x0004 | 0x0010)
    return True


def close(windows: list[Window], seconds: float = 4.0) -> list[Window]:
    """Ask each window to close, as its X button does, and return the ones still open
    (usually because the app is asking about unsaved work). Nothing is ever forced."""
    import win32gui

    def is_open(w: Window) -> bool:
        return bool(win32gui.IsWindow(w.hwnd) and win32gui.IsWindowVisible(w.hwnd) and not _cloaked(w.hwnd))

    for w in windows:
        try:
            win32gui.PostMessage(w.hwnd, WM_CLOSE, 0, 0)
        except Exception:
            pass                               # already gone, or an admin window; checked below
    _wait(lambda: not any(is_open(w) for w in windows), seconds)
    return [w for w in windows if is_open(w)]
