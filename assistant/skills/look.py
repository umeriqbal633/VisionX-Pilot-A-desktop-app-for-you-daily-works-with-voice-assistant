"""Answer a question about the screen or what the camera sees. One picture is taken when asked,
sent to Gemini, and not saved."""
from __future__ import annotations

from typing import Any

from assistant.skills import _gemini
from assistant.skills.base import Result, Skill


def grab_screen() -> Any:
    from PIL import ImageGrab
    return ImageGrab.grab()


def camera_name() -> str | None:
    """The first camera's name (looking it up doesn't turn it on)."""
    try:
        import win32com.client
        import pythoncom
        pythoncom.CoInitialize()
        wmi = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
        found = wmi.ExecQuery("SELECT Name FROM Win32_PnPEntity WHERE PNPClass='Camera' AND Status='OK'")
        return next((str(d.Name) for d in found), None)
    except Exception:
        return None


def grab_camera(name: str, warm_up: int = 15) -> Any:
    """One frame, after a few to let the camera adjust to the light. The camera is on only meanwhile."""
    import av
    with av.open(f"video={name}", format="dshow", timeout=8.0) as camera:
        frame = None
        for i, frame in enumerate(camera.decode(video=0)):
            if i >= warm_up:
                break
        if frame is None:
            raise OSError("no picture")
        return frame.to_image()


class Look(Skill):
    name = "look"
    description = ("Look at the screen, or through the camera, and answer a question about it: 'screen pe kya hai', "
                   "'yeh error kya hai', 'camera se dekho mere haath mein kya hai'.")
    parameters = {
        "type": "object",
        "properties": {
            "source": {"type": "string", "enum": ["screen", "camera"], "description": "camera only if the user says so."},
            "question": {"type": "string", "description": "The user's own words."},
        },
        "required": ["source", "question"],
    }

    def describe(self, source: str = "", question: str = "", **_) -> str:
        return f"look at the {source}: {question}"

    def run(self, source: str = "", question: str = "", **_) -> Result:
        if source not in ("screen", "camera"):
            return Result(False, "Should I look at the screen or through the camera?")
        try:
            if source == "screen":
                image = grab_screen()
            else:
                name = camera_name()
                if not name:
                    return Result(False, "I can't find a camera on this PC.")
                image = grab_camera(name)
        except Exception:
            return Result(False, f"I couldn't get a picture from the {source}"
                                 f"{'; another app may be using it' if source == 'camera' else ''}.")
        hint = "This is the user's screen." if source == "screen" else "This is what the user's camera sees right now."
        try:
            return Result(True, _gemini.ask(self.config, [_gemini.picture_part(image)], f"{hint} {question}", seconds=25.0))
        except _gemini.CantAnswer as e:
            return Result(False, str(e))
