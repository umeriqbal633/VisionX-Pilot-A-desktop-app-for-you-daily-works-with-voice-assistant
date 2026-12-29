"""How a skill waits while the user speaks (a voice message). The app sets `listen`; without the app it stays None."""
from __future__ import annotations

from typing import Callable

SPOKE, SILENT, STOPPED = "spoke", "silent", "stopped"


class Ears:
    listen: Callable[[], str] | None = None        # returns SPOKE, SILENT or STOPPED (the Stop button)


ears = Ears()
