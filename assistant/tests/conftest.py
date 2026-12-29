from unittest.mock import patch

import pytest

from assistant.core.config import Config
from assistant.core.contacts import parse_contacts
from assistant.core.groups import parse_groups
from assistant.core.ears import ears
from assistant.core.jobs import jobs
from assistant.core.memory import Memory
from assistant.core.stage import stage
from assistant.core.undo import history
from assistant.skills import _chats

# Fake groups. Names deliberately look alike ("C1" vs "C10"), like real class groups do.
TEST_GROUPS = {
    "groups": [
        {"name": "Class C10 (8 PM)", "aliases": ["c10", "c10 group"]},
        {"name": "Class C1 (6 PM)", "aliases": ["c1"]},
        {"name": "Family Group 🏠", "aliases": ["family"]},
    ]
}

# Fake people. "ali" is deliberately an alias of two contacts (the duplicate case).
TEST_CONTACTS = {
    "contacts": [
        {"name": "Ali Khan", "aliases": ["ali", "ali bhai"], "phone": "0300 1234567"},
        {"name": "Ali Raza", "aliases": ["ali"], "phone": "+92 333 7654321"},
        {"name": "Sara Ahmed", "aliases": ["sara", "sara baji"], "phone": "03211112222"},
        {"name": "Bad Number", "aliases": ["bad"], "phone": "12345"},
    ]
}


@pytest.fixture(autouse=True)
def safe_pc():
    """No test may read or change this PC's real apps, windows, power or radios."""
    history.clear()
    ears.listen = None
    _chats._found.clear()
    jobs.tell, stage.show, stage.playing = None, None, ""
    stage.video = stage.title = ""
    blocked = AssertionError("a test reached the real PC")
    stand_ins = {"assistant.core.installed_apps.installed": (),
                 "assistant.skills._windows.list_windows": [],
                 "assistant.skills._windows.own_pids": set(),
                 "assistant.core.files._known_folder": None,
                 "assistant.skills._whatsapp.look_up": {},
                 "assistant.skills.games._steam_folder": None,
                 "assistant.skills.games.epic_games": [],
                 "assistant.skills.look.camera_name": None}
    never = ["assistant.core.installed_apps.launch",
             "websockets.sync.client.connect",
             "assistant.skills._windows.close",
             "assistant.skills._system._run",
             "assistant.core.files.recycle",
             "assistant.skills.find_file._open",
             "assistant.skills.find_file._show",
             "assistant.skills.wallpaper._set",
             "assistant.skills.look.grab_screen",
             "assistant.skills.look.grab_camera",
             "assistant.core.alerts.rate",
             "assistant.core.alerts.online",
             "assistant.core.startup._registry",
             "webbrowser.open",
             "assistant.skills._system._sleep",
             "assistant.skills._system.lock",
             "assistant.skills._system.press_media_key",
             "assistant.skills._page.keys",
             "assistant.skills._page._automation",
             "assistant.skills._whatsapp.open_chat",
             "assistant.skills._whatsapp.send_voice",
             "assistant.skills._input.write",
             "assistant.skills._input.focused",
             "assistant.skills._input.in_front",
             "assistant.skills.coding._show_folder",
             "assistant.skills.games._open",
             "assistant.ui.video._Web",
             "assistant.ui.video._File",
             "assistant.skills.copied_text.copy"]
    patches = [*(patch(name, return_value=value) for name, value in stand_ins.items()),
               *(patch(name, side_effect=blocked) for name in never)]
    for p in patches:
        p.start()
    yield
    for p in reversed(patches):
        p.stop()


@pytest.fixture
def config(tmp_path) -> Config:
    return Config(
        settings={
            "assistant": {"name": "VisionX", "company": "VisionX Intelligence"},
            "routines": {"file": str(tmp_path / "routines.yaml")}, "alerts": {"file": str(tmp_path / "alerts.yaml")},
            "brain": {"provider": "anthropic", "model": "claude-haiku-5-5", "effort": "low",
                      "api_key_env": "VISIONX_ANTHROPIC_KEY"},
        },
        apps={
            "chrome": {"aliases": ["google chrome", "browser"], "target": r"C:\chrome.exe"},
            "calculator": {"aliases": ["calc"], "target": "calculator:"},
            "whatsapp": {"aliases": ["whats app"], "target": "whatsapp:"},
        },
        websites={
            "youtube": {"aliases": ["you tube", "yt"], "url": "https://www.youtube.com"},
            "github": {"aliases": [], "url": "https://github.com"},
        },
        secrets={"VISIONX_ANTHROPIC_KEY": "test-key"},
        contacts=parse_contacts(TEST_CONTACTS),
        groups=parse_groups(TEST_GROUPS),
        memory=Memory(tmp_path / "memory.yaml"),
    )
