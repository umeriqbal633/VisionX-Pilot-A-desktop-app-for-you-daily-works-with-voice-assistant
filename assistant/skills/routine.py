"""Make, change, list, run and delete routines ("good morning" = weather + volume + Chrome)."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from assistant.core import routines
from assistant.core.confirm import NO_WORDS, VOICE_YES_WORDS, YES_WORDS
from assistant.core.matching import join_or, normalize
from assistant.core.routines import MAX_STEPS, Step
from assistant.core.schedules import join_and, load_tasks, save_tasks
from assistant.skills import _schedules
from assistant.skills.base import Result, Skill

# What is deleted or changed depends on the moment, so these always need their own read-back.
NOT_IN_ROUTINES = _schedules.SCHEDULING_SKILLS | {"routine", "alert", "undo", "forget", "remember", "delete_file",
                                                  "tidy_folder", "change_file"}
SLOW = ("weather", "web_answer", "news")             # only fetch something: started together, so they overlap
TAKEN = YES_WORDS | NO_WORDS | VOICE_YES_WORDS | {"exit", "quit", "bye", "stop", "band karo", "ok", "okay", "ruko", "bas"}


class Routine(Skill):
    name = "routine"
    description = ("Routines: several commands under one name, e.g. 'good morning routine banao: mausam batao, chrome "
                   "kholo, volume 40 karo'. Make (save), run, list or delete one, or add or remove a step.")
    parameters = {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["save", "add", "remove", "run", "list", "delete"]},
            "name": {"type": ["string", "null"], "description": "The routine's name, without the word routine."},
            "commands": {"type": ["array", "null"], "items": {"type": "string"},
                         "description": "For save, add, remove: each step as its own command, in the user's words."},
        },
        "required": ["action"],
    }

    def __init__(self, config) -> None:
        super().__init__(config)
        self._plans: dict[str, tuple[str, list[Step]]] = {}      # what was read out is what is saved

    # --- finding and working out ----------------------------------------------------------
    def _all(self) -> dict[str, list[Step]]:
        return routines.load(routines.path_for(self.config))

    def _find(self, name: str | None) -> tuple[str | None, str | None]:
        saved = self._all()
        if not saved:
            return None, "You have no routines yet; say for example: make a good morning routine with weather and Chrome."
        hits = routines.find(saved, name or "")
        if len(hits) == 1:
            return hits[0], None
        return None, f"Which routine do you mean: {join_or(hits or list(saved))}?"

    def _work_out(self, command: str) -> tuple[list[Step], str | None]:
        decision = self.brain.decide(command)
        skill = self.registry.get(decision.skill) if decision.skill else None
        if skill is None:
            return [], f"I can't do '{command}', so please say that step differently."
        if skill.now_only or skill.name in NOT_IN_ROUTINES:
            return [], f"'{command}' can't be part of a routine, because it needs its own check each time."
        missing = [p for p in skill.parameters.get("required", []) if not str(decision.params.get(p, "")).strip()]
        if missing:
            return [], f"What {join_and(missing)} should '{command}' use?"
        question = skill.check(**decision.params)
        if question:
            return [], getattr(question, "text", question)
        return [Step(skill.name, decision.params, skill.describe(**decision.params))], None

    def _plan(self, action: str, name: str | None, commands: list[str] | None) -> tuple[str, list[Step], str | None]:
        """(name, steps, question) for save, add and remove."""
        key = json.dumps([action, name, commands], ensure_ascii=False)
        if key in self._plans:
            return *self._plans[key], None
        commands = [str(c).strip() for c in commands or [] if str(c).strip()]
        steps: list[Step] = []
        if action == "save":
            title = routines.core_name(name or "")
            if not title:
                return "", [], "What should I call the routine?"
            if title in TAKEN:
                return "", [], f"'{title}' already means something to me, so please pick another name."
            title = next((n for n in self._all() if routines.core_name(n) == title), title)
        else:
            found, question = self._find(name)
            if found is None:
                return "", [], question
            title, steps = found, self._all()[found]
        if not commands:
            return title, steps, f"Which steps should I {'remove from' if action == 'remove' else 'put in'} {title}?"
        if action == "remove":
            for command in commands:
                hits = [s for s in steps if set(normalize(command).split()) & set(normalize(f"{s.text} {s.skill}").split())]
                if len(hits) != 1:
                    return title, steps, f"Which step should I remove: {join_or([s.text for s in hits or steps])}?"
                steps = [s for s in steps if s is not hits[0]]
            if not steps:
                return title, steps, f"That would leave {title} empty; say delete {title} if you don't need it."
        else:
            if self.brain is None or self.registry is None:
                return title, steps, "I can't make routines right now."
            if len(steps) + len(commands) > MAX_STEPS:
                return title, steps, f"A routine can have up to {MAX_STEPS} steps, so please leave some out."
            with ThreadPoolExecutor(4) as pool:
                for new, question in pool.map(self._work_out, commands):
                    if question:
                        return title, steps, question
                    steps = steps + new
            steps = sorted(steps, key=lambda s: s.skill == "power_control")      # shutting down comes last
        self._plans[key] = (title, steps)
        return title, steps, None

    def _scheduled(self, name: str) -> list[Any]:
        return [t for t in load_tasks(_schedules.schedules_path(self.config))
                if t.skill == self.name and t.params.get("name") == name]

    def _risky(self, steps: list[Step]) -> list[Step]:
        skills = {s.skill: self.registry.get(s.skill) for s in steps} if self.registry else {}
        return [s for s in steps if (k := skills.get(s.skill)) is None or k.needs_confirm(**s.params)]

    # --- the skill --------------------------------------------------------------------------
    def needs_confirm(self, action: str = "", name: str | None = None, **_: Any) -> bool:
        if action == "run":                                   # only if a step sends something, shuts down, ...
            found, _question = self._find(name)
            return bool(found and self._risky(self._all()[found]))
        return action != "list"

    def check(self, action: str = "", name: str | None = None, commands: list[str] | None = None, **_: Any) -> str | None:
        if action in ("run", "delete"):
            return self._find(name)[1]
        return None if action == "list" else self._plan(action, name, commands)[2]

    def confirm_prompt(self, action: str = "", name: str | None = None, commands: list[str] | None = None, **_: Any) -> str:
        if action in ("run", "delete"):
            found, question = self._find(name)
            if found is None:
                return question or ""
            if action == "delete":
                return f"Delete the routine {found}{' and its schedule' if self._scheduled(found) else ''}?"
            return f"{found.capitalize()} will {join_and([s.text for s in self._risky(self._all()[found])])}. Go ahead?"
        title, steps, question = self._plan(action, name, commands)
        if question:
            return question
        when = " It also runs on its schedule." if self._scheduled(title) else ""
        return f"{title.capitalize()}: {join_and([s.text for s in steps])}.{when} Save it?"

    def describe(self, action: str = "", name: str | None = None, **_: Any) -> str:
        found = self._find(name)[0] if action == "run" else None
        if found:                                             # read out in full when it is being scheduled
            return f"run {found} ({join_and([s.text for s in self._all()[found]])})"
        return f"{action} the routine {name or ''}".strip()

    def run(self, action: str = "", name: str | None = None, commands: list[str] | None = None, **_: Any) -> Result:
        path, saved = routines.path_for(self.config), self._all()
        if action == "list":
            if not saved:
                return Result(True, "You have no routines yet.")
            return Result(True, "Your routines: " + "; ".join(
                f"{n} ({join_and([s.text for s in steps])})" for n, steps in saved.items()) + ".")
        if action in ("run", "delete"):
            found, question = self._find(name)
            if found is None:
                return Result(False, question or "I can't find that routine.")
            if action == "run":
                return self._run_steps(saved[found])
            tasks = self._scheduled(found)
            for task in tasks:
                _schedules.make_scheduler().delete(task)
            if tasks:
                where, gone = _schedules.schedules_path(self.config), {t.id for t in tasks}
                save_tasks(where, [t for t in load_tasks(where) if t.id not in gone])
            routines.save(path, {n: s for n, s in saved.items() if n != found})
            return Result(True, f"Deleted the routine {found}.")
        title, steps, question = self._plan(action, name, commands)
        self._plans.clear()
        if question:
            return Result(False, question)
        routines.save(path, {**saved, title: steps})
        return Result(True, f"Saved. Just say {title} to run it.")

    def _run_steps(self, steps: list[Step]) -> Result:
        if self.registry is None:
            return Result(False, "I can't run routines right now.")

        def one(step: Step) -> Result:
            skill = self.registry.get(step.skill)
            if skill is None or skill.now_only or step.skill in NOT_IN_ROUTINES:
                return Result(False, f"I can't {step.text} any more.")
            try:
                question = skill.check(**step.params)
                return Result(False, f"I couldn't {step.text}.") if question else skill.run(**step.params)
            except Exception:                                 # one broken step must not stop the rest
                return Result(False, f"I couldn't {step.text}.")

        with ThreadPoolExecutor(4) as pool:
            early = {i: pool.submit(one, s) for i, s in enumerate(steps) if s.skill in SLOW}
            results = [early[i].result() if i in early else one(s) for i, s in enumerate(steps)]
        return Result(all(r.ok for r in results), " ".join(r.reply for r in results if r.reply))
