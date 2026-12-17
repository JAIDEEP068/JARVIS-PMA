from .tool_registry import ToolRegistry, Tool, PermissionLevel
from . import system_info, filesystem, terminal, app_manager, window_manager, desktop_automation
from integrations.matlab.service import register_matlab_tools
from integrations.blender.service import register_blender_tools
from integrations.antigravity.service import register_antigravity_tools
from integrations.vscode.service import register_vscode_tools
from integrations.claude_code.service import register_claude_code_tools


def build_registry(permission_manager=None):
    from .tool_registry import ToolRegistry, Tool, PermissionLevel, PermissionManager
    pm = permission_manager or PermissionManager()
    reg = ToolRegistry(pm)
    reg.register(Tool("system_info", "Get OS, CPU, RAM, disk, battery, network info", {"type": "object", "properties": {}}, PermissionLevel.READ_ONLY, lambda a: system_info.system_info()))
    reg.register(Tool("list_processes", "List running processes", {"type": "object", "properties": {"limit": {"type": "integer"}}}, PermissionLevel.READ_ONLY, lambda a: {"processes": system_info.list_processes(a.get("limit", 50))}))
    reg.register(Tool("list_dir", "List directory contents", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}, PermissionLevel.READ_ONLY, lambda a: filesystem.list_dir(a["path"])))
    reg.register(Tool("search_files", "Search files by name", {"type": "object", "properties": {"root": {"type": "string"}, "pattern": {"type": "string"}}, "required": ["root", "pattern"]}, PermissionLevel.READ_ONLY, lambda a: filesystem.search_files(a["root"], a["pattern"])))
    reg.register(Tool("read_text", "Read a text file", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}, PermissionLevel.READ_ONLY, lambda a: filesystem.read_text(a["path"])))
    reg.register(Tool("make_dir", "Create a directory", {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}, PermissionLevel.LOW_RISK, lambda a: filesystem.make_dir(a["path"])))
    reg.register(Tool("run_powershell", "Run a PowerShell command", {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}, PermissionLevel.LOW_RISK, lambda a: terminal.run_powershell(a["command"])))
    async def _launch_app(args):
        return await app_manager.launch_app(args.get("name", ""), timeout=args.get("timeout", 10))

    async def _close_app(args):
        return app_manager.close_app(args.get("name", ""), force=args.get("force", False))

    reg.register(Tool("launch_app", "Launch an application", {"type": "object", "properties": {"name": {"type": "string"}, "timeout": {"type": "integer"}}, "required": ["name"]}, PermissionLevel.LOW_RISK, _launch_app))
    reg.register(Tool("close_app", "Close a running application", {"type": "object", "properties": {"name": {"type": "string"}, "force": {"type": "boolean"}}, "required": ["name"]}, PermissionLevel.LOW_RISK, _close_app))
    reg.register(Tool("list_windows", "List visible windows", {"type": "object", "properties": {}}, PermissionLevel.READ_ONLY, lambda a: window_manager.list_windows()))
    reg.register(Tool("get_date_time", "Get current date and time", {"type": "object", "properties": {}}, PermissionLevel.READ_ONLY, lambda a: {"now": __import__("datetime").datetime.now().isoformat()}))
    
    # Register desktop automation tools
    desktop_automation.register_desktop_tools(reg, reg.permission_manager)

    # Register integration tools
    register_matlab_tools(reg, reg.permission_manager)
    register_blender_tools(reg, reg.permission_manager)
    register_antigravity_tools(reg, reg.permission_manager)
    register_vscode_tools(reg, reg.permission_manager)
    register_claude_code_tools(reg, reg.permission_manager)

    return reg
