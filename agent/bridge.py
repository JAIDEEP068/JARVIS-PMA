"""Agent Bridge for Stage 7 autonomous agent.

Connects ChatService to AgentOrchestrator, enabling autonomous execution
through the existing JARVIS chat UI. All execution runs in a background
Worker thread with Qt signals for thread-safe UI updates.
"""

import asyncio
import logging
from typing import Optional, Callable, Dict, Any

from PySide6.QtCore import QThread, Signal

from agent.agent_orchestrator import AgentOrchestrator
from agent.ui_panel import AgentPanel, AgentSignals
from agent.types import AgentStatus, ExecutionState, AgentPersistence
from models.omniroute_provider import OmniRouteProvider
from pc_control.tool_registry import ToolRegistry

logger = logging.getLogger("jarvis.agent.bridge")


class AgentWorker(QThread):
    """Worker thread that runs AgentOrchestrator.run_autonomous()."""

    result = Signal(object)      # Final result dict
    error = Signal(str)          # Error message
    status = Signal(str)         # AgentStatus value
    step = Signal(object)        # Step dict
    progress = Signal(float)     # 0.0 - 1.0
    approval = Signal(object)    # Approval request dict
    log = Signal(str)            # Log message

    def __init__(self, orchestrator: AgentOrchestrator, objective: str,
                 confirm_callback=None):
        super().__init__()
        self.orchestrator = orchestrator
        self.objective = objective
        self.confirm_callback = confirm_callback

    def run(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            # Wire orchestrator callbacks to Qt signals
            self.orchestrator.on_status_change = lambda s: self.status.emit(s.value)
            self.orchestrator.on_step_change = lambda s: self.step.emit(s.to_dict())
            self.orchestrator.on_progress = lambda p: self.progress.emit(p)
            self.orchestrator.on_approval_request = lambda r: self.approval.emit(r)

            def log_cb(msg):
                self.log.emit(msg)

            result = loop.run_until_complete(
                self.orchestrator.run_autonomous(
                    self.objective,
                    confirm_callback=self.confirm_callback,
                )
            )
            self.result.emit(result)
        except Exception as e:
            logger.error("Agent worker error: %s", e)
            self.error.emit(str(e))
        finally:
            loop.close()


class AgentBridge:
    """Bridges ChatService and AgentOrchestrator for autonomous chat."""

    def __init__(
        self,
        provider: OmniRouteProvider,
        registry: ToolRegistry,
        model: str,
        panel: Optional[AgentPanel] = None,
        persistence: Optional[AgentPersistence] = None,
    ):
        self.provider = provider
        self.registry = registry
        self.model = model
        self.panel = panel
        self.persistence = persistence or AgentPersistence()

        self.orchestrator: Optional[AgentOrchestrator] = None
        self.worker: Optional[AgentWorker] = None

        # Connect panel signals if provided
        if panel:
            panel.set_orchestrator(self._get_orchestrator_ref)
            panel.signals.approval_requested.connect(self._on_panel_approval)
            panel.signals.execution_finished.connect(self._on_panel_finished)

    def _get_orchestrator_ref(self):
        """Allow panel to access orchestrator for approve/reject."""
        return self.orchestrator

    def _on_panel_approval(self, req_dict: dict):
        """Forward panel approval requests to orchestrator."""
        # Panel calls approve_request/reject_request directly on orchestrator
        pass  # Handled by panel's set_orchestrator reference

    def _on_panel_finished(self, result_dict: dict):
        """Handle execution finished signal from panel."""
        pass

    def is_agent_active(self) -> bool:
        """Check if an agent task is currently running."""
        return self.worker is not None and self.worker.isRunning()

    def start_autonomous(
        self,
        objective: str,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    ):
        """Start an autonomous agent task.

        Runs AgentOrchestrator.run_autonomous() in a background thread.
        UI updates arrive via AgentPanel signals.
        """
        if self.is_agent_active():
            logger.warning("Agent task already running")
            return False

        self.orchestrator = AgentOrchestrator(
            provider=self.provider,
            model=self.model,
            registry=self.registry,
            persistence=self.persistence,
        )

        # Wire orchestrator signals to panel
        if self.panel:
            self.orchestrator.on_status_change = lambda s: self.panel.signals.status_changed.emit(s.value)
            self.orchestrator.on_step_change = lambda s: self.panel.signals.step_changed.emit(s.to_dict())
            self.orchestrator.on_progress = lambda p: self.panel.signals.progress_changed.emit(p)
            self.orchestrator.on_approval_request = lambda r: self.panel.signals.approval_requested.emit(r)
            self.orchestrator.on_status_change = lambda s: self.panel.signals.status_changed.emit(s.value)

        self.worker = AgentWorker(self.orchestrator, objective, confirm_callback)
        if self.panel:
            self.panel.set_orchestrator(self.orchestrator)
            self.worker.status.connect(self.panel.signals.status_changed.emit)
            self.worker.step.connect(self.panel.signals.step_changed.emit)
            self.worker.progress.connect(self.panel.signals.progress_changed.emit)
            self.worker.approval.connect(self.panel.signals.approval_requested.emit)
            self.worker.log.connect(self.panel.signals.log_message.emit)
        self.worker.result.connect(self._on_result)
        self.worker.error.connect(self._on_error)
        self.worker.start()

        return True

    def cancel(self):
        """Cancel the current agent task."""
        if self.orchestrator:
            self.orchestrator.cancel()
        if self.worker:
            self.worker.terminate()
            self.worker.wait()
            self.worker = None

    def approve_request(self, request_id: str, reason: str = "User approved via UI"):
        """Approve a pending approval request."""
        if self.orchestrator:
            self.orchestrator.approve_request(request_id, reason)

    def reject_request(self, request_id: str, reason: str = "User rejected via UI"):
        """Reject a pending approval request."""
        if self.orchestrator:
            self.orchestrator.reject_request(request_id, reason)

    def get_pending_approvals(self) -> list:
        """Get pending approval requests for UI."""
        if self.orchestrator:
            return self.orchestrator.get_pending_approvals()
        return []

    def get_status(self) -> str:
        """Get current agent status."""
        if self.orchestrator:
            return self.orchestrator.status.value
        return "idle"

    def _on_result(self, result: dict):
        """Handle orchestrator result."""
        logger.info("Agent task completed: %s", result.get("status"))
        if self.panel:
            self.panel.signals.execution_finished.emit(result)
        self.worker = None

    def _on_error(self, err: str):
        """Handle orchestrator error."""
        logger.error("Agent error: %s", err)
        if self.panel:
            self.panel.signals.log_message.emit(f"Error: {err}")
        self.worker = None

    def save_state(self):
        """Persist current agent state."""
        if self.orchestrator:
            self.orchestrator.save_state()

    def load_state(self, task_id: str) -> bool:
        """Load a saved agent state for pause/resume."""
        if not self.orchestrator:
            self.orchestrator = AgentOrchestrator(
                provider=self.provider,
                model=self.model,
                registry=self.registry,
                persistence=self.persistence,
            )
        return self.orchestrator.load_state(task_id)
