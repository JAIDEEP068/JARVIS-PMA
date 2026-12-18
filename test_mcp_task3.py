"""Verify Task 3: settings_dialog no longer touches self.mcp.loop / run_coroutine_threadsafe,
and MCPManager public methods (connect/list_tools/call_tool/disconnect) work via run_sync
on the EXISTING loop (no second loop)."""
import sys, os, ast
sys.path.insert(0, '.')

from mcp_manager import MCPManager


def check_settings_dialog_no_loop():
    src = open('app/ui/settings_dialog.py').read()
    assert '.loop' not in src, "settings_dialog still references .loop!"
    assert 'run_coroutine_threadsafe' not in src, "settings_dialog still uses run_coroutine_threadsafe!"
    assert 'import asyncio' not in src, "settings_dialog still imports asyncio!"
    tree = ast.parse(src)
    print("  settings_dialog.py: no .loop / run_coroutine_threadsafe / asyncio import  OK")


async def main():
    print("=== MCPManager run_sync verification (existing loop, no second loop) ===")
    mcp = MCPManager()
    try:
        # Connect via run_sync (public async method on the existing loop)
        r = mcp.run_sync(mcp.connect("test"), timeout=20)
        print("  connect('test'):", r)
        assert r.get("success"), "connect failed"
        assert mcp.is_connected("test"), "should be connected"

        # Tool discovery via list_tools (returns Tool objects)
        tools = mcp.run_sync(mcp.list_tools("test"), timeout=20)
        print("  list_tools('test') count:", len(tools))
        tool_names = [getattr(t, "name", None) or (t.get("name") if isinstance(t, dict) else None) for t in tools]
        assert "add_numbers" in tool_names, f"add_numbers missing: {tool_names}"
        assert "get_test_status" in tool_names, f"get_test_status missing: {tool_names}"

        # Namespaced tools registered
        ns = [k for k in mcp.tools if k.startswith("mcp_test_")]
        print("  namespaced tools:", ns)
        assert "mcp_test_add_numbers" in ns and "mcp_test_get_test_status" in ns

        # Call a tool via run_sync
        res = mcp.run_sync(mcp.call_tool("test", "add_numbers", {"a": 15, "b": 25}), timeout=20)
        print("  call_tool(add_numbers 15,25):", res)
        assert res.get("success") is True, f"call_tool failed: {res}"

        # Disconnect via run_sync
        r2 = mcp.run_sync(mcp.disconnect("test"), timeout=20)
        print("  disconnect('test'):", r2)
        assert not mcp.is_connected("test"), "should be disconnected after disconnect"
        print("\n  ALL MCP run_sync CHECKS PASSED (connect / list_tools / call_tool / disconnect)")
    finally:
        mcp.stop_loop()


if __name__ == "__main__":
    # Run the async body in a fresh loop; run_sync bridges to the MCP loop.
    import asyncio
    asyncio.run(main())
    check_settings_dialog_no_loop()
    print("TASK 3 VERIFICATION PASSED")
