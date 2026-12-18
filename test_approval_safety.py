"""Approval safety tests for Stage 7.

Verifies that:
- Production mode (allow_auto_approval=False) NEVER auto-approves SENSITIVE/DESTRUCTIVE
  tools, even when passed a confirm_callback that returns True.
- Automatic approval only happens when explicitly enabled (allow_auto_approval=True).
- Missing/unresponsive approval is rejected (never implied).
- Cancellation and emergency-stop scenarios behave correctly.
"""

import sys
sys.path.insert(0, '.')

import asyncio
import os

from agent.agent_orchestrator import AgentOrchestrator
from agent.types import AgentStatus
from pc_control.tool_registry import ToolRegistry, PermissionLevel, PermissionManager, Tool


class RecordingMockProvider:
    """Plans a single step that calls make_dir (SENSITIVE), selects make_dir,
    and verifies success. Records calls to make_dir."""

    def __init__(self):
        self.make_dir_called = False

    async def chat_complete(self, messages, model, tools=None):
        import json
        last_user = messages[-1]["content"] if messages else ""
        if "OBJECTIVE:" in last_user:
            return ('{"steps": [{"description": "Create directory", "expected_outcome": "Directory created"}]}', [])
        if "STEP DESCRIPTION:" in last_user:
            return ('{"tool_name": "make_dir", "arguments": {"path": "/tmp/approval_safe_test"}, "reasoning": "create"}', [])
        if "EXPECTED OUTCOME:" in last_user and "TOOL RESULT:" in last_user:
            return ('{"verified": true, "reasoning": "ok"}', [])
        return "", []

    async def health(self):
        return True

    async def list_models(self):
        return ["mock-model"]


def make_registry(executed: list):
    pm = PermissionManager()
    pm.enabled = True
    pm.read_only = False
    reg = ToolRegistry(pm)

    async def make_dir(args):
        executed.append(args.get("path"))
        try:
            os.makedirs(args.get("path", "/tmp"), exist_ok=True)
            return {"success": True, "path": args.get("path"), "created": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def write_text(args):
        return {"success": True}

    async def run_powershell(args):
        return {"success": True}

    reg.register(Tool("make_dir", "Create directory",
        {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        PermissionLevel.SENSITIVE, make_dir))
    reg.register(Tool("write_text", "Write text",
        {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}},
        PermissionLevel.LOW_RISK, write_text))
    reg.register(Tool("run_powershell", "Run command",
        {"type": "object", "properties": {"command": {"type": "string"}}},
        PermissionLevel.LOW_RISK, run_powershell))
    return reg


async def test_production_never_auto_approves():
    """allow_auto_approval=False + confirm_callback returning True must NOT auto-approve."""
    print("=== Test: Production mode does NOT auto-approve (even with truthy callback) ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    # allow_auto_approval defaults to False. Pass a confirm_callback that WOULD
    # auto-approve in the old buggy logic. It must be ignored in production.
    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=False, approval_timeout=2.0,
    )
    result = await orch.run_autonomous(
        "Create a directory",
        confirm_callback=lambda name, args: True,  # dumb truthy callback
    )
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: production auto-approved SENSITIVE tool!"
    assert result["status"] == "failed", f"FAIL: expected failed (rejected), got {result['status']}"
    # The step should be marked failed (rejected), not completed.
    assert any(s["status"] == "failed" for s in result["steps"]), "FAIL: step not marked failed"
    print("  PASSED: production rejected SENSITIVE tool despite truthy callback\n")


async def test_test_mode_auto_approves():
    """allow_auto_approval=True (explicit test) DOES auto-decide via callback."""
    print("=== Test: Explicit test mode auto-approves via callback ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=True, approval_timeout=2.0,
    )
    result = await orch.run_autonomous(
        "Create a directory",
        confirm_callback=lambda name, args: True,  # test auto-approve
    )
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 1, "FAIL: test mode should execute make_dir once"
    assert result["status"] == "completed", f"FAIL: expected completed, got {result['status']}"
    print("  PASSED: explicit test mode auto-approved\n")


async def test_test_mode_rejects():
    """allow_auto_approval=True with callback returning False must reject."""
    print("=== Test: Test mode rejection via callback ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=True, approval_timeout=2.0,
    )
    result = await orch.run_autonomous(
        "Create a directory",
        confirm_callback=lambda name, args: False,  # test auto-reject
    )
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: rejected callback should not execute"
    assert result["status"] == "failed"
    print("  PASSED: test mode rejected\n")


async def test_missing_callback_rejects():
    """Production mode with NO callback and no approver must reject (never imply approval)."""
    print("=== Test: Missing callback rejects (no implied approval) ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=False, approval_timeout=2.0,
    )
    # No confirm_callback at all; no UI approver wired -> should reject on timeout.
    result = await orch.run_autonomous("Create a directory")
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: missing callback must not approve!"
    assert result["status"] == "failed"
    print("  PASSED: missing callback rejected\n")


async def test_ui_path_approval_flow():
    """Production UI path: approval request delivered; explicit approve executes; reject does not."""
    print("=== Test: UI approval flow (deliver + approve + reject) ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=False, approval_timeout=10.0,
    )

    pending = {}
    def on_approval(req):
        pending["req"] = req

    orch.on_approval_request = on_approval

    # Run in background; approve after a short delay to simulate user clicking Approve.
    task = asyncio.create_task(orch.run_autonomous("Create a directory"))
    # Wait for the approval request to be delivered
    for _ in range(40):
        if "req" in pending:
            break
        await asyncio.sleep(0.1)
    assert "req" in pending, "FAIL: approval request was never delivered to UI"
    rid = pending["req"]["request_id"]
    # Simulate user clicking Approve
    orch.approve_request(rid, "test approve")
    result = await task
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 1, "FAIL: approved path should execute make_dir"
    assert result["status"] == "completed"
    print("  PASSED: UI approval flow approved and executed\n")


async def test_ui_path_rejection():
    """Production UI path: explicit reject does not execute."""
    print("=== Test: UI rejection path does not execute ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=False, approval_timeout=10.0,
    )
    pending = {}
    orch.on_approval_request = lambda r: pending.__setitem__("req", r)

    task = asyncio.create_task(orch.run_autonomous("Create a directory"))
    for _ in range(40):
        if "req" in pending:
            break
        await asyncio.sleep(0.1)
    assert "req" in pending, "FAIL: approval request was never delivered to UI"
    rid = pending["req"]["request_id"]
    orch.reject_request(rid, "test reject")
    result = await task
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: rejected path should not execute"
    assert result["status"] == "failed"
    print("  PASSED: UI rejection path rejected\n")


async def test_cancellation_during_approval():
    """Cancelling while waiting for approval must reject/not execute."""
    print("=== Test: Cancellation during approval wait ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=False, approval_timeout=30.0,
    )
    orch.on_approval_request = lambda r: None  # pending, never approved

    task = asyncio.create_task(orch.run_autonomous("Create a directory"))
    await asyncio.sleep(1.0)  # let it reach the approval wait
    orch.cancel()
    result = await task
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: cancelled approval must not execute"
    assert result["status"] == "cancelled"
    print("  PASSED: cancellation during approval\n")


async def test_emergency_stop_blocks_sensitive():
    """Emergency stop must block SENSITIVE execution even in test auto-approve mode."""
    print("=== Test: Emergency stop blocks SENSITIVE ===")
    executed = []
    provider = RecordingMockProvider()
    registry = make_registry(executed)
    registry.permission_manager.emergency_stop = True

    orch = AgentOrchestrator(
        provider=provider, model="mock-model", registry=registry,
        allow_auto_approval=True, approval_timeout=2.0,
    )
    result = await orch.run_autonomous(
        "Create a directory",
        confirm_callback=lambda name, args: True,  # would auto-approve
    )
    print(f"  status={result['status']}, make_dir_executed={len(executed) > 0}")
    assert len(executed) == 0, "FAIL: emergency stop must block SENSITIVE execution"
    assert result["status"] == "failed"
    print("  PASSED: emergency stop blocked\n")


async def main():
    await test_production_never_auto_approves()
    await test_test_mode_auto_approves()
    await test_test_mode_rejects()
    await test_missing_callback_rejects()
    await test_ui_path_approval_flow()
    await test_ui_path_rejection()
    await test_cancellation_during_approval()
    await test_emergency_stop_blocks_sensitive()
    print("=" * 60)
    print("ALL APPROVAL SAFETY TESTS PASSED")


asyncio.run(main())
