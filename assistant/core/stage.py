"""How skills reach the video player in the window. The app sets `show`; without a window it stays None."""
from __future__ import annotations

from typing import Any, Callable


class Stage:
    def __init__(self) -> None:
        self.show: Callable[[str, Any], None] | None = None      # ("youtube", (id, title)), ("file", path), ("pause", None)...
        self.title = ""
        self.video = ""                                          # YouTube id of the last one that was played, here or in the browser
        self.playing = ""                                        # title of what is on, "" = nothing

    @property
    def ready(self) -> bool:
        return self.show is not None

    def do(self, what: str, value: Any = None) -> bool:
        if self.show is None:
            return False
        if what == "youtube":
            self.playing = value[1]
        elif what == "file":
            self.playing = value
        elif what == "stop":
            self.playing = ""
        self.show(what, value)
        return True


stage = Stage()
