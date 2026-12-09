from PySide6.QtWidgets import (QDialog, QVBoxLayout, QLineEdit, QSpinBox, QCheckBox, QPushButton, QLabel,
                               QHBoxLayout, QListWidget, QListWidgetItem, QTextEdit, QFormLayout, QComboBox,
                               QDialogButtonBox, QMessageBox)
from PySide6.QtCore import Qt
import os, sys, asyncio


class AddMcpServerDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Add MCP Server")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.cmd_edit = QLineEdit(sys.executable)
        self.args_edit = QLineEdit("mcp_test_server.py")
        self.env_edit = QLineEdit()
        form.addRow("Server name:", self.name_edit)
        form.addRow("Executable:", self.cmd_edit)
        form.addRow("Arguments (space-separated):", self.args_edit)
        form.addRow("Env vars (KEY=VAL, comma sep):", self.env_edit)
        layout.addLayout(form)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def values(self):
        import shlex
        name = self.name_edit.text().strip()
        cmd = self.cmd_edit.text().strip()
        args = shlex.split(self.args_edit.text().strip()) if self.args_edit.text().strip() else []
        env = {}
        for part in self.env_edit.text().split(","):
            part = part.strip()
            if not part:
                continue
            if "=" in part:
                k, v = part.split("=", 1)
                env[k.strip()] = v.strip()
        return name, cmd, args, env


class SettingsDialog(QDialog):
    def __init__(self, config, cred, mcp_manager=None, chat_service=None):
        super().__init__()
        self.config = config
        self.cred = cred
        self.mcp = mcp_manager
        self.chat = chat_service
        self.setWindowTitle("Settings")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("OmniRoute URL"))
        self.url = QLineEdit(config.get("omniroute", "base_url", default="http://127.0.0.1:20128"))
        layout.addWidget(self.url)
        layout.addWidget(QLabel("Connection timeout (s)"))
        self.ct = QSpinBox(); self.ct.setValue(config.get("omniroute", "connection_timeout", default=10)); self.ct.setRange(1, 60)
        layout.addWidget(self.ct)
        layout.addWidget(QLabel("Request timeout (s)"))
        self.rt = QSpinBox(); self.rt.setValue(config.get("omniroute", "request_timeout", default=120)); self.rt.setRange(10, 600)
        layout.addWidget(self.rt)
        self.stream = QCheckBox("Streaming"); self.stream.setChecked(config.get("omniroute", "streaming", default=True))
        layout.addWidget(self.stream)
        layout.addWidget(QLabel("API Key (stored securely)"))
        self.key = QLineEdit(); self.key.setEchoMode(QLineEdit.Password)
        self.key.setText(self.cred.get_api_key() or "")
        layout.addWidget(self.key)

        layout.addWidget(QLabel("MCP Servers"))
        self.server_list = QListWidget()
        layout.addWidget(self.server_list)

        btns = QHBoxLayout()
        self.add_btn = QPushButton("Add Server"); self.add_btn.clicked.connect(self.add_server)
        self.remove_btn = QPushButton("Remove"); self.remove_btn.clicked.connect(self.remove_server)
        self.connect_btn = QPushButton("Connect"); self.connect_btn.clicked.connect(self.connect_server)
        self.disconnect_btn = QPushButton("Disconnect"); self.disconnect_btn.clicked.connect(self.disconnect_server)
        for b in (self.add_btn, self.remove_btn, self.connect_btn, self.disconnect_btn):
            btns.addWidget(b)
        layout.addLayout(btns)

        self.tools_view = QTextEdit(); self.tools_view.setReadOnly(True)
        layout.addWidget(QLabel("Discovered Tools"))
        layout.addWidget(self.tools_view)
        self.refresh_servers()

        save = QPushButton("Save"); save.clicked.connect(self.save)
        layout.addWidget(save)

    def refresh_servers(self):
        self.server_list.clear()
        if not self.mcp:
            return
        for name, cfg in self.mcp.servers.items():
            status = "connected" if self.mcp.is_connected(name) else "disconnected"
            item = QListWidgetItem(f"{name} ({status})")
            item.setData(Qt.UserRole, name)
            self.server_list.addItem(item)
        self.refresh_tools()

    def refresh_tools(self):
        if not self.mcp:
            self.tools_view.setText("")
            return
        lines = []
        for ns, (sname, tname) in self.mcp.tools.items():
            lines.append(f"{ns}  (server: {sname})")
        self.tools_view.setText("\n".join(lines))

    def selected_server(self):
        item = self.server_list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def add_server(self):
        if not self.mcp:
            QMessageBox.warning(self, "MCP", "MCP manager not available")
            return
        dlg = AddMcpServerDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        name, cmd, args, env = dlg.values()
        if not name or not cmd:
            QMessageBox.warning(self, "MCP", "Server name and executable are required")
            return
        if name in self.mcp.servers:
            QMessageBox.warning(self, "MCP", f"Server '{name}' already exists")
            return
        from mcp_manager import MCPServerConfig
        self.mcp.servers[name] = MCPServerConfig(name, cmd, args, env)
        self.mcp.save()
        self.refresh_servers()

    def remove_server(self):
        name = self.selected_server()
        if not name or not self.mcp:
            return
        if self.mcp.is_connected(name):
            try:
                future = asyncio.run_coroutine_threadsafe(self.mcp.disconnect(name), self.mcp.loop)
                future.result(timeout=20)
            except Exception as e:
                QMessageBox.warning(self, "MCP", f"Disconnect error: {e}")
        if name in self.mcp.servers:
            del self.mcp.servers[name]
        self.mcp.save()
        self.refresh_servers()

    def connect_server(self):
        name = self.selected_server()
        if not name or not self.mcp:
            return
        try:
            future = asyncio.run_coroutine_threadsafe(self.mcp.connect(name), self.mcp.loop)
            future.result(timeout=20)
        except Exception as e:
            QMessageBox.warning(self, "MCP", f"Connect error: {e}")
        self.refresh_servers()

    def disconnect_server(self):
        name = self.selected_server()
        if not name or not self.mcp:
            return
        try:
            future = asyncio.run_coroutine_threadsafe(self.mcp.disconnect(name), self.mcp.loop)
            future.result(timeout=20)
        except Exception as e:
            QMessageBox.warning(self, "MCP", f"Disconnect error: {e}")
        self.refresh_servers()

    def save(self):
        self.config.set("omniroute", "base_url", value=self.url.text())
        self.config.set("omniroute", "connection_timeout", value=self.ct.value())
        self.config.set("omniroute", "request_timeout", value=self.rt.value())
        self.config.set("omniroute", "streaming", value=self.stream.isChecked())
        self.cred.set_api_key(self.key.text().strip())
        self.accept()
