"""Type for the user where their cursor is, press a few safe keys, and press a button by its name in the app in front.

Not free control of the PC: nothing goes into command windows or password boxes, Enter and every button wait for a yes, and it
only works while the user is there (never in routines or scheduled tasks)."""
from __future__ import annotations

import time
from typing import Any

from assistant.core.matching import join_or, normalize
from assistant.core.memory import looks_secret
from assistant.skills import _input, _page, _windows
from assistant.skills.base import Result, Skill

C, S = _page.CTRL, _page.SHIFT
KEYS: dict[str, tuple[tuple[int, ...], str, bool]] = {          # codes, what to say, only while in a text box
    "enter": ((0x0D,), "Pressed Enter.", True), "new_line": ((S, 0x0D), "New line.", True), "tab": ((0x09,), "Pressed Tab.", False),
    "escape": ((0x1B,), "Pressed Escape.", False), "backspace": ((0x08,), "Deleted one letter.", True),
    "delete_word": ((C, 0x08), "Deleted the last word.", True), "select_all": ((C, 0x41), "Everything is selected.", True),
    "copy": ((C, 0x43), "Copied.", False), "cut": ((C, 0x58), "Cut.", True), "paste": ((C, 0x56), "Pasted.", True),
    "undo": ((C, 0x5A), "Took that back.", True), "redo": ((C, 0x59), "Did it again.", True), "save": ((C, 0x53), "Saved.", False)}
LONGEST = 2000


class TypingHelp(Skill):
    name = "typing"
    description = ("In the app in front: type text at the cursor ('yahan likho ke ...', 'type this'), press a key such as enter, copy, paste, "
                   "undo or save, or press a button or menu by its name (click). Not for web pages (web_page) or WhatsApp messages.")
    parameters = {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["type", "key", "click"]},
        "text": {"type": "string", "description": "type: the exact words. key: one of " + ", ".join(KEYS) + ". click: the name on the button."}},
        "required": ["action", "text"]}
    now_only = True
    _found: _page.Item | None = None

    def _window(self) -> tuple[_windows.Window | None, str | None]:
        window = _windows.front_window()
        if window is None:
            return None, "Open the app in front first, and then ask me again."
        if window.exe in _input.COMMAND_LINES:
            return None, f"I don't type or press anything in {window.app}, because there it could be a command for your PC."
        return window, None

    def check(self, action: str = "", text: str = "", **_: Any) -> str | None:
        self._found = None
        window, problem = self._window()
        if problem:
            return problem
        if action == "key":
            return None if self._key(text) in KEYS else "I can't press that key."
        if action == "type":
            if len(text) > LONGEST:
                return "That's too long for me to type at once."
            return "I don't type passwords, PINs or card numbers." if looks_secret(text) else None
        said = normalize(text)
        try:
            named = [(normalize(i.name), i) for i in _input.things(window)]
        except Exception:
            return f"I couldn't look inside {window.app}, so please press it yourself."
        for fits in (lambda n: n == said, lambda n: f" {said} " in f" {n} "):
            hits = {n: i for n, i in reversed(named) if n and fits(n)}
            if len(hits) == 1:
                self._found = next(iter(hits.values()))
                return None
            if hits:
                return f"Which one: {join_or([i.name[:40] for i in hits.values()][:4])}?"
        return f"I can't see anything called {text} in {window.app}."

    @staticmethod
    def _key(text: str) -> str:
        return normalize(text).replace(" ", "_")

    def needs_confirm(self, action: str = "", text: str = "", **_: Any) -> bool:
        return action == "click" or (action == "key" and self._key(text) == "enter")

    def confirm_prompt(self, action: str = "", text: str = "", **_: Any) -> str:
        app = getattr(_windows.front_window(), "app", "the app in front")
        if action == "click":
            return f"Should I press {self._found.name if self._found else text} in {app}?"
        return f"Should I press Enter in {app}? It may send or start something."

    def describe(self, action: str = "", text: str = "", **_: Any) -> str:
        return {"type": f"type '{text}'", "key": f"press {text}"}.get(action, f"press the button {text}")

    def run(self, action: str = "", text: str = "", **_: Any) -> Result:
        item, self._found = self._found, None
        window, problem = self._window()
        if problem:
            return Result(False, problem)
        if action == "click":
            if item is None:
                return Result(False, "I lost sight of that, so please ask me again.")
            return Result(True, f"Pressed {item.name}.") if _input.press(item) else Result(False, f"{window.app} didn't let me press {item.name}.")
        if not _input.in_front(window) and not _windows.focus(window):
            return Result(False, f"Windows didn't let me reach {window.app}.")
        time.sleep(.15)                                        # the text box gets its cursor back
        try:
            place = _input.focused()
        except Exception:
            place = _input.Focus(False, False)
        key = KEYS.get(self._key(text)) if action == "key" else None
        if action == "type" or (key and key[2]):
            if place.secret:
                return Result(False, "That's a password box, so please type there yourself.")
            if not place.writable or "terminal" in normalize(place.name).split():
                return Result(False, f"Click where the text should go in {window.app} first, and then ask me again.")
        if action == "key":
            if key is None:
                return Result(False, "I can't press that key.")
            return Result(True, key[1]) if _page.keys(window, *key[0]) else Result(False, f"Windows didn't let me reach {window.app}.")
        words = " ".join(text.split())                         # a line break would press Enter
        typed = _input.write(window, words)
        if typed < len(words.encode("utf-16-le")) // 2:
            return Result(False, "I couldn't type all of it, because another window came in front." if typed else f"{window.app} didn't let me type.")
        return Result(True, f"Typed it in {window.app}.")
