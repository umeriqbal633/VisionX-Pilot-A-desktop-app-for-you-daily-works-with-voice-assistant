import time

import pytest

from assistant.core.backup import first_answer


class Fail(Exception): pass


class Refuse(Fail):
    final = True


def fails(error):
    def work(): raise error
    return work


def slow(value, seconds=0.3):
    return lambda: time.sleep(seconds) or value


def test_quick_main_answer_never_asks_the_backup():
    asked = []
    assert first_answer(lambda: "main", lambda: asked.append(1), 0.2, Fail) == ("main", False)
    assert asked == []


def test_backup_after_a_failure_or_a_long_wait():
    assert first_answer(fails(Fail()), lambda: "b", 5, Fail) == ("b", True)
    start = time.monotonic()
    assert first_answer(slow("main", 1), lambda: "b", 0.05, Fail) == ("b", True)
    assert time.monotonic() - start < 0.5


def test_slow_main_still_wins_if_the_backup_fails():
    assert first_answer(slow("main"), fails(Fail()), 0.05, Fail) == ("main", False)


def test_errors():
    with pytest.raises(Fail, match="first"):
        first_answer(fails(Fail("first")), fails(Fail("second")), 1, Fail)
    with pytest.raises(Refuse):
        first_answer(fails(Refuse()), lambda: "b", 1, Fail)
