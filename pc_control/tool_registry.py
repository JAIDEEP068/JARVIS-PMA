import os, json, datetime, asyncio
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, Any

AUDIT_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "pc_audit.log")


class PermissionLevel(Enum):
    READ_ONLY = "read_only"
    LOW_RISK = "low_risk"
    SENSITIVE = "sensitive"
    DESTRUCTIVE = "destructive"


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    permission: PermissionLevel
    func: Callable[[Dict[str, Any]], Dict[str, Any]]


class PermissionManager:
    def __init__(self):
        self.enabled = False
        self.read_only = True
        self.emergency_stop = False
        self.confirm_callback = None

    def set_confirm_callback(self, cb):
        self.confirm_callback = cb

    def is_allowed(self, level, name, args):
        if self.emergency_stop or not self.enabled:
            return False
        if level == PermissionLevel.READ_ONLY:
            return True
        if level == PermissionLevel.LOW_RISK:
            if not self.read_only:
                return True
            return False
        if self.confirm_callback:
            return bool(self.confirm_callback(name, args))
        return False

    def audit(self, name, args, decision, result):
        try:
            os.makedirs(os.path.dirname(AUDIT_LOG), exist_ok=True)
            with open(AUDIT_LOG, "a", encoding="utf-8") as f:
                redacted = {k: ("***" if any(s in k.lower() for s in ["key", "token", "password"]) else v) for k, v in (args or {}).items()}
                f.write(json.dumps({"ts": datetime.datetime.utcnow().isoformat(), "tool": name, "args": redacted, "decision": decision, "result": str(result)[:300]}) + "\n")
        except Exception:
            pass


class ToolRegistry:
    def __init__(self, permission_manager=None):
        self.tools: Dict[str, Tool] = {}
        self.permission_manager = permission_manager or PermissionManager()

    def register(self, tool: Tool):
        self.tools[tool.name] = tool

    def get(self, name):
        return self.tools.get(name)

    def list_schemas(self):
        return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.input_schema}} for t in self.tools.values()]

    def execute(self, name, args, confirm=None):
        t = self.get(name)
        if not t:
            self.permission_manager.audit(name, args, "denied_unknown", None)
            return {"success": False, "error": "Unknown tool"}
        allowed = self.permission_manager.is_allowed(t.permission, name, args)
        if confirm and not allowed and t.permission not in (PermissionLevel.READ_ONLY,):
            allowed = bool(confirm(name, args))
        if not allowed:
            self.permission_manager.audit(name, args, "denied", None)
            return {"success": False, "error": "Permission denied"}
        try:
            if asyncio.iscoroutinefunction(t.func):
                loop = asyncio.new_event_loop()
                try:
                    result = loop.run_until_complete(t.func(args or {}))
                finally:
                    loop.close()
            else:
                result = t.func(args or {})
            self.permission_manager.audit(name, args, "allowed", result)
            return result
        except Exception as e:
            self.permission_manager.audit(name, args, "error", str(e))
            return {"success": False, "error": str(e)}

    async def execute_async(self, name, args, confirm=None):
        t = self.get(name)
        if not t:
            self.permission_manager.audit(name, args, "denied_unknown", None)
            return {"success": False, "error": "Unknown tool"}
        allowed = self.permission_manager.is_allowed(t.permission, name, args)
        if confirm and not allowed and t.permission not in (PermissionLevel.READ_ONLY,):
            allowed = bool(confirm(name, args))
        if not allowed:
            self.permission_manager.audit(name, args, "denied", None)
            return {"success": False, "error": "Permission denied"}
        try:
            if asyncio.iscoroutinefunction(t.func):
                result = await t.func(args or {})
            else:
                result = t.func(args or {})
            self.permission_manager.audit(name, args, "allowed", result)
            return result
        except Exception as e:
            self.permission_manager.audit(name, args, "error", str(e))
            return {"success": False, "error": str(e)}
