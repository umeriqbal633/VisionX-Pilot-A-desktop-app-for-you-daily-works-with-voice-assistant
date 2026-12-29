"""Only one VisionX runs at a time; starting it again shows that one. But if the program was changed since it started, the old copy
is ended first. (Closing the window only hides it, so on 2026-12-29 an old copy kept answering after two updates.)"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
_ALLOWED = 0x1000 | 0x0001 | 0x00100000                     # look at it, end it, wait for it


def newest_change(folder: Path = APP) -> float:
    """When the program was last changed (seconds since 1970)."""
    return max((f.stat().st_mtime for f in folder.rglob("*.py") if "tests" not in f.parts and "__pycache__" not in f.parts), default=0.0)


def owner(pipe: int) -> int:
    """The program at the other end of this connection; 0 = unknown."""
    pid = wintypes.ULONG()
    ok = ctypes.windll.kernel32.GetNamedPipeServerProcessId(wintypes.HANDLE(pipe), ctypes.byref(pid))
    return pid.value if ok else 0


def _open(pid: int) -> int:
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    return kernel32.OpenProcess(_ALLOWED, False, pid) or 0 if pid else 0


def started(pid: int) -> float:
    """When it was started (seconds since 1970); 0 = unknown."""
    handle = _open(pid)
    if not handle:
        return 0.0
    times = [wintypes.FILETIME() for _ in range(4)]
    ok = ctypes.windll.kernel32.GetProcessTimes(wintypes.HANDLE(handle), *(ctypes.byref(t) for t in times))
    ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(handle))
    return ((times[0].dwHighDateTime << 32) + times[0].dwLowDateTime) / 1e7 - 11644473600 if ok else 0.0


def outdated(pid: int) -> bool:
    began = started(pid)
    return bool(began) and began < newest_change()


def end(pid: int, patience: float = 10.0) -> bool:
    """Wait until it has gone after being asked to; a copy that doesn't know that request is ended. True = it is gone."""
    handle = _open(pid)
    if not handle:
        return True
    kernel32 = ctypes.windll.kernel32
    try:
        if kernel32.WaitForSingleObject(wintypes.HANDLE(handle), int(patience * 1000)) == 0:
            return True
        kernel32.TerminateProcess(wintypes.HANDLE(handle), 0)
        gone = kernel32.WaitForSingleObject(wintypes.HANDLE(handle), 3000) == 0
        time.sleep(0.3)                                      # the microphone and the channel become free
        return gone
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))
