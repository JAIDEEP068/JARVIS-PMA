from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QPushButton, QListWidget


class Sidebar(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("JARVIS"))
        self.new_chat_btn = QPushButton("New Chat")
        layout.addWidget(self.new_chat_btn)
        self.conv_list = QListWidget()
        layout.addWidget(self.conv_list, 1)
        self.settings_btn = QPushButton("Settings")
        layout.addWidget(self.settings_btn)
        self.status_label = QLabel("Disconnected")
        layout.addWidget(self.status_label)
