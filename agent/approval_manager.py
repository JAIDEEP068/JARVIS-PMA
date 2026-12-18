"""Human Approval Manager for Stage 7 autonomous agent.

Coordinates with the existing PermissionManager - it does NOT duplicate
or bypass its permission logic. PermissionManager remains the single
authority for all access control decisions.

The ApprovalManager adds an agent-specific approval workflow:
- Before SENSITIVE/DESTRUCTIVE tools, requests approval via confirm_callback
- Tracks pending approval requests
- Integrates with UI for approve/reject decisions
"""

import logging
import uuid
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, Callable, List
from enum import Enum

from pc_control.tool_registry import PermissionLevel

logger = logging.getLogger("jarvis.agent.approval")


class ApprovalStatus(Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass
class ApprovalRequest:
    """A pending approval request for a sensitive tool call."""
    id: str
    tool_name: str
    args: Dict[str, Any]
    permission_level: PermissionLevel
    reason: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: float = field(default_factory=__import__("time").time)
    decided_at: Optional[float] = None
    decision_reason: Optional[str] = None


class ApprovalManager:
    """Manages human approval for agent tool executions.

    Delegates all permission authority to PermissionManager. This manager
    only coordinates the approval request/response lifecycle.
    """

    def __init__(self, permission_manager, confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None):
        self.permission_manager = permission_manager
        self.confirm_callback = confirm_callback
        self._pending_requests: Dict[str, ApprovalRequest] = {}
        self._decision_event = __import__("asyncio").Event()

    def requires_approval(self, tool) -> bool:
        """Check if a tool requires human approval based on PermissionManager logic."""
        if not tool:
            return True
        return tool.permission in (PermissionLevel.SENSITIVE, PermissionLevel.DESTRUCTIVE)

    def is_allowed(self, tool, args: Dict[str, Any]) -> bool:
        """Check if a tool execution is allowed by PermissionManager.

        This is the single authority - PermissionManager decides.
        """
        if not tool:
            return False
        return self.permission_manager.is_allowed(tool.permission, tool.name, args)

    def request_approval(
        self,
        tool_name: str,
        args: Dict[str, Any],
        permission_level: PermissionLevel,
        reason: str,
    ) -> str:
        """Create a new approval request and return its ID.

        The request is stored as PENDING. The UI can display it and
        call approve() or reject() when the user responds.
        """
        req_id = f"approval_{uuid.uuid4().hex[:12]}"
        req = ApprovalRequest(
            id=req_id,
            tool_name=tool_name,
            args=args,
            permission_level=permission_level,
            reason=reason,
        )
        self._pending_requests[req_id] = req
        logger.info("Approval request created: %s for tool %s", req_id, tool_name)
        return req_id

    def approve(self, request_id: str, reason: Optional[str] = None) -> bool:
        """Approve a pending approval request."""
        req = self._pending_requests.get(request_id)
        if not req:
            logger.warning("Approval request not found: %s", request_id)
            return False
        if req.status != ApprovalStatus.PENDING:
            logger.warning("Approval request already decided: %s (%s)", request_id, req.status)
            return False
        req.status = ApprovalStatus.APPROVED
        req.decided_at = __import__("time").time()
        req.decision_reason = reason or "Approved by user"
        logger.info("Approval request %s approved", request_id)
        return True

    def reject(self, request_id: str, reason: Optional[str] = None) -> bool:
        """Reject a pending approval request."""
        req = self._pending_requests.get(request_id)
        if not req:
            logger.warning("Approval request not found: %s", request_id)
            return False
        if req.status != ApprovalStatus.PENDING:
            logger.warning("Approval request already decided: %s (%s)", request_id, req.status)
            return False
        req.status = ApprovalStatus.REJECTED
        req.decided_at = __import__("time").time()
        req.decision_reason = reason or "Rejected by user"
        logger.info("Approval request %s rejected", request_id)
        return True

    def get_pending(self) -> List[ApprovalRequest]:
        """Get all pending approval requests."""
        return [r for r in self._pending_requests.values() if r.status == ApprovalStatus.PENDING]

    def get_request(self, request_id: str) -> Optional[ApprovalRequest]:
        """Get a specific approval request by ID."""
        return self._pending_requests.get(request_id)

    def execute_with_approval(
        self,
        tool_name: str,
        args: Dict[str, Any],
        registry,
        confirm_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    ) -> Dict[str, Any]:
        """Execute a tool through PermissionManager with approval handling.

        This is the main entry point. It:
        1. Checks PermissionManager.is_allowed (single authority)
        2. If not allowed and tool is SENSITIVE/DESTRUCTIVE, creates approval request
        3. If confirm_callback is available, calls it synchronously for immediate decision
        4. Executes via registry.execute_async if approved

        Returns the tool result dict.
        """
        tool = registry.get(tool_name)
        if not tool:
            return {"success": False, "error": f"Unknown tool: {tool_name}"}

        cb = confirm_callback or self.confirm_callback

        # PermissionManager is the single authority. If it allows, execute directly.
        if self.permission_manager.is_allowed(tool.permission, tool_name, args):
            import asyncio
            return asyncio.run(registry.execute_async(tool_name, args, confirm=None))

        # Not allowed by PermissionManager. For SENSITIVE/DESTRUCTIVE we require
        # explicit human confirmation. We NEVER mutate permission state to force
        # execution; instead we pass the user's decision through PermissionManager's
        # own confirm hook so the manager remains the authority for this call.
        if tool.permission in (PermissionLevel.SENSITIVE, PermissionLevel.DESTRUCTIVE):
            if cb:
                try:
                    allowed = bool(cb(tool_name, args))
                except Exception as e:
                    logger.error("Confirm callback error: %s", e)
                    allowed = False
                if allowed:
                    # Execute using the user's decision as the confirm callback.
                    # No permission state is mutated; PermissionManager still gates.
                    import asyncio
                    return asyncio.run(
                        registry.execute_async(tool_name, args, confirm=lambda _n, _a, _d=allowed: _d)
                    )
                return {"success": False, "error": "Permission denied by user"}
            # No callback: create a pending approval request for the UI.
            req_id = self.request_approval(
                tool_name=tool_name,
                args=args,
                permission_level=tool.permission,
                reason=f"Agent requests to execute {tool_name}",
            )
            return {
                "success": False,
                "error": "Approval required",
                "approval_required": True,
                "approval_request_id": req_id,
                "tool_name": tool_name,
                "args": args,
            }

        # Other non-allowed permission levels: deny without a callback.
        return {"success": False, "error": "Permission denied"}
