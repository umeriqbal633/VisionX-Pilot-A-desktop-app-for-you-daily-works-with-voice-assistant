"""Not losing the thread: what was said, notes about it, tasks, facts, and looking things up."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from assistant.core.brain import Brain
from assistant.core.conversation import RECENT, Conversation, NoteKeeper, ago, known, summarise
from assistant.core.logger import ActionLogger
from assistant.core.memory import IN_PROMPT, Memory
from assistant.core.providers.base import ProviderResponse
from assistant.core.registry import discover
from assistant.interfaces.live import LiveError
from assistant.main import Session, handle
from assistant.skills.briefing import Briefing
from assistant.skills.forget import Forget
from assistant.skills.recall import Recall
from assistant.skills.remember import Remember
from assistant.skills.tasks import Tasks
from assistant.skills.undo import Undo
from assistant.tests.test_live import DONE, FakeLive, Line, make, make_live, spoken


def talk(c, *pairs):
    for you, visionx in pairs:
        c.hear("you", you)
        c.hear("visionx", visionx)
    c.flush()


LESSON = [("teach me arabic", "Shukran means thank you."), ("next", "Afwan means you're welcome."), ("next", "Kaif haluk?")]


# --- what was said ---

def test_the_conversation_survives_a_restart(config):
    c = config.conversation
    c.hear("you", "teach me arabic")
    c.hear("visionx", "Shukran ")
    c.hear("more", "means thank you.")
    c.hear("note", "not part of it")
    c.flush()
    again = Conversation(c.path.parent).for_brain()
    assert "User: teach me arabic\nYou: Shukran means thank you." in again and "not part" not in again


def test_the_command_being_answered_is_not_repeated_and_old_talk_is_cut(config):
    c = config.conversation
    talk(c, *[(f"question {i}", "answer " * 20) for i in range(40)])
    c.hear("you", "what now")
    c.flush()
    text = c.for_brain()
    assert "what now" not in text and "question 39" in text and "question 1\n" not in text and len(text) < RECENT + 500


def test_passwords_are_not_kept_and_a_damaged_line_is_skipped(config):
    c = config.conversation
    talk(c, ("my password is tiger", "Okay."), ("hello", "Hi."))
    with c.path.open("a", encoding="utf-8") as f:
        f.write('{"at": "2026')
    lines = Conversation(c.path.parent).lines
    assert [r["text"] for r in lines] == ["Okay.", "hello", "Hi."]


def test_times_in_words():
    now = datetime(2026, 12, 29, 10, 0)
    assert ago("2026-12-29T04:56:00", now) == "today 4:56 AM" and ago("2026-12-28T16:00:00", now) == "yesterday 4:00 PM"
    assert ago("2026-12-20T16:00:00", now) == "Sunday 20 December" and ago("x", now) == "earlier"


# --- the backup knows what was said ---

class Provider:
    def __init__(self, *answers): self.answers, self.seen = list(answers), []
    def choose(self, system, tools, command):
        self.seen.append((system, tools, command))
        return self.answers.pop(0)


def test_when_live_fails_the_backup_goes_on_and_live_then_starts_from_our_record(config):
    live = FakeLive(spoken("Shukran means thank you."), LiveError("no answer came"))
    io, session, _, _ = make(live)
    io.conversation = config.conversation
    provider = Provider(ProviderResponse(text="We were learning Arabic."))
    session.brain = Brain(provider, discover(config), facts=lambda: known(config))
    io.type("teach me arabic")
    io.type("what were we talking about")
    io.on_state = lambda s: io.close() if s == "waiting" and io.voice.said else None
    session.run()
    assert "Shukran means thank you." in provider.seen[0][0] and io.voice.said == ["We were learning Arabic."]
    assert live.freshened == 1
    assert [r["text"] for r in config.conversation.lines][-2:] == ["what were we talking about", "We were learning Arabic."]


def test_a_fresh_line_or_a_long_break_does_not_continue_the_old_one():
    lines = [Line() for _ in range(3)]
    live, opened = make_live(*lines)
    from assistant.tests.test_live import wait
    for i in range(3):
        live.ask("x")
        opened[-1].push({"sessionResumptionUpdate": {"newHandle": f"h{i}"}})
        opened[-1].push(DONE)
        wait(lambda: not live._busy)
        if i == 0:
            live.fresh()
        elif i == 1:
            live.close()
            live._last -= live.RESUME + 1
    assert len(opened) == 3 and all(x.inbox[0]["setup"]["sessionResumption"] == {} for x in lines)


def test_typed_mode_keeps_the_conversation(config):
    provider = Provider(ProviderResponse(text="Hi."), ProviderResponse(text="You said hello."))
    inputs = ["hello", "what did I say", None]
    io = SimpleNamespace(listen=lambda t: inputs.pop(0), say=lambda t: None, ask=lambda q: "")
    registry = discover(config)
    session = Session(io, Brain(provider, registry, facts=lambda: known(config)), registry, ActionLogger(config.memory.path.with_name("a.jsonl")))
    session.conversation = config.conversation
    session.run()
    assert "User: hello\nYou: Hi." in provider.seen[1][0]


# --- notes ---

def test_a_note_is_written_once_after_a_quiet_time(config):
    c, asked = config.conversation, []
    keeper = NoteKeeper(c, lambda text: asked.append(text) or "The user is learning Arabic greetings; next was kaif haluk.")
    talk(c, *LESSON)
    keeper.look()
    assert not asked                                                    # still talking
    later = datetime.now() + timedelta(minutes=10)
    assert keeper.look(later) and keeper.look(later) and len(asked) == 1
    assert "teach me arabic" in asked[0] and "learning Arabic greetings" in c.for_brain() and c.without_note() == []


def test_failed_empty_or_too_short_notes(config):
    c = config.conversation
    talk(c, ("hi", "Hello."))
    assert not summarise(lambda t: "x", c)
    talk(c, *LESSON)

    def broken(_): raise RuntimeError("limit")
    assert not NoteKeeper(c, broken).look(datetime.now() + timedelta(minutes=10)) and c.notes() == []
    assert summarise(lambda t: "NOTHING", c) and "Notes about" not in c.for_brain()


def test_the_note_keeps_facts_that_were_missed_but_changes_none(config):
    config.memory.learn("city", "Lahore")
    talk(config.conversation, *LESSON)
    said = "Arabic lesson.\nFACT: Sister | Ayesha studies medicine\nFACT: city | Karachi\nFACT: atm card | 1234\nFACT: broken"
    assert summarise(lambda t: said if "city: Lahore" in t else "", config.conversation, config.memory)
    assert config.memory.all() == {"city": "Lahore", "sister": "Ayesha studies medicine"}
    assert config.conversation.notes()[-1]["text"] == "Arabic lesson."


# --- looking up ---

def test_recall_finds_facts_tasks_and_earlier_talk(config):
    talk(config.conversation, *LESSON)
    summarise(lambda t: "The user is learning Arabic greetings.", config.conversation)
    config.memory.learn("sister", "Ayesha, lives in Multan")
    Tasks(config).run(action="add", items=["Arabic homework"])
    found = Recall(config).run(about="arabic lesson").reply
    assert "Shukran means thank you" in found and "Arabic homework" in found and "Ayesha" not in found
    assert "sister: Ayesha" in Recall(config).run(about="sister").reply
    assert "sister: Ayesha" in Recall(config).run().reply and "learning Arabic" in Recall(config).run().reply
    assert "learning Arabic" in Recall(config).run(about="zzz").reply     # no match: the notes may still help


def test_recall_with_nothing(config):
    assert "don't remember" in Recall(config).run(about="x").reply


def test_without_the_live_voice_the_answer_is_worded_by_the_brain(config):
    config.memory.learn("sister", "Ayesha")
    provider = Provider(ProviderResponse(tool_name="recall", tool_input={"about": "sister"}), ProviderResponse(text="Your sister is Ayesha."))
    registry, said = discover(config), []
    logger = ActionLogger(config.memory.path.with_name("a.jsonl"))
    out = handle("who is my sister", Brain(provider, registry), registry, SimpleNamespace(say=said.append), logger)
    assert said == ["Your sister is Ayesha."] == [out.reply]
    assert provider.seen[1][1] == [] and "sister: Ayesha" in provider.seen[1][2]


# --- facts ---

def test_many_facts_stay_small_in_the_prompt_and_nothing_is_lost(config):
    config.memory.learn("name", "Ali")
    for i in range(80):
        config.memory.learn(f"thing {i}", "x" * 40)
    text = config.memory.for_brain()
    assert "- name: Ali" in text and "- thing 79" in text and "- thing 3:" not in text and "use recall" in text
    assert len(text) < IN_PROMPT + 900 and len(config.memory.all()) == 81


def test_a_damaged_file_is_kept_aside_not_overwritten(tmp_path):
    memory = Memory(tmp_path / "memory.yaml")
    memory.path.write_text("facts: [::", encoding="utf-8")
    memory.learn("city", "Lahore")
    assert memory.all() == {"city": "Lahore"} and (tmp_path / "memory.yaml.damaged").read_text(encoding="utf-8") == "facts: [::"


def test_forgetting_a_fact_also_takes_it_out_of_the_conversations(config):
    c = config.conversation
    talk(c, ("teach me arabic", "Shukran."))
    c._rewrite([{**r, "at": "2026-01-01T10:00:00"} for r in c.lines])
    talk(c, ("میرا شہر لاہور ہے", "ٹھیک ہے"))
    Remember(config).run(topic="city", fact="Lahore")
    talk(c, ("weather in Lahore", "Sunny."))
    assert Forget(config).run(which="city").ok
    assert [r["text"] for r in Conversation(c.path.parent).lines] == ["teach me arabic", "Shukran."]
    assert "Lahore" not in known(config)


def test_forgetting_conversations_or_everything(config):
    skill = Forget(config)
    assert skill.check(which="conversations")
    talk(config.conversation, *LESSON)
    config.memory.learn("city", "Lahore")
    assert skill.check(which="conversations") is None and "conversations" in skill.confirm_prompt(which="conversations")
    assert skill.run(which="conversations").ok and config.conversation.lines == [] and config.memory.all()
    talk(config.conversation, *LESSON)
    assert skill.run(which="everything").ok and known(config) == ""


def test_live_starts_fresh_after_forgetting(config):
    from assistant.tests.test_live import call
    live = FakeLive([call("forget", which="city"), *spoken("ok")])
    _, session, _, _ = make(live)
    session.talk.turn("forget my city")
    assert live.freshened == 1


# --- tasks ---

def test_tasks_add_list_done_undo(config):
    skill = Tasks(config)
    assert skill.run(action="list").reply == "Your to-do list is empty."
    assert skill.run(action="add", items=["finish website", "buy milk"]).ok
    assert "by tomorrow" in skill.run(action="add", items=["assignment"], day="kal").reply
    assert skill.run(action="add", items=["Buy milk"]).reply == "That is already on your list."
    assert skill.run(action="list").reply.startswith("You have 3 tasks: 1. assignment (by tomorrow), 2. finish website")
    assert skill.run(action="done", items=["website"]).reply == "Done: finish website. 2 left."
    assert "finish website" not in known(config) and "buy milk" in known(config)
    assert "Finished this week: finish website" in skill.run(action="list").reply
    assert Undo(config).run().ok and len(config.todo.open()) == 3


def test_tasks_ask_instead_of_guessing_and_removing_needs_a_yes(config):
    skill = Tasks(config)
    assert skill.check(action="add", items=[]) and skill.check(action="done", items=["x"]) == "Your to-do list is empty."
    skill.run(action="add", items=["call Ali", "call Sara"])
    assert skill.check(action="done", items=["call"]).startswith("Which one") and "can't find" in skill.check(action="done", items=["gym"])
    assert skill.check(action="add", items=["x"], day="someday")
    assert skill.needs_confirm(action="remove") and not skill.needs_confirm(action="done")
    assert skill.confirm_prompt(items=["2"]) == "Remove call Sara from your list?"
    assert skill.run(action="remove", items=["all"]).ok and config.todo.all() == []
    assert not skill.run(action="add", items=["my atm card pin"]).ok


def test_tasks_are_in_the_briefing_and_the_window(config, monkeypatch):
    from assistant.ui.vitals import coming_up
    Tasks(config).run(action="add", items=["report"], day="today")
    monkeypatch.setattr("assistant.skills.briefing.Weather.check", lambda s: "no city")
    monkeypatch.setattr("assistant.skills.briefing._system.battery", lambda: None)
    assert "On your to-do list: report (by today)." in Briefing(config).run(news=False).reply
    assert coming_up(config)[0] == ("By today", "report")


@pytest.mark.parametrize("name", ["conversation.jsonl", "notes.yaml", "tasks.yaml", "memory.yaml.damaged"])
def test_personal_files_are_never_committed(name):
    from pathlib import Path
    import subprocess
    root = Path(__file__).parents[2]
    assert subprocess.run(["git", "check-ignore", "-q", f"assistant/config/{name}"], cwd=root).returncode == 0


def test_the_first_start_takes_over_earlier_talk_from_the_action_log(tmp_path):
    log = tmp_path / "actions.jsonl"
    rows = [{"command": "what is dmaic", "reply": "Five steps."}, {"command": "my password is hunter2", "reply": "I can't keep that."},
            {"command": "good morning", "reply": "Hi.", "scheduled": True}]
    log.write_text("".join(json.dumps({"timestamp": "2026-12-28T10:00:00+05:00", **r}) + "\n" for r in rows) + "half a li", encoding="utf-8")
    c = Conversation(tmp_path / "config", log)
    assert [r["text"] for r in c.lines] == ["what is dmaic", "Five steps.", "I can't keep that."]
    log.write_text("", encoding="utf-8")
    assert len(Conversation(tmp_path / "config", log).lines) == 3      # kept from now on
