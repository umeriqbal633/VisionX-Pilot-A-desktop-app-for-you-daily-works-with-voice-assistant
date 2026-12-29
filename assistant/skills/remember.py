"""Remember a fact the user states about themselves."""
from __future__ import annotations

from assistant.core.memory import MAX_FACTS, MAX_LENGTH, looks_secret
from assistant.core.undo import history
from assistant.skills.base import Result, Skill


class Remember(Skill):
    name = "remember"
    description = ("Save a lasting fact about the user: name, family, work, projects, plans, likes ('yaad rakho', 'mera naam ... hai'). "
                   "Not for reminders or to-do tasks, and never for passwords or card numbers.")
    parameters = {
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "Short English label, e.g. 'name', 'city', 'mother birthday'."},
            "fact": {"type": "string", "description": "Just the value, e.g. 'Lahore' or '5 March'."},
        },
        "required": ["topic", "fact"],
    }

    def describe(self, topic: str = "", fact: str = "", **_) -> str:
        return f"remember {topic}: {fact}"

    def run(self, topic: str = "", fact: str = "", **_) -> Result:
        topic, fact = " ".join(topic.split()).lower()[:40], " ".join(fact.split())
        if not topic or not fact:
            return Result(False, "What should I remember?")
        if looks_secret(f"{topic} {fact}"):
            return Result(False, "I don't keep passwords, PINs, card or ID numbers, because my memory isn't a safe place for them.")
        if len(fact) > MAX_LENGTH:
            return Result(False, "That's too long for me to remember, so please make it shorter.")
        memory = self.config.memory
        before = memory.all()
        if topic not in before and len(before) >= MAX_FACTS:
            return Result(False, "My memory is full, so please ask me to forget something first.")
        if before.get(topic) == fact:
            return Result(True, f"I already know that your {topic} is {fact}.")
        memory.learn(topic, fact)
        history.add(f"remembering your {topic}", lambda: memory.save(before))
        return Result(True, f"I'll remember that your {topic} is {fact}.")
