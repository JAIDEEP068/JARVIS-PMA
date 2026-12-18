"""Execution Manager for Stage 7 autonomous agent.

Executes tool steps sequentially via ToolRegistry, captures results and
errors, tracks execution status, supports cancellation and timeouts.
Fully async - does not block the calling event loop or UI.
"""

import asyncio
import logging
from typing import Optional, Dict, Any, Callable, Awaitable

from agent.types import Task, Step, StepStatus, AgentStatus
from pc_control.tool_registry import ToolRegistry, PermissionLevel

logger = logging.getLogger("jarvis.agent.execution")


class ExecutionManager:
    """Executes agent task steps sequentially through the ToolRegistry."""

    def __init__(
        self,
        registry: ToolRegistry,
        default_timeout: float = 60.0,
        max_steps: int = 20,
        max_retries: int = 3,
    ):
        self.registry = registry
        self.default_timeout = default_timeout
        self.max_steps = max_steps
        self.max_retries = max_retries
        self._cancel_event = asyncio.Event()

    def cancel(self) -> None:
        """Request cancellation of the current execution."""
        self._cancel_event.set()

    def reset_cancel(self) -> None:
        """Clear the cancellation flag (for new executions)."""
        self._cancel_event.clear()

    def is_cancelled(self) -> bool:
        """Check if cancellation has been requested."""
        return self._cancel_event.is_set()

    async def execute_step(
        self,
        step: Step,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    ) -> Dict[str, Any]:
        """Execute a single step through the ToolRegistry.

        Respects permission checks, timeouts, and cancellation.

        Returns:
            The tool result dict (contains 'success', 'error', etc.)
        """
        if self.is_cancelled():
            step.status = StepStatus.SKIPPED
            step.error = "Execution cancelled"
            return {"success": False, "error": "Execution cancelled", "cancelled": True}

        # Check emergency stop
        pm = self.registry.permission_manager
        if pm.emergency_stop:
            step.status = StepStatus.SKIPPED
            step.error = "Emergency stop active"
            return {"success": False, "error": "Emergency stop active", "emergency_stop": True}

        step.status = StepStatus.IN_PROGRESS
        step.retry_count = 0

        tool = self.registry.get(step.tool_name or "")
        if not tool:
            step.status = StepStatus.FAILED
            step.error = f"Unknown tool: {step.tool_name}"
            return {"success": False, "error": f"Unknown tool: {step.tool_name}"}

        # Execute with timeout
        try:
            result = await asyncio.wait_for(
                self.registry.execute_async(
                    step.tool_name,
                    step.tool_args,
                    confirm=confirm_callback,
                ),
                timeout=self.default_timeout,
            )
        except asyncio.CancelledError:
            step.status = StepStatus.SKIPPED
            step.error = "Execution cancelled"
            return {"success": False, "error": "Execution cancelled", "cancelled": True}
        except asyncio.TimeoutError:
            step.status = StepStatus.FAILED
            step.error = f"Step timed out after {self.default_timeout}s"
            logger.error("Step %s timed out", step.id)
            return {"success": False, "error": step.error, "timeout": True}
        except Exception as e:
            step.status = StepStatus.FAILED
            step.error = str(e)
            logger.error("Step %s failed: %s", step.id, e)
            return {"success": False, "error": str(e)}

        # Update step based on result
        if result.get("success"):
            step.status = StepStatus.COMPLETED
            step.result = result
            step.error = None
        else:
            step.status = StepStatus.FAILED
            step.error = result.get("error", "Unknown error")
            step.result = result

        return result

    async def execute_task(
        self,
        task: Task,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
        progress_callback: Optional[Callable[[Task], None]] = None,
    ) -> Task:
        """Execute all pending steps of a task sequentially.

        Stops on cancellation, emergency stop, or when all steps are done.
        Updates task.status and step statuses in place.

        Args:
            task: The task to execute.
            confirm_callback: Optional callback for permission approvals.
            progress_callback: Optional callback called after each step.

        Returns:
            The updated task.
        """
        self.reset_cancel()
        task.status = AgentStatus.EXECUTING
        task.updated_at = __import__("time").time()

        if progress_callback:
            progress_callback(task)

        while task.current_step_index < len(task.steps):
            # Check cancellation before each step
            if self.is_cancelled():
                task.status = AgentStatus.CANCELLED
                task.updated_at = __import__("time").time()
                if progress_callback:
                    progress_callback(task)
                return task

            # Check emergency stop
            if self.registry.permission_manager.emergency_stop:
                task.status = AgentStatus.FAILED
                task.error = "Emergency stop active"
                task.updated_at = __import__("time").time()
                if progress_callback:
                    progress_callback(task)
                return task

            step = task.current_step()
            if step is None:
                break

            # Skip already completed steps
            if step.status == StepStatus.COMPLETED:
                task.current_step_index += 1
                if progress_callback:
                    progress_callback(task)
                continue

            # Skip failed steps that have exhausted retries
            if step.status == StepStatus.FAILED and step.retry_count >= step.max_retries:
                task.current_step_index += 1
                if progress_callback:
                    progress_callback(task)
                continue

            # Execute the step
            result = await self.execute_step(step, confirm_callback)

            # Check if cancellation happened during execution
            if self.is_cancelled():
                task.status = AgentStatus.CANCELLED
                task.updated_at = __import__("time").time()
                if progress_callback:
                    progress_callback(task)
                return task

            # Move to next step
            task.current_step_index += 1
            task.updated_at = __import__("time").time()

            if progress_callback:
                progress_callback(task)

        # Determine final task status
        if self.is_cancelled():
            task.status = AgentStatus.CANCELLED
        elif any(s.status == StepStatus.FAILED for s in task.steps):
            task.status = AgentStatus.FAILED
        elif all(s.status == StepStatus.COMPLETED or s.status == StepStatus.SKIPPED for s in task.steps):
            task.status = AgentStatus.COMPLETED
        else:
            task.status = AgentStatus.FAILED

        task.updated_at = __import__("time").time()

        if progress_callback:
            progress_callback(task)

        return task

    async def execute_step_with_retries(
        self,
        step: Step,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
        should_retry: Optional[Callable[[Dict[str, Any], str], bool]] = None,
    ) -> Dict[str, Any]:
        """Execute a step with bounded retries.

        should_retry(result, error) returns True if the step should be retried.
        Non-idempotent actions should return False to avoid blind repetition.

        Returns the final result dict.
        """
        last_result = {"success": False, "error": "Not executed"}

        while step.retry_count < step.max_retries:
            if self.is_cancelled():
                step.status = StepStatus.SKIPPED
                step.error = "Execution cancelled"
                return {"success": False, "error": "Execution cancelled", "cancelled": True}

            result = await self.execute_step(step, confirm_callback)
            last_result = result

            if result.get("success"):
                return result

            # Check if we should retry
            if should_retry and not should_retry(result, step.error or ""):
                logger.info("Step %s not retryable (non-idempotent or permanent failure)", step.id)
                return result

            step.retry_count += 1
            if step.retry_count < step.max_retries:
                step.status = StepStatus.PENDING  # Reset for retry
                logger.info("Retrying step %s (attempt %d/%d)", step.id, step.retry_count + 1, step.max_retries)
                await asyncio.sleep(1.0)  # Brief backoff between retries

        return last_result
