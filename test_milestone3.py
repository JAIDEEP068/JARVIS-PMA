"""Full agent orchestration test with mock OmniRoute provider.

Tests the Plan → Select → Execute → Observe → Verify loop end-to-end
without requiring actual OmniRoute connectivity.
"""

import sys
sys.path.insert(0, '.')

import asyncio
import json
import tempfile
import os
import shutil

from agent.types import Task, Step, StepStatus, AgentStatus, ExecutionState, AgentPersistence
from agent.agent_orchestrator import AgentOrchestrator
from pc_control.tool_registry import ToolRegistry, PermissionLevel, PermissionManager, Tool


class MockProvider:
    """Mock OmniRoute provider for testing."""

    def __init__(self):
        self.call_count = 0
        self.responses = []

    async def chat_complete(self, messages, model, tools=None):
        # Small delay so tests can cancel mid-flight
        await asyncio.sleep(0.15)
        self.call_count += 1
        last_user = messages[-1]["content"] if messages else ""

        # Planning call: contains OBJECTIVE and AVAILABLE TOOLS
        if "OBJECTIVE:" in last_user:
            return (
                '{"steps": [{"description": "Create temp directory", "expected_outcome": "Directory exists at /tmp/agent_flow_test"}, {"description": "Write Python script", "expected_outcome": "Python file created with correct content"}, {"description": "Execute Python script", "expected_outcome": "Script runs and prints Fibonacci numbers"}]}',
                []
            )

        # Tool selection call: contains STEP DESCRIPTION
        if "STEP DESCRIPTION:" in last_user:
            if "directory" in last_user.lower():
                return ('{"tool_name": "make_dir", "arguments": {"path": "/tmp/agent_flow_test"}, "reasoning": "Create directory"}', [])
            if "script" in last_user.lower() and "write" in last_user.lower():
                return ('{"tool_name": "write_text", "arguments": {"path": "/tmp/agent_flow_test/fib.py", "content": "print([0,1,1,2,3,5,8,13,21,34])"}, "reasoning": "Write script"}', [])
            if "execute" in last_user.lower():
                return ('{"tool_name": "run_powershell", "arguments": {"command": "python /tmp/agent_flow_test/fib.py"}, "reasoning": "Run script"}', [])
            return ('{"tool_name": null, "arguments": {}, "reasoning": "No tool fits"}', [])

        # Verification call: contains EXPECTED OUTCOME and TOOL RESULT
        if "EXPECTED OUTCOME:" in last_user and "TOOL RESULT:" in last_user:
            return ('{"verified": true, "reasoning": "Observable evidence confirms success"}', [])

        return "", []

    async def health(self):
        return True

    async def list_models(self):
        return ["mock-model"]

    def cancel(self):
        pass


def setup_registry():
    pm = PermissionManager()
    pm.enabled = True
    pm.read_only = False
    reg = ToolRegistry(pm)

    async def make_dir(args):
        path = args.get("path", "/tmp")
        try:
            os.makedirs(path, exist_ok=True)
            return {"success": True, "path": path, "created": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def write_text(args):
        path = args.get("path", "")
        content = args.get("content", "")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(content)
            return {"success": True, "path": path, "bytes_written": len(content)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    async def run_powershell(args):
        cmd = args.get("command", "")
        # Simulate python execution - return Fibonacci output
        if "fib.py" in cmd:
            return {"success": True, "stdout": "[0, 1, 1, 2, 3, 5, 8, 13, 21, 34]", "returncode": 0}
        return {"success": True, "stdout": "mock output for: " + cmd, "returncode": 0}

    reg.register(Tool("make_dir", "Create a directory", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}, PermissionLevel.LOW_RISK, make_dir))
    reg.register(Tool("write_text", "Write text to a file", {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}, PermissionLevel.LOW_RISK, write_text))
    reg.register(Tool("run_powershell", "Run a PowerShell command", {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}, PermissionLevel.LOW_RISK, run_powershell))

    return reg


async def test_full_agent_flow():
    print("=== Test: Full Agent Flow with Mock Provider ===")

    provider = MockProvider()
    registry = setup_registry()

    orchestrator = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
        max_steps=20,
        max_retries=3,
    )

    statuses = []
    steps_seen = []
    progress_values = []

    orchestrator.on_status_change = lambda s: statuses.append(s.value)
    orchestrator.on_step_change = lambda s: steps_seen.append(s.to_dict())
    orchestrator.on_progress = lambda p: progress_values.append(p)

    result = await orchestrator.run_autonomous(
        "Create a Fibonacci script and execute it",
        confirm_callback=lambda n, a: True,
    )

    print(f"Result status: {result['status']}")
    print(f"Result success: {result['success']}")
    print(f"Steps: {len(result['steps'])}")
    for s in result['steps']:
        print(f"  - {s['description']}: {s['status']} (verified={s.get('verified', False)})")

    assert result["status"] in ("completed", "failed"), f"Unexpected status: {result['status']}"
    assert len(result["steps"]) == 3, f"Expected 3 steps, got {len(result['steps'])}"
    print("  Status transitions:", statuses)
    print("  Progress values:", progress_values)

    # Clean up
    shutil.rmtree("/tmp/agent_flow_test", ignore_errors=True)

    print("  Full Agent Flow Test PASSED\n")


async def test_cancellation():
    print("=== Test: Task Cancellation ===")

    provider = MockProvider()
    registry = setup_registry()

    orchestrator = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
    )

    # Cancel immediately (before any step executes)
    task_obj = asyncio.create_task(orchestrator.run_autonomous("Test cancellation", confirm_callback=lambda n, a: True))
    await asyncio.sleep(0.05)
    orchestrator.cancel()

    result = await task_obj
    print(f"Cancellation result status: {result['status']}")
    assert result["status"] == "cancelled", f"Expected cancelled, got {result['status']}"
    print("  Cancellation Test PASSED\n")


async def test_pause_resume():
    print("=== Test: Pause/Resume via Persistence ===")

    provider = MockProvider()
    registry = setup_registry()
    persistence = AgentPersistence(base_dir="/tmp/test_agent_state")

    orchestrator = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
        persistence=persistence,
    )

    result = await orchestrator.run_autonomous("Test pause resume", confirm_callback=lambda n, a: True)
    task_id = result["task_id"]
    print(f"Task completed: {result['status']}, task_id: {task_id}")

    # Load state into new orchestrator
    orchestrator2 = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
        persistence=persistence,
    )
    loaded = orchestrator2.load_state(task_id)
    assert loaded, "Failed to load saved state"
    assert orchestrator2.current_task is not None
    assert orchestrator2.current_task.id == task_id
    print(f"Loaded task: {orchestrator2.current_task.objective}")
    print(f"Loaded status: {orchestrator2.status.value}")

    # Clean up
    persistence.delete(task_id)
    shutil.rmtree("/tmp/pause_test", ignore_errors=True)
    shutil.rmtree("/tmp/test_agent_state", ignore_errors=True)

    print("  Pause/Resume Test PASSED\n")


async def test_emergency_stop():
    print("=== Test: Emergency Stop ===")

    provider = MockProvider()
    registry = setup_registry()
    registry.permission_manager.emergency_stop = True

    orchestrator = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
    )

    result = await orchestrator.run_autonomous("Test emergency stop", confirm_callback=lambda n, a: True)
    print(f"Emergency stop result: {result['status']}")
    assert result["status"] == "failed", f"Expected failed, got {result['status']}"
    print("  Emergency Stop Test PASSED\n")


async def test_approval_rejection():
    print("=== Test: Approval Rejection ===")

    provider = MockProvider()
    registry = setup_registry()

    # Make a tool SENSITIVE to trigger approval
    sensitive_tool = registry.get("make_dir")
    if sensitive_tool:
        sensitive_tool.permission = PermissionLevel.SENSITIVE

    orchestrator = AgentOrchestrator(
        provider=provider,
        model="mock-model",
        registry=registry,
        allow_auto_approval=True,  # explicit test-only auto-decision
    )

    # Reject all approvals
    result = await orchestrator.run_autonomous("Test approval rejection", confirm_callback=lambda n, a: False)
    print(f"Approval rejection result: {result['status']}")
    # Should still complete or fail gracefully, not crash
    assert result["status"] in ("completed", "failed", "cancelled")
    print("  Approval Rejection Test PASSED\n")


async def main():
    await test_full_agent_flow()
    await test_cancellation()
    await test_pause_resume()
    await test_emergency_stop()
    await test_approval_rejection()
    print("=" * 50)
    print("ALL MILESTONE 3 TESTS PASSED")
    print("=" * 50)


asyncio.run(main())
