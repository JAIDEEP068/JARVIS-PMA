from PySide6.QtWidgets import QWidget, QHBoxLayout, QComboBox, QPushButton


class ModelSelector(QWidget):
    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        self.combo = QComboBox()
        layout.addWidget(self.combo, 1)
        self.refresh_btn = QPushButton("Refresh")
        layout.addWidget(self.refresh_btn)

    def set_models(self, models):
        self.combo.clear()
        self.combo.addItems(models)

    def current(self):
        return self.combo.currentText()
