"""Agent Orchestrator for Stage 7 autonomous agent.

Core state machine: Plan → Select Tool → Permission Check → Execute →
Observe → Verify → Continue / Recover / Request Approval → Final Response.

OmniRoute drives planning, tool selection, and recovery decisions. No
hardcoded keyword-to-tool mappings.
"""

import asyncio
import json
import logging
import time
from typing import Optional, Dict, Any, Callable, List, Tuple

from agent.types import Task, Step, StepStatus, AgentStatus, ExecutionState, AgentPersistence
from agent.task_planner import TaskPlanner
from agent.tool_selector import ToolSelector
from agent.observation_engine import ObservationEngine
from agent.error_recovery import ErrorRecoveryManager
from agent.approval_manager import ApprovalManager, ApprovalStatus
from pc_control.tool_registry import ToolRegistry, PermissionLevel

logger = logging.getLogger("jarvis.agent.orchestrator")


class AgentOrchestrator:
    """Coordinates the autonomous agent execution loop."""

    def __init__(
        self,
        provider,
        model: str,
        registry: ToolRegistry,
        persistence: Optional[AgentPersistence] = None,
        max_steps: int = 20,
        max_retries: int = 3,
        allow_auto_approval: bool = False,
        approval_timeout: float = 300.0,
    ):
        self.provider = provider
        self.model = model
        self.registry = registry
        self.persistence = persistence or AgentPersistence()

        self.planner = TaskPlanner(provider, model)
        self.tool_selector = ToolSelector(provider, model)
        self.observer = ObservationEngine(provider, model)
        self.recovery = ErrorRecoveryManager(provider, model, max_retries=max_retries)
        self.approval = ApprovalManager(registry.permission_manager)

        self.max_steps = max_steps
        self.max_retries = max_retries
        # Automatic approval is OFF by default. It is available ONLY when a
        # test harness explicitly enables it (allow_auto_approval=True).
        # Production code paths must leave this False so SENSITIVE/DESTRUCTIVE
        # actions always require explicit human approval via the UI.
        self.allow_auto_approval = allow_auto_approval
        self.approval_timeout = approval_timeout

        self._current_task: Optional[Task] = None
        self._status: AgentStatus = AgentStatus.IDLE
        self._cancel_event = asyncio.Event()

        # Callbacks for UI integration
        self.on_status_change: Optional[Callable[[AgentStatus], None]] = None
        self.on_step_change: Optional[Callable[[Step], None]] = None
        self.on_approval_request: Optional[Callable[[Dict[str, Any]], None]] = None
        self.on_progress: Optional[Callable[[float], None]] = None

    # ── Lifecycle ──────────────────────────────────────────────

    def cancel(self) -> None:
        """Request cancellation of the current agent task."""
        self._cancel_event.set()
        if self._current_task:
            self._current_task.cancel_requested = True

    def reset(self) -> None:
        """Reset orchestrator state for a new task."""
        self._cancel_event.clear()
        self._current_task = None
        self._status = AgentStatus.IDLE

    @property
    def status(self) -> AgentStatus:
        return self._status

    @property
    def current_task(self) -> Optional[Task]:
        return self._current_task

    # ── Main entry point ───────────────────────────────────────

    async def run_autonomous(
        self,
        objective: str,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    ) -> Dict[str, Any]:
        """Execute an objective autonomously through the full agent loop.

        Returns:
            {
                "success": bool,
                "final_result": str,
                "task_id": str,
                "steps": [...],
                "status": str,
            }
        """
        self.reset()
        self._status = AgentStatus.PLANNING
        if self.on_status_change:
            self.on_status_change(self._status)

        # ── PLAN ──
        tool_schemas = self.registry.list_schemas()
        task = await self.planner.plan(objective, tool_schemas)
        self._current_task = task
        self._status = AgentStatus.EXECUTING

        if self.persistence:
            self.persistence.save(ExecutionState(task=task, agent_status=self._status))

        # Build context from completed steps (outputs available for later steps)
        step_context: Dict[str, Any] = {}

        steps_executed = 0
        infinite_loop_guard = set()

        # ── MAIN LOOP ──
        while self._current_task and steps_executed < self.max_steps:
            if self._cancel_event.is_set():
                self._status = AgentStatus.CANCELLED
                task.status = AgentStatus.CANCELLED
                break

            # Check emergency stop
            if self.registry.permission_manager.emergency_stop:
                self._status = AgentStatus.FAILED
                task.status = AgentStatus.FAILED
                task.final_result = "Emergency stop active"
                break

            # Find next pending/failed step
            step = self._next_actionable_step(task)
            if step is None:
                # All steps done
                break

            # Infinite loop detection: same step with same args retried too many times
            step_sig = f"{step.id}:{step.tool_name}:{json.dumps(step.tool_args, sort_keys=True)}"
            if step_sig in infinite_loop_guard:
                logger.warning("Infinite loop detected on step %s", step.id)
                step.status = StepStatus.FAILED
                step.error = "Infinite loop detected"
                break
            infinite_loop_guard.add(step_sig)
            if len(infinite_loop_guard) > 100:
                infinite_loop_guard.clear()

            # ── SELECT TOOL ──
            tool_name, tool_args, reasoning = await self.tool_selector.select_tool(
                step, tool_schemas, context=step_context
            )

            if not tool_name:
                # No tool fits this step - mark as skipped or try next
                logger.info("No tool for step %s: %s", step.id, reasoning)
                step.status = StepStatus.SKIPPED
                step.verification_notes = reasoning
                task.current_step_index += 1
                steps_executed += 1
                if self.on_step_change:
                    self.on_step_change(step)
                continue

            # Validate args against schema
            from agent.tool_selector import ToolSelector as TS
            valid, err = TS.validate_args(tool_name, tool_args, tool_schemas)
            if not valid:
                logger.warning("Invalid args for %s: %s", tool_name, err)
                step.status = StepStatus.FAILED
                step.error = f"Invalid arguments: {err}"
                task.current_step_index += 1
                steps_executed += 1
                continue

            step.tool_name = tool_name
            step.tool_args = tool_args

            # Execution confirm callback (default: passthrough). For
            # SENSITIVE/DESTRUCTIVE it is replaced below with a callback that
            # reflects the agent-level approval decision.
            exec_confirm = confirm_callback

            # ── PERMISSION CHECK ──
            tool = self.registry.get(tool_name)
            perm_level = tool.permission if tool else PermissionLevel.READ_ONLY

            if perm_level in (PermissionLevel.SENSITIVE, PermissionLevel.DESTRUCTIVE):
                # Approval decision. Automatic approval is ONLY available when a
                # test harness explicitly enabled it (allow_auto_approval=True).
                # In production (default) we never auto-approve: we always route
                # through the ApprovalManager and wait for an explicit human
                # decision via the UI. Missing/unresponsive approval is rejected,
                # never implied as approved.
                if self.allow_auto_approval and confirm_callback:
                    approved = bool(confirm_callback(tool_name, tool_args))
                else:
                    self._status = AgentStatus.WAITING_APPROVAL
                    if self.on_status_change:
                        self.on_status_change(self._status)

                    req_id = self.approval.request_approval(
                        tool_name=tool_name,
                        args=tool_args,
                        permission_level=perm_level,
                        reason=f"Step {step.id}: {step.description}",
                    )

                    # Deliver the request to the UI (panel / callback).
                    if self.on_approval_request:
                        self.on_approval_request({
                            "request_id": req_id,
                            "tool_name": tool_name,
                            "args": tool_args,
                            "reason": step.description,
                            "permission_level": perm_level.value,
                        })

                    # Wait for the explicit human decision (rejected on timeout).
                    approved = await self._wait_for_approval(req_id, timeout=self.approval_timeout)

                self._status = AgentStatus.EXECUTING
                if self.on_status_change:
                    self.on_status_change(self._status)

                if not approved:
                    step.status = StepStatus.FAILED
                    step.error = "User rejected approval"
                    task.current_step_index += 1
                    steps_executed += 1
                    continue

                # Execution confirm callback reflects the agent-level decision.
                # For SENSITIVE/DESTRUCTIVE the user (or explicit test mode) already
                # approved, so we feed that decision into PermissionManager's
                # confirm hook instead of bypassing the permission system.
                if self.allow_auto_approval:
                    exec_confirm = confirm_callback
                else:
                    exec_confirm = (lambda _name, _args, _ok=approved: _ok)

            # ── EXECUTE ──
            result = await self._execute_step_with_retries(
                step, tool_schemas, exec_confirm
            )

            # ── OBSERVE & VERIFY ──
            observable_evidence = self._gather_evidence(step, result, step_context)
            verified = await self.observer.verify_step(step, result, observable_evidence)

            # Store result in context for future steps
            step_context[step.id] = {
                "result": result,
                "verified": verified,
                "tool_name": tool_name,
            }

            # Also capture common evidence types for downstream steps
            if result.get("success"):
                if "stdout" in result:
                    step_context[f"{step.id}_stdout"] = result["stdout"]
                if "file_path" in result:
                    step_context[f"{step.id}_file_path"] = result["file_path"]

            step.verified = verified
            task.current_step_index += 1
            steps_executed += 1

            if self.on_step_change:
                self.on_step_change(step)

            if self.on_progress:
                self.on_progress(task.progress)

            # Persist state
            if self.persistence:
                self.persistence.save(ExecutionState(task=task, agent_status=self._status))

            # ── RECOVER ──
            if not result.get("success", False) or not verified:
                recovered, new_tool, new_args = await self.recovery.recover(
                    step, result, tool_schemas
                )
                if recovered:
                    # Retry the step with the new tool/args
                    step.tool_name = new_tool
                    step.tool_args = new_args
                    step.status = StepStatus.PENDING
                    # Don't increment current_step_index - retry same step
                    steps_executed -= 1  # Compensate for the increment above
                    task.current_step_index -= 1
                    continue

        # ── FINALIZE ──
        if self._cancel_event.is_set():
            self._status = AgentStatus.CANCELLED
            task.status = AgentStatus.CANCELLED
        elif all(s.status in (StepStatus.COMPLETED, StepStatus.SKIPPED) for s in task.steps):
            self._status = AgentStatus.COMPLETED
            task.status = AgentStatus.COMPLETED
            task.final_result = self._synthesize_final_result(task, step_context)
        elif any(s.status == StepStatus.FAILED for s in task.steps):
            self._status = AgentStatus.FAILED
            task.status = AgentStatus.FAILED
            task.final_result = f"Task failed. Completed {len(task.completed_steps())}/{len(task.steps)} steps."
        else:
            self._status = AgentStatus.FAILED
            task.status = AgentStatus.FAILED

        task.updated_at = time.time()

        if self.persistence:
            self.persistence.save(ExecutionState(task=task, agent_status=self._status))

        if self.on_status_change:
            self.on_status_change(self._status)

        return {
            "success": task.status == AgentStatus.COMPLETED,
            "final_result": task.final_result or "",
            "task_id": task.id,
            "steps": [s.to_dict() for s in task.steps],
            "status": task.status.value,
        }

    # ── Internal helpers ───────────────────────────────────────

    def _next_actionable_step(self, task: Task) -> Optional[Step]:
        """Find the next step that needs execution (pending or failed-with-retries-left)."""
        idx = task.current_step_index
        if idx >= len(task.steps):
            return None

        # Start from current index, find next actionable step
        for i in range(idx, len(task.steps)):
            step = task.steps[i]
            if step.status == StepStatus.PENDING:
                task.current_step_index = i
                return step
            if step.status == StepStatus.FAILED and step.retry_count < step.max_retries:
                task.current_step_index = i
                return step
        return None

    async def _execute_step_with_retries(
        self,
        step: Step,
        tool_schemas: List[Dict[str, Any]],
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]],
    ) -> Dict[str, Any]:
        """Execute a step using ExecutionManager with retries."""
        from agent.execution_manager import ExecutionManager

        exec_mgr = ExecutionManager(
            self.registry,
            default_timeout=60.0,
            max_steps=self.max_steps,
            max_retries=self.max_retries,
        )

        def should_retry(result: Dict[str, Any], error: str) -> bool:
            # Don't retry permission denials or emergency stops
            if result.get("emergency_stop"):
                return False
            if result.get("cancelled"):
                return False
            if "Permission denied" in str(result.get("error", "")):
                return False
            return True  # Retry other failures

        result = await exec_mgr.execute_step_with_retries(
            step, confirm_callback, should_retry
        )
        return result

    async def _wait_for_approval(self, request_id: str, timeout: Optional[float] = None) -> bool:
        """Wait for user approval decision on a request.

        Uses self.approval_timeout by default. Returns True only on an
        explicit APPROVED decision; rejected/expired/timeout all return False.
        """
        import asyncio
        if timeout is None:
            timeout = self.approval_timeout
        start = time.time()
        while time.time() - start < timeout:
            if self._cancel_event.is_set():
                return False
            req = self.approval.get_request(request_id)
            if req and req.status != ApprovalStatus.PENDING:
                return req.status == ApprovalStatus.APPROVED
            await asyncio.sleep(0.5)
        # Timeout - treat as rejected (never implies approval)
        req = self.approval.get_request(request_id)
        if req and req.status == ApprovalStatus.PENDING:
            req.status = ApprovalStatus.EXPIRED
        return False

    def _gather_evidence(
        self,
        step: Step,
        result: Dict[str, Any],
        step_context: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Gather observable evidence for verification."""
        evidence = {
            "step_description": step.description,
            "tool_name": step.tool_name,
            "tool_result": result,
        }

        # File evidence
        if "file_path" in result:
            evidence["file"] = ObservationEngine.gather_file_evidence(result["file_path"])

        # Command evidence
        if "stdout" in result or "stderr" in result:
            evidence["command"] = ObservationEngine.gather_command_evidence(result)

        # Window evidence
        if "window" in result:
            evidence["window"] = ObservationEngine.gather_window_evidence(result["window"])

        return evidence

    def _synthesize_final_result(self, task: Task, step_context: Dict[str, Any]) -> str:
        """Synthesize a human-readable final result from completed steps."""
        parts = [f"Task: {task.objective}\n"]
        for step in task.steps:
            if step.status == StepStatus.COMPLETED:
                parts.append(f"  ✓ {step.description}")
                if step.result:
                    stdout = step.result.get("stdout", "")
                    if stdout:
                        parts.append(f"    Output: {stdout[:200]}")
            elif step.status == StepStatus.FAILED:
                parts.append(f"  ✗ {step.description}: {step.error}")
            elif step.status == StepStatus.SKIPPED:
                parts.append(f"  - {step.description}: skipped")
        return "\n".join(parts)

    # ── Approval decision methods (called by UI) ───────────────

    def approve_request(self, request_id: str, reason: Optional[str] = None) -> bool:
        """Approve a pending approval request (called from UI)."""
        return self.approval.approve(request_id, reason)

    def reject_request(self, request_id: str, reason: Optional[str] = None) -> bool:
        """Reject a pending approval request (called from UI)."""
        return self.approval.reject(request_id, reason)

    def get_pending_approvals(self) -> List[Dict[str, Any]]:
        """Get pending approval requests for UI display."""
        reqs = self.approval.get_pending()
        return [
            {
                "request_id": r.id,
                "tool_name": r.tool_name,
                "args": r.args,
                "reason": r.reason,
                "permission_level": r.permission_level.value,
                "created_at": r.created_at,
            }
            for r in reqs
        ]

    def save_state(self) -> None:
        """Persist current execution state."""
        if self._current_task and self.persistence:
            self.persistence.save(
                ExecutionState(task=self._current_task, agent_status=self._status)
            )

    def load_state(self, task_id: str) -> bool:
        """Load a previously saved execution state for pause/resume."""
        if not self.persistence:
            return False
        state = self.persistence.load(task_id)
        if not state:
            return False
        self._current_task = state.task
        self._status = state.agent_status
        return True
