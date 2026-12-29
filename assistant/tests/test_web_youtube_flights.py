from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import groq
import httpx
import pytest

from assistant.core.providers.gemini import GeminiError
from assistant.skills import flights, open_website, web_answer, youtube
from assistant.skills.flights import Flights
from assistant.skills.web_answer import WebAnswer
from assistant.skills.youtube import YouTube, first_video, video_id

VID = "a18py61_F_w"


def groq_says(content, searched=True):
    client = MagicMock()
    if isinstance(content, Exception):
        client.chat.completions.create.side_effect = content
    else:
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(
                content=content, executed_tools=["search"] if searched else None))])
    return client


@pytest.fixture
def keys(config):
    config.secrets = {"GROQ_API_KEY": "g", "GEMINI_API_KEY": "m"}
    return config


def test_web_answer_is_clean_and_dated(keys):
    client = groq_says("**Dollar** ka rate 280 hai【1†L3-L5】. https://x.com/a")
    with patch.object(web_answer, "_client", return_value=client):
        assert WebAnswer(keys).run(question="dollar rate?").reply == "Dollar ka rate 280 hai."
    sent = client.chat.completions.create.call_args.kwargs
    assert str(datetime.now().year) in sent["messages"][1]["content"] and sent["tools"] == [{"type": "browser_search"}]


@pytest.mark.parametrize("answer", ["NOT FOUND", "", groq.APIConnectionError(request=httpx.Request("POST", "https://x"))])
def test_no_web_answer_opens_google_and_says_so(keys, answer):
    with patch.object(web_answer, "_client", return_value=groq_says(answer)), patch.object(open_website, "_open") as opened:
        assert "opened a Google search" in WebAnswer(keys).run(question="a & b?").reply
    opened.assert_called_once_with("https://www.google.com/search?q=a+%26+b%3F")


def test_an_answer_without_a_search_is_not_trusted(keys):
    with patch.object(web_answer, "_client", return_value=groq_says("Argentina won.", searched=False)), \
            patch.object(open_website, "_open"):
        assert "Argentina" not in WebAnswer(keys).run(question="Who won the World Cup?").reply


@pytest.mark.parametrize("text, found", [
    (f"https://www.youtube.com/watch?v={VID}&t=3", VID), (f"https://m.youtube.com/watch?app=x&v={VID}", VID),
    (f"youtu.be/{VID}?si=1", VID), (f"https://youtube.com/shorts/{VID}", VID),
    ("https://evil.com/watch?v=" + VID, None), ("hello", None), (None, None)])
def test_video_id(text, found):
    assert video_id(text) == found


def test_play_opens_only_a_built_youtube_address(config):
    with patch.object(youtube, "first_video", return_value=(VID, "Tajdar-e-Haram")), patch.object(youtube, "_open") as opened:
        assert YouTube(config).run(action="play", query="tajdar").reply == "Playing Tajdar-e-Haram."
    opened.assert_called_once_with("https://www.youtube.com/watch?v=" + VID)


def test_play_falls_back_to_results(config):
    with patch.object(youtube, "first_video", return_value=None), patch.object(youtube, "_open") as opened:
        assert "results" in YouTube(config).run(action="play", query="a&b").reply
    opened.assert_called_once_with("https://www.youtube.com/results?search_query=a%26b")


def test_first_video_ignores_other_sites():
    page = httpx.Response(200, text="url=/l/?uddg=https%3A%2F%2Fevil.com%2Fwatch%3Fv%3Da18py61_F_w&rut=1")
    with patch.object(youtube.httpx, "get", return_value=page):
        assert first_video("x") is None
    with patch.object(youtube.httpx, "get", side_effect=httpx.ConnectError("x")):
        assert first_video("x") is None


def test_summary_uses_the_copied_link(keys):
    with patch.object(youtube, "clipboard_text", return_value=f"https://youtu.be/{VID}"), \
            patch.object(youtube, "generate", return_value=[{"text": "A song.\n"}]) as ask:
        assert YouTube(keys).run(action="summarize").reply == "A song."
    assert ask.call_args.args[3]["contents"][0]["parts"][0]["fileData"]["fileUri"].endswith(VID)


def test_summary_needs_a_link_and_can_fail_politely(keys):
    with patch.object(youtube, "clipboard_text", return_value="shopping list"), patch.object(youtube, "generate") as ask:
        assert "Which video" in YouTube(keys).check(action="summarize")
        assert not YouTube(keys).run(action="summarize").ok
    ask.assert_not_called()                                       # other clipboard text is never sent anywhere
    with patch.object(youtube, "clipboard_text", return_value=f"https://youtu.be/{VID}"), \
            patch.object(youtube, "generate", side_effect=GeminiError("x")):
        assert "couldn't summarize" in YouTube(keys).run(action="summarize").reply


def test_summary_of_the_playing_video_or_one_by_name(keys):
    skill = YouTube(keys)
    with patch.object(youtube, "clipboard_text", return_value=""), patch.object(skill, "_summarize") as summary, \
            patch.object(youtube, "first_video", return_value=(VID, "Any song")) as search:
        youtube.stage.video, youtube.stage.title = "playing0001", "Python course for beginners"
        assert skill.check(action="summarize") is None
        skill.run(action="summarize")
        skill.run(action="summarize", query="python course for beginners")
        assert [c.args[0] for c in summary.call_args_list] == ["playing0001"] * 2
        search.assert_not_called()
        skill.run(action="summarize", query="how volcanoes work")
        assert summary.call_args.args[0] == VID


@pytest.fixture
def today():
    with patch.object(flights, "_today", return_value=datetime(2026, 12, 28, 18)):
        yield


@pytest.mark.parametrize("params, address, words", [
    ({}, "Flights+from+Lahore+to+Dubai", "to Dubai."),
    ({"date": "2027-01-05"}, "Flights+from+Lahore+to+Dubai+on+2027-01-05+one+way", "on 5 January."),
    ({"date": "tomorrow", "return_date": "2027-01-09"},
     "Flights+from+Lahore+to+Dubai+on+2026-12-29+through+2027-01-09", "back on 9 January.")])
def test_flights(config, today, params, address, words):
    with patch.object(flights, "_open") as opened:
        result = Flights(config).run(origin="Lahore", destination="Dubai", **params)
    opened.assert_called_once_with("https://www.google.com/travel/flights?q=" + address)
    assert result.reply.endswith(words)


@pytest.mark.parametrize("params", [{"date": "2026-12-01"}, {"date": "2027-01-09", "return_date": "2027-01-05"}, {"date": "soon"}])
def test_flight_dates_that_cannot_be(config, today, params):
    assert Flights(config).check(origin="a", destination="b", **params)
    assert not Flights(config).run(origin="a", destination="b", **params).ok       # the browser is blocked
