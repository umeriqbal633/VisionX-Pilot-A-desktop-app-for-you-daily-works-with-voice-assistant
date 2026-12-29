"""The user's to-do list: things they have to do themselves."""
from __future__ import annotations

from datetime import datetime, time
from typing import Any

from assistant.core.matching import join_or, normalize
from assistant.core.memory import looks_secret
from assistant.core.schedules import ScheduleError, join_and, resolve_date
from assistant.core.todo import MAX_OPEN, Task, finished_lately
from assistant.core.undo import history
from assistant.skills.base import Result, Skill

ALL = {"everything", "all", "sab", "saare", "sare", "all tasks"}


class Tasks(Skill):
    name = "tasks"
    description = ("The user's own to-do list: work they have to do, without a clock time ('mujhe assignment karna hai, likh lo', "
                   "'mere kaam batao', 'report wala kaam ho gaya'). Reminders at a time = set_reminder.")
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["add", "list", "done", "remove"]},
            "items": {"type": ["array", "null"], "items": {"type": "string"},
                      "description": "add: each task in the user's words. done/remove: a word of the task or its number, or 'all'."},
            "day": {"type": ["string", "null"], "description": "add: finish by today, tomorrow, a weekday, or YYYY-MM-DD."},
        },
        "required": ["action"],
    }

    def describe(self, action: str = "list", items: Any = None, **_: Any) -> str:
        return f"{action} to-do tasks" + (f": {join_and(self._items(items))}" if self._items(items) else "")

    @staticmethod
    def _items(items: Any) -> list[str]:
        return [" ".join(str(i).split()) for i in ([items] if isinstance(items, str) else items or []) if str(i).strip()]

    def _pick(self, items: Any) -> tuple[list[Task], str | None]:
        """The tasks meant, or a question."""
        todo, wanted, picked = self.config.todo, self._items(items), []
        if not todo.open():
            return [], "Your to-do list is empty."
        if not wanted:
            return [], "Which task do you mean?"
        if any(normalize(w) in ALL for w in wanted):
            return todo.open(), None
        for w in wanted:
            found = todo.find(w)
            if not found:
                return [], f"I can't find a task called {w}."
            if len(found) > 1:
                return [], f"Which one do you mean: {join_or([t.text for t in found[:4]])}?"
            picked += [t for t in found if t not in picked]
        return picked, None

    def check(self, action: str = "list", items: Any = None, day: str | None = None, **_: Any) -> str | None:
        if action in ("done", "remove"):
            return self._pick(items)[1]
        if action == "add":
            if not self._items(items):
                return "What should I add to your list?"
            try:
                self._due(day)
            except ScheduleError as e:
                return str(e)
        return None

    def needs_confirm(self, action: str = "list", **_: Any) -> bool:
        return action == "remove"

    def confirm_prompt(self, items: Any = None, **_: Any) -> str:
        tasks = self._pick(items)[0]
        return (f"Remove {join_and([t.text for t in tasks])} from your list?" if len(tasks) < 4
                else f"Remove all {len(tasks)} of these tasks from your list?")

    @staticmethod
    def _due(day: str | None) -> str:
        return resolve_date(day, time(23, 59), datetime.now()).isoformat() if day else ""

    def run(self, action: str = "list", items: Any = None, day: str | None = None, **_: Any) -> Result:
        todo, before = self.config.todo, self.config.todo.all()
        if action == "list":
            return self._tell()
        if action == "add":
            if question := self.check("add", items, day):
                return Result(False, question)
            now, have = datetime.now().isoformat(timespec="seconds"), {normalize(t.text) for t in todo.open()}
            new = [Task(i[:200], now, self._due(day)) for i in self._items(items) if normalize(i) not in have]
            if any(looks_secret(t.text) for t in new):
                return Result(False, "I don't keep passwords, PINs, card or ID numbers in the list.")
            if not new:
                return Result(True, "That is already on your list.")
            if len(have) + len(new) > MAX_OPEN:
                return Result(False, "Your list is full, so please finish or remove something first.")
            todo.save([*before, *new])
            history.add("adding that task", lambda: todo.save(before))
            return Result(True, f"Added to your list: {join_and([str(t) for t in new])}.")
        tasks, question = self._pick(items)
        if question:
            return Result(False, question)
        if action == "done":
            todo.finish(tasks)
        else:
            todo.save([t for t in before if t not in tasks])
        history.add("that change to your list", lambda: todo.save(before))
        left = len(todo.open())
        what = join_and([t.text for t in tasks]) if len(tasks) < 4 else f"{len(tasks)} tasks"
        return Result(True, f"{'Done' if action == 'done' else 'Removed'}: {what}. " +
                      ("Nothing is left on your list." if not left else f"{left} left."))

    def _tell(self) -> Result:
        tasks, done = self.config.todo.open(), finished_lately(self.config.todo.all())
        finished = f" Finished this week: {join_and([t.text for t in done[-4:]])}." if done else ""
        if not tasks:
            return Result(True, "Your to-do list is empty." + finished)
        more = f" And {len(tasks) - 8} more." if len(tasks) > 8 else ""
        listed = ", ".join(f"{i}. {t}" for i, t in enumerate(tasks[:8], 1))
        return Result(True, f"You have {len(tasks)} {'task' if len(tasks) == 1 else 'tasks'}: {listed}.{more}{finished}")
