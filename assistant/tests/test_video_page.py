"""The video page and the copied-text panel, with stand-in players."""
import os
import urllib.error
import urllib.request
from unittest.mock import MagicMock, patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QApplication, QWidget

from assistant.core.stage import stage
from assistant.ui import clip, video
from assistant.ui.window import Window

VID = "aqz-KE-bpKQ"


@pytest.fixture
def window():
    qt = QApplication.instance() or QApplication([])
    with patch.object(video, "_Web", side_effect=lambda *a: MagicMock(widget=QWidget())), \
            patch.object(video, "_File", side_effect=lambda *a: MagicMock(widget=QWidget())):
        w = Window()
        yield w
        w.video_page.timer.stop()
    w.deleteLater()
    qt.processEvents()


def test_playing_pausing_and_closing(window):
    p, closed = window.video_page, []
    p.closed.connect(lambda: closed.append(1))
    assert p.play("youtube", (VID, "A <b>song</b>")) and not window.dock["Video"].isHidden() and stage.playing == "A <b>song</b>"
    p.do("pause")
    p.now.go.assert_called_with(False)
    p.do("quieter")
    p.now.loud.assert_called_with(60)
    p.hush(True)                                             # VisionX listens
    p.now.loud.assert_called_with(video.QUIET)
    p.hush(False)
    p.now.loud.assert_called_with(60)
    p.do("stop")
    assert closed and p.now is None and stage.playing == "" and window.dock["Video"].isHidden()


def test_only_real_video_ids(window):
    assert not window.video_page.play("youtube", ('x");alert(1)', "x"))


def test_a_blocked_video_opens_in_the_browser(window):
    p = window.video_page
    p.play("youtube", (VID, "x"))
    with patch.object(video.webbrowser, "open") as opened:
        p._seen(-1, 150)
    opened.assert_called_once_with("https://www.youtube.com/watch?v=" + VID)
    assert p.now is None


def test_closing_the_page_lets_the_music_go_on(window):
    window.video_page.play("file", r"C:\Music\song.mp3")
    window.open_page("Video")
    window._escape()
    assert window.stack.currentIndex() == 0 and window.video_page.now is not None


def test_full_screen_shows_only_the_video(window):
    window.show()
    window.video_page.play("youtube", (VID, "x"))
    window.video_page.do("full_screen")
    assert window.header.isHidden() and window.right.isHidden() and window.dock_row.isHidden()
    window._escape()
    assert not window.header.isHidden() and not window.dock_row.isHidden()      # the test screen is too narrow for the conversation


def test_the_page_is_only_served_at_its_secret_address():
    server = video._Server()
    host, _, path = server.show(VID, 80).removeprefix("http://").partition("/")

    def get(path, host=host):                                # 127.0.0.1: looking up "localhost" takes Python 2 s here
        return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{server.port}/{path}", headers={"Host": host}), timeout=5).read()
    assert VID in get(path).decode()
    for wrong in (("",), (path, "evil.example")):             # another path, or another site's name pointing here
        with pytest.raises(urllib.error.HTTPError):
            get(*wrong)
    server._http.shutdown()


LONG = "This is a longer piece of writing that somebody has copied from a page."


@pytest.mark.parametrize("text,ok", [(LONG, True), ("یہ ایک لمبی تحریر ہے جو کسی نے ایک صفحے سے کاپی کی ہے تاکہ پڑھ سکے", True), ("short words", False),
                                     ("https://example.com/a/very/long/address/that/goes/on/and/on/and/on", False), ("password: hunter2 " + LONG, False),
                                     ("4111 1111 1111 1111 " + LONG, False), ("x = [1, 2, 3]; y = {4: 5}; z = (6, 7) != 8 && 9 <= 10", False)])
def test_which_copied_text_gets_the_panel(text, ok):
    assert clip.wanted(text) == ok


def test_the_panel_sends_a_command_only_when_clicked(window):
    on, asked = [True], []
    w = clip.ClipWatcher(lambda: on[0], {"live": {"language": "Urdu"}})
    w.asked.connect(asked.append)
    with patch.object(clip, "clipboard_text", return_value=LONG), patch.object(clip, "from_others", return_value=True):
        w.look()
        assert w.panel.isVisible() and not asked
        w.panel.buttons["Translate"].click()
        assert "Urdu" in asked[0] and not w.panel.isVisible()
        first = w.panel
        w.look()                                             # the same text again: not twice
        assert w.panel is first
        on[0] = False
        w._last = ""
        w.look()
        assert w.panel is first
    with patch.object(clip, "from_others", return_value=False):
        on[0] = True
        w.look()
        assert w.panel is first
    w.stop()
