"""Shared fixtures for the dida365 unit tests.

The unit tests never touch the network. We patch `requests.Session` /
`httpx.AsyncClient` to feed canned MCP responses.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest


def make_mcp_response(payload: dict[str, Any], *, content_type: str = "application/json") -> MagicMock:
    """Build a fake `requests.Response` returning `payload` as JSON-RPC body."""
    resp = MagicMock()
    resp.status_code = 200
    resp.headers = {"Content-Type": content_type}
    resp.text = json.dumps(payload)
    resp.iter_lines = lambda decode_unicode=False: iter([])
    resp.close = lambda: None
    return resp


@pytest.fixture
def initialize_response() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "TickTick MCP Server", "version": "1.26.0"},
        },
    }


@pytest.fixture
def tools_list_response() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 2,
        "result": {
            "tools": [
                {
                    "name": "list_projects",
                    "description": "List all projects of the current user.",
                    "inputSchema": {"properties": {}, "required": []},
                },
                {
                    "name": "create_project",
                    "description": "Create a new project (list).",
                    "inputSchema": {
                        "properties": {
                            "name": {"type": "string"},
                            "color": {
                                "anyOf": [{"type": "string"}, {"type": "null"}],
                                "default": None,
                            },
                        },
                        "required": ["name"],
                    },
                },
                {
                    "name": "get_user_preference",
                    "description": "Get user preferences.",
                    "inputSchema": {"properties": {}, "required": []},
                },
            ]
        },
    }


@pytest.fixture
def tool_call_response_envelope() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps({"result": [{"id": "p1", "name": "Inbox"}]}),
                }
            ],
            "isError": False,
        },
    }


@pytest.fixture
def tool_call_response_bare() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps({"id": "p1", "name": "new project"}),
                }
            ],
            "isError": False,
        },
    }


@pytest.fixture
def tool_call_response_error() -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {
            "content": [{"type": "text", "text": "task not found"}],
            "isError": True,
        },
    }
