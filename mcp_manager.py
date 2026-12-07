import json, os, asyncio
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config", "mcp_servers.json")


class MCPServerConfig:
    def __init__(self, name, command, args=None, env=None, enabled=True):
        self.name = name
        self.command = command
        self.args = args or []
        self.env = env or {}
        self.enabled = enabled


class MCPManager:
    def __init__(self):
        self.servers = {}
        self.sessions = {}   # name -> ClientSession
        self.tools = {}      # namespaced name -> (server_name, tool_name)
        self._tasks = {}     # name -> asyncio.Task holding the connection open
        self._stops = {}     # name -> asyncio.Event
        self.load()

    def load(self):
        if os.path.exists(CONFIG):
            try:
                data = json.load(open(CONFIG))
                for s in data.get("servers", []):
                    self.servers[s["name"]] = MCPServerConfig(**s)
            except Exception:
                pass

    def save(self):
        data = {"servers": [{"name": s.name, "command": s.command, "args": s.args, "env": s.env, "enabled": s.enabled} for s in self.servers.values()]}
        os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
        json.dump(data, open(CONFIG, "w"), indent=2)

    async def _run_connection(self, name, ready):
        cfg = self.servers[name]
        params = StdioServerParameters(command=cfg.command, args=cfg.args, env=cfg.env)
        stop = self._stops[name]
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self.sessions[name] = session
                    tools = await session.list_tools()
                    for t in tools.tools:
                        ns = f"mcp_{name}_{t.name}"
                        self.tools[ns] = (name, t.name)
                    ready.set_result({"success": True, "tools": [t.name for t in tools.tools]})
                    await stop.wait()
        except Exception as e:
            if not ready.done():
                ready.set_exception(e)
            raise
        finally:
            self.sessions.pop(name, None)
            for ns in [k for k, v in self.tools.items() if v[0] == name]:
                del self.tools[ns]

    async def connect(self, name):
        if name in self._tasks:
            return {"success": True, "tools": [t for t, (s, _) in [(k, v) for k, v in self.tools.items()] if s == name]}
        loop = asyncio.get_event_loop()
        ready = loop.create_future()
        stop = asyncio.Event()
        self._stops[name] = stop
        task = asyncio.ensure_future(self._run_connection(name, ready))
        self._tasks[name] = task
        try:
            result = await asyncio.wait_for(ready, timeout=15)
            return result
        except Exception as e:
            await self.disconnect(name)
            raise

    async def disconnect(self, name):
        if name in self._stops:
            self._stops[name].set()
        if name in self._tasks:
            task = self._tasks.pop(name)
            try:
                await asyncio.wait_for(task, timeout=10)
            except Exception:
                task.cancel()
        self._stops.pop(name, None)
        self.sessions.pop(name, None)
        for ns in [k for k, v in list(self.tools.items()) if v[0] == name]:
            del self.tools[ns]
        return {"success": True}

    async def call_tool(self, server_name, tool_name, args):
        session = self.sessions.get(server_name)
        if not session:
            return {"success": False, "error": "Server not connected"}
        res = await session.call_tool(tool_name, args)
        return {"success": True, "result": [c.text if hasattr(c, "text") else str(c) for c in (res.content or [])]}
