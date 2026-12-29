"""Work with the web page that is open in front: scroll, tabs, read it, follow a link, press a button.

A link is followed at once; a button can buy, send or delete, so it is read back and waits for a yes. VisionX never
types into a page. Its words go to Gemini only when the user asks about them."""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from assistant.core.matching import join_or, normalize
from assistant.core.memory import looks_secret
from assistant.skills import _gemini, _page
from assistant.skills.base import Ask, Result, Skill

C, S, A = _page.CTRL, _page.SHIFT, _page.ALT
KEYS: dict[str, tuple[tuple[int, ...], str]] = {
    "scroll_down": ((0x22,), "Scrolled down."), "scroll_up": ((0x21,), "Scrolled up."),
    "bottom": ((C, 0x23), "That's the end of the page."), "top": ((C, 0x24), "That's the top of the page."),
    "back": ((A, 0x25), "Went back."), "forward": ((A, 0x27), "Went forward."), "reload": ((0x74,), "Reloaded the page."),
    "new_tab": ((C, 0x54), "Opened a new tab."), "close_tab": ((C, 0x57), "Closed the tab."),
    "reopen_tab": ((C, S, 0x54), "Opened the last closed tab again."),
    "next_tab": ((C, 0x09), "That's the next tab."), "previous_tab": ((C, S, 0x09), "That's the previous tab."),
    "zoom_in": ((C, 0xBB), "Made it bigger."), "zoom_out": ((C, 0xBD), "Made it smaller."), "zoom_reset": ((C, 0x30), "Back to normal size."),
}
NO_BROWSER = "Open the web page in front first, and then ask me again."


class WebPage(Skill):
    name = "web_page"
    now_only = True
    description = ("Control or read the web page open in the browser: scroll, tabs, back, zoom ('neeche karo', 'tab band karo'), answer about or "
                   "sum up the page (ask), or click a link or button by its text (click). To open a site use open_website.")
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["ask", "click", *KEYS]},
            "text": {"type": ["string", "null"], "description": "For ask: the question. For click: the words on the link or button, "
                                                               "in the page's language."}},
        "required": ["action"],
    }

    _found: _page.Item | None = None          # what check() found: exactly that is pressed after the yes

    def _match(self, words: str) -> tuple[_page.Item | None, str | None]:
        window = _page.browser()
        if window is None:
            return None, NO_BROWSER
        said = normalize(words)
        if not said:
            return None, "Which link or button should I click?"
        try:
            things = _page.items(window)
        except Exception:
            return None, "I couldn't read that page, so please click it yourself."
        named = [(normalize(i.name), i) for i in things]
        for fits in (lambda n: n == said, lambda n: f" {said} " in f" {n} ",
                     lambda n: SequenceMatcher(None, n, said).ratio() > .8):
            hits = {n: i for n, i in reversed(named) if n and fits(n)}          # the same words twice: the first one
            if hits:
                kinds = {i.kind for n, i in named if n in hits}
                if len(hits) == 1 and len(kinds) == 1:
                    return next(iter(hits.values())), None
                if len(hits) == 1:                                             # a link and a button alike: the careful one
                    return next(i for n, i in named if n in hits and i.kind == "button"), None
                names = list(dict.fromkeys(i.name[:40] for n, i in named if n in hits))
                return None, f"Which one: {join_or(names[:4])}?"
        return None, f"I can't see a link or button called {words}."

    def check(self, action: str = "", text: str | None = None, **_: Any) -> str | Ask | None:
        self._found = None
        if action != "click":
            return None if _page.browser() else NO_BROWSER
        self._found, problem = self._match(text or "")
        return problem

    def needs_confirm(self, action: str = "", **_: Any) -> bool:
        return action == "click" and (self._found is None or self._found.kind != "link")

    def confirm_prompt(self, text: str | None = None, **_: Any) -> str:
        return f"Should I press the button {self._found.name if self._found else text} on this page?"

    def describe(self, action: str = "", text: str | None = None, **_: Any) -> str:
        return {"ask": f"read the page: {text or 'sum it up'}", "click": f"click {text}"}.get(action, action.replace("_", " "))

    def run(self, action: str = "", text: str | None = None, **_: Any) -> Result:
        window = _page.browser()
        if window is None:
            return Result(False, NO_BROWSER)
        if action == "ask":
            return self._ask(window, text or "Sum up this page.")
        if action == "click":
            item, self._found = self._found, None
            if item is None:
                return Result(False, "I lost sight of that, so please ask me again.")
            return Result(True, f"Clicked {item.name}.") if _page.press(item) else Result(False, f"The page didn't let me click {item.name}.")
        if action not in KEYS:
            return Result(False, "I can't do that with a page.")
        combination, done = KEYS[action]
        return Result(True, done) if _page.keys(window, *combination) else Result(False, "Windows didn't let me reach the browser.")

    def _ask(self, window: Any, question: str) -> Result:
        try:
            page = _page.text(window)
        except Exception:
            page = ""
        if not page:
            return Result(False, "I couldn't read that page.")
        lines = [line for line in page.splitlines() if not looks_secret(line)]      # such lines never leave the PC
        try:
            return Result(True, _gemini.ask(self.config, [{"text": f"Web page \"{window.title}\":\n" + "\n".join(lines)}], question))
        except _gemini.CantAnswer as e:
            return Result(False, str(e))
