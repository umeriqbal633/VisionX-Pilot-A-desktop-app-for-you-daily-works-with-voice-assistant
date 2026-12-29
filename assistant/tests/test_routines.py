from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from assistant import run_task
from assistant.core import routines
from assistant.core.brain import Decision
from assistant.core.logger import ActionLogger
from assistant.core.registry import Registry
from assistant.core.schedules import load_tasks
from assistant.main import handle, make_brain
from assistant.skills import _schedules
from assistant.skills.base import Result, Skill
from assistant.skills.routine import Routine
from assistant.skills.schedule_task import ScheduleTask

ran = []


def fake(skill_name, risky=False, fails=False):
    class Fake(Skill):
        name, description = skill_name, "x"
        risk = "confirm" if risky else "safe"

        def describe(self, what="", **_):
            return f"{skill_name} {what}".strip()

        def run(self, what="", **_):
            if fails:
                raise RuntimeError
            ran.append(skill_name)
            return Result(True, f"{skill_name} done.")
    return Fake


@pytest.fixture
def setup(config, tmp_path):
    ran.clear()
    config.settings["scheduler"] = {"file": str(tmp_path / "s.yaml")}
    skills = [k(config) for k in (Routine, ScheduleTask, fake("weather"), fake("open_app"), fake("send_whatsapp", True),
                                  fake("power_control", True), fake("delete_file", True), fake("broken", fails=True))]
    registry = Registry(skills)
    brain = make_brain(MagicMock(), registry, config)
    known = {"mausam": "weather", "chrome": "open_app", "ali": "send_whatsapp", "pc": "power_control", "file": "delete_file",
             "toota": "broken"}
    real = brain.decide

    def decide(command):
        found = brain.shortcut(command)
        return found or next((Decision(skill=s, params={"what": w}) for w, s in known.items() if w in command), Decision(reply="?"))
    brain.decide = decide
    brain.real = real
    with patch.object(_schedules, "make_scheduler", return_value=MagicMock(create=MagicMock(return_value=True))) as scheduler, \
            patch.object(_schedules, "now", return_value=datetime(2026, 12, 28, 18, 0)):
        yield registry.get("routine"), registry, brain, scheduler


def saved(skill):
    return {n: [s.skill for s in steps] for n, steps in skill._all().items()}


def test_make_run_change_delete(setup):
    skill, *_ = setup
    new = {"action": "save", "name": "Good Morning routine", "commands": ["pc band karo", "mausam batao", "chrome kholo"]}
    assert skill.needs_confirm(**new) and skill.check(**new) is None
    assert skill.confirm_prompt(**new) == "Good morning: weather mausam, open_app chrome and power_control pc. Save it?"
    assert skill.run(**new).ok and saved(skill) == {"good morning": ["weather", "open_app", "power_control"]}
    assert skill.run(action="remove", name="good morning", commands=["pc wala"]).ok
    assert skill.run(action="add", name="good morning", commands=["ali ko salam"]).ok
    assert saved(skill) == {"good morning": ["weather", "open_app", "send_whatsapp"]}
    assert "good morning (weather mausam" in skill.run(action="list").reply
    assert skill.run(action="run", name="good morning").reply == "weather done. open_app done. send_whatsapp done."
    assert skill.run(action="delete", name="good morning").ok and saved(skill) == {}


@pytest.mark.parametrize("params, part", [
    ({"name": "x", "commands": ["file delete karo"]}, "can't be part"), ({"name": "x", "commands": ["hmm"]}, "can't do 'hmm'"),
    ({"name": "", "commands": ["chrome"]}, "call the routine"), ({"name": "x", "commands": []}, "Which steps"),
    ({"name": "yes", "commands": ["chrome"]}, "another name"), ({"name": "stop", "commands": ["chrome"]}, "another name"),
    ({"name": "x", "commands": ["chrome"] * 9}, "up to 8")])
def test_what_cannot_be_saved(setup, params, part):
    skill = setup[0]
    assert part in skill.check(action="save", **params) and not skill.run(action="save", **params).ok and saved(skill) == {}


def test_a_broken_step_does_not_stop_the_rest(setup):
    skill = setup[0]
    skill.run(action="save", name="x", commands=["toota", "chrome"])
    result = skill.run(action="run", name="x")
    assert not result.ok and result.reply == "I couldn't broken toota. open_app done."


def test_risky_steps_ask_once_when_run_by_name(setup, tmp_path):
    skill, registry, brain, _ = setup
    skill.run(action="save", name="good night", commands=["ali ko salam", "pc band"])
    skill.run(action="save", name="good morning", commands=["chrome"])
    io = MagicMock(extra_yes=frozenset())
    io.ask.return_value = "no"
    handle("good night", brain, registry, io, ActionLogger(tmp_path / "l"))
    assert ran == [] and "Good night will send_whatsapp ali and power_control pc. Go ahead?" in io.ask.call_args.args[0]
    io.ask.reset_mock()
    handle("Good morning!", brain, registry, io, ActionLogger(tmp_path / "l"))
    assert ran == ["open_app"] and not io.ask.called


def test_the_name_alone_needs_no_brain(setup):
    skill, _, brain, _ = setup
    skill.run(action="save", name="good morning", commands=["chrome"])
    for said in ("good morning", "Good morning routine chalao", "run my good morning routine"):
        assert brain.real(said) == Decision(skill="routine", params={"action": "run", "name": "good morning"})
    brain.provider.choose.assert_not_called()
    assert brain.shortcut("good morning bhejo Ali ko") is None and "good morning" in brain.facts()


def test_scheduling_reads_out_every_step_and_runs_without_the_brain(setup, config, tmp_path):
    skill, registry, _, _ = setup
    skill.run(action="save", name="good morning", commands=["mausam", "ali ko salam"])
    schedule = registry.get("schedule_task")
    when = {"command": "good morning routine chalao", "time": "07:00", "repeat": "daily"}
    assert "run good morning (weather mausam and send_whatsapp ali)" in schedule.confirm_prompt(**when)
    assert schedule.run(**when).ok
    task = load_tasks(tmp_path / "s.yaml")[0]
    registry.attach(None)
    said = []
    with patch.object(run_task, "discover", return_value=registry):
        assert run_task.run(task.id, config, ActionLogger(tmp_path / "l"), said.append, tmp_path / "lock").ok
    assert ran == ["weather", "send_whatsapp"] and "weather done." in said[0]
    assert "also runs on its schedule" in skill.confirm_prompt(action="remove", name="good morning", commands=["ali"])
    assert skill.confirm_prompt(action="delete", name="good morning") == "Delete the routine good morning and its schedule?"
    skill.run(action="delete", name="good morning")
    assert load_tasks(tmp_path / "s.yaml") == []


def test_damaged_file_is_no_routines(tmp_path):
    (tmp_path / "r.yaml").write_text("routines: [1, 2")
    assert routines.load(tmp_path / "r.yaml") == {}
