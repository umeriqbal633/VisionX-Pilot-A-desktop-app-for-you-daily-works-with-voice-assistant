"""Starting VisionX again: an up-to-date copy is shown, one from before an update makes room. The other copy is a real program here."""
import os
import subprocess
import sys
import time
from unittest.mock import patch

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from assistant.core import one_copy
from assistant.ui import app as ui_app

OTHER_COPY = """
import sys
from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtNetwork import QLocalServer
name, obeys = sys.argv[1], sys.argv[2] == "obeys"
app, server = QCoreApplication([]), QLocalServer()
def asked():
    s = server.nextPendingConnection()
    s.waitForReadyRead(500)
    print(bytes(s.readAll()).decode(), flush=True)
    if obeys:
        app.quit()
server.newConnection.connect(asked)
server.listen(name)
print("ready", flush=True)
QTimer.singleShot(20000, app.quit)
app.exec()
"""


@pytest.fixture
def other_copy(monkeypatch):
    QApplication.instance() or QApplication([])
    name = f"visionx-test-{os.getpid()}-{time.monotonic_ns()}"
    monkeypatch.setattr(ui_app, "CHANNEL", name)
    running = []

    def start(obeys: bool):
        p = subprocess.Popen([sys.executable, "-c", OTHER_COPY, name, "obeys" if obeys else "ignores"], stdout=subprocess.PIPE, text=True)
        running.append(p)
        assert p.stdout.readline().strip() == "ready"
        return p
    yield start
    for p in running:
        p.kill()
        p.wait()


def test_no_other_copy(other_copy):
    assert not ui_app.show_running_copy()


def test_an_up_to_date_copy_comes_to_the_front(other_copy):
    p = other_copy(obeys=False)
    assert ui_app.show_running_copy()
    assert p.stdout.readline().strip() == "show" and p.poll() is None


def test_a_copy_from_before_an_update_is_asked_to_leave(other_copy):
    p = other_copy(obeys=True)
    with patch.object(one_copy, "newest_change", return_value=time.time() + 60):
        assert not ui_app.show_running_copy()                    # so the new one starts
    assert p.stdout.readline().strip() == "quit" and p.wait(3) == 0


def test_a_copy_that_does_not_know_that_request_is_ended(other_copy):
    p = other_copy(obeys=False)
    end = one_copy.end
    with patch.object(one_copy, "newest_change", return_value=time.time() + 60), \
            patch.object(one_copy, "end", side_effect=lambda pid: end(pid, patience=.3)):
        assert not ui_app.show_running_copy()
    assert p.poll() is not None


def test_times(tmp_path):
    assert abs(one_copy.started(os.getpid()) - time.time()) < 600 and one_copy.started(0) == 0
    (tmp_path / "tests").mkdir()
    for name, when in (("a.py", 100), ("tests/b.py", 900), ("c.txt", 900)):
        (tmp_path / name).write_text("")
        os.utime(tmp_path / name, (when, when))
    assert one_copy.newest_change(tmp_path) == 100                # a changed test or setting is no new version
