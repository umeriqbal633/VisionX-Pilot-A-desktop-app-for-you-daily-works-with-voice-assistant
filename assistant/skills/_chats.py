"""Which WhatsApp chat the user means: their own contacts file, a phone number, or WhatsApp's own search.
(Leading "_": not a skill.) A name that is only close is asked about, never used."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any

from assistant.core.contacts import find_contacts, resolve_contact, suggested_contact
from assistant.core.installed_apps import best_names
from assistant.core.matching import compact, join_or, normalize
from assistant.core.phone import PhoneError, display_phone, normalize_phone
from assistant.skills import _whatsapp
from assistant.skills.base import Ask

MYSELF = {"me", "myself", "main", "mujhe", "mujhe hi", "khud", "khud ko", "mera number", "mere number", "my number", "my own number"}
KEEP = 180.0                                       # seconds a search result is remembered between question and doing


@dataclass(frozen=True)
class Target:
    name: str
    phone: str | None = None                       # None = opened through WhatsApp's search

    @property
    def spoken(self) -> str:
        """For the read-back."""
        shown = display_phone(self.phone) if self.phone else ""
        return f"{self.name} ({shown})" if shown and shown != self.name else self.name


_found: dict[str, tuple[float, Target]] = {}


def queries(spoken: str) -> list[str]:
    """What to type into WhatsApp's search: as said, 'Bilal99' as 'Bilal 99', then the longest word."""
    spoken = " ".join(spoken.split())
    apart = re.sub(r"(?<=[^\W\d])(?=\d)|(?<=\d)(?=[^\W\d])", " ", spoken)
    longest = max(re.findall(r"[^\W\d_]+", spoken), key=len, default="")
    return list(dict.fromkeys(q for q in (spoken, apart, longest) if q))


def search(spoken: str, key: str) -> tuple[Target | None, "str | Ask | None"]:
    """The chat in WhatsApp with this name, or a question. `key` = the skill's parameter to fill after "Did you mean X?"."""
    remembered = _found.get(compact(spoken))
    if remembered and time.monotonic() - remembered[0] < KEEP:
        return remembered[1], None
    names: list[str] = []
    for query in queries(spoken):
        try:
            chats = _whatsapp.look_up(query)
        except OSError:
            chats = None
        if chats is None:
            return None, "I couldn't open WhatsApp; is WhatsApp Desktop installed?"
        same = [n for n in chats if compact(n) == compact(spoken)]
        close, sure = (same, len(same) == 1) if same else best_names(spoken, list(chats))
        if sure:
            if chats[close[0]] > 1:
                return None, f"WhatsApp has {chats[close[0]]} chats called {close[0]}, so please open the right one yourself."
            target = Target(close[0])
            _found[compact(spoken)] = _found[compact(close[0])] = (time.monotonic(), target)
            return target, None
        names = names or close
        if len(names) > 1:
            break
    if len(names) == 1:
        return None, Ask(f"Did you mean {names[0]}?", {key: names[0]})
    if names:
        return None, f"Which one do you mean: {join_or(names[:4])}?"
    return None, f"I can't find {spoken} in your contacts or in WhatsApp."


def person(config: Any, spoken: str) -> tuple[Target | None, "str | Ask | None"]:
    """Anyone the user can write to."""
    spoken = spoken.strip()
    if not spoken:
        return None, "Who should it go to?"
    if re.fullmatch(r"[+\d][\d\s()-]{8,}", spoken):
        try:
            phone = normalize_phone(spoken)
            return Target(display_phone(phone), phone), None
        except PhoneError:
            return None, "That phone number doesn't look right, so please say it again."
    if normalize(spoken) in MYSELF:
        own = [c for c in config.contacts or [] if c.phone and re.search(r"\((me|you|main)\)", c.name, re.IGNORECASE)]
        return (Target(own[0].name, own[0].phone), None) if len(own) == 1 else (None, "What is your own number?")
    contact, question = resolve_contact(config.contacts or [], spoken)
    if contact:
        return Target(contact.name, contact.phone), None
    if find_contacts(config.contacts or [], spoken):     # two people with that name, or a wrong number in the file
        return None, question
    target, asked = search(spoken, "contact")
    if target is None and isinstance(asked, str) and asked.startswith("I can't find") and (close := suggested_contact(config.contacts, spoken)):
        return None, Ask(f"Did you mean {close}?", {"contact": close})
    return target, asked
