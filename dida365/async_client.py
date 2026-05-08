"""Asynchronous high-level dida365 client.

Mirror of `Client` using `httpx.AsyncClient`. The public method shape is
identical; static type hints for tool methods live in `async_client.pyi`.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from types import MappingProxyType
from typing import Any

from ._async_transport import PROTOCOL_VERSION, AsyncMCPTransport
from .client import _resolve_token, _summarize_content, _unwrap_content
from .exceptions import MCPProtocolError, ToolError

logger = logging.getLogger("dida365")

DEFAULT_URL = "https://mcp.dida365.com"


class AsyncClient:
    """Async client for the dida365 MCP server. See `Client` for parameter docs.

    The handshake and `tools/list` happen on first use (or via
    `await client.connect()`); construction itself does not perform IO.
    Use as `async with dida365.AsyncClient() as c: ...`.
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
    ) -> None:
        from . import __version__

        self._transport = AsyncMCPTransport(
            url,
            _resolve_token(token),
            timeout=timeout,
            max_retries=max_retries,
        )
        self._client_name = client_name
        self._client_version = client_version or __version__
        self._initialized = False
        self._tools: dict[str, dict[str, Any]] = {}

    async def connect(self) -> None:
        """Run the MCP handshake and load the tool catalogue."""
        if self._initialized:
            return
        await self._ensure_initialized()
        result = await self._transport.request("tools/list") or {}
        self._tools = {t["name"]: t for t in result.get("tools", [])}
        logger.debug("loaded %d MCP tools (async)", len(self._tools))

    async def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        await self._transport.request(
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
        await self._transport.notify("notifications/initialized")
        self._initialized = True

    async def list_tools(self, *, refresh: bool = False) -> Mapping[str, dict[str, Any]]:
        if refresh or not self._tools:
            await self.connect()
        return MappingProxyType(self._tools)

    async def tool_schema(self, name: str) -> dict[str, Any]:
        await self._ensure_loaded()
        if name not in self._tools:
            raise KeyError(name)
        return self._tools[name].get("inputSchema", {})

    async def call_tool(self, tool: str, /, **arguments: Any) -> Any:
        await self._ensure_loaded()
        result = await self._transport.request(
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

    async def _ensure_loaded(self) -> None:
        if not self._tools:
            await self.connect()

    async def close(self) -> None:
        await self._transport.close()

    async def __aenter__(self) -> AsyncClient:
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.close()

    def __repr__(self) -> str:
        return f"AsyncClient(url={self._transport.url!r})"

    # ---- dynamic dispatch ----

    def __getattr__(self, name: str) -> Callable[..., Awaitable[Any]]:
        if name.startswith("_"):
            raise AttributeError(name)
        tools = self.__dict__.get("_tools") or {}
        if name not in tools:
            raise AttributeError(
                f"{name!r} is not a known dida365 MCP tool "
                f"(call `await client.connect()` first if you haven't)"
            )

        async def _bound(**kwargs: Any) -> Any:
            return await self.call_tool(name, **kwargs)

        _bound.__name__ = name
        _bound.__doc__ = tools[name].get("description", "")
        self.__dict__[name] = _bound
        return _bound

    def __dir__(self) -> list[str]:
        return list(super().__dir__()) + list(self._tools)
