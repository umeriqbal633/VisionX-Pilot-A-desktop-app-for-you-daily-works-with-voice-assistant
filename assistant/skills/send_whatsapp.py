"""Open WhatsApp Desktop with a message typed to a contact. The user presses Enter to send."""
from __future__ import annotations

from assistant.core.contacts import find_contacts
from assistant.core.groups import find_groups
from assistant.skills import _chats, _whatsapp
from assistant.skills.base import Ask, Result, Skill


class SendWhatsApp(Skill):
    name = "send_whatsapp"
    description = (
        "Send a WhatsApp message to anyone (it is read back for a yes first). It searches WhatsApp for the name itself. "
        "Use for 'X ko message bhejo ke ...', 'tell X that ...', 'X ko WhatsApp karo ...'."
    )
    parameters = {
        "type": "object",
        "properties": {
            "contact": {
                "type": "string",
                "description": "The person's name exactly as the user said it, e.g. 'Ali' or 'Bilal99', a phone number, or 'me' for the user's own.",
            },
            "message": {
                "type": "string",
                "description": (
                    "The message in the user's exact words, same language and script. "
                    "Do not translate (Roman Urdu stays Roman Urdu), correct or rephrase it. "
                    "Leave out the command words, e.g. for 'Ali ko message bhejo ke main late hoon' "
                    "the message is 'main late hoon'."
                ),
            },
        },
        "required": ["contact", "message"],
    }
    risk = "confirm"

    def check(self, contact: str = "", **_) -> str | Ask | None:
        groups = find_groups(self.config.groups, contact)
        if len(groups) == 1 and not find_contacts(self.config.contacts or [], contact):   # not a person, but one of the user's groups
            return f"{groups[0].name} is a WhatsApp group; should I send it to the group?"
        return _chats.person(self.config, contact)[1]

    def describe(self, contact: str = "", message: str = "", **_) -> str:
        found, _ = _chats.person(self.config, contact)
        who = found.spoken if found else contact
        return f"send '{message.strip()}' to {who} on WhatsApp"

    def confirm_prompt(self, contact: str = "", message: str = "", **_) -> str:
        found, question = _chats.person(self.config, contact)
        if found is None:
            return getattr(question, "text", question) or ""
        return f"Send '{message.strip()}' to {found.spoken}?"

    def run(self, contact: str = "", message: str = "", **_) -> Result:
        found, question = _chats.person(self.config, contact)
        if found is None:
            return Result(False, getattr(question, "text", question) or "I couldn't find that contact.")
        settings = self.config.settings.get("whatsapp", {})
        auto, timeout = bool(settings.get("auto_send", False)), float(settings.get("window_timeout", 10))
        try:
            if found.phone:
                _whatsapp.launch(_whatsapp.chat_url(found.phone, message.strip()))
                status = _whatsapp.send_verified(message.strip(), timeout=timeout) if auto else _whatsapp.TYPED
            else:                                            # only WhatsApp knows this name: open the chat through its search
                status = _whatsapp.send_to_group(found.name, message.strip(), send=auto, timeout=timeout, fits=_whatsapp.is_chat)
        except OSError:
            return Result(False, "I couldn't open WhatsApp; is WhatsApp Desktop installed?")
        if status == _whatsapp.TYPED:
            return Result(True, f"WhatsApp is open with your message to {found.name}, so press Enter to send it.")
        if status == _whatsapp.SENT:
            return Result(True, f"Sent your message to {found.name}.")
        if status == _whatsapp.DRAFT_CONFLICT:
            return Result(False, f"{found.name}'s chat already had unsent text, so I didn't send anything; "
                                 "please check WhatsApp.")
        if status in (_whatsapp.NOT_FOUND, _whatsapp.WRONG_CHAT, _whatsapp.AMBIGUOUS) or (status == _whatsapp.NOT_FRONT and not found.phone):
            return Result(False, f"I couldn't open the chat with {found.name}, so I sent nothing.")
        reason = {
            _whatsapp.NOT_FRONT: "WhatsApp didn't come to the front",
            _whatsapp.NO_TEXT: "I couldn't see the message in WhatsApp's message box",
            _whatsapp.NOT_CLEARED: "WhatsApp didn't take the Enter key",
        }.get(status, "something went wrong")
        return Result(False, f"{reason}, so your message to {found.name} is typed but not sent.")
