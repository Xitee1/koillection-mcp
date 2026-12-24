"""Read-only client for the Koillection REST API.

The login is the only POST request. Everything else goes through `_get`.
"""

import json
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any
from uuid import UUID

import httpx2
from mcp.server.mcpserver.exceptions import ToolError

LOGIN_PATH = "/api/authentication_token"

# Fields of these types have no value. Their upload path is in the named property.
UPLOAD_PROPERTIES = {"image": "image", "sign": "image", "file": "file", "video": "video"}
JSON_TYPES = {"list", "choice-list"}

# The request and field that the current tool call reads, for unexpected errors.
_position: ContextVar[str] = ContextVar("position")


class KoillectionError(ToolError):
    """An error whose message is shown to the MCP client."""


class _Entry(dict[str, Any]):
    """A JSON object from a response that notes each field before it is read."""

    def __init__(self, data: dict[str, Any], path: str) -> None:
        super().__init__(data)
        self._path = path

    def __getitem__(self, name: str) -> Any:
        _position.set(f"{self._path}, field '{name}'")
        return super().__getitem__(name)


@contextmanager
def report_unexpected_errors() -> Iterator[None]:
    """Report where an unexpected error occurred, but never its text, which can contain data."""
    _position.set("start, before the first request")
    try:
        yield
    except ToolError:
        raise
    except Exception as error:
        raise KoillectionError(
            f"Unexpected error: {type(error).__name__} at {_position.get()}."
        ) from error


class KoillectionClient:
    def __init__(self, url: str, username: str, password: str) -> None:
        self._username = username
        self._password = password
        self._token: str | None = None
        self._http = httpx2.AsyncClient(
            base_url=url, headers={"Accept": "application/ld+json"}, timeout=30
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def list_collections(self) -> list[dict[str, Any]]:
        return [_collection(entry) for entry in await self._get_all("/api/collections")]

    async def get_collection(self, collection_id: UUID) -> dict[str, Any]:
        path = f"/api/collections/{collection_id}"
        collection = await self._get(path, not_found=f"Unknown collection ID: {collection_id}")
        children = await self._get_all(f"{path}/children")
        items = await self._get_all(f"{path}/items")
        return {
            **_collection(collection),
            "children": [_collection(entry) for entry in children],
            "items": [_item(entry) for entry in items],
        }

    async def search_items(self, name: str) -> list[dict[str, Any]]:
        # Koillection 1.9.1 has no search parameter in its API, so the filter runs here.
        wanted = _normalize(name)
        entries = await self._get_all("/api/items")
        items = [_item(entry) for entry in entries if wanted in _normalize(entry["name"])]
        if not items:
            return []
        titles = {entry["id"]: entry["title"] for entry in await self.list_collections()}
        return [{**item, "collection_title": titles.get(item["collection_id"])} for item in items]

    async def get_item(self, item_id: UUID) -> dict[str, Any]:
        path = f"/api/items/{item_id}"
        item = await self._get(path, not_found=f"Unknown item ID: {item_id}")
        collection = await self._get(f"{path}/collection")
        fields = await self._get_all(f"{path}/data")
        # The API sorts by ID. The position is the order shown in Koillection.
        fields.sort(key=lambda entry: (entry["position"] is None, entry["position"]))
        return {
            **_item(item),
            "collection_title": collection["title"],
            # Items have a description since Koillection 1.9.0.
            "description": item.get("description"),
            "scraped_from_url": item["scrapedFromUrl"],
            "created_at": item["createdAt"],
            "updated_at": item["updatedAt"],
            "fields": [_field(entry) for entry in fields],
        }

    async def _get_all(self, path: str) -> list[_Entry]:
        """Read every page of a list. The API fixes the page size at 30 entries."""
        entries: list[_Entry] = []
        page = 1
        while True:
            data = await self._get(path, params={"page": page})
            entries += [_Entry(entry, path) for entry in data["member"]]
            # A list with a single page has no view.
            if "view" not in data or "next" not in data["view"]:
                break
            page += 1
        if len(entries) != data["totalItems"]:
            raise KoillectionError(
                f"Incomplete list from {path}: received {len(entries)} of {data['totalItems']} "
                "entries. The data may have changed while reading, try again."
            )
        return entries

    async def _get(
        self, path: str, params: dict[str, Any] | None = None, not_found: str | None = None
    ) -> _Entry:
        if self._token is None:
            await self._login()
        response = await self._send("GET", path, params=params, headers=self._authorization())
        if response.status_code == 401:
            # The token has expired.
            await self._login()
            response = await self._send("GET", path, params=params, headers=self._authorization())
        if response.status_code == 404 and not_found:
            raise KoillectionError(not_found)
        return _parse(response, path)

    async def _login(self) -> None:
        credentials = {"username": self._username, "password": self._password}
        response = await self._send("POST", LOGIN_PATH, json=credentials)
        if response.status_code == 401:
            raise KoillectionError(
                "Login failed: check KOILLECTION_USERNAME and KOILLECTION_PASSWORD."
            )
        self._token = _parse(response, LOGIN_PATH)["token"]

    def _authorization(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx2.Response:
        _position.set(path)
        try:
            return await self._http.request(method, path, **kwargs)
        except httpx2.RequestError as error:
            raise KoillectionError(
                f"Server unreachable: check KOILLECTION_URL ({type(error).__name__}: {error})."
            ) from error


def _parse(response: httpx2.Response, path: str) -> _Entry:
    if response.status_code != 200:
        raise KoillectionError(
            f"Unexpected response from {path}: check KOILLECTION_URL (HTTP {response.status_code})."
        )
    try:
        data = response.json()
    except ValueError as error:
        raise KoillectionError(
            f"Unexpected response from {path}: check KOILLECTION_URL (not JSON)."
        ) from error
    return _Entry(data, path)


def _normalize(text: str) -> str:
    """Ignore case and accents, like the search in Koillection."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(char for char in decomposed if unicodedata.category(char) != "Mn")


def _list(value: str) -> Any:
    """Decode a list. Koillection before 1.5.12 did not validate it, so it can be plain text."""
    try:
        return json.loads(value)
    except ValueError:
        return value


def _id(iri: str | None) -> str | None:
    """Return the ID from a reference such as `/api/collections/<id>`."""
    return iri.rsplit("/", 1)[-1] if iri else None


def _collection(entry: _Entry) -> dict[str, Any]:
    return {"id": entry["id"], "title": entry["title"], "parent_id": _id(entry["parent"])}


def _item(entry: _Entry) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "name": entry["name"],
        "quantity": entry["quantity"],
        "collection_id": _id(entry["collection"]),
    }


def _field(entry: _Entry) -> dict[str, Any]:
    value = entry["value"]
    if entry["type"] in UPLOAD_PROPERTIES:
        value = entry[UPLOAD_PROPERTIES[entry["type"]]]
    elif entry["type"] in JSON_TYPES and value:
        value = _list(value)
    return {
        "label": entry["label"],
        "type": entry["type"],
        "value": value,
        "currency": entry["currency"],
        "original_filename": entry["originalFilename"],
    }
