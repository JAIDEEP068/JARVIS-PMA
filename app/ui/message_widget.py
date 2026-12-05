import markdown
from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel
from PySide6.QtCore import Qt


class MessageWidget(QWidget):
    def __init__(self, role, content):
        super().__init__()
        layout = QVBoxLayout(self)
        name = QLabel("You" if role == "user" else "JARVIS")
        name.setStyleSheet("font-weight:bold;color:#8ab4f8;" if role == "user" else "font-weight:bold;color:#a0c4ff;")
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.RichText)
        self.body.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.body.setOpenExternalLinks(True)
        layout.addWidget(name)
        layout.addWidget(self.body)
        self._role = role
        self._raw = content or ""
        self._render()

    def _render(self):
        text = self._raw
        if self._role == "user":
            html = text.replace("\n", "<br>")
        else:
            try:
                html = markdown.markdown(text, extensions=["fenced_code", "tables", "nl2br"])
            except Exception:
                html = text.replace("\n", "<br>")
        self.body.setText(html)

    def set_content(self, text):
        self._raw = text or ""
        self._render()

    def append(self, text):
        self._raw += text
        self._render()
