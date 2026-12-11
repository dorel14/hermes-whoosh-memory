"""Serveur MCP stdio minimal pour les tests : un outil caption(image, question)."""

try:
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:
    from mcp.server.fastmcp import FastMCP as Server

app = Server("caption-test")

@app.tool()
def caption(image: str, question: str = "") -> str:
    """Describe an image."""
    return '{"caption": "test %d %s", "tags": ["ok"]}' % (len(image), question)

if __name__ == "__main__":
    app.run()
