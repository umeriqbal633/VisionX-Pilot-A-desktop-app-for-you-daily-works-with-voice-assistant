"""The video page: YouTube's own player (shown by Windows' built-in WebView2) and the user's video and music files.

YouTube only plays when it knows which page shows it, so a tiny page is served to this PC alone, at an address nobody can guess."""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from assistant.core.stage import stage

log = logging.getLogger("visionx")
WATCH = "https://www.youtube.com/watch?v="
SKIP, QUIET = 10, 12                                         # seconds; volume (%) while VisionX listens or talks
PAGE = """<!doctype html><meta charset="utf-8"><meta name="referrer" content="strict-origin-when-cross-origin"><title>VisionX</title>
<style>html,body,#p{margin:0;width:100%;height:100%;background:#000;overflow:hidden}</style><div id="p"></div>
<script>var S={id:"@ID",state:-1,error:0},P=null;
function onYouTubeIframeAPIReady(){P=new YT.Player("p",{width:"100%",height:"100%",videoId:"@ID",
 playerVars:{autoplay:1,playsinline:1,rel:0,origin:location.origin},
 events:{onReady:function(e){S.ready=1;e.target.setVolume(@VOLUME);e.target.playVideo()},onStateChange:function(e){S.state=e.data},
 onError:function(e){S.error=e.data}}})}
</script><script src="https://www.youtube.com/iframe_api" onerror="S.error=1"></script>"""


def get_ready() -> bool:
    """Before the window system starts, or not at all. False = this PC can't show web video."""
    try:
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--autoplay-policy=no-user-gesture-required")
        from PySide6.QtWebView import QtWebView
        QtWebView.initialize()
        return True
    except Exception:
        log.warning("no web video on this PC")
        return False


class _Server:
    """Hands the player page to this PC only."""

    def __init__(self) -> None:
        self.page, self.path = b"", ""
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                right = self.path == me.path and self.headers.get("Host") == f"localhost:{me.port}"
                self.send_response(200 if right else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if right:
                    self.wfile.write(me.page)

            def log_message(self, *_: Any) -> None:
                pass

        self._http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self._http.server_port
        threading.Thread(target=self._http.serve_forever, daemon=True, name="video-page").start()

    def show(self, video: str, volume: int) -> str:
        self.page = PAGE.replace("@ID", video).replace("@VOLUME", str(volume)).encode()
        self.path = "/" + secrets.token_urlsafe(16)
        return f"http://localhost:{self.port}{self.path}"


class _Web:
    """YouTube."""

    def __init__(self, video: str, volume: int) -> None:
        from PySide6.QtWebView import QWebView
        self.view = QWebView()
        self.widget = QWidget.createWindowContainer(self.view)
        self.server = _Server()
        self.volume = volume
        self.play(video)

    def play(self, video: str) -> None:
        self.video = video
        self.view.setUrl(QUrl(self.server.show(video, self.volume)))

    def _js(self, code: str) -> None:
        self.view.runJavaScript(f"P&&P.playVideo&&(function(){{{code}}})()", lambda _: None)

    def go(self, on: bool) -> None:
        self._js("P.playVideo()" if on else "P.pauseVideo()")

    def skip(self, seconds: int) -> None:
        self._js(f"P.seekTo(Math.max(0,P.getCurrentTime()+({int(seconds)})),true)")

    def loud(self, percent: int) -> None:
        self.volume = int(percent)
        self._js(f"P.setVolume({self.volume});P.unMute()")

    def look(self, tell: Any) -> None:
        """tell(state, error); state 1 = playing, 2 = paused, 0 = ended."""
        def answer(text: Any) -> None:
            try:
                seen = json.loads(text)
                if seen["id"] == self.video:                     # not the page from before
                    tell(seen["state"], seen["error"])
            except (TypeError, ValueError, KeyError):
                pass
        self.view.runJavaScript("JSON.stringify(window.S||{})", answer)

    def stop(self) -> None:
        self.view.setUrl(QUrl("about:blank"))


class _File:
    """The user's own video or music file."""

    def __init__(self, path: str, volume: int) -> None:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        self.widget = QVideoWidget()
        self.sound = QAudioOutput()
        self.player = QMediaPlayer()
        self.player.setAudioOutput(self.sound)
        self.player.setVideoOutput(self.widget)
        self.loud(volume)
        self.play(path)

    def play(self, path: str) -> None:
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()

    def go(self, on: bool) -> None:
        self.player.play() if on else self.player.pause()

    def skip(self, seconds: int) -> None:
        self.player.setPosition(max(0, self.player.position() + seconds * 1000))

    def loud(self, percent: int) -> None:
        self.sound.setVolume((percent / 100) ** 2)           # the ear hears the square root

    def look(self, tell: Any) -> None:
        p = self.player
        if p.mediaStatus() == p.MediaStatus.EndOfMedia:
            return tell(0, 0)
        tell({p.PlaybackState.PlayingState: 1, p.PlaybackState.PausedState: 2}.get(p.playbackState(), -1), 0 if p.error() == p.Error.NoError else 1)

    def stop(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())


class VideoPage(QFrame):
    closed = Signal()                                        # the user is done with it
    on_air = Signal(bool)                                    # something is loaded
    full = Signal(bool)
    trouble = Signal(str)                                    # one sentence for the conversation

    def __init__(self) -> None:
        super().__init__(objectName="panel")
        self.players: dict[str, Any] = {}                    # "youtube", "file": made when first needed
        self.now: Any = None
        self.what, self.value = "", ""
        self.volume, self.muted, self.paused, self._hushed = 80, False, False, False
        self._state = -1
        page = QVBoxLayout(self)
        page.setContentsMargins(14, 12, 14, 12)
        page.setSpacing(10)
        self.title = QLabel(objectName="title", textFormat=Qt.TextFormat.PlainText)
        page.addWidget(self.title)
        self.screen_ = QStackedWidget()
        page.addWidget(self.screen_, 1)
        row = QHBoxLayout()
        self.pause_button = QPushButton("Pause", clicked=lambda: self.do("resume" if self.paused else "pause"))
        self.mute_button = QPushButton("Sound off", clicked=lambda: self.do("unmute" if self.muted else "mute"))
        self.full_button = QPushButton("Full screen", clicked=lambda: self.do("small" if self.is_full else "full_screen"))
        self.browser_button = QPushButton("Open in browser", clicked=self.to_browser)
        close = QPushButton("Close", clicked=lambda: self.do("stop"))
        back, ahead = QPushButton("− 10 s", clicked=lambda: self.do("back")), QPushButton("+ 10 s", clicked=lambda: self.do("forward"))
        back.setAccessibleName("Back 10 seconds")
        ahead.setAccessibleName("Forward 10 seconds")
        for b in (back, self.pause_button, ahead, self.mute_button):
            row.addWidget(b)
        row.addStretch()
        for b in (self.browser_button, self.full_button, close):
            row.addWidget(b)
        page.addLayout(row)
        self.is_full = False
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._look)

    # --- orders -------------------------------------------------------------------------------
    def play(self, what: str, value: Any) -> bool:
        """what = "youtube" with (id, title), or "file" with a path. False = it can't be shown here."""
        if what == "youtube":
            source, title = str(value[0]), str(value[1])
            if not re.fullmatch(r"[\w-]{11}", source):
                return False
        else:
            source = str(value)
            title = os.path.splitext(os.path.basename(source))[0]
        if self.now is not None:
            self.now.stop()
        self.muted = self.paused = False
        try:
            player = self.players.get(what)
            if player is None:
                player = self.players[what] = (_Web if what == "youtube" else _File)(source, self._level())
                self.screen_.addWidget(player.widget)
            else:
                player.loud(self._level())
                player.play(source)
        except Exception:
            log.exception("the video player didn't open")
            self.stop()
            return False
        self.now, self.what, self.value, self._state = player, what, source, -1
        self.screen_.setCurrentWidget(player.widget)
        self.title.setText(title)
        self.browser_button.setVisible(what == "youtube")
        self._buttons()
        stage.playing = title
        self.timer.start()
        self.on_air.emit(True)
        return True

    def do(self, what: str) -> None:
        if what == "stop":
            self.stop()
            return self.closed.emit()
        if self.now is None:
            return
        if what in ("pause", "resume"):
            self.paused = what == "pause"
            self.now.go(not self.paused)
        elif what in ("forward", "back"):
            self.now.skip(SKIP if what == "forward" else -SKIP)
        elif what in ("louder", "quieter"):
            self.muted, self.volume = False, max(5, min(100, self.volume + (20 if what == "louder" else -20)))
            self.now.loud(self._level())
        elif what in ("mute", "unmute"):
            self.muted = what == "mute"
            self.now.loud(self._level())
        elif what in ("full_screen", "small"):
            self.is_full = what == "full_screen"
            self.full.emit(self.is_full)
        self._buttons()

    def hush(self, on: bool) -> None:
        """Quieter while VisionX listens or talks."""
        if on != self._hushed:
            self._hushed = on
            if self.now is not None:
                self.now.loud(self._level())

    def stop(self) -> None:
        self.timer.stop()
        if self.now is not None:
            self.now.stop()
        self.now, stage.playing = None, ""
        if self.is_full:
            self.is_full = False
            self.full.emit(False)
        self.on_air.emit(False)

    def to_browser(self) -> None:
        if self.what == "youtube" and self.value:
            webbrowser.open(WATCH + self.value)
        self.do("stop")

    # --- what the player says -------------------------------------------------------------------
    def _level(self) -> int:
        return 0 if self.muted else min(self.volume, QUIET) if self._hushed else self.volume

    def _buttons(self) -> None:
        self.pause_button.setText("Play" if self.paused else "Pause")
        self.mute_button.setText("Sound on" if self.muted else "Sound off")
        self.full_button.setText("Leave full screen" if self.is_full else "Full screen")

    def _look(self) -> None:
        if self.now is not None:
            player = self.now
            player.look(lambda state, error: self.now is player and self._seen(state, error))

    def _seen(self, state: int, error: int) -> None:
        if self.now is None:
            return
        if error:
            if self.what == "youtube":
                self.trouble.emit("This video can't be shown here, so I've opened it in your browser.")
                self.to_browser()
            else:
                self.trouble.emit("I can't play that file.")
                self.do("stop")
        elif state in (1, 2) and state != self._state:       # also when paused inside the picture
            self.paused = state == 2
            self._buttons()
        elif state == 0 and self.is_full:
            self.do("small")
        self._state = state
