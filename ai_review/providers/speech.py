"""One push-to-talk turn. Qt objects stay on the GUI thread."""
import base64
import json
from uuid import uuid4

ENDPOINTS = {
    "Beijing": "wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
    "Singapore": "wss://dashscope-intl.aliyuncs.com/api-ws/v1/realtime",
}
MODEL = "qwen3-asr-flash-realtime"
PREFIX = "conversation.item.input_audio_transcription."


class Turn:
    def __init__(self, send, notify, language="zh"):
        self.send = send
        self.notify = notify
        self.language = language
        self.pending = bytearray()
        self.ready = self.released = self.closed = False
        self.parts = {}

    def event(self, kind, **data):
        if not self.closed:
            self.send(json.dumps(dict(type=kind, event_id=uuid4().hex, **data)))

    def connected(self):
        self.event("session.update", session={
            "input_audio_format": "pcm", "sample_rate": 16000,
            "input_audio_transcription": {"language": self.language},
            "turn_detection": {"type": "server_vad", "threshold": 0.0,
                               "silence_duration_ms": 600},
        })

    def feed(self, pcm):
        if not self.closed and not self.released:
            self.pending.extend(pcm)
            self.flush()

    def flush(self):
        if not self.ready or self.closed:
            return
        while len(self.pending) >= 3200 or (self.released and self.pending):
            chunk = self.pending[:3200]
            del self.pending[:3200]
            self.event("input_audio_buffer.append", audio=base64.b64encode(chunk).decode())
        if self.released:
            self.event("session.finish")

    def release(self):
        if not self.released and not self.closed:
            self.released = True
            self.flush()

    def finish(self, kind, value=""):
        if not self.closed:
            self.closed = True
            self.pending.clear()
            self.notify(kind, value)

    def receive(self, raw):
        if self.closed:
            return
        try:
            data = json.loads(raw)
            kind = data["type"]
            if kind == "session.updated" and not self.ready:
                self.ready = True
                self.flush()
            elif kind in (PREFIX + "text", PREFIX + "completed"):
                item = data["item_id"]
                if not isinstance(item, str):
                    raise ValueError
                complete = kind.endswith(".completed")
                value = data["transcript"] if complete else data.get("text", "") + data.get("stash", "")
                if not isinstance(value, str):
                    raise ValueError
                self.parts[item] = (value, complete)
                self.notify("partial", self.text())
            elif kind == "session.finished":
                if not self.released or any(not done for _, done in self.parts.values()):
                    self.finish("error")
                else:
                    self.finish("final" if self.text() else "empty", self.text())
            elif kind in ("error", PREFIX + "failed"):
                self.finish("error")
        except (KeyError, TypeError, ValueError, AttributeError):
            self.finish("error")

    def text(self):
        return "".join(value for value, _ in self.parts.values()).strip()


class Stream:
    def __init__(self, config, notify):
        from PyQt6.QtCore import QTimer, QUrl
        from PyQt6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
        from PyQt6.QtNetwork import QNetworkRequest
        from PyQt6.QtWebSockets import QWebSocket

        fmt = QAudioFormat()
        fmt.setSampleRate(16000)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        device = QMediaDevices.defaultAudioInput()
        if device.isNull() or not device.isFormatSupported(fmt):
            raise OSError
        self.socket = QWebSocket()
        self.source = QAudioSource(device, fmt, self.socket)
        self.timer = QTimer(self.socket)
        self.timer.setSingleShot(True)
        self.notify = notify
        self.turn = Turn(self.socket.sendTextMessage, self.update, config["voice_language"])
        self.socket.connected.connect(self.turn.connected)
        self.socket.textMessageReceived.connect(self.turn.receive)
        self.socket.disconnected.connect(self.fail)
        self.socket.errorOccurred.connect(self.fail)
        self.timer.timeout.connect(self.fail)
        url = ENDPOINTS[config["voice_region"]] + "?model=" + MODEL
        self.request = QNetworkRequest(QUrl(url))
        self.request.setRawHeader(b"Authorization", b"Bearer " + config["voice_api_key"].strip().encode())
        self.request.setRawHeader(b"OpenAI-Beta", b"realtime=v1")

    def start(self):
        self.level = 0
        self.io = self.source.start()
        if self.io is None:
            self.turn.finish("microphone")
            return
        self.io.readyRead.connect(self.read)
        self.timer.start(10000)
        self.socket.open(self.request)

    def read(self):
        if not self.turn.closed and not self.turn.released:
            pcm = bytes(self.io.readAll())
            if pcm and len(pcm) % 2 == 0:
                peak = max(map(abs, memoryview(pcm).cast("h")))
                self.level = max(self.level, min(8, max(0, peak.bit_length() - 6)))
            self.turn.feed(pcm)
            if self.turn.ready:
                self.timer.stop()

    def release(self):
        if self.turn.closed or self.turn.released:
            return
        self.read()
        self.turn.release()
        self.source.stop()
        self.timer.start(12000)

    def fail(self, *_):
        self.turn.finish("error")

    def cancel(self):
        self.turn.finish("cancel")

    def update(self, kind, value):
        if self.turn.closed:
            self.timer.stop()
            self.source.stop()
            self.socket.abort()
            self.socket.deleteLater()
        self.notify(kind, value)
