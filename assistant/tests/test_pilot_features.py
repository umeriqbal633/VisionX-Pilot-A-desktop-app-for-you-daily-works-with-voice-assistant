"""Background work, the coding helper, typing, games and speaking first."""
import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from assistant.core import files
from assistant.core.company import Company, reminder
from assistant.core.jobs import Jobs, jobs
from assistant.core.stage import stage
from assistant.core.undo import history
from assistant.skills import _input, _page, _windows, coding, games, youtube
from assistant.skills.background import Background
from assistant.skills.coding import CantWrite, Coding, mistakes, safe_files
from assistant.skills.games import Games
from assistant.skills.typing_help import TypingHelp
from assistant.skills.video import Video
from assistant.skills.youtube import YouTube

SITE = {"name": "tip calculator", "start": "open index.html", "how": "Open the page.",
        "files": [{"path": "index.html", "content": '<link href="css/a.css"><h1>Tip</h1>'}, {"path": "css/a.css", "content": "h1{}"}]}


# --- background work ---
def test_without_the_app_work_is_done_at_once():
    assert Jobs().run("x", lambda job: "done", "later") == "done"


def test_with_the_app_the_answer_comes_later():
    j, told, go, said = Jobs(), [], threading.Event(), threading.Event()
    j.tell = lambda text: (told.append(text), said.set())
    assert j.run("the report", lambda job: go.wait(5) and "ready", "I'm on it.") == "I'm on it."
    assert [x.title for x in j.running()] == ["the report"] and not told
    go.set()
    assert said.wait(5) and told == ["ready"] and not j.running()


def test_stopped_work_says_nothing():
    j, told, begun, go = Jobs(), [], threading.Event(), threading.Event()
    j.tell = told.append

    def work(job):
        begun.set()
        go.wait(5)
        job.go_on()
        return "ready"
    j.run("it", work, "")
    begun.wait(5)
    assert j.stop_all() == 1
    go.set()
    for t in [t for t in threading.enumerate() if t.name == "job"]:
        t.join(5)
    assert told == [] and not j.running()


def test_broken_work_is_reported():
    j, told, said = Jobs(), [], threading.Event()
    j.tell = lambda text: (told.append(text), said.set())
    j.run("the page", lambda job: 1 / 0, "")
    assert said.wait(5) and "isn't finished" in told[0]


def test_background_skill(config):
    assert "not working" in Background(config).run().reply


# --- coding ---
@pytest.fixture
def docs(tmp_path):
    with patch.object(files, "roots", return_value={"Documents": tmp_path}):
        yield tmp_path


def written(*answers):
    return patch.object(Coding, "_ask", side_effect=[a if isinstance(a, Exception) else json.loads(json.dumps(a)) for a in answers])


def test_a_web_page_is_saved_and_shown(config, docs):
    with written(SITE), patch.object(coding.webbrowser, "open") as shown:
        result = Coding(config).run("make", "a tip calculator")
    folder = docs / "VisionX Projects" / "Tip Calculator"
    assert result.ok and (folder / "css/a.css").read_text() == "h1{}" and shown.call_args.args[0].endswith("index.html")


def test_programs_are_never_started(config, docs):
    with written({**SITE, "files": [{"path": "main.py", "content": "print(1)"}], "start": "main.py"}), patch.object(coding, "_show_folder") as folder:
        assert "don't start programs" in Coding(config).run("make", "a program").reply
    folder.assert_called_once()


@pytest.mark.parametrize("path", ["../x.py", "C:/x.py", "/x.py", "a/../../x.py", "run.bat", "x.exe", "x.ps1", ".env", "a/.git/x.py", "con.py", ""])
def test_unsafe_places_and_kinds_are_refused(path):
    with pytest.raises(CantWrite):
        safe_files([{"path": path, "content": "x"}])


def test_mistakes_are_found():
    assert "main.py" in mistakes({"main.py": "def ("}) and "missing" in mistakes({"index.html": '<script src="app.js"></script>'})
    assert mistakes({"a/index.html": '<script src="../app.js"></script><script src="https://x.y/z.js"></script>', "app.js": ""}) == ""


def test_broken_code_is_written_again_then_refused(config, docs):
    bad = {**SITE, "files": [{"path": "main.py", "content": "def ("}]}
    with written(bad, SITE) as asked, patch.object(coding.webbrowser, "open"):
        assert Coding(config).run("make", "x").ok and "had mistakes" in asked.call_args.args[1]
    with written(bad, bad):
        assert "haven't saved" in Coding(config).run("make", "x").reply


def test_a_change_can_be_undone(config, docs):
    folder = docs / "VisionX Projects" / "Shop"
    folder.mkdir(parents=True)
    (folder / "index.html").write_text("old")
    new = {**SITE, "files": [{"path": "index.html", "content": "new"}, {"path": "extra.js", "content": "1"}]}
    with written(new), patch.object(coding.webbrowser, "open"):
        Coding(config).run("change", "add a button", "shop")
    assert (folder / "index.html").read_text() == "new"
    assert history.pop().restore() and (folder / "index.html").read_text() == "old" and not (folder / "extra.js").exists()


def test_a_project_with_a_password_stays_here(config, docs):
    folder = docs / "VisionX Projects" / "Shop"
    folder.mkdir(parents=True)
    (folder / "a.py").write_text('password = "hunter2hunter2"')
    with patch.object(Coding, "_ask") as asked:
        assert "password" in Coding(config).run("change", "x").reply
    asked.assert_not_called()


def test_coding_questions(config, docs):
    c = Coding(config)
    assert c.check("make") and "haven't written" in c.check("open")


# --- video ---
def test_youtube_uses_the_window_if_it_is_there(config):
    shown = []
    stage.show = lambda what, value: shown.append((what, value))
    with patch.object(youtube, "first_video", return_value=("abcdefghijk", "Song")), patch.object(youtube, "_open") as browser:
        YouTube(config).run("play", "song")
        assert shown == [("youtube", ("abcdefghijk", "Song"))] and stage.playing == "Song"
        browser.assert_not_called()
        YouTube(config).run("play_in_browser", "song")
        browser.assert_called_once()


def test_video_controls(config, tmp_path):
    v = Video(config)
    assert "window" in v.check("pause")
    shown = []
    stage.show = lambda what, value: shown.append((what, value))
    assert "No video" in v.check("pause")
    clip = tmp_path / "trip.mp4"
    clip.write_bytes(b"x")
    with patch.object(files, "roots", return_value={"Downloads": tmp_path}):
        assert v.run("play_file", "trip").reply == "Playing trip."
    assert v.run("louder").ok and shown == [("file", str(clip)), ("louder", None)]


# --- typing ---
WORD = _windows.Window(5, "Letter", "Word", "winword", 1)


def at(window, focus=_input.Focus(True, False), items=()):
    return (patch.object(_windows, "front_window", return_value=window), patch.object(_input, "in_front", return_value=True),
            patch.object(_input, "focused", return_value=focus), patch.object(_input, "things", return_value=list(items)))


def test_types_where_the_cursor_is(config):
    a, b, c, d = at(WORD)
    with a, b, c, d, patch.object(_input, "write", side_effect=lambda w, t: len(t.encode("utf-16-le")) // 2) as write:
        assert TypingHelp(config).run("type", "Salam\nدوست 😀").ok
    assert write.call_args.args[1] == "Salam دوست 😀"                    # a line break would press Enter


@pytest.mark.parametrize("window,focus,words", [
    (_windows.Window(5, "x", "Windows Terminal", "windowsterminal", 1), _input.Focus(True, False), "command"),
    (WORD, _input.Focus(True, True), "password box"), (WORD, _input.Focus(False, False), "Click where"),
    (WORD, _input.Focus(True, False, "Terminal 1, bash"), "Click where"), (None, _input.Focus(True, False), "Open the app")])
def test_where_it_never_types(config, window, focus, words):
    a, b, c, d = at(window, focus)
    with a, b, c, d:                                                    # _input.write would fail the test
        assert words in TypingHelp(config).run("type", "hello").reply


def test_enter_and_buttons_need_a_yes(config):
    t, pay = TypingHelp(config), _page.Item("Pay now", "button")
    a, b, c, d = at(WORD, items=[pay, _page.Item("Save", "button"), _page.Item("Save as", "menu item")])
    with a, b, c, d, patch.object(_input, "press", return_value=True) as press:
        assert t.needs_confirm("key", "enter") and not t.needs_confirm("key", "tab") and not t.needs_confirm("type", "x")
        assert t.check("click", "pay") is None and t.needs_confirm("click", "pay") and "Pay now" in t.confirm_prompt("click", "pay")
        assert t.run("click", "pay").ok and press.call_args.args[0] is pay
        assert t.check("click", "save") is None and "can't see" in t.check("click", "print")
    assert t.now_only and "password" in _typed_secret(t)


def _typed_secret(t):
    a, b, c, d = at(WORD)
    with a, b, c, d:
        return t.check("type", "my password is hunter22")


# --- games ---
def test_steam_and_epic_are_read(tmp_path):
    lib = tmp_path / "lib"
    for base in (tmp_path, lib):
        (base / "steamapps").mkdir(parents=True)
    (tmp_path / "steamapps/libraryfolders.vdf").write_text('"libraryfolders" { "1" { "path" "%s" } }' % str(lib).replace("\\", "\\\\"))
    (lib / "steamapps/appmanifest_730.acf").write_text('"AppState"\n{\n"appid"\t\t"730"\n"name"\t\t"Counter-Strike 2"\n"StateFlags"\t\t"6"\n}')
    (lib / "steamapps/appmanifest_228980.acf").write_text('"appid" "228980"\n"name" "Steamworks Common Redistributables"')
    assert games.steam_games(tmp_path) == [games.Game("Counter-Strike 2", "Steam", "steam://rungameid/730", True)]
    (tmp_path / "a.item").write_text(json.dumps({"DisplayName": "Fortnite", "AppName": "Fortnite"}))
    (tmp_path / "b.item").write_text(json.dumps({"DisplayName": "Bad", "AppName": "x?action=y"}))
    (tmp_path / "c.item").write_text("broken")
    assert [g.name for g in _epic(tmp_path)] == ["Fortnite"]


_epic = games.epic_games                                     # conftest replaces it by name


def test_games_skill(config):
    two = [games.Game("Grand Theft Auto V", "Steam", "steam://rungameid/271590", True), games.Game("Fortnite", "Epic", "com.epicgames.launcher://x")]
    assert "can't find any" in Games(config).run().reply
    with patch.object(games, "installed", return_value=two), patch.object(games, "_open") as opened:
        g = Games(config)
        assert g.run("play", "fortnite").reply == "Starting Fortnite." and opened.call_args.args == ("com.epicgames.launcher://x",)
        assert "can't find a game" in g.check("play", "minecraft")
        assert "Grand Theft Auto V needs an update" in g.run("update").reply and opened.call_args.args == ("steam://open/downloads",)


# --- speaking first ---
NOON = datetime(2026, 12, 29, 12, 0)


def company(config, tmp_path, here=True, lines=()):
    said = []
    config.conversation = MagicMock(lines=list(lines))
    return Company(config, said.append, tmp_path / "greeted.txt", lambda: here, lambda: "It's Tuesday."), said


def test_the_day_is_told_once(config, tmp_path):
    c, said = company(config, tmp_path)
    config.settings["alerts"]["quiet_hours"] = "23:00-07:00"
    assert not c.greet(NOON.replace(hour=3))
    assert c.greet(NOON) and not c.greet(NOON) and c.greet(NOON + timedelta(days=1)) and said == ["It's Tuesday."] * 2
    config.settings["company"] = {"day_at_start": False}
    assert not c.greet(NOON + timedelta(days=2))


def test_check_ins(config, tmp_path):
    config.todo = MagicMock()
    config.todo.open.return_value = [MagicMock(text="assignment", due=NOON.date().isoformat())]
    c, said = company(config, tmp_path, lines=[{"at": NOON.isoformat()}])
    c._last = NOON
    later = NOON + timedelta(hours=2)
    assert not c.check_in(later)                             # off unless chosen
    config.settings["company"] = {"check_in_minutes": 60}
    assert not c.check_in(NOON + timedelta(minutes=59)) and c.check_in(later) and not c.check_in(later + timedelta(minutes=5))
    assert "assignment is due today" in said[0]
    c.here = lambda: False
    assert not c.check_in(later + timedelta(hours=3))


def test_nothing_to_remind_of(config):
    config.todo = MagicMock()
    config.todo.open.return_value = []
    assert reminder(config, date(2026, 12, 29)) == ""


# --- none of it runs without the user ---
def test_things_that_need_the_user_are_not_scheduled(config):
    from assistant.core.registry import discover
    from assistant.skills.schedule_task import ScheduleTask
    from assistant.core.brain import Decision
    registry = discover(config)
    assert {s for s in ("typing", "video", "background", "web_page", "send_voice_message") if registry.get(s).now_only} == \
        {"typing", "video", "background", "web_page", "send_voice_message"}
    s = ScheduleTask(config)
    s.registry, s.brain = registry, MagicMock(decide=lambda c: Decision("typing", {"action": "type", "text": "x"}))
    assert "can't schedule" in s.check(command="type x", time="8pm")
