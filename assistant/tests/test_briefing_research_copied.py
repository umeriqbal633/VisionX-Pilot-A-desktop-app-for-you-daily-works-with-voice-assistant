"""Research reports, the copied text and the daily briefing, with every outside call mocked."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree

import groq
import httpx
import pytest

from assistant.core import files, word_file
from assistant.core.providers.gemini import GeminiError, GeminiSlow
from assistant.core.schedules import ScheduledTask, save_tasks
from assistant.skills import _gemini, briefing, copied_text, news, research
from assistant.skills.base import Result
from assistant.skills.briefing import Briefing
from assistant.skills.copied_text import CopiedText
from assistant.skills.read_file import office_text
from assistant.skills.research import Research, opened_pages


@pytest.fixture
def ready(config, tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    config.secrets = {"GROQ_API_KEY": "g", "GEMINI_API_KEY": "m"}
    config.settings["files"] = {"folders": [str(tmp_path), str(docs)]}
    config.docs = docs
    return config


def page(url, title, kind="browser.open"):
    return SimpleNamespace(type=kind, output=f"L0: \nL1: URL: {url}\nL2: {title}\nL3: \nL4: words")


def says(*answers):
    client = MagicMock()
    client.chat.completions.create.side_effect = [
        a if isinstance(a, Exception) else SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=a[0], executed_tools=a[1]))])
        for a in answers]
    return client


BUSY = groq.APIConnectionError(request=httpx.Request("POST", "https://x"))
GOOD = ("**Panels** cost Rs 40 a watt【1†L2】.\n\n## Prices\nThey & others < 50.", [page("https://exa.ai/search?q=x", "Search", "browser_search"),
        page("https://a.pk/solar", "Solar prices"), page("https://a.pk/solar", "Solar prices")])


def test_a_report_is_saved_with_the_pages_that_were_opened(ready):
    with patch.object(research, "_client", return_value=says(BUSY, GOOD)):
        result = Research(ready).run(topic="solar panels: cost?")
    assert result.ok and result.reply == "Panels cost Rs 40 a watt. The full report is in Documents as solar panels cost.docx."
    text = office_text(ready.docs / "solar panels cost.docx")
    assert "They & others < 50." in text and text.count("https://a.pk/solar") == 1 and "exa.ai" not in text and "【" not in text
    assert files.last.path.name == "solar panels cost.docx"
    with patch.object(research, "_client", return_value=says(GOOD)):              # never over an older report
        assert "(2).docx" in Research(ready).run(topic="solar panels: cost?").reply


@pytest.mark.parametrize("answers", [(BUSY, BUSY), (("From memory.", []), ("", [page("https://a.pk", "A")]))])
def test_no_report_without_opened_pages(ready, answers):
    with patch.object(research, "_client", return_value=says(*answers)):
        assert not Research(ready).run(topic="x").ok
    assert list(ready.docs.iterdir()) == []


def test_odd_tool_output_is_ignored():
    assert opened_pages([SimpleNamespace(type="browser.open", output=None), SimpleNamespace(type="browser.open", output="no address")]) == []


def test_the_word_file_is_valid_and_reads_urdu_from_the_right(tmp_path):
    path = tmp_path / "r.docx"
    word_file.write(path, "Title", "## سرخی\nلاہور **اچھا** شہر ہے\n- one\x07")
    import zipfile
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode()
        ElementTree.fromstring(z.read("[Content_Types].xml"))
    ElementTree.fromstring(xml)
    assert xml.count("<w:bidi/>") == 2 and "\x07" not in xml
    with pytest.raises(FileExistsError):
        word_file.write(path, "x", "y")


# --- copied text -----------------------------------------------------------------------------------
def test_a_changed_text_is_copied_with_its_lines_and_an_answer_is_spoken(ready):
    with patch.object(copied_text, "clipboard_text", return_value="helo\nwrld"), patch.object(copied_text, "copy", return_value=True) as copy, \
            patch.object(_gemini, "generate", return_value=[{"text": "Hello\nworld\n"}]) as gemini:
        assert "copied" in CopiedText(ready).run(request="fix it", new_text=True).reply
        copy.assert_called_once_with("Hello\nworld")
        assert CopiedText(ready).run(request="what is it").reply == "Hello world" and copy.call_count == 1
    assert "helo\nwrld" in gemini.call_args.args[3]["contents"][0]["parts"][0]["text"]


@pytest.mark.parametrize("text", ["", "  ", "my password is hunter2", "4111 1111 1111 1111"])
def test_nothing_secret_or_empty_is_sent(ready, text):
    with patch.object(copied_text, "clipboard_text", return_value=text), patch.object(_gemini, "generate") as gemini:
        assert not CopiedText(ready).run(request="explain").ok
    gemini.assert_not_called()


def test_a_failed_change_leaves_the_clipboard_alone(ready):
    with patch.object(copied_text, "clipboard_text", return_value="text"), patch.object(copied_text, "copy") as copy, \
            patch.object(_gemini, "generate", side_effect=GeminiError("Busy.")):
        assert CopiedText(ready).run(request="translate", new_text=True) == Result(False, "Busy.")
    copy.assert_not_called()


# --- briefing ----------------------------------------------------------------------------------------
def test_the_briefing_tells_only_what_is_left_of_today(ready, tmp_path, monkeypatch):
    class Now(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 29, 12, 0)                                   # a Tuesday
    monkeypatch.setattr(briefing, "datetime", Now)
    monkeypatch.setattr(briefing._system, "battery", lambda: (20, False))
    ready.settings["scheduler"] = {"file": str(tmp_path / "s.yaml")}
    task = lambda id, repeat, time, text, date="2026-12-01", days=(): ScheduledTask(id, repeat, time, "say_reminder", {"text": text}, date, list(days))
    save_tasks(tmp_path / "s.yaml", [task("a", "daily", "18:00", "walk"), task("b", "once", "15:00", "dentist", "2026-12-29"),
                                     task("c", "daily", "08:00", "gone"), task("d", "weekly", "16:00", "monday thing", days=["mon"]),
                                     task("e", "once", "15:00", "tomorrow's", "2026-12-30"), task("f", "weekly", "17:00", "class", days=["tue"])])
    with patch.object(briefing, "headlines", return_value=["Big story"]) as news:
        reply = Briefing(ready).run().reply
        assert reply == ("It's Tuesday, 29 December. Today: dentist at 3:00 PM, class at 5:00 PM, walk at 6:00 PM. "
                         "The battery is at 20%, so plug it in. In the news: Big story.")
        ready.memory.save({"city": "Lahore"})
        with patch.object(briefing.Weather, "run", return_value=Result(True, "Lahore: clear.")):
            assert "Lahore: clear." in Briefing(ready).run(news=False).reply
    news.assert_called_once()


# --- news and the second try -------------------------------------------------------------------------
def test_only_headlines_that_stand_on_an_opened_page_are_read(ready):
    news._kept.clear()
    front = page("https://dawn.example/latest", "Latest\nL4: ## Govt keeps petrol, diesel\u00ad rates unchanged\nL5: ## City \u2018wins\u2019 the cup")
    said = "1. Govt keeps petrol, diesel rates unchanged\u30101\u2020L4\u3011\n\n- City 'wins' the cup.\nA minister did something bad\nCity wins"
    with patch.object(news, "_client", return_value=says((said, [front]))):
        assert news.News(ready).run().reply == "Today's headlines: Govt keeps petrol, diesel rates unchanged. City 'wins' the cup."
    with patch.object(news, "_client") as again:                       # kept for a while
        assert news.News(ready).run().ok
    again.assert_not_called()
    search = page("https://exa.ai/search?q=x", "Govt keeps petrol, diesel rates unchanged", "browser_search")
    with patch.object(news, "_client", return_value=says((said, [search]), BUSY)):
        assert not news.News(ready).run(about="petrol").ok


def test_a_hanging_call_is_tried_once_more(ready):
    small, big = [{"text": "hi"}], [_gemini.data_part("application/pdf", b"x" * 4_000_000)]
    with patch.object(_gemini, "generate", side_effect=[GeminiSlow("Slow."), [{"text": "Hello"}]]) as call:
        assert _gemini.ask(ready, small, "x") == "Hello" and call.call_count == 2
    for parts, error, calls in ((small, GeminiSlow("Slow."), 2), (small, GeminiError("Limit."), 1), (big, GeminiSlow("Slow."), 1)):
        with patch.object(_gemini, "generate", side_effect=error) as call, pytest.raises(_gemini.CantAnswer):
            _gemini.ask(ready, parts, "x")
        assert call.call_count == calls


def test_a_long_topic_is_cut_at_a_word():
    assert research.shortened("a" * 60 + " bcdefghij klm") == "a" * 60 + " bcdefghij" and research.shortened("b" * 90) == "b" * 70
