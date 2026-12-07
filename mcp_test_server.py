from mcp.server.mcpserver import MCPServer

mcp = MCPServer("jarvis-test-server")

@mcp.tool()
def get_test_status() -> str:
    return "MCP_SERVER_CONNECTED_SUCCESSFULLY"

@mcp.tool()
def add_numbers(a: float, b: float) -> float:
    return a + b

if __name__ == "__main__":
    mcp.run(transport="stdio")
