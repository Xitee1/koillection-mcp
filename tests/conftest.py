"""A simulated Koillection server with sample data.

Paths, page size, response format and status codes follow Koillection 1.9.1. A test can replace
single responses, for example with those of an older version.
"""

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

USERNAME = "sample-user"
PASSWORD = "sample-password"
PAGE_SIZE = 30

MUSIC = "00000000-0000-7000-8000-000000000001"
DISC = "00000000-0000-7000-8000-000000000002"
ITEM = "00000000-0000-7000-8000-000000000100"
UNKNOWN = "00000000-0000-7000-8000-00000000ffff"


def collection(id_: str, title: str, parent: str | None) -> dict[str, Any]:
    return {"id": id_, "title": title, "parent": parent and f"/api/collections/{parent}"}


def item(number: int, name: str) -> dict[str, Any]:
    return {
        "id": f"00000000-0000-7000-8000-{number:012d}",
        "name": name,
        "quantity": 1,
        "description": None,
        "collection": f"/api/collections/{DISC}",
        "scrapedFromUrl": None,
        "createdAt": "2026-01-01T12:00:00+00:00",
        "updatedAt": None,
    }


def datum(position: int | None, type_: str, label: str, **values: Any) -> dict[str, Any]:
    empty = dict.fromkeys(("value", "currency", "image", "file", "video", "originalFilename"), None)
    return {"position": position, "type": type_, "label": label, **empty, **values}


COLLECTIONS = [collection(MUSIC, "Music", None), collection(DISC, "Blu-ray 7", MUSIC)]
ITEMS = [item(100, "Beyoncé Live"), *(item(100 + n, f"Sample Video {n}") for n in range(1, 65))]
DATA = [
    datum(3, "image", "Cover", image="uploads/cover.png"),
    datum(1, "text", "Disc", value="BD-007"),
    datum(None, "text", "Note", value="Sample"),
    datum(2, "list", "Genres", value='["House", "Trance"]'),
    datum(4, "price", "Price", value="9.99", currency="EUR"),
    datum(5, "file", "Booklet", file="uploads/a1.pdf", originalFilename="booklet.pdf"),
]

LISTS = {
    "/api/collections": COLLECTIONS,
    f"/api/collections/{MUSIC}/children": COLLECTIONS[1:],
    f"/api/collections/{MUSIC}/items": [],
    f"/api/collections/{DISC}/children": [],
    f"/api/collections/{DISC}/items": ITEMS,
    "/api/items": ITEMS,
    f"/api/items/{ITEM}/data": DATA,
}
OBJECTS = {
    **{f"/api/collections/{entry['id']}": entry for entry in COLLECTIONS},
    f"/api/items/{ITEM}": ITEMS[0],
    f"/api/items/{ITEM}/collection": COLLECTIONS[1],
}


class FakeKoillection(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.logins = 0
        self.valid_token: str | None = None
        self.missing_entries = 0
        self.lists = dict(LISTS)
        self.objects = dict(OBJECTS)
        self.requests: list[tuple[str, str]] = []

    def expire_token(self) -> None:
        self.valid_token = None


class Handler(BaseHTTPRequestHandler):
    server: FakeKoillection

    def do_POST(self) -> None:
        self.server.requests.append(("POST", self.path))
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path != "/api/authentication_token":
            self._reply(405, {})
        elif body != {"username": USERNAME, "password": PASSWORD}:
            self._reply(401, {"code": 401, "message": "Invalid credentials."})
        else:
            self.server.logins += 1
            self.server.valid_token = f"sample-token-{self.server.logins}"
            self._reply(200, {"token": self.server.valid_token})

    def do_GET(self) -> None:
        self.server.requests.append(("GET", self.path))
        url = urlsplit(self.path)
        if self.headers["Authorization"] != f"Bearer {self.server.valid_token}":
            self._reply(401, {"code": 401, "message": "Expired JWT Token"})
        elif url.path in self.server.lists:
            page = int(parse_qs(url.query).get("page", ["1"])[0])
            self._reply(200, self._page(url.path, self.server.lists[url.path], page))
        elif url.path in self.server.objects:
            self._reply(200, self.server.objects[url.path])
        else:
            self._reply(404, {"status": 404, "detail": "Not Found"})

    def _page(self, path: str, entries: list[dict[str, Any]], page: int) -> dict[str, Any]:
        end = page * PAGE_SIZE
        total = len(entries) + self.server.missing_entries
        data = {"totalItems": total, "member": entries[end - PAGE_SIZE : end]}
        if len(entries) > PAGE_SIZE:
            data["view"] = {"@id": f"{path}?page={page}"}
            if end < len(entries):
                data["view"]["next"] = f"{path}?page={page + 1}"
        return data

    def _reply(self, status: int, data: dict[str, Any]) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/ld+json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def koillection() -> Iterator[FakeKoillection]:
    with FakeKoillection() as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()
