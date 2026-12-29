"""Work with the text the user has copied: explain, sum up, translate or improve it. It goes to Gemini only when asked."""
from __future__ import annotations

from typing import Any

from assistant.core.memory import looks_secret
from assistant.skills import _gemini
from assistant.skills.base import Result, Skill
from assistant.skills.youtube import clipboard_text

MAX_TEXT = 50_000


def copy(text: str) -> bool:
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(13, text)              # CF_UNICODETEXT
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception:
        return False


class CopiedText(Skill):
    name = "copied_text"
    description = ("Do something with the text the user has copied (Ctrl+C): explain, summarize, translate, correct, shorten or answer it, "
                   "e.g. 'jo copy kiya hai uska tarjuma karo', 'fix the grammar of this'.")
    parameters = {
        "type": "object",
        "properties": {
            "request": {"type": "string", "description": "What to do with it, in the user's words."},
            "new_text": {"type": ["boolean", "null"], "description": "True if the user wants a changed text (translation, correction, reply) "
                                                                    "to paste; false for an explanation or summary to hear."}},
        "required": ["request"],
    }

    def _problem(self) -> str | None:
        text = clipboard_text().strip()
        if not text:
            return "Copy the text first with Control C, and then ask me again."
        if looks_secret(text):
            return "That looks like a password or card number, so I won't send it anywhere."
        return None

    def describe(self, request: str = "", **_: Any) -> str:
        return f"{request or 'read'} the copied text"

    def run(self, request: str = "", new_text: bool | None = None, **_: Any) -> Result:
        if problem := self._problem():
            return Result(False, problem)
        text = clipboard_text().strip()
        part = {"text": f"The copied text:\n{text[:MAX_TEXT]}"}
        try:
            if not new_text:
                return Result(True, _gemini.ask(self.config, [part], request))
            changed = _gemini.write(self.config, [part], request)
        except _gemini.CantAnswer as e:
            return Result(False, str(e))
        if not copy(changed):
            return Result(False, "I wrote it, but Windows didn't let me copy it.")
        return Result(True, "Done. The new text is copied, so just paste it with Control V.")
