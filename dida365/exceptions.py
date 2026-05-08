from __future__ import annotations

from typing import Any


class DidaError(Exception):
    """Base exception for the dida365 client."""


class MCPProtocolError(DidaError):
    """Network failure, HTTP error, or JSON-RPC error from the MCP server."""

    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class AuthenticationError(MCPProtocolError):
    """The MCP server rejected the bearer token (HTTP 401 or 403)."""


class ToolError(DidaError):
    """A tool call returned isError=true."""

    def __init__(
        self,
        tool: str,
        message: str,
        *,
        payload: Any = None,
    ) -> None:
        super().__init__(f"{tool}: {message}")
        self.tool = tool
        self.payload = payload
