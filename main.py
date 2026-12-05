import os, sys, logging
from logging.handlers import RotatingFileHandler
from PySide6.QtWidgets import QApplication
from config.config_manager import ConfigManager
from security.credential_manager import CredentialManager
from app.ui.main_window import MainWindow

base = os.path.dirname(os.path.abspath(__file__))
os.makedirs(os.path.join(base, "logs"), exist_ok=True)
handler = RotatingFileHandler(os.path.join(base, "logs", "jarvis.log"), maxBytes=1_000_000, backupCount=3)
logging.basicConfig(level=logging.INFO, handlers=[handler])

def main():
    app = QApplication(sys.argv)
    config = ConfigManager(os.path.join(base, "config", "settings.yaml"))
    cred = CredentialManager()
    win = MainWindow(config, cred)
    win.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
