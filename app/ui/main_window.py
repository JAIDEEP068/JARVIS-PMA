import asyncio
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QLabel, QPushButton,
    QComboBox, QStatusBar, QSplitter, QFrame, QMessageBox, QCheckBox, QMenu)
from PySide6.QtCore import Qt, QThread, Signal
from app.ui.sidebar import Sidebar
from app.ui.chat_view import ChatView
from app.ui.input_widget import InputWidget
from app.ui.model_selector import ModelSelector
from app.ui.message_widget import MessageWidget
from app.ui.settings_dialog import SettingsDialog
from app.services.chat_service import ChatService
from models.omniroute_provider import OmniRouteProvider
from security.credential_manager import CredentialManager
from config.config_manager import ConfigManager
from memory.database import Database, ConversationRepository
from models.model_discovery import ModelDiscovery
from agent.bridge import AgentBridge
from agent.ui_panel import AgentPanel


class Worker(QThread):
    chunk = Signal(str)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, chat_service, text, model, stream):
        super().__init__()
        self.chat_service = chat_service
        self.text = text
        self.model = model
        self.stream = stream

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            if self.stream:
                def on_chunk(c):
                    self.chunk.emit(c)
                res = loop.run_until_complete(self.chat_service.send(self.text, self.model, stream=True, on_chunk=on_chunk))
                self.done.emit(res)
            else:
                res = loop.run_until_complete(self.chat_service.send(self.text, self.model, stream=False))
                self.done.emit(res)
        except Exception as e:
            self.error.emit(str(e))
        finally:
            loop.close()


class MainWindow(QMainWindow):
    def __init__(self, config, cred):
        super().__init__()
        self.config = config
        self.cred = cred
        self.setWindowTitle("JARVIS")
        self.resize(1100, 700)
        self.provider = OmniRouteProvider(
            base_url=config.get("omniroute", "base_url", default="http://127.0.0.1:20128"),
            api_key=cred.get_api_key(),
            connection_timeout=config.get("omniroute", "connection_timeout", default=10),
            request_timeout=config.get("omniroute", "request_timeout", default=120),
        )
        from mcp_manager import MCPManager
        self.mcp_manager = MCPManager()
        self.chat_service = ChatService(self.provider, mcp=self.mcp_manager)
        self.db = Database("data/jarvis.db")
        self.repo = ConversationRepository(self.db)
        self.chat_service.repo = self.repo
        self.current_conv = None
        self.worker = None

        # Agent bridge (Stage 7)
        self.agent_bridge = AgentBridge(
            provider=self.provider,
            registry=self.chat_service.registry,
            model="",
            panel=None,
        )

        central = QWidget()
        self.setCentralWidget(central)
        h = QHBoxLayout(central)

        self.sidebar = Sidebar()
        h.addWidget(self.sidebar, 0)

        right = QWidget()
        rv = QVBoxLayout(right)
        top = QWidget()
        th = QHBoxLayout(top)
        self.title_label = QLabel("New Chat")
        th.addWidget(self.title_label, 1)
        self.model_selector = ModelSelector()
        th.addWidget(self.model_selector)
        self.pc_toggle = QCheckBox("PC Control")
        th.addWidget(self.pc_toggle)
        self.agent_toggle = QCheckBox("Agent Mode")
        th.addWidget(self.agent_toggle)
        self.conn_label = QLabel("Disconnected")
        th.addWidget(self.conn_label)
        rv.addWidget(top)

        self.chat_view = ChatView()
        self.status_indicator = QLabel("")
        rv.addWidget(self.status_indicator)
        rv.addWidget(self.chat_view, 1)

        # Agent panel (Stage 7) - initially hidden
        self.agent_panel = AgentPanel()
        self.agent_panel.hide()
        rv.addWidget(self.agent_panel)

        self.input_widget = InputWidget()
        rv.addWidget(self.input_widget)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.hide()
        rv.addWidget(self.stop_btn)

        h.addWidget(right, 1)

        self.sidebar.new_chat_btn.clicked.connect(self.new_chat)
        self.sidebar.settings_btn.clicked.connect(self.open_settings)
        self.input_widget.send_requested.connect(self.send_message)
        self.model_selector.refresh_btn.clicked.connect(self.refresh_models)
        self.stop_btn.clicked.connect(self.stop_gen)
        self.sidebar.conv_list.itemClicked.connect(self.load_conv)
        self.sidebar.conv_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sidebar.conv_list.customContextMenuRequested.connect(self.conv_context_menu)
        self.pc_toggle.toggled.connect(lambda v: (setattr(self.chat_service, 'pc_enabled', v), setattr(self.chat_service.registry.permission_manager, 'enabled', v)))
        self.agent_toggle.toggled.connect(self._on_agent_toggled)

        self.refresh_connection()
        self.refresh_models()
        self.load_conversations()

    def refresh_connection(self):
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            ok = loop.run_until_complete(self.provider.health())
        finally:
            loop.close()
        self.conn_label.setText("Connected" if ok else "Disconnected")
        self.sidebar.status_label.setText("Connected" if ok else "Disconnected")

    def refresh_models(self):
        import asyncio
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            md = ModelDiscovery(self.provider)
            models = loop.run_until_complete(md.discover())
            self.model_selector.set_models(models)
            if not models:
                QMessageBox.warning(self, "Model discovery", "No models available.")
        except Exception as e:
            self.model_selector.set_models([])
            QMessageBox.warning(self, "Model discovery", str(e))
        finally:
            loop.close()

    def new_chat(self):
        self.chat_service.new_conversation()
        self.current_conv = self.repo.create()
        self.chat_view.clear()
        self.title_label.setText("New Chat")

    def load_conversations(self):
        self.sidebar.conv_list.clear()
        for c in self.repo.list():
            from PySide6.QtWidgets import QListWidgetItem
            item = QListWidgetItem(c["title"])
            item.setData(Qt.UserRole, c["id"])
            self.sidebar.conv_list.addItem(item)

    def load_conv(self, item):
        cid = item.data(Qt.UserRole)
        self.current_conv = cid
        self.chat_service.messages = self.repo.get_messages(cid)
        self.chat_view.clear()
        for m in self.chat_service.messages:
            if m.get("role") == "user":
                self.chat_view.add_message(MessageWidget("user", m.get("content", "")))
            elif m.get("role") == "assistant" and not m.get("tool_calls") and (m.get("content") or "").strip():
                self.chat_view.add_message(MessageWidget("assistant", m.get("content", "")))
        self.title_label.setText(item.text())

    def send_message(self, text):
        model = self.model_selector.current()
        if not model:
            QMessageBox.warning(self, "No model", "Select a model first")
            return
        if self.current_conv is None:
            self.new_chat()

        # Agent Mode (Stage 7)
        if self.agent_toggle.isChecked():
            self.agent_bridge.model = model
            self.agent_bridge.panel = self.agent_panel
            self.agent_panel.show()

            def confirm_cb(tool_name, args):
                reply = QMessageBox.question(
                    self, "Agent Approval",
                    f"Agent wants to execute '{tool_name}' with args: {args}\n\nApprove?",
                    QMessageBox.Yes | QMessageBox.No,
                )
                return reply == QMessageBox.Yes

            self.agent_bridge.start_autonomous(text, confirm_callback=confirm_cb)
            self.chat_view.add_message(MessageWidget("user", text))
            assistant_widget = MessageWidget("agent", "")
            self.chat_view.add_message(assistant_widget)
            self.status_indicator.setText("Agent executing...")
            self.agent_toggle.setEnabled(False)

            # Re-enable toggle when agent finishes
            self.agent_bridge.worker.finished.connect(
                lambda: (self.agent_toggle.setEnabled(True), self.status_indicator.setText(""))
            )
            return

        self.chat_view.add_message(MessageWidget("user", text))
        assistant_widget = MessageWidget("assistant", "")
        self.chat_view.add_message(assistant_widget)
        stream = self.config.get("omniroute", "streaming", default=True)
        self.status_indicator.setText("JARVIS is thinking...")
        self.worker = Worker(self.chat_service, text, model, stream)
        if stream:
            self.worker.chunk.connect(lambda c: assistant_widget.append(c))
            self.stop_btn.show()
        self.worker.done.connect(lambda r: self._on_done(r, assistant_widget))
        self.worker.error.connect(lambda e: (self.status_indicator.setText(""), QMessageBox.critical(self, "Error", e)))
        self.worker.start()

    def _on_agent_toggled(self, checked):
        self.agent_panel.setVisible(checked)
        if not checked:
            self.status_indicator.setText("")
        if checked:
            self.agent_toggle.setEnabled(True)


    def _on_done(self, result, widget):
        if True:
            widget.set_content(result)
        self.status_indicator.setText("")
        self.stop_btn.hide()
        if self.current_conv is not None:
            self.repo.save_messages(self.current_conv, self.chat_service.messages)
            # auto title
            convs = {c["id"]: c for c in self.repo.list()}
            if self.current_conv in convs and convs[self.current_conv]["title"] in (None, "", "New Chat"):
                first_user = next((m["content"] for m in self.chat_service.messages if m["role"] == "user"), "")
                title = " ".join(first_user.split()[:6]) or f"Chat - {__import__('datetime').datetime.now().strftime('%d %b %Y %H:%M')}"
                self.repo.update_title(self.current_conv, title)
        self.load_conversations()

    def stop_gen(self):
        self.provider.cancel()
        self.stop_btn.hide()

    def open_settings(self):
        dlg = SettingsDialog(self.config, self.cred, mcp_manager=self.mcp_manager, chat_service=self.chat_service)
        if dlg.exec():
            self.provider.base_url = self.config.get("omniroute", "base_url", default=self.provider.base_url)
            self.provider.api_key = self.cred.get_api_key()
            self.provider.connection_timeout = self.config.get("omniroute", "connection_timeout", default=10)
            self.provider.request_timeout = self.config.get("omniroute", "request_timeout", default=120)
            self.refresh_connection()
            self.refresh_models()

    def conv_context_menu(self, pos):
        item = self.sidebar.conv_list.itemAt(pos)
        if not item:
            return
        cid = item.data(Qt.UserRole)
        menu = QMenu(self)
        act = menu.addAction("Delete")
        chosen = menu.exec(self.sidebar.conv_list.mapToGlobal(pos))
        if chosen == act:
            reply = QMessageBox.question(self, "Delete conversation", "Delete this conversation?\nThis will permanently delete the conversation and its associated messages. This action cannot be undone.", QMessageBox.Yes | QMessageBox.No)
            if reply == QMessageBox.Yes:
                try:
                    self.repo.delete(cid)
                except Exception as e:
                    QMessageBox.critical(self, "Error", str(e))
                    return
                if self.current_conv == cid:
                    self.current_conv = None
                    self.chat_service.new_conversation()
                    self.chat_view.clear()
                    self.title_label.setText("New Chat")
                self.load_conversations()
                # open another if exists
                if self.sidebar.conv_list.count() > 0:
                    self.sidebar.conv_list.setCurrentRow(0)
                    self.load_conv(self.sidebar.conv_list.item(0))

    def closeEvent(self, event):
        self.db.close()
        if hasattr(self, 'mcp_manager') and self.mcp_manager:
            self.mcp_manager.stop_loop()
        if hasattr(self, 'agent_bridge') and self.agent_bridge:
            self.agent_bridge.cancel()
        super().closeEvent(event)
