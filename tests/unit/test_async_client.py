"""Asynchronous client smoke tests with httpx mocked transport."""

from __future__ import annotations

import json

import httpx
import pytest

import dida365


def _route_handler(initialize, tools, tool_call_response):

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body.get("method")
        if method == "initialize":
            return httpx.Response(200, json=initialize, headers={"Content-Type": "application/json"})
        if method == "notifications/initialized":
            return httpx.Response(202, content=b"", headers={"Content-Type": "application/json"})
        if method == "tools/list":
            return httpx.Response(200, json=tools, headers={"Content-Type": "application/json"})
        if method == "tools/call":
            return httpx.Response(200, json=tool_call_response, headers={"Content-Type": "application/json"})
        return httpx.Response(500, json={"error": "unexpected"})

    return handler


@pytest.mark.asyncio
async def test_async_client_call_tool(monkeypatch, initialize_response, tools_list_response, tool_call_response_bare):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    transport = httpx.MockTransport(_route_handler(initialize_response, tools_list_response, tool_call_response_bare))

    # Patch httpx.AsyncClient construction to use our MockTransport.
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs.setdefault("transport", transport)
        return real(*args, **kwargs)

    monkeypatch.setattr("dida365._async_transport.httpx.AsyncClient", factory)

    async with dida365.AsyncClient() as c:
        out = await c.create_project(name="hi")
        assert out == {"id": "p1", "name": "new project"}


@pytest.mark.asyncio
async def test_async_client_repr_masks_token(monkeypatch, initialize_response, tools_list_response, tool_call_response_bare):
    monkeypatch.setenv("DIDA365_TOKEN", "secret-token-xxxxxxxx")
    transport = httpx.MockTransport(_route_handler(initialize_response, tools_list_response, tool_call_response_bare))
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs.setdefault("transport", transport)
        return real(*args, **kwargs)

    monkeypatch.setattr("dida365._async_transport.httpx.AsyncClient", factory)

    c = dida365.AsyncClient()
    text = repr(c) + repr(c._transport)
    assert "secret-token-xxxxxxxx" not in text
    await c.close()
