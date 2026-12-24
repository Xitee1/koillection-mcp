"""Test the tools through an MCP client against the simulated Koillection server."""

import sys
from collections.abc import AsyncIterator
from typing import Any

import pytest
from conftest import (
    DISC,
    ITEM,
    ITEMS,
    MUSIC,
    PASSWORD,
    UNKNOWN,
    USERNAME,
    FakeKoillection,
    datum,
)
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

from koillection_mcp.client import KoillectionClient
from koillection_mcp.server import create_server, main

pytestmark = pytest.mark.anyio

FIELD_TYPES = [
    "text",
    "textarea",
    "markdown",
    "country",
    "date",
    "rating",
    "number",
    "price",
    "link",
    "list",
    "choice-list",
    "checkbox",
    "image",
    "sign",
    "file",
    "video",
    "section",
    "blank-line",
]
TOOLS = {"list_collections", "get_collection", "search_items", "get_item"}


@pytest.fixture
async def client(koillection: FakeKoillection) -> AsyncIterator[Client]:
    server = create_server(KoillectionClient(koillection.url, USERNAME, PASSWORD))
    async with Client(server, raise_exceptions=True) as client:
        yield client


async def call(client: Client, tool: str, **arguments: Any) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    return result.structured_content


async def call_error(client: Client, tool: str, **arguments: Any) -> str:
    result = await client.call_tool(tool, arguments)
    assert result.is_error
    return result.content[0].text


async def test_login_once(client: Client, koillection: FakeKoillection) -> None:
    await call(client, "list_collections")
    await call(client, "list_collections")
    assert koillection.logins == 1


async def test_login_again_after_expired_token(
    client: Client, koillection: FakeKoillection
) -> None:
    await call(client, "list_collections")
    koillection.expire_token()
    assert len((await call(client, "list_collections"))["collections"]) == 2
    assert koillection.logins == 2


async def test_only_login_uses_post(client: Client, koillection: FakeKoillection) -> None:
    await call(client, "list_collections")
    await call(client, "get_collection", collection_id=DISC)
    await call(client, "search_items", name="sample")
    await call(client, "get_item", item_id=ITEM)
    posts = [path for method, path in koillection.requests if method != "GET"]
    assert posts == ["/api/authentication_token"]


async def test_list_collections(client: Client) -> None:
    assert await call(client, "list_collections") == {
        "collections": [
            {"id": MUSIC, "title": "Music", "parent_id": None},
            {"id": DISC, "title": "Blu-ray 7", "parent_id": MUSIC},
        ]
    }


async def test_collection_with_children(client: Client) -> None:
    assert await call(client, "get_collection", collection_id=MUSIC) == {
        "id": MUSIC,
        "title": "Music",
        "parent_id": None,
        "children": [{"id": DISC, "title": "Blu-ray 7", "parent_id": MUSIC}],
        "items": [],
    }


async def test_collection_with_items_on_several_pages(client: Client) -> None:
    collection = await call(client, "get_collection", collection_id=DISC)
    assert [item["id"] for item in collection["items"]] == [item["id"] for item in ITEMS]


async def test_incomplete_list(client: Client, koillection: FakeKoillection) -> None:
    koillection.missing_entries = 1
    error = await call_error(client, "search_items", name="sample")
    assert "received 65 of 66 entries" in error


async def test_search_ignores_case_and_accents(client: Client) -> None:
    assert await call(client, "search_items", name="BEYONCE") == {
        "items": [
            {
                "id": ITEM,
                "name": "Beyoncé Live",
                "quantity": 1,
                "collection_id": DISC,
                "collection_title": "Blu-ray 7",
            }
        ]
    }


async def test_search_reads_all_pages(client: Client) -> None:
    items = (await call(client, "search_items", name="video 64"))["items"]
    assert [item["name"] for item in items] == ["Sample Video 64"]


async def test_search_without_match(client: Client) -> None:
    assert await call(client, "search_items", name="missing") == {"items": []}


async def test_item_with_custom_fields(client: Client) -> None:
    item = await call(client, "get_item", item_id=ITEM)
    assert item["name"] == "Beyoncé Live"
    assert item["collection_title"] == "Blu-ray 7"
    assert [(field["label"], field["value"]) for field in item["fields"]] == [
        ("Disc", "BD-007"),
        ("Genres", ["House", "Trance"]),
        ("Cover", "uploads/cover.png"),
        ("Price", "9.99"),
        ("Booklet", "uploads/a1.pdf"),
        ("Note", "Sample"),
    ]
    assert item["fields"][3]["currency"] == "EUR"
    assert item["fields"][4]["original_filename"] == "booklet.pdf"


async def test_item_without_description(client: Client, koillection: FakeKoillection) -> None:
    # Items have a description since Koillection 1.9.0.
    item = {name: value for name, value in ITEMS[0].items() if name != "description"}
    koillection.objects[f"/api/items/{ITEM}"] = item
    assert (await call(client, "get_item", item_id=ITEM))["description"] is None


async def test_every_field_type_with_and_without_value(
    client: Client, koillection: FakeKoillection
) -> None:
    fields = [
        (datum(1, "text", "text", value="Sample"), "Sample"),
        (datum(2, "textarea", "textarea", value="Line 1\nLine 2"), "Line 1\nLine 2"),
        (datum(3, "markdown", "markdown", value="**Sample**"), "**Sample**"),
        (datum(4, "country", "country", value="DE"), "DE"),
        (datum(5, "date", "date", value="2026-01-31"), "2026-01-31"),
        (datum(6, "rating", "rating", value="10"), "10"),
        (datum(7, "number", "number", value="-1.5"), "-1.5"),
        (datum(8, "price", "price", value="9.99", currency="EUR"), "9.99"),
        (datum(9, "link", "link", value="https://example.com/a"), "https://example.com/a"),
        (datum(10, "list", "list", value='["House", "Trance"]'), ["House", "Trance"]),
        (datum(11, "choice-list", "choice-list", value='["House"]'), ["House"]),
        (datum(12, "checkbox", "checkbox", value="0"), "0"),
        (datum(13, "image", "image", image="uploads/a.png"), "uploads/a.png"),
        (datum(14, "sign", "sign", image="uploads/b.png"), "uploads/b.png"),
        (datum(15, "file", "file", file="uploads/c.pdf"), "uploads/c.pdf"),
        (datum(16, "video", "video", video="uploads/d.mp4"), "uploads/d.mp4"),
        (datum(17, "section", "section"), None),
        (datum(18, "blank-line", None), None),
        # Koillection before 1.5.12 did not validate lists.
        (datum(19, "list", "invalid list", value="House, Trance"), "House, Trance"),
        *((datum(None, type_, "empty"), None) for type_ in FIELD_TYPES),
    ]
    koillection.lists[f"/api/items/{ITEM}/data"] = [entry for entry, _ in fields]
    item = await call(client, "get_item", item_id=ITEM)
    assert [field["value"] for field in item["fields"]] == [value for _, value in fields]


@pytest.mark.parametrize(
    ("tool", "arguments", "path"),
    [
        ("list_collections", {}, "/api/collections"),
        ("get_collection", {"collection_id": DISC}, f"/api/collections/{DISC}/items"),
        ("search_items", {"name": "sample"}, "/api/items"),
        ("get_item", {"item_id": ITEM}, f"/api/items/{ITEM}/data"),
    ],
)
async def test_unexpected_data(
    client: Client,
    koillection: FakeKoillection,
    tool: str,
    arguments: dict[str, Any],
    path: str,
) -> None:
    field = {"list_collections": "title", "get_item": "label"}.get(tool, "name")
    entry = koillection.lists[path][0]
    koillection.lists[path] = [{key: value for key, value in entry.items() if key != field}]
    assert await call_error(client, tool, **arguments) == (
        f"Error executing tool {tool}: Unexpected error: KeyError at {path}, field '{field}'."
    )


async def test_unexpected_error_hides_content(client: Client, koillection: FakeKoillection) -> None:
    # The parent must be a reference, not a list.
    entry = {"id": DISC, "title": "Private Title", "parent": ["Private Title"]}
    koillection.lists["/api/collections"] = [entry]
    error = await call_error(client, "list_collections")
    assert "AttributeError at /api/collections, field 'parent'" in error
    assert "Private Title" not in error
    assert PASSWORD not in error
    assert koillection.valid_token not in error


async def test_response_with_wrong_structure(client: Client, koillection: FakeKoillection) -> None:
    koillection.objects[f"/api/items/{ITEM}"] = ["Private Title"]
    error = await call_error(client, "get_item", item_id=ITEM)
    assert f"ValueError at /api/items/{ITEM}." in error
    assert "Private Title" not in error


async def test_unknown_ids(client: Client) -> None:
    error = await call_error(client, "get_collection", collection_id=UNKNOWN)
    assert f"Unknown collection ID: {UNKNOWN}" in error
    error = await call_error(client, "get_item", item_id=UNKNOWN)
    assert f"Unknown item ID: {UNKNOWN}" in error


async def test_wrong_login(koillection: FakeKoillection) -> None:
    server = create_server(KoillectionClient(koillection.url, USERNAME, "wrong-password"))
    async with Client(server) as client:
        error = await call_error(client, "list_collections")
    assert "Login failed" in error
    assert "wrong-password" not in error


async def test_unreachable_server() -> None:
    # Port 9 (discard) is not in use on the loopback interface.
    server = create_server(KoillectionClient("http://127.0.0.1:9", USERNAME, PASSWORD))
    async with Client(server) as client:
        error = await call_error(client, "list_collections")
    assert "Server unreachable" in error


async def test_stdio(koillection: FakeKoillection) -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-c", "from koillection_mcp.server import main; main()"],
        env={
            "KOILLECTION_URL": koillection.url,
            "KOILLECTION_USERNAME": USERNAME,
            "KOILLECTION_PASSWORD": PASSWORD,
        },
    )
    async with Client(stdio_client(parameters)) as client:
        tools = (await client.list_tools()).tools
        assert {tool.name for tool in tools} == TOOLS
        assert all(tool.annotations.read_only_hint for tool in tools)
        assert len((await call(client, "list_collections"))["collections"]) == 2


def test_missing_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("KOILLECTION_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("KOILLECTION_USERNAME", USERNAME)
    monkeypatch.delenv("KOILLECTION_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="Missing environment variables: KOILLECTION_PASSWORD"):
        main()
