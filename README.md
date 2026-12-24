# koillection-mcp

A small MCP server that lets AI assistants look up what is recorded in
[Koillection](https://github.com/benjaminjonard/koillection), a self-hosted collection manager.

It only reads. The login is the only POST request, everything else is GET, and no tool can change
data. Koillection itself stores the day on which an account was last active, also for API requests.

## Tools

| Tool | Returns |
| --- | --- |
| `list_collections` | All collections on every level |
| `get_collection` | One collection with its direct child collections and all of its items |
| `search_items` | Items from all collections whose name contains the text, ignoring case and accents |
| `get_item` | One item with its description and all of its custom fields |

Lists are always complete. The Koillection API returns 30 entries per page, and the server reads
every page. The API of Koillection 1.9.1 has no search, so `search_items` reads all items and
filters them itself.

The server was checked against the source code of Koillection 1.6.0 to 1.9.1. Items have a
description since 1.9.0. With older versions, `get_item` returns `null` for it.

An unexpected error names its type, the request path and the field, but no recorded data.

## Configuration

The configuration comes only from environment variables:

| Variable | Value |
| --- | --- |
| `KOILLECTION_URL` | Address of Koillection, for example `https://koillection.example.com` |
| `KOILLECTION_USERNAME` | Username, not the email address |
| `KOILLECTION_PASSWORD` | Password |

Koillection only returns the data of the account that logs in.

Create a file that only its owner can read, then fill it in with an editor:

```sh
install -m 600 /dev/null ~/.config/koillection-mcp.env
```

```sh
KOILLECTION_URL='https://koillection.example.com'
KOILLECTION_USERNAME='username'
KOILLECTION_PASSWORD='password'
```

Keep the single quotes. Without them, characters such as `$` and `#` in a password are interpreted.

## Start

The server needs [uv](https://docs.astral.sh/uv/) and communicates over stdio. In the project folder:

```sh
uv run --env-file ~/.config/koillection-mcp.env koillection-mcp
```

Example entry for an MCP client, with absolute paths:

```json
{
  "mcpServers": {
    "koillection": {
      "command": "uv",
      "args": [
        "run",
        "--directory",
        "/path/to/koillection-mcp",
        "--env-file",
        "/home/user/.config/koillection-mcp.env",
        "koillection-mcp"
      ]
    }
  }
}
```

## Development

```sh
uv run pytest
uv run ruff check
uv run ruff format --check
```

The tests use a simulated Koillection server with sample data.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
