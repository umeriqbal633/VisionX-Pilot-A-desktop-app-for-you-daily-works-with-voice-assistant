"""Open the WhatsApp chat with a contact, without typing anything."""
from __future__ import annotations

from assistant.skills import _chats, _whatsapp
from assistant.skills.base import Ask, Result, Skill


class OpenWhatsAppChat(Skill):
    name = "open_whatsapp_chat"
    description = (
        "Search a person or group in WhatsApp and open the chat, with no message. "
        "Use for 'Ali ki chat kholo', 'WhatsApp pe Bilal99 search karo'. "
        "To just open the WhatsApp app, use open_app instead."
    )
    parameters = {
        "type": "object",
        "properties": {
            "contact": {
                "type": "string",
                "description": "The person's name exactly as the user said it, e.g. 'Ali'.",
            }
        },
        "required": ["contact"],
    }
    risk = "safe"

    def check(self, contact: str = "", **_) -> str | Ask | None:
        return _chats.person(self.config, contact)[1]

    def describe(self, contact: str = "", **_) -> str:
        found, _ = _chats.person(self.config, contact)
        return f"open the WhatsApp chat with {found.name if found else contact}"

    def run(self, contact: str = "", **_) -> Result:
        found, question = _chats.person(self.config, contact)
        if found is None:
            return Result(False, getattr(question, "text", question) or "I couldn't find that contact.")
        try:
            if not found.phone:
                box, _why = _whatsapp.open_chat(found.name)
                return Result(True, f"The chat with {found.name} is open.") if box else Result(False, f"I couldn't open the chat with {found.name}.")
            _whatsapp.launch(_whatsapp.chat_url(found.phone))
        except OSError:
            return Result(False, "I couldn't open WhatsApp; is WhatsApp Desktop installed?")
        return Result(True, f"Opening your WhatsApp chat with {found.name}.")
