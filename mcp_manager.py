import json, os, asyncio, threading, time, logging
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
        self.sessions = {}    # name -> ClientSession (owned by MCP loop)
        self.tools = {}       # namespaced name -> (server_name, tool_name)
        self.tool_schemas = {}  # namespaced name -> input schema
        self._tasks = {}      # name -> asyncio.Task holding the connection open
        self._stops = {}      # name -> asyncio.Event (owned by MCP loop)
        self._loop = None     # Dedicated MCP event loop
        self._loop_thread = None
        self._start_loop()
        self.load()

    def _start_loop(self):
        self._ready = threading.Event()
        self._loop_thread = threading.Thread(target=self._run_loop, daemon=True)
        self._loop_thread.start()
        self._ready.wait(timeout=5)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        self._loop.run_forever()

    def stop_loop(self):
        if self._loop:
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._loop_thread:
            self._loop_thread.join(timeout=5)

    @property
    def loop(self):
        return self._loop

    def run_sync(self, coro, timeout: float = 30.0):
        """Run an awaitable on the EXISTING dedicated MCP loop from a synchronous
        (e.g., Qt GUI) thread and return its result. Uses the manager's own loop;
        does not create a second event loop. Suitable for calling the public async
        methods (connect/disconnect/list_tools/call_tool) from non-async code."""
        if self._loop is None:
            raise RuntimeError("MCP event loop is not running")
        cf = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return cf.result(timeout=timeout)

    # ------------------------------------------------------------------
    # Public async API — safe to call from any event loop.
    # Each method submits its work to the dedicated MCP loop and awaits
    # the result without blocking the caller's loop.
    # ------------------------------------------------------------------

    async def connect(self, name):
        logger = logging.getLogger("jarvis")
        logger.info("mcp connect start: %s", name)
        if name in self._tasks:
            logger.info("mcp already connected: %s", name)
            return {"success": True, "tools": [t for t, (s, _) in [(k, v) for k, v in self.tools.items()] if s == name]}

        cf = asyncio.run_coroutine_threadsafe(self._start_connection(name), self._loop)
        return await asyncio.wrap_future(cf)

    async def disconnect(self, name):
        logger = logging.getLogger("jarvis")
        logger.info("mcp disconnect: %s", name)
        if name in self._stops:
            self._loop.call_soon_threadsafe(self._stops[name].set)
        cf = asyncio.run_coroutine_threadsafe(self._finish_disconnect(name), self._loop)
        return await asyncio.wrap_future(cf)

    async def call_tool(self, server_name, tool_name, args):
        logger = logging.getLogger("jarvis")
        import jsonschema
        session = self.sessions.get(server_name)
        if not session:
            return {"success": False, "error": "Server not connected"}
        ns = f"mcp_{server_name}_{tool_name}"
        schema = self.tool_schemas.get(ns, {})
        try:
            jsonschema.validate(instance=args or {}, schema=schema)
        except jsonschema.ValidationError as e:
            logger.warning("mcp validation failed %s/%s: %s", server_name, tool_name, e.message)
            return {"success": False, "error": f"Validation error: {e.message}"}
        except Exception as e:
            logger.warning("mcp validation error %s/%s: %s", server_name, tool_name, e)
            return {"success": False, "error": f"Validation error: {e}"}
        cf = asyncio.run_coroutine_threadsafe(
            self._call_tool_async(server_name, tool_name, args), self._loop
        )
        return await asyncio.wrap_future(cf)

    async def list_tools(self, name):
        cf = asyncio.run_coroutine_threadsafe(self._list_tools_async(name), self._loop)
        return await asyncio.wrap_future(cf)

    def is_connected(self, name):
        return name in self.sessions

    # ------------------------------------------------------------------
    # Internal coroutines — all run on the dedicated MCP loop.
    # ------------------------------------------------------------------

    async def _start_connection(self, name):
        cfg = self.servers[name]
        params = StdioServerParameters(command=cfg.command, args=cfg.args, env=cfg.env)
        loop = asyncio.get_event_loop()
        ready = loop.create_future()
        stop = asyncio.Event()
        self._stops[name] = stop

        async def _run():
            try:
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        self.sessions[name] = session
                        tools = await session.list_tools()
                        for t in tools.tools:
                            ns = f"mcp_{name}_{t.name}"
                            self.tools[ns] = (name, t.name)
                            self.tool_schemas[ns] = getattr(t, "input_schema", None) or {}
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
                for ns in [k for k in list(self.tool_schemas) if k.startswith(f"mcp_{name}_")]:
                    del self.tool_schemas[ns]
                self._tasks.pop(name, None)
                self._stops.pop(name, None)

        task = asyncio.ensure_future(_run())
        self._tasks[name] = task
        return await ready

    async def _finish_disconnect(self, name):
        if name in self._tasks:
            task = self._tasks.pop(name, None)
            if task:
                try:
                    await asyncio.wait_for(task, timeout=10)
                except Exception:
                    task.cancel()
        self._stops.pop(name, None)
        self.sessions.pop(name, None)
        for ns in [k for k, v in list(self.tools.items()) if v[0] == name]:
            del self.tools[ns]
        for ns in [k for k in list(self.tool_schemas) if k.startswith(f"mcp_{name}_")]:
            del self.tool_schemas[ns]
        return {"success": True}

    async def _call_tool_async(self, server_name, tool_name, args):
        session = self.sessions.get(server_name)
        if not session:
            return {"success": False, "error": "Server not connected"}
        res = await session.call_tool(tool_name, args)
        return {"success": True, "result": [c.text if hasattr(c, "text") else str(c) for c in (res.content or [])]}

    async def _list_tools_async(self, name):
        session = self.sessions.get(name)
        if not session:
            return []
        tools = await session.list_tools()
        return tools.tools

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
