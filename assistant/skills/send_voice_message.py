"""Send the user's own voice as a WhatsApp voice message. WhatsApp records it; VisionX presses its buttons and hears when the user is done."""
from __future__ import annotations

from typing import Any

from assistant.core.ears import SILENT, ears
from assistant.core.stage import stage
from assistant.skills import _chats, _whatsapp
from assistant.skills.base import Result, Skill


class SendVoiceMessage(Skill):
    name = "send_voice_message"
    description = ("Record the user's own voice and send it on WhatsApp as a voice message ('Ali ko voice message bhejo', 'voice note'). "
                   "Call it at once; the user speaks the message afterwards.")
    parameters = {"type": "object", "properties": {
        "contact": {"type": "string", "description": "The person or group, as the user said it, or a phone number."}}, "required": ["contact"]}
    risk = "confirm"
    now_only = True

    def check(self, contact: str = "", **_: Any) -> Any:
        if ears.listen is None:
            return "I can only record voice messages while VisionX's window is running."
        return _chats.person(self.config, contact)[1]

    def confirm_prompt(self, contact: str = "", **_: Any) -> str:
        target = _chats.person(self.config, contact)[0]
        who = target.spoken if target else contact
        return f"Record a voice message for {who}? After your yes, speak after the beep; I send it when you stop talking."

    def describe(self, contact: str = "", **_: Any) -> str:
        return f"send a voice message to {contact}"

    def run(self, contact: str = "", **_: Any) -> Result:
        if question := self.check(contact):
            return Result(False, getattr(question, "text", question))
        target = _chats.person(self.config, contact)[0]
        timeout = float(self.config.settings.get("whatsapp", {}).get("window_timeout", 10))
        playing = bool(stage.playing) and stage.do("pause")
        try:
            status = _whatsapp.send_voice(target.name, target.phone, ears.listen, timeout=timeout)
        except OSError:
            return Result(False, "I couldn't open WhatsApp; is WhatsApp Desktop installed?")
        finally:
            if playing:
                stage.do("resume")
        return Result(status == _whatsapp.SENT, {
            _whatsapp.SENT: f"Sent your voice message to {target.name}.",
            SILENT: "I didn't hear anything, so I sent nothing.",
            _whatsapp.CANCELLED: "Okay, I threw the recording away.",
            _whatsapp.DRAFT_CONFLICT: f"{target.name}'s chat has unsent text in it, so I couldn't record there.",
            _whatsapp.NO_BUTTON: "I couldn't start WhatsApp's recorder, so nothing was sent.",
            _whatsapp.NOT_CLEARED: "I'm not sure that WhatsApp sent it, so please have a look.",
        }.get(status, f"I couldn't open the chat with {target.name}, so nothing was sent."))


