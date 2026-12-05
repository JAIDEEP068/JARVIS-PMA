from PySide6.QtWidgets import QWidget, QHBoxLayout, QTextEdit, QPushButton
from PySide6.QtCore import Qt, Signal


class InputWidget(QWidget):
    send_requested = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        self.input = QTextEdit()
        self.input.setFixedHeight(60)
        self.input.setPlaceholderText("Message JARVIS...")
        layout.addWidget(self.input)
        self.send_btn = QPushButton("Send")
        layout.addWidget(self.send_btn)
        self.send_btn.clicked.connect(self._send)
        self.input.installEventFilter(self)

    def eventFilter(self, obj, event):
        from PySide6.QtCore import QEvent
        if obj is self.input and event.type() == QEvent.KeyPress:
            from PySide6.QtGui import QKeyEvent
            if event.key() == Qt.Key_Return and not (event.modifiers() & Qt.ShiftModifier):
                self._send()
                return True
        return super().eventFilter(obj, event)

    def _send(self):
        text = self.input.toPlainText().strip()
        if text:
            self.send_requested.emit(text)
            self.input.clear()
