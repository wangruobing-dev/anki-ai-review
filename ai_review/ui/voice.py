"""Native controls keep microphone activation out of card JavaScript."""
import json
from time import monotonic
from uuid import uuid4

from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QPushButton

from ..providers.speech import Stream


class VoiceButton(QPushButton):
    def __init__(self, controller):
        self.controller = controller
        self.web = controller.reviewer.web
        super().__init__(self.web)
        self.stream = None
        self.mode = None
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("QPushButton {padding: 6px 12px; border-radius: 8px; background: #225b96; color: white;}")
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)

        self.labels = self.controller.locale()
        shortcut = self.controller.config["voice_shortcut"]
        self.key = getattr(Qt.Key, "Key_" + shortcut)
        self.idle = "🎙 " + self.labels["voice_hold"] + " · " + shortcut
        self.label(self.idle)
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.begin("mouse")
            event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.release_voice("mouse")
            event.accept()

    def label(self, value):
        self.setText(value)
        self.adjustSize()
        self.move(12, max(0, self.web.height() - self.height() - 12))

    def dispose(self):
        QApplication.instance().removeEventFilter(self)
        self.cancel()
        self.hide()
        self.deleteLater()

    def active(self):
        c = self.controller
        return (c.mw.state == "review" and c.mw.isActiveWindow()
                and c.mw.reviewer is c.reviewer and c.reviewer.web is self.web
                and getattr(c.reviewer.card, "id", None) == c.session.card_id
                and c.session.session_id == self.session_id)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.web and kind == QEvent.Type.Resize:
            self.label(self.text())
        if self.stream and ((obj is self.web and kind == QEvent.Type.Hide)
                            or (obj is self.controller.mw and kind == QEvent.Type.WindowDeactivate)):
            self.cancel()
        if kind not in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride):
            return False
        key = event.key()
        escape = self.stream and key == Qt.Key.Key_Escape
        held = self.mode == "key"
        if not escape and (key != self.key or (not held and (
                event.modifiers() != Qt.KeyboardModifier.NoModifier or not self.isEnabled()
                or not self.isVisible() or not self.controller.mw.isActiveWindow()))):
            return False
        event.accept()
        if not event.isAutoRepeat():
            if kind == QEvent.Type.KeyPress:
                if escape:
                    self.cancel()
                else:
                    self.begin("key")
            elif kind == QEvent.Type.KeyRelease and not escape:
                self.release_voice("key")
        return True

    def emit_voice(self, kind, value=""):
        payload = json.dumps([self.session_id, self.turn_id, kind, value,
                              self.controller.config["voice_submit"]])
        self.web.eval(f"window.AIReview && window.AIReview.voice(...{payload});")

    def begin(self, mode):
        if self.stream or not self.isEnabled():
            return
        c = self.controller
        self.session_id = c.session.session_id
        if not self.active():
            return
        c._cancel_rating()
        self.turn_id = uuid4().hex
        self.emit_voice("start")
        secret = c.config["voice_api_key"].strip()
        if not secret or not secret.isascii() or not secret.isprintable():
            self.update_voice("setup", "")
            return
        self.mode = mode
        self.started = monotonic()
        try:
            self.stream = Stream(c.config, self.update_voice)
            self.timer.start(200)
            self.stream.start()
            if self.stream:
                self.tick()
        except (ImportError, RuntimeError, OSError, ValueError):
            if self.stream:
                self.stream.turn.finish("microphone")
            else:
                self.update_voice("microphone", "")

    def tick(self):
        if not self.active():
            self.cancel()
        elif self.mode:
            seconds = int(monotonic() - self.started)
            if seconds >= 60:
                self.stream.turn.finish("limit")
            else:
                meter = "▮" * self.stream.level + "·" * (8 - self.stream.level)
                self.stream.level = 0
                self.label(f"● {seconds} s  {meter}  Esc")

    def release_voice(self, mode):
        if self.stream and self.mode == mode:
            self.mode = None
            self.label(self.labels["voice_wait"] + " · Esc")
            self.stream.release()

    def cancel(self):
        if self.stream:
            self.stream.cancel()

    def update_voice(self, kind, value):
        if kind != "partial":
            self.timer.stop()
            self.mode = self.stream = None
            self.label(self.idle)
        self.emit_voice(kind if self.active() else "cancel", value)
