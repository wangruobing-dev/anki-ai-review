"""Temporary, non-focusable cancel button over the reviewer webview."""

from aqt.qt import QApplication, QEvent, QPushButton, Qt, QTimer


class RatingCountdown(QPushButton):
    def __init__(self, reviewer, cancel, finish, labels):
        super().__init__(reviewer.web)
        self.reviewer = reviewer
        self.cancel = cancel
        self.finish = finish
        self.labels = labels
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet("padding: 7px 14px; background: #18569c; color: white; border-radius: 6px;")
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.pressed.connect(cancel)
        self.display(labels["rate_wait"])
        QApplication.instance().installEventFilter(self)

    def display(self, message):
        self.setText(message)
        self.adjustSize()
        parent = self.parentWidget()
        self.move(max(0, (parent.width() - self.width()) // 2), max(0, parent.height() - self.height() - 8))
        self.show()
        self.raise_()

    def show_ready(self):
        self.display(self.labels["rate_ready"])

    def start(self, rating, seconds):
        if self.timer.isActive():
            return
        if seconds == 0:
            # Leave Anki's answer-button construction hook before submitting.
            # The parented timer can still be stopped by a manual rating.
            self.remaining = 0
            self.timer.setSingleShot(True)
            self.timer.start(0)
            return
        self.rating = self.labels[f"rating_{rating}"]
        self.remaining = seconds
        self.refresh()
        self.timer.start(1000)

    def refresh(self):
        self.display(self.labels["rate_pending"].format(rating=self.rating, seconds=self.remaining))

    def tick(self):
        self.remaining -= 1
        if self.remaining <= 0:
            self.finish(self)
        else:
            self.refresh()

    def stop(self):
        QApplication.instance().removeEventFilter(self)
        self.timer.stop()
        self.hide()
        self.deleteLater()

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.ShortcutOverride and event.key() == Qt.Key.Key_Escape:
            event.accept()
            return True
        if kind == QEvent.Type.KeyPress:
            if event.isAutoRepeat() and event.key() in (Qt.Key.Key_Enter, Qt.Key.Key_Return):
                return True
            if event.key() == Qt.Key.Key_Escape:
                self.cancel()
                return True
            if event.key() in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3, Qt.Key.Key_4):
                self.cancel()
        elif kind == QEvent.Type.WindowDeactivate and obj is self.window():
            self.cancel()
        elif kind == QEvent.Type.MouseButtonPress and self.reviewer.state == "answer":
            bottom = self.reviewer.bottom.web
            if bottom.rect().contains(bottom.mapFromGlobal(event.globalPosition().toPoint())):
                self.cancel()
        return False
