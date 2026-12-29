import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from assistant import run_task
from assistant.core.logger import ActionLogger
from assistant.core.schedules import load_tasks
from assistant.skills import _schedules, _system
from assistant.skills.set_reminder import SetReminder

NOW = datetime(2026, 12, 28, 18, 0, 20)      # Monday 6 PM and 20 seconds


@pytest.fixture
def setup(config, tmp_path):
    config.settings["scheduler"] = {"file": str(tmp_path / "s.yaml")}
    scheduler = MagicMock()
    scheduler.create.return_value = True
    with patch.object(_schedules, "now", return_value=NOW), patch.object(_schedules, "make_scheduler", return_value=scheduler):
        yield config, scheduler, tmp_path / "s.yaml"


@pytest.mark.parametrize("params, when, reply", [
    ({"in_minutes": 10}, ("once", "2026-12-28", "18:11"), "Today at 6:11 PM"),       # never early
    ({"in_minutes": 600}, ("once", "2026-12-29", "04:01"), "Tomorrow at 4:01 AM"),
    ({"time": "21:00"}, ("once", "2026-12-28", "21:00"), "Today at 9:00 PM"),
    ({"time": "08:00", "repeat": "daily"}, ("daily", "2026-12-29", "08:00"), "Every day at 8:00 AM"),
    ({"time": "08:00", "repeat": "weekly", "days": ["jumma"]}, ("weekly", "2027-01-01", "08:00"), "Every Friday"),
])
def test_reminder_times(setup, params, when, reply):
    config, scheduler, path = setup
    result = SetReminder(config).run(text="dawai lena", **params)
    task = load_tasks(path)[0]
    assert (task.repeat, task.date, task.time) == when
    assert task.skill == "say_reminder" and task.params == {"text": "dawai lena"}
    assert result.ok and reply in result.reply and "dawai lena" in result.reply
    scheduler.create.assert_called_once()


@pytest.mark.parametrize("params", [{}, {"in_minutes": 0.0}, {"in_minutes": -5}, {"in_minutes": 10**7},
                                    {"time": "17:00", "date": "today"}, {"time": "banana"}])
def test_bad_times_ask_and_save_nothing(setup, params):
    config, scheduler, path = setup
    assert SetReminder(config).check(text="x", **params)
    assert not SetReminder(config).run(text="x", **params).ok
    assert load_tasks(path) == [] and not scheduler.create.called


def test_windows_refusal_leaves_no_reminder(setup):
    config, scheduler, path = setup
    scheduler.create.return_value = False
    assert not SetReminder(config).run(text="x", in_minutes=5).ok and load_tasks(path) == []


def test_when_due_it_shows_speaks_and_is_removed(setup, tmp_path):
    config, scheduler, path = setup
    SetReminder(config).run(text="chai", in_minutes=5)
    spoken = []
    with patch.object(_system, "notify", return_value=True) as notify:
        run_task.run(load_tasks(path)[0].id, config, ActionLogger(tmp_path / "log.jsonl"), spoken.append, tmp_path / "lock")
    notify.assert_called_once_with("VisionX", "chai")
    assert spoken == ["Reminder: chai"] and load_tasks(path) == []
    assert json.loads((tmp_path / "log.jsonl").read_text(encoding="utf-8"))["ok"]


def test_reminder_words_never_become_script_text():
    text = "'); Remove-Item C:\\ -Recurse #"
    with patch.object(_system, "_run", return_value=MagicMock(stdout="shown")) as run:
        assert _system.notify("VisionX", text)
    assert text not in " ".join(run.call_args.args[0]) and run.call_args.kwargs["env"]["VX_TEXT"] == text
    assert "\\v1.0\\" in _system._TOAST_SCRIPT


def test_a_reminder_cannot_be_nested_in_a_schedule():
    assert "set_reminder" in _schedules.SCHEDULING_SKILLS


def test_a_repeating_reminder_sent_to_schedule_task_still_works(setup):
    from assistant.core.brain import Decision
    from assistant.core.registry import discover
    config, scheduler, path = setup
    registry = discover(config)
    brain = MagicMock()
    brain.decide.return_value = Decision("set_reminder", {"text": "namaz"})
    registry.attach(brain)
    skill = registry.get("schedule_task")
    params = {"command": "namaz yaad dilao", "time": "13:00", "repeat": "weekly", "days": ["friday"]}
    assert skill.check(**params) is None
    assert skill.confirm_prompt(**params) == "Every Friday at 1:00 PM: remind you: namaz. Schedule it?"
    assert skill.run(**params).ok
    assert (load_tasks(path)[0].skill, load_tasks(path)[0].params) == ("say_reminder", {"text": "namaz"})
