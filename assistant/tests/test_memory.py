from datetime import datetime

import pytest

from assistant.core.brain import Brain
from assistant.core.memory import MAX_FACTS, MAX_LENGTH, looks_secret
from assistant.core.providers.base import Provider, ProviderResponse
from assistant.core.registry import discover
from assistant.skills.forget import Forget
from assistant.skills.remember import Remember
from assistant.skills.undo import Undo


def test_remember_update_and_undo(config):
    skill = Remember(config)
    assert skill.run(topic="City", fact="Lahore").reply == "I'll remember that your city is Lahore."
    skill.run(topic="city", fact="کراچی")
    assert config.memory.all() == {"city": "کراچی"}
    assert Undo(config).run().ok and config.memory.get("CITY") == "Lahore"


@pytest.mark.parametrize("topic, fact", [("bank password", "abc"), ("pin code", "1234"), ("pin", "1234"), ("atm card", "x"),
                                         ("card", "4111 1111 1111 1111"), ("cnic", "x"), ("note", "my OTP is 5")])
def test_secrets_are_refused(config, topic, fact):
    assert not Remember(config).run(topic=topic, fact=fact).ok and config.memory.all() == {}


@pytest.mark.parametrize("text", ["phone 0300 1234567", "birthday 5 March 1998", "likes to pin photos", "business card design"])
def test_ordinary_facts_are_not_secrets(text):
    assert not looks_secret(text)


def test_limits(config):
    config.memory.save({f"t{i}": "x" for i in range(MAX_FACTS)})
    assert not Remember(config).run(topic="new", fact="x").ok
    assert Remember(config).run(topic="t1", fact="y").ok
    assert not Remember(config).run(topic="t1", fact="y" * (MAX_LENGTH + 1)).ok


def test_forget_asks_first_and_leaves_nothing_behind(config):
    config.memory.save({"city": "Lahore", "mother birthday": "5 March", "father birthday": "6 May"})
    skill = Forget(config)
    assert skill.risk == "confirm"
    assert skill.confirm_prompt(which="city") == "Forget your city, 'Lahore'?"
    assert skill.check(which="birthday").startswith("Which one")
    assert skill.run(which="city").ok
    assert "Lahore" not in config.memory.path.read_text(encoding="utf-8")
    assert not Undo(config).run().ok                                  # really gone
    assert "2 facts" in skill.confirm_prompt(which="everything")
    assert skill.run(which="sab").ok and config.memory.all() == {}


def test_brain_sees_the_facts_and_new_ones_at_once(config):
    seen = []

    class Fake(Provider):
        def choose(self, system, tools, command):
            seen.append((system, [t["name"] for t in tools]))
            return ProviderResponse(text="ok")

    brain = Brain(Fake(), discover(config), facts=config.memory.for_brain)
    brain.decide("x")
    config.memory.save({"name": "Ali"})
    brain.decide("x")
    assert "told you about themselves" not in seen[0][0] and "- name: Ali" in seen[1][0]
    assert f"{datetime.now():%d %B %Y}" in seen[0][0]
    assert "say_reminder" not in seen[0][1] and "set_reminder" in seen[0][1]


def test_brain_cannot_call_an_internal_skill(config):
    class Fake(Provider):
        def choose(self, system, tools, command):
            return ProviderResponse(tool_name="say_reminder", tool_input={"text": "x"})
    assert Brain(Fake(), discover(config)).decide("x").skill is None


def test_a_broken_memory_file_is_not_fatal(config):
    config.memory.path.write_text("facts: [::", encoding="utf-8")
    assert config.memory.all() == {} and config.memory.for_brain() == ""
