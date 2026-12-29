"""The desktop app: window + tray icon + conversation. Only one copy runs at a time."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from assistant.core import files, one_copy, startup
from assistant.core.config import LOG_FILE, Config, save_choice, save_secret
from assistant.core.company import at_the_pc
from assistant.core.conversation import ago
from assistant.core.stage import stage
from assistant.interfaces import phone_page
from assistant.interfaces.audio import devices
from assistant.skills import _system
from assistant.skills.forget import forget_facts
from assistant.ui import video
from assistant.ui.clip import ClipWatcher
from assistant.ui.parts import picture
from assistant.ui.vitals import Vitals
from assistant.ui.window import Window
from assistant.ui.worker import Worker

CHANNEL = "VisionX-one-copy"
DOTS = {"muted": "#7A86A8", "listening": "#22D3FF", "failed": "#FF4D4D"}


def show_running_copy() -> bool:
    """True if VisionX is already running; its window comes to the front. A copy from before an update makes room instead."""
    socket = QLocalSocket()
    socket.connectToServer(CHANNEL)
    if not socket.waitForConnected(300):
        return False
    pid = one_copy.owner(int(socket.socketDescriptor()))
    if one_copy.outdated(pid):
        socket.write(b"quit")
        socket.waitForBytesWritten(300)
        return not one_copy.end(pid)
    socket.write(b"show")
    socket.waitForBytesWritten(300)
    return True


def check_key(key: str) -> str:
    """'' if Google accepts the key, else what is wrong with it."""
    import httpx
    try:
        answer = httpx.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1", timeout=10,
                           headers={"x-goog-api-key": key})
    except (httpx.HTTPError, UnicodeError):
        return "I couldn't reach Google. Check the internet and try again."
    return "" if answer.status_code == 200 else "Google didn't accept that key. Copy it again from Google AI Studio."


class App(QObject):
    staged = Signal(str, object)                     # from a skill, in another thread: play, pause and so on
    key_checked = Signal(str, str)                   # key, what is wrong ("" = fine)

    def __init__(self, qt: QApplication, build: Callable[..., Any], hotkey: str, config: Config) -> None:
        super().__init__()
        self.qt, self.config = qt, config
        self._key_name = config.settings.get("live", {}).get("api_key_env", "GEMINI_API_KEY")
        self.window = Window(hotkey, config.settings, bool(config.secret(self._key_name)), devices("input"), devices("output"))
        self.worker = Worker(build)
        self.vitals = Vitals(config)
        self._again = False                          # start the conversation again once it has stopped
        self._told = False
        self._icons: dict[str | None, QIcon] = {}

        menu = QMenu()
        self.open_action = QAction("Open VisionX", menu, triggered=self.show)
        self.mic_action = QAction('Listen for "Hey VisionX"', menu, checkable=True, checked=True)
        self.mic_action.toggled.connect(self.switch_mic)
        self.quit_action = QAction("Quit", menu, triggered=self.quit)
        menu.addAction(self.open_action)
        menu.addAction(self.mic_action)
        menu.addSeparator()
        menu.addAction(self.quit_action)
        self._menu = menu
        self.tray = QSystemTrayIcon(self._icon(None))
        self.tray.setToolTip("VisionX")
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda why: why != QSystemTrayIcon.ActivationReason.Context and self.show())

        w, k = self.window, self.worker
        w.set_switch(w.startup, startup.is_on())
        w.typed.connect(k.type)
        w.listen_now.connect(k.listen_now)
        w.mic_switched.connect(self.switch_mic)
        w.startup_switched.connect(self.switch_startup)
        w.closed_to_tray.connect(self.tell_about_tray)
        w.stop.connect(k.hush)
        w.quit_wanted.connect(self.quit)
        w.file_given.connect(self.take_file)
        w.page_opened.connect(self.prepare_page)
        w.app_wanted.connect(self.vitals.focus)
        w.seen.connect(self.vitals.watch)
        self.vitals.news.connect(w.show_news)
        w.orb.loudness, w.engine, w.sound_page.heard = k.loudness, k.engine, k.heard
        self.staged.connect(self.show_video)
        stage.show = self.staged.emit
        k.state.connect(lambda s: w.video_page.hush(s in ("listening", "thinking", "speaking")))
        self.clip = ClipWatcher(lambda: bool(config.settings.get("look", {}).get("copied_text", True)) and k.io is not None and at_the_pc(),
                                config.settings)
        self.clip.asked.connect(k.type)
        for page in (w.setup_page, w.sound_page, w.look_page):
            page.choice.connect(self.choose)
        w.setup_page.key_entered.connect(self.try_key)
        self.key_checked.connect(self.use_key)
        w.sound_page.volume_changed.connect(self.set_volume)
        w.sound_page.test.connect(lambda: k.announce("This is how I sound."))
        w.memory_page.forget.connect(self.forget)
        w.memory_page.task_done.connect(self.finish_task)
        w.memory_page.forget_talk.connect(self.forget_talk)
        self.phone = phone_page.PhonePage(k.type, k.hush, "")
        k.state.connect(lambda s: setattr(self.phone, "state", s))
        k.question.connect(lambda on: setattr(self.phone, "asking", on))
        k.message.connect(self.phone.add)
        w.phone_page.switched.connect(self.switch_phone)
        w.phone_page.new_code.connect(lambda: self.open_phone(new=True))
        k.state.connect(self.set_state)
        k.message.connect(w.add_message)
        k.question.connect(w.set_question)
        k.goodbye.connect(w.hide)
        k.failed.connect(self.fail)
        k.finished.connect(self._finished)
        self._quitting = False

        self.server = QLocalServer(self)
        QLocalServer.removeServer(CHANNEL)
        self.server.newConnection.connect(self._second_copy)
        self.server.listen(CHANNEL)

    def _icon(self, dot: str | None) -> QIcon:
        if dot not in self._icons:
            self._icons[dot] = QIcon(picture(64, dot))
        return self._icons[dot]

    def start(self, hidden: bool = False) -> None:
        self.tray.show()
        if not hidden or not QSystemTrayIcon.isSystemTrayAvailable():
            self.show()
        self.vitals.start()
        self.worker.start()
        if self.config.settings.get("phone", {}).get("enabled", False):
            self.window.set_switch(self.window.phone_page.on, True)
            self.open_phone()

    def show(self, *_: Any) -> None:
        if self.window.isMinimized() or not self.window.isVisible():
            self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def _second_copy(self) -> None:
        """VisionX was started again: come to the front, or make room if that one is newer."""
        socket = self.server.nextPendingConnection()
        socket.waitForReadyRead(500)
        wish = bytes(socket.readAll())
        socket.deleteLater()
        self.quit() if wish == b"quit" else self.show()

    def show_video(self, what: str, value: Any) -> None:
        page = self.window.video_page
        if what not in ("youtube", "file"):
            return page.do(what)
        if not page.play(what, value):
            if what == "youtube":
                video.webbrowser.open(video.WATCH + value[0])
            else:
                self.window.add_message("note", "I can't play that here.")
            return
        if self.window.stack.currentWidget() is not page:
            self.window.open_page("Video")
        if not self.window.isVisible() or self.window.isMinimized():
            self.show()

    def set_state(self, state: str) -> None:
        self.window.set_state(state)
        self.tray.setIcon(self._icon(DOTS.get(state)))

    def switch_mic(self, on: bool) -> None:
        self.worker.set_muted(not on)
        self.window.set_switch(self.window.mic, on)
        self.mic_action.blockSignals(True)
        self.mic_action.setChecked(on)
        self.mic_action.blockSignals(False)

    def switch_startup(self, on: bool) -> None:
        if not startup.switch(on):
            self.window.add_message("note", "Windows didn't let me change that.")
        self.window.set_switch(self.window.startup, startup.is_on())

    def tell_about_tray(self) -> None:
        if not self._told:
            self._told = True
            self.tray.showMessage("VisionX is still running", 'Say "Hey VisionX" any time. To end it, open it and press Quit.',
                                  self._icon(None), 4000)

    def fail(self, why: str) -> None:
        self.set_state("failed")
        self.window.add_message("note", why)
        self.show()
        if not self.config.secret(self._key_name) and self.window.stack.currentIndex() == 0:
            self.window.open_page("Setup")

    # --- the pages -------------------------------------------------------------------------
    def choose(self, section: str, name: str, value: Any) -> None:
        try:
            save_choice(self.config.settings, section, name, value)
        except OSError:
            self.window.add_message("note", "I couldn't save that choice.")
        if section == "look":
            self.window.restyle()
        else:
            self.worker.apply(self.config, section, name, value)

    def try_key(self, key: str) -> None:
        threading.Thread(target=lambda: self.key_checked.emit(key, check_key(key)), daemon=True).start()

    def use_key(self, key: str, wrong: str) -> None:
        if not wrong:
            try:
                save_secret(self._key_name, key)
            except (OSError, ValueError):
                wrong = "I couldn't save the key."
        if wrong:
            return self.window.setup_page.show_key_result(wrong, False)
        self.config.secrets[self._key_name] = key
        self.window.setup_page.show_key_result("Saved. VisionX is connecting with it now.", True)
        if self.worker.isRunning():
            self._again = True
            self.worker.stop()
        else:
            self.worker.start()

    def prepare_page(self, name: str) -> None:
        if name == "Phone":
            address = phone_page.home_address()
            if self.window.phone_page.on.isChecked() and (not self.phone.address or f"//{address}:" not in self.phone.address):
                self.open_phone()                    # another Wi-Fi since it was opened
        elif name == "Memory":
            c = self.config
            facts, when = c.memory.all(), c.memory.learned()
            self.window.memory_page.show_all(
                [(k, facts[k], ago(when[k]) if k in when else "") for k in reversed(facts)], [t.text for t in c.todo.open()],
                [(n["at"], ago(n["at"]), n["text"]) for n in reversed(c.conversation.notes()) if n["text"]][:30],
                bool(c.conversation.lines))
        elif name == "Sound":
            try:
                self.window.sound_page.volume.setValue(_system.get_volume())
            except Exception:                        # no loudspeaker
                pass

    def switch_phone(self, on: bool) -> None:
        self.choose("phone", "enabled", on)
        if on:
            self.open_phone()
        else:
            self.phone.stop()
            self.window.phone_page.show_link("")

    def open_phone(self, new: bool = False) -> None:
        self.phone.stop()
        problem = "I can't find your Wi-Fi. Connect this PC and open this page again."
        try:
            self.phone.secret = phone_page.load_secret(new=new)
            started = self.phone.start()
        except OSError:
            started, problem = False, "I couldn't save the code for your phone."
        self.window.phone_page.show_link(self.phone.link if started else "", problem if not started else "")

    def set_volume(self, percent: int) -> None:
        try:
            _system.set_volume(percent)
        except Exception:
            self.window.add_message("note", "Windows didn't let me change the volume.")

    def forget(self, topic: str) -> None:
        forget_facts(self.config, [topic])
        self.worker.fresh()
        self.prepare_page("Memory")

    def finish_task(self, text: str) -> None:
        self.config.todo.finish([t for t in self.config.todo.open() if t.text == text])
        self.worker.fresh()
        self.prepare_page("Memory")

    def forget_talk(self, at: str) -> None:
        if at:
            self.config.conversation.drop_note(at)
        else:
            self.config.conversation.clear()
        self.worker.fresh()
        self.prepare_page("Memory")

    def take_file(self, name: str) -> None:
        path = Path(name)
        if not path.is_file():
            self.window.add_message("note", "Please give me a single file, not a folder.")
            return
        files.last.path = files.last.given = path
        self.window.drop.show_file(name)
        self.window.add_message("note", f"{path.name} is ready. Ask me anything about it.")
        self.window.box.setFocus()

    def quit(self, *_: Any) -> None:
        self._quitting = True
        stage.show = None
        self.clip.stop()
        self.window.video_page.stop()
        self.window.hide()
        self.tray.hide()
        self.vitals.stop()
        self.phone.stop()
        self._again = False
        self.worker.stop()
        if self.worker.isFinished() or not self.worker.wait(8000):     # a stuck request must not keep it alive
            self.worker.terminate()
        self.qt.quit()

    def _finished(self) -> None:
        if self._quitting:
            self.qt.quit()
        elif self._again:
            self._again = False
            self.worker.start()


def run(build: Callable[..., Any], hotkey: str, hidden: bool, config: Config) -> int:
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_FILE.with_name("app.log"), level=logging.WARNING, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")
    try:                                             # so the taskbar shows VisionX, not Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VisionXIntelligence.VisionX")
    except Exception:
        pass
    video.get_ready()
    qt = QApplication.instance() or QApplication(["VisionX"])
    qt.setApplicationName("VisionX")
    qt.setQuitOnLastWindowClosed(False)
    if show_running_copy():
        return 0
    app = App(qt, build, hotkey, config)
    app.start(hidden)
    return qt.exec()
