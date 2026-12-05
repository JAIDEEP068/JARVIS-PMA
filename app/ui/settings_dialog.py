from PySide6.QtWidgets import QDialog, QVBoxLayout, QLineEdit, QSpinBox, QCheckBox, QPushButton, QLabel, QHBoxLayout


class SettingsDialog(QDialog):
    def __init__(self, config, cred):
        super().__init__()
        self.config = config
        self.cred = cred
        self.setWindowTitle("Settings")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("OmniRoute URL"))
        self.url = QLineEdit(config.get("omniroute","base_url", default="http://127.0.0.1:20128"))
        layout.addWidget(self.url)
        layout.addWidget(QLabel("Connection timeout (s)"))
        self.ct = QSpinBox(); self.ct.setValue(config.get("omniroute","connection_timeout", default=10)); self.ct.setRange(1,60)
        layout.addWidget(self.ct)
        layout.addWidget(QLabel("Request timeout (s)"))
        self.rt = QSpinBox(); self.rt.setValue(config.get("omniroute","request_timeout", default=120)); self.rt.setRange(10,600)
        layout.addWidget(self.rt)
        self.stream = QCheckBox("Streaming"); self.stream.setChecked(config.get("omniroute","streaming", default=True))
        layout.addWidget(self.stream)
        layout.addWidget(QLabel("API Key (stored securely)"))
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.Password)
        self.key.setText(self.cred.get_api_key() or "")
        layout.addWidget(self.key)
        btns = QHBoxLayout()
        save = QPushButton("Save"); save.clicked.connect(self.save)
        btns.addWidget(save)
        layout.addLayout(btns)

    def save(self):
        self.config.set("omniroute","base_url", value=self.url.text())
        self.config.set("omniroute","connection_timeout", value=self.ct.value())
        self.config.set("omniroute","request_timeout", value=self.rt.value())
        self.config.set("omniroute","streaming", value=self.stream.isChecked())
        self.cred.set_api_key(self.key.text().strip())
        self.accept()
