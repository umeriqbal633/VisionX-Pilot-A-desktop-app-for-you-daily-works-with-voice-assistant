"""The video player in VisionX's own window: the user's video files, and pause, sound and so on for whatever is playing."""
from __future__ import annotations

from typing import Any

from assistant.core import files
from assistant.core.stage import stage
from assistant.skills.base import Result, Skill

CONTROLS = {"pause": "Paused.", "resume": "Playing again.", "stop": "Video closed.", "forward": "Went forward.", "back": "Went back.",
            "louder": "Louder.", "quieter": "Quieter.", "mute": "Sound off.", "unmute": "Sound on.", "full_screen": "Full screen.",
            "small": "Back to normal size."}


class Video(Skill):
    name = "video"
    now_only = True
    description = ("Play a video or music file of the user's in VisionX's window (play_file), or control the video playing there: pause, resume, "
                   "stop, forward, back, sound, full screen. To play something from YouTube use youtube.")
    parameters = {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["play_file", *CONTROLS]},
        "name": {"type": ["string", "null"], "description": "play_file: words from the file name; empty = the newest video."}},
        "required": ["action"]}

    def _pick(self, name: str | None) -> tuple[files.Item | None, str | None]:
        if not name:
            return files.pick(self.config, kind="video", newest=True)
        found, question = files.pick(self.config, name, "video")
        if found is None and question and question.startswith("I can't find"):
            return files.pick(self.config, name, "audio")
        return found, question

    def check(self, action: str = "", name: str | None = None, **_: Any) -> str | None:
        if not stage.ready:
            return "The video player is only in VisionX's window."
        if action == "play_file":
            return self._pick(name)[1]
        return None if stage.playing else "No video is playing in my window."

    def describe(self, action: str = "", name: str | None = None, **_: Any) -> str:
        return f"play the video {name or ''}".strip() if action == "play_file" else f"{action.replace('_', ' ')} the video"

    def run(self, action: str = "", name: str | None = None, **_: Any) -> Result:
        if question := self.check(action, name):
            return Result(False, question)
        if action == "play_file":
            item = self._pick(name)[0]
            files.last.path = item.path
            stage.do("file", str(item.path))
            return Result(True, f"Playing {item.path.stem}.")
        if action not in CONTROLS:
            return Result(False, "I can't do that with a video.")
        stage.do(action)
        return Result(True, CONTROLS[action])
