"""Synchronous high-level dida365 client.

Each tool exposed by the MCP server is reachable as a method on `Client`
with the same name and the same keyword-argument shape as in the MCP
schema. Static type hints for those methods live in `client.pyi` and are
generated from the server-advertised JSON Schemas.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ._transport import PROTOCOL_VERSION, MCPTransport
from .exceptions import DidaError, MCPProtocolError, ToolError

logger = logging.getLogger("dida365")

DEFAULT_URL = "https://mcp.dida365.com"


def _read_dotenv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _resolve_token(explicit: str | None) -> str:
    if explicit:
        return explicit
    # Process env: only the namespaced name. Generic names like `TOKEN` or
    # `DIDA_TOKEN` collide too easily with credentials of other tools.
    v = os.environ.get("DIDA365_TOKEN")
    if v:
        return v
    # Local .env: project-scoped, so we tolerate the broader `TOKEN` name
    # for backward compatibility with the original setup.
    cwd_env = _read_dotenv(Path.cwd() / ".env")
    for key in ("DIDA365_TOKEN", "TOKEN"):
        if key in cwd_env:
            return cwd_env[key]
    raise DidaError(
        "no token found; pass token=... or set DIDA365_TOKEN in the "
        "environment or in ./.env (TOKEN is also accepted in .env)"
    )


class Client:
    """Client for the dida365 MCP server.

    Parameters
    ----------
    token:
        Bearer token from dida365 (settings → API token). If omitted, the
        client looks for `DIDA365_TOKEN` in the environment, then for
        `DIDA365_TOKEN` or `TOKEN` in `./.env`.
    url:
        MCP endpoint, defaults to `https://mcp.dida365.com`.
    timeout:
        Per-request timeout in seconds. Pass a `(connect, read)` tuple to
        configure independently.
    max_retries:
        Number of automatic retries for transient failures (5xx, 429,
        connection errors). Uses exponential backoff and honors
        `Retry-After`.

    The MCP handshake and `tools/list` happen during construction. After
    that, every advertised tool name is callable as a method on the client
    with the same name; e.g. `client.create_task(task={...})`.

    The instance is a context manager — `with Client() as c: ...` closes
    the underlying HTTP session on exit.
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        url: str = DEFAULT_URL,
        timeout: float | tuple[float, float] = 30.0,
        max_retries: int = 3,
        client_name: str = "dida365-py",
        client_version: str | None = None,
    ):
        from . import __version__

        self._transport = MCPTransport(
            url,
            _resolve_token(token),
            timeout=timeout,
            max_retries=max_retries,
        )
        self._client_name = client_name
        self._client_version = client_version or __version__
        self._initialized = False
        self._tools: dict[str, dict[str, Any]] = {}
        # Eager handshake + tool-catalogue fetch. Attribute access is then
        # a pure dict lookup — pickle/copy/hasattr/IDE probes never hit
        # the network.
        self._refresh_tools()

    # ---- protocol plumbing ----

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        self._transport.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {
                    "name": self._client_name,
                    "version": self._client_version,
                },
            },
        )
        self._transport.notify("notifications/initialized")
        self._initialized = True

    def _refresh_tools(self) -> None:
        self._ensure_initialized()
        result = self._transport.request("tools/list") or {}
        self._tools = {t["name"]: t for t in result.get("tools", [])}
        logger.debug("loaded %d MCP tools", len(self._tools))

    # ---- public API ----

    def list_tools(self, *, refresh: bool = False) -> Mapping[str, dict[str, Any]]:
        """Return the tool catalog as a read-only mapping `name → schema dict`."""
        if refresh:
            self._refresh_tools()
        return MappingProxyType(self._tools)

    def tool_schema(self, name: str) -> dict[str, Any]:
        """Return the JSON schema dida365 advertises for a given tool."""
        if name not in self._tools:
            raise KeyError(name)
        return self._tools[name].get("inputSchema", {})

    def call_tool(self, tool: str, /, **arguments: Any) -> Any:
        """Invoke an MCP tool by name and return its parsed payload.

        - The tool's `content[0].text` JSON is parsed and returned.
        - Single-key envelopes (`{"result": ...}` / `{"results": ...}`)
          are stripped so callers see consistent shapes.
        - When the tool reports `isError`, a `ToolError` is raised.
        """
        self._ensure_initialized()
        result = self._transport.request(
            "tools/call",
            {"name": tool, "arguments": arguments},
        )
        if not isinstance(result, dict):
            raise MCPProtocolError(
                f"server returned no usable result for tools/call {tool!r}: {result!r}"
            )
        if result.get("isError"):
            raise ToolError(tool, _summarize_content(result), payload=result)
        return _unwrap_content(result)

    def close(self) -> None:
        """Close the underlying HTTP session. Idempotent."""
        self._transport.close()

    def __enter__(self) -> Client:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"Client(url={self._transport.url!r})"

    # ---- dynamic dispatch ----

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name.startswith("_"):
            raise AttributeError(name)
        tools = self.__dict__.get("_tools") or {}
        if name not in tools:
            raise AttributeError(f"{name!r} is not a known dida365 MCP tool")

        def _bound(**kwargs: Any) -> Any:
            return self.call_tool(name, **kwargs)

        _bound.__name__ = name
        _bound.__doc__ = tools[name].get("description", "")
        self.__dict__[name] = _bound
        return _bound

    def __dir__(self) -> list[str]:
        return list(super().__dir__()) + list(self._tools)


# ---- response unwrapping (shared with AsyncClient) ----


def _unwrap_content(result: dict[str, Any]) -> Any:
    structured = result.get("structuredContent")
    if isinstance(structured, (dict, list)):
        return _unwrap_envelope(structured)
    content = result.get("content") or []
    if len(content) == 1 and content[0].get("type") == "text":
        text = content[0].get("text", "")
        try:
            data = json.loads(text)
        except (ValueError, TypeError):
            return text
        return _unwrap_envelope(data)
    return content


def _unwrap_envelope(data: Any) -> Any:
    """Strip a single-key `{result: ...}` / `{results: ...}` envelope.

    The dida365 server returns mixed shapes — some tools wrap their payload
    in `{"result": ...}`, some return the bare object, search uses
    `results`, and batch ops return multi-key dicts that should NOT be
    unwrapped. We only flatten when the dict has exactly one such key.
    """
    if isinstance(data, dict) and len(data) == 1:
        for key in ("result", "results"):
            if key in data:
                return data[key]
    return data


def _summarize_content(result: dict[str, Any]) -> str:
    parts: list[str] = []
    for block in result.get("content") or []:
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "\n".join(parts) or "tool reported an error"
