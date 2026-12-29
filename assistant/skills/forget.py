"""Forget one remembered fact, or all of them (asks first)."""
from __future__ import annotations

from assistant.core.config import Config
from assistant.core.matching import join_or, normalize
from assistant.core.undo import history
from assistant.skills.base import Result, Skill

ALL = {"everything", "all", "sab", "sab kuch"}
TALK = {"conversation", "conversations", "our conversation", "our conversations", "chat", "chats", "history", "baatein"}


class Forget(Skill):
    name = "forget"
    description = "Delete something you remember about the user ('bhool jao'), the saved conversations, or 'everything'."
    parameters = {
        "type": "object",
        "properties": {"which": {"type": "string", "description": "The topic in English, e.g. 'city', 'conversations', or 'everything'."}},
        "required": ["which"],
    }
    risk = "confirm"

    def _topics(self, which: str) -> tuple[list[str], str | None]:
        facts = self.config.memory.all()
        talked = bool(self.config.conversation.lines or self.config.conversation.notes())
        if normalize(which) in TALK:
            return [], None if talked else "I don't have any saved conversations."
        if normalize(which) in ALL and (facts or talked):
            return list(facts), None
        if not facts:
            return [], "I don't remember anything about you yet."
        found = self.config.memory.find(which)
        if len(found) == 1:
            return found, None
        if found:
            return [], f"Which one should I forget: {join_or(found[:4])}?"
        return [], f"I don't remember anything about {which}."

    def check(self, which: str = "", **_) -> str | None:
        return self._topics(which)[1]

    def confirm_prompt(self, which: str = "", **_) -> str:
        topics, question = self._topics(which)
        if question:
            return question
        if normalize(which) in ALL:
            return f"Forget everything I know about you ({len(topics)} facts) and all our conversations?"
        if normalize(which) in TALK:
            return "Forget all our saved conversations?"
        return f"Forget your {topics[0]}, '{self.config.memory.all()[topics[0]]}'?"

    def run(self, which: str = "", **_) -> Result:
        topics, question = self._topics(which)
        if question:
            return Result(False, question)
        history.add("forgetting that")          # forgotten means gone: no copy is kept for undo
        if normalize(which) in ALL | TALK:
            self.config.conversation.clear()
        if normalize(which) in TALK:
            return Result(True, "I've forgotten our conversations.")
        forget_facts(self.config, topics)
        return Result(True, "I've forgotten everything about you." if normalize(which) in ALL
                      else f"I've forgotten your {topics[0]}.")


def forget_facts(config: Config, topics: list[str]) -> None:
    """Out of the facts, and out of the conversations they were mentioned in."""
    facts, learned = config.memory.all(), config.memory.learned()
    config.memory.drop(*topics)
    for topic in topics:
        config.conversation.scrub(facts.get(topic, ""), learned.get(topic, ""))
