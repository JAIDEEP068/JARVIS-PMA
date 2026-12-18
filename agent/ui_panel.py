"""Agent UI Panel for Stage 7 autonomous agent.

Displays task objective, plan, execution progress, approval requests,
and results. All updates arrive through Qt signals for thread safety
since agent execution runs in a background Worker thread.
"""

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QProgressBar, QListWidget, QListWidgetItem, QTextEdit,
    QGroupBox, QFrame, QScrollArea, QMessageBox
)
from PySide6.QtCore import Qt, Signal, QObject
from PySide6.QtGui import QColor

from agent.types import StepStatus, AgentStatus


class AgentSignals(QObject):
    """Qt signals for thread-safe agent → UI communication."""
    status_changed = Signal(str)          # AgentStatus value
    step_changed = Signal(object)          # Step dict
    progress_changed = Signal(float)       # 0.0 - 1.0
    approval_requested = Signal(object)    # Approval request dict
    execution_finished = Signal(object)    # Final result dict
    log_message = Signal(str)              # Log text


class AgentPanel(QWidget):
    """Qt widget showing autonomous agent execution state."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.signals = AgentSignals()
        self._pending_approvals = {}
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # Header
        header = QGroupBox("Autonomous Agent")
        header_layout = QVBoxLayout(header)
        self.title_label = QLabel("Idle")
        self.title_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        header_layout.addWidget(self.title_label)
        layout.addWidget(header)

        # Status & progress
        status_row = QHBoxLayout()
        self.status_label = QLabel("Status: Idle")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.progress_bar, 2)
        layout.addLayout(status_row)

        # Plan view
        plan_group = QGroupBox("Plan")
        plan_layout = QVBoxLayout(plan_group)
        self.plan_list = QListWidget()
        self.plan_list.setMaximumHeight(200)
        plan_layout.addWidget(self.plan_list)
        layout.addWidget(plan_group)

        # Current step
        step_group = QGroupBox("Current Step")
        step_layout = QVBoxLayout(step_group)
        self.current_step_label = QLabel("No active step")
        self.current_tool_label = QLabel("")
        step_layout.addWidget(self.current_step_label)
        step_layout.addWidget(self.current_tool_label)
        layout.addWidget(step_group)

        # Approval requests
        approval_group = QGroupBox("Approval Requests")
        approval_layout = QVBoxLayout(approval_group)
        self.approval_list = QListWidget()
        self.approval_list.setMaximumHeight(120)
        approval_layout.addWidget(self.approval_list)

        btn_row = QHBoxLayout()
        self.approve_btn = QPushButton("Approve")
        self.reject_btn = QPushButton("Reject")
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(False)
        btn_row.addWidget(self.approve_btn)
        btn_row.addWidget(self.reject_btn)
        btn_row.addStretch()
        approval_layout.addLayout(btn_row)
        layout.addWidget(approval_group)

        # Log
        log_group = QGroupBox("Agent Log")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(150)
        log_layout.addWidget(self.log_view)
        layout.addWidget(log_group)

        # Control buttons
        ctrl_row = QHBoxLayout()
        self.cancel_btn = QPushButton("Cancel Task")
        self.cancel_btn.setEnabled(False)
        ctrl_row.addWidget(self.cancel_btn)
        ctrl_row.addStretch()
        layout.addLayout(ctrl_row)

        # Wire buttons
        self.approve_btn.clicked.connect(self._on_approve)
        self.reject_btn.clicked.connect(self._on_reject)
        self.cancel_btn.clicked.connect(self._on_cancel)

        self._selected_approval_id = None

    def _connect_signals(self):
        self.signals.status_changed.connect(self._on_status_changed)
        self.signals.step_changed.connect(self._on_step_changed)
        self.signals.progress_changed.connect(self._on_progress_changed)
        self.signals.approval_requested.connect(self._on_approval_requested)
        self.signals.execution_finished.connect(self._on_execution_finished)
        self.signals.log_message.connect(self._on_log_message)
        self.approval_list.itemSelectionChanged.connect(self._on_approval_selection)

    # ── Signal handlers (executed on UI thread) ────────────────

    def _on_status_changed(self, status_str: str):
        self.status_label.setText(f"Status: {status_str}")
        self.title_label.setText(f"Agent: {status_str}")
        active = status_str in ("executing", "waiting_approval", "planning")
        self.cancel_btn.setEnabled(active)
        if status_str == "idle" or status_str == "completed" or status_str == "failed" or status_str == "cancelled":
            self.cancel_btn.setEnabled(False)

    def _on_step_changed(self, step_dict: dict):
        self.current_step_label.setText(f"Step: {step_dict.get('description', '')}")
        self.current_tool_label.setText(f"Tool: {step_dict.get('tool_name', '—')}")

        # Update plan list
        self.plan_list.clear()
        # step_dict is a single step; we need to reconstruct from task
        # The orchestrator will send full task updates via a separate mechanism
        # For now, add this step
        item = QListWidgetItem(f"[{step_dict.get('status', '?')}] {step_dict.get('description', '')}")
        if step_dict.get('status') == 'completed':
            item.setForeground(QColor("#4CAF50"))
        elif step_dict.get('status') == 'failed':
            item.setForeground(QColor("#F44336"))
        elif step_dict.get('status') == 'in_progress':
            item.setForeground(QColor("#2196F3"))
        self.plan_list.addItem(item)

    def _on_progress_changed(self, value: float):
        self.progress_bar.setValue(int(value * 100))

    def _on_approval_requested(self, req_dict: dict):
        rid = req_dict["request_id"]
        self._pending_approvals[rid] = req_dict

        item_text = f"{req_dict['tool_name']}: {req_dict['reason'][:60]}..."
        item = QListWidgetItem(item_text)
        item.setData(Qt.UserRole, rid)
        item.setForeground(QColor("#FF9800"))
        self.approval_list.addItem(item)

        self.approve_btn.setEnabled(True)
        self.reject_btn.setEnabled(True)
        self.signals.log_message.emit(f"Approval requested: {req_dict['tool_name']}")

    def _on_approval_selection(self):
        items = self.approval_list.selectedItems()
        if items:
            self._selected_approval_id = items[0].data(Qt.UserRole)
        else:
            self._selected_approval_id = None

    def _on_approve(self):
        if self._selected_approval_id:
            self.approve_request(self._selected_approval_id, "User approved via UI")

    def _on_reject(self):
        if self._selected_approval_id:
            self.reject_request(self._selected_approval_id, "User rejected via UI")

    def _on_cancel(self):
        self.cancel_task()

    def _on_execution_finished(self, result_dict: dict):
        status = result_dict.get("status", "unknown")
        self._on_status_changed(status)
        self.progress_bar.setValue(100 if status == "completed" else 0)
        self.cancel_btn.setEnabled(False)
        self.approve_btn.setEnabled(False)
        self.reject_btn.setEnabled(False)

        msg = result_dict.get("final_result", "")
        if msg:
            self.signals.log_message.emit(f"Final result: {msg[:500]}")

    def _on_log_message(self, msg: str):
        self.log_view.append(msg)

    # ── Public API (called by bridge/orchestrator) ─────────────

    def approve_request(self, request_id: str, reason: str):
        self.signals.log_message.emit(f"Approving: {request_id}")
        # The bridge will call orchestrator.approve_request
        from agent.agent_orchestrator import AgentOrchestrator
        # We need a reference to the orchestrator - set via set_orchestrator
        if hasattr(self, '_orchestrator') and self._orchestrator:
            self._orchestrator.approve_request(request_id, reason)
        self._remove_approval_item(request_id)

    def reject_request(self, request_id: str, reason: str):
        self.signals.log_message.emit(f"Rejecting: {request_id}")
        if hasattr(self, '_orchestrator') and self._orchestrator:
            self._orchestrator.reject_request(request_id, reason)
        self._remove_approval_item(request_id)

    def cancel_task(self):
        self.signals.log_message.emit("Cancelling task...")
        if hasattr(self, '_orchestrator') and self._orchestrator:
            self._orchestrator.cancel()

    def set_orchestrator(self, orchestrator):
        self._orchestrator = orchestrator

    def _remove_approval_item(self, request_id: str):
        for i in range(self.approval_list.count()):
            item = self.approval_list.item(i)
            if item.data(Qt.UserRole) == request_id:
                self.approval_list.takeItem(i)
                break
        self._pending_approvals.pop(request_id, None)
        if not self._pending_approvals:
            self.approve_btn.setEnabled(False)
            self.reject_btn.setEnabled(False)
            self._selected_approval_id = None

    def update_plan(self, steps: list):
        """Refresh the full plan view from a list of step dicts."""
        self.plan_list.clear()
        for s in steps:
            status = s.get("status", "?")
            desc = s.get("description", "")
            tool = s.get("tool_name", "")
            item = QListWidgetItem(f"[{status}] {desc}" + (f" → {tool}" if tool else ""))
            if status == "completed":
                item.setForeground(QColor("#4CAF50"))
            elif status == "failed":
                item.setForeground(QColor("#F44336"))
            elif status == "in_progress":
                item.setForeground(QColor("#2196F3"))
            elif status == "pending":
                item.setForeground(QColor("#9E9E9E"))
            self.plan_list.addItem(item)
