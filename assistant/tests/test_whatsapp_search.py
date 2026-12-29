"""Finding any chat through WhatsApp's own search, and voice messages. WhatsApp is always a stand-in here."""
from unittest.mock import patch

import pytest

from assistant.core.contacts import Contact
from assistant.core.ears import SILENT, SPOKE, STOPPED, ears
from assistant.skills import _chats, _whatsapp
from assistant.skills.base import Ask
from assistant.skills.open_whatsapp_chat import OpenWhatsAppChat
from assistant.skills.send_voice_message import SendVoiceMessage
from assistant.skills.send_whatsapp import SendWhatsApp
from assistant.skills.send_whatsapp_group import SendWhatsAppGroup
from assistant.tests.test_whatsapp_group import Box, Clock

# Rows as WhatsApp showed them on 2026-12-29 (names made up)
ROWS = ["Chats", "View status Bilal 99 Yesterday 0:04", "Bilal 99 Yesterday", "Bilal Anwar Yesterday see you Sunday", "Bilal Anwar Yesterday",
        "2 unread messages Class C10 (8 PM) 8:21 pm hello", "Class C10 (8 PM) 8:21 pm", "Bilal, Office 04/12/2026 ok", "Bilal, Office 04/12/2026",
        "Contacts", "Bilal Shop", "Groups in common", "Cricket Sunday Bilal 99 is also in this group", "Messages", "Bilal Yesterday"]


def test_names_are_read_from_the_rows():
    assert _whatsapp.chats_in(ROWS * 3) == {"Bilal 99": 1, "Bilal Anwar": 1, "Class C10 (8 PM)": 1, "Bilal, Office": 1, "Bilal Shop": 1}


def test_two_chats_with_one_name_are_counted():
    assert _whatsapp.chats_in(["Ali Yesterday", "Ali 02/10/2026"]) == {"Ali": 2}


def test_status_rows_match_but_are_not_opened():
    assert _whatsapp.result_matches("View status Bilal 99 Yesterday 0:04", "Bilal 99")
    assert _whatsapp._row(ROWS, "Bilal 99") == "Bilal 99 Yesterday"


def test_the_open_chat_must_carry_the_exact_name():
    assert _whatsapp.is_chat("Type a message to Bilal 99", "bilal 99") and _whatsapp.is_chat("Type a message to group C1", "C1")
    assert not _whatsapp.is_chat("Type a message to Bilal 999", "Bilal 99")


def test_someone_who_is_only_in_whatsapp(config):
    skill = SendWhatsApp(config)
    with patch.object(_whatsapp, "look_up", return_value={"Bilal 99": 1, "Bilal Anwar": 1}) as asked, \
            patch.object(_whatsapp, "send_to_group", return_value=_whatsapp.SENT) as send:
        assert skill.check(contact="Bilal99", message="kya haal hai") is None
        assert skill.confirm_prompt(contact="Bilal99", message="kya haal hai") == "Send 'kya haal hai' to Bilal 99?"
        assert skill.run(contact="Bilal99", message="kya haal hai").reply == "Sent your message to Bilal 99."
    assert asked.call_count == 1 and send.call_args.args == ("Bilal 99", "kya haal hai") and send.call_args.kwargs["fits"] is _whatsapp.is_chat


@pytest.mark.parametrize("spoken,chats,words", [
    ("Bilal", {"Bilal 99": 1, "Bilal Anwar": 1}, "Which one do you mean: Bilal 99 or Bilal Anwar?"),
    ("Bilal 99", {"Bilal 99": 2}, "2 chats called Bilal 99"),
    ("Zubair", {}, "can't find Zubair"),
])
def test_unclear_names_are_asked_about(config, spoken, chats, words):
    with patch.object(_whatsapp, "look_up", return_value=chats), patch.object(_whatsapp, "send_to_group") as send:
        assert words in SendWhatsApp(config).check(contact=spoken, message="hi")
        assert not SendWhatsApp(config).run(contact=spoken, message="hi").ok
    send.assert_not_called()


def test_a_close_name_is_only_suggested(config):
    with patch.object(_whatsapp, "look_up", return_value={"Ahmed Raza": 1}):
        asked = OpenWhatsAppChat(config).check(contact="Ahmd Raza")
    assert asked == Ask("Did you mean Ahmed Raza?", {"contact": "Ahmed Raza"})


def test_other_spellings_are_searched_too(config):
    assert _chats.queries("Bilal99") == ["Bilal99", "Bilal 99", "Bilal"]
    with patch.object(_whatsapp, "look_up", side_effect=[{}, {"Bilal 99": 1}]):
        assert _chats.person(config, "Bilal99")[0].name == "Bilal 99"


def test_whatsapp_missing(config):
    with patch.object(_whatsapp, "look_up", return_value=None):
        assert "installed" in SendWhatsApp(config).check(contact="Zubair", message="hi")


def test_a_number_needs_no_contact(config):
    with patch.object(_whatsapp, "launch") as opened, patch.object(_whatsapp, "send_verified", return_value=_whatsapp.SENT):
        config.settings["whatsapp"] = {"auto_send": True}
        skill = SendWhatsApp(config)
        assert skill.check(contact="0300 7654321", message="hi") is None and "+92 300" in skill.confirm_prompt(contact="0300 7654321", message="hi")
        assert skill.run(contact="0300 7654321", message="hi").ok
    assert "phone=923007654321" in opened.call_args.args[0]


def test_a_group_that_is_not_in_the_file(config):
    with patch.object(_whatsapp, "look_up", return_value={"Cricket Boys": 1}), patch.object(_whatsapp, "send_to_group", return_value=_whatsapp.SENT) as send:
        assert SendWhatsAppGroup(config).run(group="cricket", message="hi").ok
    assert send.call_args.args[0] == "Cricket Boys"


class Recorder:
    """WhatsApp with a chat open."""

    def __init__(self, chat="Type a message to Bilal 99", text="", works=True):
        self.box, self.recording, self.pressed, self.works = Box(chat, text), False, [], works

    def compose(self):
        return None if self.recording else self.box

    def has(self, button):
        return self.works and (button == "Voice message") != self.recording

    def press(self, button):
        self.pressed.append(button)
        self.recording = button == "Voice message"
        return True


def record(app, heard, listen=None):
    clock = Clock()
    return _whatsapp_send_voice("Bilal 99", None, listen or (lambda: heard), window=lambda: app, opener=lambda *a, **k: (app.box, ""),
                                sleep=clock.sleep, clock=clock.now)


_whatsapp_send_voice = _whatsapp.send_voice                     # conftest blocks the real one by name


@pytest.mark.parametrize("heard,status,last", [(SPOKE, "sent", "Send"), (SILENT, "silent", "Cancel"), (STOPPED, "cancelled", "Cancel")])
def test_only_speech_is_sent(heard, status, last):
    app = Recorder()
    app.box.name = lambda: "Type a message to Bilal 99"
    assert record(app, heard) == status and app.pressed == ["Voice message", last]


def test_a_failure_while_speaking_throws_the_recording_away():
    app = Recorder()
    app.box.name = lambda: "x"

    def broken():
        raise RuntimeError
    with pytest.raises(RuntimeError):
        record(app, "", broken)
    assert app.pressed[-1] == "Cancel"


def test_no_recording_over_a_draft_or_without_the_button():
    assert record(Recorder(text="half a note"), SPOKE) == _whatsapp.DRAFT_CONFLICT
    assert record(Recorder(works=False), SPOKE) == _whatsapp.NO_BUTTON


def test_voice_message_skill(config):
    skill = SendVoiceMessage(config)
    assert "window" in skill.check(contact="Ali Khan") and skill.now_only and skill.needs_confirm()
    ears.listen = lambda: SPOKE
    with patch.object(_whatsapp, "look_up", return_value={"Bilal 99": 1}), patch.object(_whatsapp, "send_voice", return_value=_whatsapp.SENT) as send:
        assert skill.check(contact="Bilal99") is None and "Bilal 99" in skill.confirm_prompt(contact="Bilal99")
        assert skill.run(contact="Bilal99").reply == "Sent your voice message to Bilal 99."
    assert send.call_args.args[:2] == ("Bilal 99", None)


class Link:
    """WhatsApp shows `after` once a number's link was opened."""

    def __init__(self, before, after):
        self.name_, self.after = before, after

    def compose(self):
        box = Box("x")
        box.name = lambda n=self.name_: n
        return box

    def bring_to_front(self):
        self.name_ = self.after


@pytest.mark.parametrize("before,after,ok", [("Type a message to Sara", "Type a message to Ali Office", True), ("Type a message to Sara", "Type a message to Sara", False),
                                             ("Type a message to Ali Khan", "Type a message to Ali Khan", True)])
def test_a_link_that_did_not_change_the_chat_is_not_trusted(before, after, ok):
    clock, app = Clock(), Link(before, after)
    box, _ = _open_chat("Ali Khan", "+923001234567", window=lambda: app, sleep=clock.sleep, clock=clock.now, open_url=lambda u: None)
    assert bool(box) == ok


_open_chat = _whatsapp.open_chat


def test_my_own_number(config):
    skill = SendWhatsApp(config)
    assert skill.check(contact="mere number", message="test") == "What is your own number?"
    config.contacts.append(Contact("Umer (Me)", (), "+923009998877", ""))
    for spoken in ("me", "mere number", "Mera number", "khud ko"):
        assert skill.confirm_prompt(contact=spoken, message="test").startswith("Send 'test' to Umer (Me)")
