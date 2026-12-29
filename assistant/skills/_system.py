"""Windows settings and health readings used by the PC control skills. (Leading "_": not a skill.)

Volume uses Core Audio, brightness uses WMI, dark mode the user's own registry setting, and
Wi-Fi/Bluetooth the Windows radio API. None of it needs admin rights."""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from ctypes import HRESULT, POINTER, c_float, c_int, c_uint32, c_void_p, c_wchar_p, wintypes
from typing import Any

from comtypes import COMMETHOD, GUID, IUnknown

NO_WINDOW = 0x08000000
_run = subprocess.run          # one name for tests to block without blocking all of subprocess


# --- sound (Core Audio) -----------------------------------------------------------------------
def _skip(name: str) -> Any:
    """A method we never call; it only keeps the ones after it in the right place."""
    return COMMETHOD([], HRESULT, name)


class _EndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [
        _skip("RegisterControlChangeNotify"), _skip("UnregisterControlChangeNotify"),
        _skip("GetChannelCount"), _skip("SetMasterVolumeLevel"),
        COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float), (["in"], c_void_p)),
        _skip("GetMasterVolumeLevel"),
        COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float))),
        _skip("SetChannelVolumeLevel"), _skip("SetChannelVolumeLevelScalar"),
        _skip("GetChannelVolumeLevel"), _skip("GetChannelVolumeLevelScalar"),
        COMMETHOD([], HRESULT, "SetMute", (["in"], c_int), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(c_int))),
    ]


class _SimpleVolume(IUnknown):
    _iid_ = GUID("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "SetMasterVolume", (["in"], c_float), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetMasterVolume", (["out"], POINTER(c_float))),
    ]


class _Session(IUnknown):
    _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
    _methods_ = [_skip(n) for n in (
        "GetState", "GetDisplayName", "SetDisplayName", "GetIconPath", "SetIconPath", "GetGroupingParam",
        "SetGroupingParam", "RegisterNotification", "UnregisterNotification", "GetSessionIdentifier",
        "GetSessionInstanceIdentifier")] + [
        COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(c_uint32)))]


class _SessionList(IUnknown):
    _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int))),
        COMMETHOD([], HRESULT, "GetSession", (["in"], c_int), (["out"], POINTER(POINTER(IUnknown)))),
    ]


class _SessionManager(IUnknown):
    _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
    _methods_ = [
        _skip("GetAudioSessionControl"), _skip("GetSimpleAudioVolume"),
        COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(_SessionList)))),
    ]


class _Device(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], wintypes.DWORD),
                           (["in"], c_void_p), (["out"], POINTER(POINTER(IUnknown))))]


class _Devices(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        _skip("EnumAudioEndpoints"),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int), (["in"], c_int),
                  (["out"], POINTER(POINTER(_Device)))),
    ]


def _speakers(interface: Any) -> Any:
    import comtypes
    from comtypes.client import CreateObject
    comtypes.CoInitialize()
    devices = CreateObject(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=_Devices)
    device = devices.GetDefaultAudioEndpoint(0, 1)                      # playback, multimedia
    return device.Activate(interface._iid_, 23, None).QueryInterface(interface)


def _percent(value: float) -> int:
    return max(0, min(100, int(round(value))))


def get_volume() -> int:
    return _percent(_speakers(_EndpointVolume).GetMasterVolumeLevelScalar() * 100)


def set_volume(percent: int) -> None:
    _speakers(_EndpointVolume).SetMasterVolumeLevelScalar(_percent(percent) / 100, None)


def is_muted() -> bool:
    return bool(_speakers(_EndpointVolume).GetMute())


def set_muted(muted: bool) -> None:
    _speakers(_EndpointVolume).SetMute(int(muted), None)


def _app_sessions(exe: str) -> list[Any]:
    from assistant.skills._windows import process_path
    sessions = _speakers(_SessionManager).GetSessionEnumerator()
    found = []
    for i in range(sessions.GetCount()):
        session = sessions.GetSession(i)
        path = process_path(session.QueryInterface(_Session).GetProcessId())
        if os.path.splitext(os.path.basename(path))[0].lower() == exe:
            found.append(session.QueryInterface(_SimpleVolume))
    return found


def get_app_volume(exe: str) -> int | None:
    """One app's own volume in the mixer, or None if it has no sound open."""
    sessions = _app_sessions(exe)
    return _percent(sessions[0].GetMasterVolume() * 100) if sessions else None


def set_app_volume(exe: str, percent: int) -> None:
    for session in _app_sessions(exe):
        session.SetMasterVolume(_percent(percent) / 100, None)


# --- keys, lock, screen -----------------------------------------------------------------------
MEDIA_KEYS = {"play_pause": 0xB3, "next_track": 0xB0, "previous_track": 0xB1}


def press_media_key(which: str) -> None:
    code = MEDIA_KEYS[which]
    ctypes.windll.user32.keybd_event(code, 0, 1, 0)
    ctypes.windll.user32.keybd_event(code, 0, 3, 0)


def lock() -> bool:
    return bool(ctypes.windll.user32.LockWorkStation())


def _wmi() -> Any:
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    return win32com.client.GetObject(r"winmgmts:\\.\root\WMI")


def get_brightness() -> int | None:
    """None on screens Windows can't dim (most separate monitors)."""
    try:
        return next((int(s.CurrentBrightness) for s in _wmi().InstancesOf("WmiMonitorBrightness")), None)
    except Exception:
        return None


def set_brightness(percent: int) -> None:
    for screen in _wmi().InstancesOf("WmiMonitorBrightnessMethods"):
        values = screen.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
        values.Properties_("Timeout").Value = 0
        values.Properties_("Brightness").Value = _percent(percent)
        screen.ExecMethod_("WmiSetBrightness", values)


_THEME = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def get_theme() -> tuple[int, int]:
    """(apps, taskbar): 1 = light, 0 = dark."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME) as key:
        def read(name: str) -> int:
            try:
                return int(winreg.QueryValueEx(key, name)[0])
            except FileNotFoundError:
                return 1
        return read("AppsUseLightTheme"), read("SystemUsesLightTheme")


def set_theme(apps: int, taskbar: int) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, apps)
        winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, taskbar)
    # Tell open programs, without waiting long for any that are stuck.
    ctypes.windll.user32.SendMessageTimeoutW(wintypes.HWND(0xFFFF), 0x001A, 0, c_wchar_p("ImmersiveColorSet"),
                                             2, 300, None)


# --- power ------------------------------------------------------------------------------------
# No /f and no delay: a delay makes Windows force apps shut, which would lose unsaved work.
SHUTDOWN_ARGS = {"restart": ["/r", "/t", "0"], "shutdown": ["/s", "/t", "0"], "sign_out": ["/l"]}


def power(action: str) -> bool:
    if action == "sleep":
        return _sleep()
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "shutdown.exe")
    return _run([exe, *SHUTDOWN_ARGS[action]], creationflags=NO_WINDOW,
                          capture_output=True, timeout=20).returncode == 0


def _sleep() -> bool:
    import win32api
    import win32security
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), 0x28)
    right = win32security.LookupPrivilegeValue(None, "SeShutdownPrivilege")
    win32security.AdjustTokenPrivileges(token, False, [(right, 2)])
    return bool(ctypes.windll.powrprof.SetSuspendState(0, 0, 0))


# --- Wi-Fi and Bluetooth ----------------------------------------------------------------------
# A fixed script; only the two words from the fixed lists below are ever put into it.
_RADIO_SCRIPT = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-For($op, $type) { $t = $asTask.MakeGenericMethod($type).Invoke($null, @($op)); [void]$t.Wait(8000); $t.Result }
[void][Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime]
[void](Wait-For ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]))
$all = Wait-For ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$radio = $all | Where-Object { $_.Kind -eq '%s' } | Select-Object -First 1
if (-not $radio) { 'Missing' } else { (Wait-For ($radio.SetStateAsync('%s')) ([Windows.Devices.Radios.RadioAccessStatus])).ToString() }
"""


def set_radio(kind: str, on: bool) -> str:
    """'ok', 'missing' (no such radio) or 'failed'."""
    kind = {"wifi": "WiFi", "bluetooth": "Bluetooth"}[kind]
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        out = _run([exe, "-NoProfile", "-NonInteractive", "-Command",
                              _RADIO_SCRIPT % (kind, "On" if on else "Off")],
                             capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW,
                             stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "failed"
    word = out.strip().splitlines()[-1].strip() if out.strip() else ""
    return {"Allowed": "ok", "Missing": "missing"}.get(word, "failed")


# --- notifications ----------------------------------------------------------------------------
# A fixed script; the words to show travel as environment variables, never as script text.
_TOAST_SCRIPT = r"""
[void][Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent('ToastText02')
$lines = $xml.GetElementsByTagName('text')
[void]$lines.Item(0).AppendChild($xml.CreateTextNode($env:VX_TITLE))
[void]$lines.Item(1).AppendChild($xml.CreateTextNode($env:VX_TEXT))
$xml.DocumentElement.SetAttribute('scenario', 'reminder')
$xml.DocumentElement.SetAttribute('duration', 'long')
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
'shown'
"""


def notify(title: str, text: str) -> bool:
    """Show a Windows notification. Its small print says Windows PowerShell until VisionX is installed
    as an app of its own."""
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                       "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        out = _run([exe, "-NoProfile", "-NonInteractive", "-Command", _TOAST_SCRIPT], capture_output=True, text=True,
                   timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL,
                   env={**os.environ, "VX_TITLE": title, "VX_TEXT": text}).stdout
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False
    return "shown" in (out or "")


# --- health -----------------------------------------------------------------------------------
def cpu_percent(seconds: float = 0.5) -> int:
    def times() -> tuple[int, int]:
        idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return idle.value, kernel.value + user.value                    # kernel time includes idle
    idle1, all1 = times()
    time.sleep(seconds)
    idle2, all2 = times()
    return _percent(100 * (1 - (idle2 - idle1) / max(1, all2 - all1)))


def memory() -> tuple[int, float]:
    """(percent used, total GB)."""
    class Status(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD)] + [
            (n, ctypes.c_ulonglong) for n in ("total", "free", "ptotal", "pfree", "vtotal", "vfree", "ext")]
    s = Status(size=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
    return int(s.load), s.total / 1024 ** 3


def disk_free_gb() -> int:
    return shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\").free // 1024 ** 3


def battery() -> tuple[int, bool] | None:
    """(percent, plugged in), or None without a battery."""
    class Status(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                    ("saver", ctypes.c_ubyte), ("life", wintypes.DWORD), ("full", wintypes.DWORD)]
    s = Status()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)) or s.flag & 128 or s.percent > 100:
        return None
    return s.percent, s.ac == 1


def uptime_hours() -> float:
    ctypes.windll.kernel32.GetTickCount64.restype = ctypes.c_ulonglong
    return ctypes.windll.kernel32.GetTickCount64() / 3_600_000


def biggest_app() -> tuple[str, float] | None:
    """(friendly name, GB of memory) of the program using the most memory, all its processes together."""
    from assistant.skills._windows import _friendly, process_path, _process_table
    import win32process
    totals: dict[str, float] = {}
    for pid in _process_table():
        path = process_path(pid) if pid else ""
        if not path:
            continue
        handle = None
        try:
            import win32api
            handle = win32api.OpenProcess(0x1000, False, pid)
            totals[path] = totals.get(path, 0) + win32process.GetProcessMemoryInfo(handle)["WorkingSetSize"]
        except Exception:
            continue
        finally:
            if handle:
                handle.Close()
    if not totals:
        return None
    path = max(totals, key=totals.get)
    return _friendly(path), totals[path] / 1024 ** 3
