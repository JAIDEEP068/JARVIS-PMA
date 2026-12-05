from .browser_manager import BrowserManager


def register_browser_tools(registry, permission_manager, browser_manager):
    from pc_control.tool_registry import Tool, PermissionLevel

    async def launch(args):
        return await browser_manager.launch()

    async def navigate(args):
        return await browser_manager.navigate(args["url"])

    async def read(args):
        return await browser_manager.read_text(args.get("section"))

    async def status(args):
        return await browser_manager.status()

    async def new_tab(args):
        return await browser_manager.new_tab(args.get("url"))

    async def close_tab(args):
        return await browser_manager.close()

    registry.register(Tool("browser_launch", "Launch Chrome browser", {"type": "object", "properties": {}}, PermissionLevel.LOW_RISK, launch))
    registry.register(Tool("browser_navigate", "Navigate to URL", {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}, PermissionLevel.LOW_RISK, navigate))
    registry.register(Tool("browser_read", "Read current page text", {"type": "object", "properties": {"section": {"type": "string"}}}, PermissionLevel.READ_ONLY, read))
    registry.register(Tool("browser_status", "Browser status", {"type": "object", "properties": {}}, PermissionLevel.READ_ONLY, status))
    async def resume(args):
        return await browser_manager.resume_verification()

    registry.register(Tool("browser_resume", "Resume after manual verification", {"type": "object", "properties": {}}, PermissionLevel.READ_ONLY, resume))
