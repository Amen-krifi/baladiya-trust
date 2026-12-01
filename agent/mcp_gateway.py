"""The agent's connection to BaladiyaTreasuryMCP, through the real MCP protocol.

Two transports:
  - "memory" (default): the server runs inside the agent's process and messages go through
    in-memory streams. Same JSON-RPC protocol, no subprocess: works everywhere, including Windows
    with the PostgreSQL checkpointer (psycopg async needs a SelectorEventLoop, which cannot start
    subprocesses on Windows).
  - "stdio": the server runs as a separate process (`python -m mcp_server.baladiya_treasury_mcp`),
    like a remote tool server. Use it on Linux / Docker.
Choose with AGENT_MCP_TRANSPORT = memory | stdio.
"""
import json
import os
import sys
from contextlib import asynccontextmanager

from mcp import Client, StdioServerParameters


class McpToolError(Exception):
    """A tool answered with is_error (unknown id, invalid amount...)."""


class McpGateway:
    def __init__(self, client):
        self.client = client

    @classmethod
    @asynccontextmanager
    async def open(cls, transport: str | None = None):
        transport = (transport or os.getenv("AGENT_MCP_TRANSPORT", "memory")).lower()
        if transport == "stdio":
            target = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.baladiya_treasury_mcp"])
        else:
            from mcp_server.baladiya_treasury_mcp import mcp as target
        async with Client(target) as client:
            yield cls(client)

    async def list_tools(self) -> list[str]:
        return [t.name for t in (await self.client.list_tools()).tools]

    async def call_tool(self, name: str, args: dict) -> dict:
        result = await self.client.call_tool(name, args)
        if result.is_error:
            raise McpToolError(result.content[0].text if result.content else f"{name} failed")
        if result.structured_content is not None:
            return result.structured_content
        return json.loads(result.content[0].text)

    async def read_resource(self, uri: str) -> dict:
        return json.loads((await self.client.read_resource(uri)).contents[0].text)

    async def get_prompt(self, name: str, args: dict) -> str:
        return (await self.client.get_prompt(name, args)).messages[0].content.text
