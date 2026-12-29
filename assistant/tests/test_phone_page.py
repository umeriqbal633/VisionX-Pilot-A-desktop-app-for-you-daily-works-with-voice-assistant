"""The phone page: only signed requests, each once; on this PC's own address only."""
import hashlib
import hmac
import http.client
import json
import os
from unittest.mock import MagicMock

import pytest

from assistant.interfaces import phone_page
from assistant.interfaces.phone_page import PhonePage, load_secret

SECRET = "0123456789abcdef" * 2


@pytest.fixture
def page():
    p = PhonePage(MagicMock(), MagicMock(), SECRET)
    assert p.start("127.0.0.1", 0)
    yield p
    p.stop()


def call(page, path, body=None, headers=None):
    host, port = page.address[7:-1].split(":")
    c = http.client.HTTPConnection(host, int(port), timeout=5)
    c.request("GET" if body is None else "POST", path, body, headers or {})
    answer = c.getresponse()
    text = answer.read().decode()
    c.close()
    return answer.status, text, answer.headers


def talk(page, what, number=1, secret=SECRET, session=None, sent=None):
    body = json.dumps(what)
    signed = f"{session or page.session}\nphone1\n{number}\n{body}".encode()
    return call(page, "/talk", sent or body, {"X-Phone": "phone1", "X-Number": str(number),
                                              "X-Signature": hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()})


def test_a_signed_command_reaches_visionx_and_news_come_back(page):
    page.add("visionx", "Hi")
    page.add("more", ", I'm VisionX.")
    page.asking = True
    status, text, _ = talk(page, {"text": " chrome kholo ", "after": 0})
    news = json.loads(text)
    page.on_text.assert_called_once_with("chrome kholo")
    assert status == 200 and news["asking"] and [m["text"] for m in news["messages"]] == ["Hi, I'm VisionX."]
    assert json.loads(talk(page, {"after": news["messages"][-1]["id"]}, 2)[1])["messages"] == []
    talk(page, {"stop": True}, 3)
    page.on_stop.assert_called_once_with()


def test_nothing_gets_in_without_the_secret_twice_or_changed(page):
    order = {"text": "pc band karo"}
    assert talk(page, order, secret="f" * 32)[0] == 403
    assert talk(page, order, session="an old one")[0] == 403
    assert talk(page, order, sent='{"text": "something else"}')[0] == 403
    assert call(page, "/talk", json.dumps(order))[0] == 403
    page.on_text.assert_not_called()
    assert talk(page, order, 5)[0] == 200
    assert talk(page, order, 5)[0] == 403 and talk(page, order, 4)[0] == 403        # a recording played again
    page.on_text.assert_called_once()


def test_odd_requests_are_refused(page):
    assert call(page, "/../.env")[0] == 404 and call(page, "/talk")[0] == 404
    assert call(page, "/talk", "x" * 9000)[0] == 400
    assert talk(page, ["not", "a", "dict"])[0] == 200
    page.on_text.assert_not_called()


def test_the_page_never_contains_the_secret(page):
    status, text, headers = call(page, "/")
    assert status == 200 and SECRET not in text and "default-src 'none'" in headers["Content-Security-Policy"]
    assert SECRET not in call(page, "/hello")[1]
    assert page.link.endswith("#" + SECRET)


def test_the_code_survives_a_restart_and_can_be_replaced(tmp_path):
    path = tmp_path / "phone.key"
    first = load_secret(path)
    assert load_secret(path) == first and len(first) == 32
    assert load_secret(path, new=True) != first
    path.write_text("broken", encoding="ascii")
    assert len(load_secret(path)) == 32


def test_only_private_addresses(monkeypatch):
    fake = MagicMock()
    fake.__enter__.return_value = fake
    monkeypatch.setattr(phone_page.socket, "socket", lambda *a: fake)
    for address, wanted in (("192.168.1.5", "192.168.1.5"), ("8.8.8.8", None), ("127.0.0.1", None)):
        fake.getsockname.return_value = (address, 1)
        assert phone_page.home_address() == wanted


def test_the_switch_opens_and_closes_it(monkeypatch, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    from assistant.core.config import Config, save_choice
    from assistant.core.memory import Memory
    from assistant.ui import app as app_module
    qt = QApplication.instance() or QApplication([])
    monkeypatch.setattr(app_module, "CHANNEL", "VisionX-phone-test")
    monkeypatch.setattr(app_module, "devices", lambda kind: [])
    monkeypatch.setattr(app_module.startup, "is_on", lambda: False)
    monkeypatch.setattr(app_module, "save_choice", lambda *a: save_choice(*a, tmp_path / "choices.yaml"))
    monkeypatch.setattr(phone_page, "SECRET_FILE", tmp_path / "phone.key")
    monkeypatch.setattr(phone_page, "load_secret", lambda new=False: load_secret(tmp_path / "phone.key", new))
    monkeypatch.setattr(phone_page, "home_address", lambda: "127.0.0.1")
    app = app_module.App(qt, MagicMock(), "Ctrl+Alt+Space", Config(memory=Memory(tmp_path / "m.yaml")))
    page = app.window.phone_page
    try:
        assert app.phone.address == ""                                             # off until switched on
        page.on.click()
        first = app.phone.link
        assert app.phone.address and not page.code.pixmap().isNull()
        page.new_code.emit()
        assert app.phone.link.split("#")[1] != first.split("#")[1]
        page.on.click()
        assert app.phone.address == "" and page.code.isHidden()
        monkeypatch.setattr(phone_page, "home_address", lambda: None)
        page.on.click()
        assert "Wi-Fi" in page.help.text() and page.code.isHidden()
    finally:
        app.phone.stop()
        app.server.close()
        app.window.deleteLater()
