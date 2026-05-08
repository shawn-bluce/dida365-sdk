"""Python client for the dida365 (TickTick) MCP server.

Wraps the tools exposed by https://mcp.dida365.com so they can be called
as plain Python methods. Each MCP tool is reachable on `Client` /
`AsyncClient` under its original name, e.g. `client.create_task(task={...})`.
"""

from __future__ import annotations

from importlib import metadata as _metadata

from . import types
from .async_client import AsyncClient
from .client import Client
from .exceptions import (
    AuthenticationError,
    DidaError,
    MCPProtocolError,
    ToolError,
)

try:
    __version__ = _metadata.version("dida365")
except _metadata.PackageNotFoundError:  # not installed (e.g. running from source tree)
    __version__ = "0.1.0"

__all__ = [
    "AsyncClient",
    "AuthenticationError",
    "Client",
    "DidaError",
    "MCPProtocolError",
    "ToolError",
    "__version__",
    "types",
]
