"""MCP server with the lookup tools for Koillection."""

import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any
from uuid import UUID

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from koillection_mcp.client import KoillectionClient, report_unexpected_errors

VARIABLES = ("KOILLECTION_URL", "KOILLECTION_USERNAME", "KOILLECTION_PASSWORD")

INSTRUCTIONS = """\
Look up what the user has recorded in Koillection, their collection manager. All tools only read.
Items belong to collections, and collections can contain child collections.
To compare many names, read the whole collection once with get_collection instead of calling
search_items for each name. Details such as a disc number are often in the custom fields, which
only get_item returns."""

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)


def create_server(client: KoillectionClient) -> MCPServer:
    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await client.close()

    # Below WARNING, the HTTP library logs requests and, at DEBUG, their headers with the token.
    server = MCPServer(
        "koillection", instructions=INSTRUCTIONS, lifespan=lifespan, log_level="WARNING"
    )

    @server.tool(annotations=READ_ONLY)
    async def list_collections() -> dict[str, Any]:
        """List all collections on every level. parent_id is null for top-level collections."""
        with report_unexpected_errors():
            return {"collections": await client.list_collections()}

    @server.tool(annotations=READ_ONLY)
    async def get_collection(collection_id: UUID) -> dict[str, Any]:
        """Read one collection with its direct child collections and all of its items."""
        with report_unexpected_errors():
            return await client.get_collection(collection_id)

    @server.tool(annotations=READ_ONLY)
    async def search_items(name: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
        """Find items in all collections whose name contains the text.

        Case and accents are ignored. Descriptions and custom fields are not searched.
        """
        with report_unexpected_errors():
            return {"items": await client.search_items(name)}

    @server.tool(annotations=READ_ONLY)
    async def get_item(item_id: UUID) -> dict[str, Any]:
        """Read one item with its description and all of its custom fields."""
        with report_unexpected_errors():
            return await client.get_item(item_id)

    return server


def main() -> None:
    missing = [name for name in VARIABLES if not os.environ.get(name)]
    if missing:
        sys.exit(f"Missing environment variables: {', '.join(missing)}")
    url, username, password = (os.environ[name] for name in VARIABLES)
    if not url.startswith(("http://", "https://")):
        sys.exit(
            "Invalid environment variable: KOILLECTION_URL must start with http:// or https://"
        )
    create_server(KoillectionClient(url, username, password)).run()
