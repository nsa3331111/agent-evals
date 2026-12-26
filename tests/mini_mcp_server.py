"""A two-tool MCP server for testing MCPTarget over real stdio."""

import json

from mcp.server.mcpserver import MCPServer

mcp = MCPServer("mini")


@mcp.tool()
def trial_balance(company: str) -> str:
    """Returns a tiny trial balance as JSON."""
    if company != "Demo Co":
        raise ValueError(f"unknown company {company}")
    return json.dumps({"company": company, "debits": 1500, "credits": 1500, "ties_out": True})


@mcp.tool()
def echo(text: str) -> str:
    """Echoes text."""
    return text


if __name__ == "__main__":
    mcp.run()
