"""Smoke test: real OmniRoute chat completion WITH tool calling (no mocks).
Confirms the provider returns tool_calls and a model can select/use a tool."""
import sys, json, asyncio
sys.path.insert(0, '.')

from security.credential_manager import CredentialManager
from models.omniroute_provider import OmniRouteProvider
from pc_control.tool_registry import ToolRegistry, PermissionManager, Tool


async def main():
    key = CredentialManager().get_api_key()
    provider = OmniRouteProvider("http://127.0.0.1:20128", api_key=key)

    # Build a tiny registry with a real tool to test tool-calling end to end
    pm = PermissionManager()
    pm.enabled = True
    pm.read_only = False
    reg = ToolRegistry(pm)

    async def add_numbers(args):
        return {"success": True, "result": args.get("a", 0) + args.get("b", 0)}

    reg.register(Tool("add_numbers", "Add two numbers",
        {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}}, "required": ["a", "b"]},
        __import__("pc_control.tool_registry", fromlist=["PermissionLevel"]).PermissionLevel.LOW_RISK, add_numbers))

    tools = reg.list_schemas()
    print("Tools:", json.dumps(tools, indent=2)[:500])

    # Try a few models
    models = ["auto/best-chat", "auto/best-coding", "auto/pro-chat"]
    for m in models:
        try:
            content, tool_calls = await provider.chat_complete(
                messages=[{"role": "user", "content": "What is 157 + 243? Use the add_numbers tool with a=157 and b=243, then tell me the sum."}],
                model=m,
                tools=tools,
            )
            print(f"\n=== model={m} ===")
            print("content:", (content or "")[:300])
            print("tool_calls:", json.dumps(tool_calls, indent=2)[:800] if tool_calls else None)
            if tool_calls:
                print("  -> provider returned tool_calls (tool calling works)")
            else:
                print("  -> no tool_calls (model may not support tool calling here)")
        except Exception as e:
            print(f"\n=== model={m} ERROR: {e} ===")


asyncio.run(main())
