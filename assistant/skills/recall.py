"""Look something up in what VisionX remembers: facts, tasks and earlier conversations. Stays on this PC."""
from __future__ import annotations

from typing import Any

from assistant.core.conversation import SMALL, ago
from assistant.core.matching import normalize
from assistant.skills.base import Result, Skill


class Recall(Skill):
    name = "recall"
    description = ("Look in your memory of the user and of earlier conversations ('yaad hai hum ne kya baat ki thi', 'what do you know "
                   "about me', 'kal kya kar rahe the'). Use it before saying you don't know or remember something about them.")
    material = True
    parameters = {"type": "object", "properties": {
        "about": {"type": ["string", "null"], "description": "Two to five English search words, e.g. 'arabic lesson words'; empty = everything."}}}

    def describe(self, about: str | None = None, **_: Any) -> str:
        return f"look up {about or 'what I remember'}"

    def run(self, about: str | None = None, **_: Any) -> Result:
        facts, words = self.config.memory.all(), set(normalize(about or "").split()) - SMALL
        if words:
            topics = [k for k, v in facts.items() if words & set(normalize(f"{k} {v}").split())] or self.config.memory.find(about or "")
            tasks = [str(t) for t in self.config.todo.all() if words & set(normalize(t.text).split())]
            talk = self.config.conversation.search(about or "")
        else:
            topics, tasks, talk = list(facts), [str(t) for t in self.config.todo.open()], ""
        parts = []
        if topics:
            parts.append("Facts: " + "; ".join(f"{k}: {facts[k]}" for k in topics[-40:]) + ".")
        if tasks:
            parts.append("Tasks: " + "; ".join(tasks[:20]) + ".")
        if talk:
            parts.append("Earlier conversations:\n" + talk)
        notes = [n for n in self.config.conversation.notes() if n["text"]]
        if not talk and notes:                       # nothing by those words: the notes may still help
            parts.append("Notes about the last conversations: " + " ".join(f"{ago(n['at'])}: {n['text']}" for n in notes[-6:]))
        if not parts:
            return Result(True, "I don't remember anything about that." if about else "I don't remember anything yet.")
        return Result(True, "\n".join(parts))
