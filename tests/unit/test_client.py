"""End-to-end tests for the synchronous Client with a mocked HTTP session."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock

import pytest

import dida365
from dida365.exceptions import (
    AuthenticationError,
    MCPProtocolError,
    ToolError,
)


def make_resp(payload: dict[str, Any] | None, *, status: int = 200, ctype: str = "application/json", text: str | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    resp.headers = {"Content-Type": ctype}
    resp.text = text if text is not None else (json.dumps(payload) if payload is not None else "")
    resp.iter_lines = lambda decode_unicode=False: iter([])
    resp.close = lambda: None
    return resp


def post_sequence(*responses):
    """Return a side_effect that yields responses in order, raising if exhausted."""
    it = iter(responses)

    def _post(url, **kwargs):
        try:
            return next(it)
        except StopIteration:
            raise AssertionError(f"unexpected extra POST to {url}")

    return _post


@pytest.fixture
def fake_session(monkeypatch, initialize_response, tools_list_response):
    sess = MagicMock()
    sess.headers = {}

    sess.post.side_effect = post_sequence(
        make_resp(initialize_response),  # initialize
        make_resp(None, text=""),         # notifications/initialized -> 200/empty
        make_resp(tools_list_response),   # tools/list
    )
    monkeypatch.setattr("dida365._transport.MCPTransport._build_session", lambda *_: sess)
    return sess


def test_eager_init_loads_tools(fake_session, monkeypatch):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    tools = client.list_tools()
    assert set(tools) == {"list_projects", "create_project", "get_user_preference"}
    # Mapping is read-only.
    with pytest.raises(TypeError):
        tools["x"] = {}  # type: ignore[index]


def test_attribute_access_does_not_hit_network(fake_session, monkeypatch):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    posts_before = fake_session.post.call_count
    # All these should be pure cache lookups.
    assert hasattr(client, "list_projects")
    assert "list_projects" in dir(client)
    assert not hasattr(client, "definitely_not_a_tool")
    assert fake_session.post.call_count == posts_before


def test_pickle_protocol_does_not_explode(fake_session, monkeypatch):
    """`copy.copy` and `getattr(obj, '__reduce_ex__', None)` shouldn't trigger I/O."""
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    posts_before = fake_session.post.call_count
    # These are typical attribute probes done by stdlib introspection.
    assert getattr(client, "__reduce_ex__", None) is not None
    assert getattr(client, "_does_not_exist_", "default") == "default"
    assert fake_session.post.call_count == posts_before


def test_call_tool_unwraps_envelope(fake_session, monkeypatch, tool_call_response_envelope):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    fake_session.post.side_effect = post_sequence(make_resp(tool_call_response_envelope))
    out = client.list_projects()
    assert out == [{"id": "p1", "name": "Inbox"}]


def test_call_tool_dynamic_method(fake_session, monkeypatch, tool_call_response_bare):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    fake_session.post.side_effect = post_sequence(make_resp(tool_call_response_bare))
    out = client.create_project(name="hello")
    assert out == {"id": "p1", "name": "new project"}
    # The arguments envelope is what the server received.
    sent_body = json.loads(fake_session.post.call_args.kwargs["data"])
    assert sent_body["method"] == "tools/call"
    assert sent_body["params"] == {"name": "create_project", "arguments": {"name": "hello"}}


def test_create_project_does_not_collide_with_call_tool_signature(fake_session, monkeypatch, tool_call_response_bare):
    """Regression: `name` kwarg used to clash with `call_tool(self, name, ...)`."""
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    fake_session.post.side_effect = post_sequence(make_resp(tool_call_response_bare))
    client.call_tool("create_project", name="x")  # must not raise TypeError


def test_tool_error_raised(fake_session, monkeypatch, tool_call_response_error):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    fake_session.post.side_effect = post_sequence(make_resp(tool_call_response_error))
    with pytest.raises(ToolError) as ei:
        client.call_tool("get_task_by_id", task_id="x")
    assert ei.value.tool == "get_task_by_id"
    assert "task not found" in str(ei.value)


def test_authentication_error_on_401(monkeypatch, initialize_response):
    sess = MagicMock()
    sess.headers = {}
    sess.post.side_effect = post_sequence(make_resp(None, status=401, text="invalid token"))
    monkeypatch.setattr("dida365._transport.MCPTransport._build_session", lambda *_: sess)
    monkeypatch.setenv("DIDA365_TOKEN", "bad")
    with pytest.raises(AuthenticationError) as ei:
        dida365.Client()
    assert ei.value.code == 401


def test_protocol_error_on_5xx(monkeypatch):
    sess = MagicMock()
    sess.headers = {}
    sess.post.side_effect = post_sequence(make_resp(None, status=500, text="boom"))
    monkeypatch.setattr("dida365._transport.MCPTransport._build_session", lambda *_: sess)
    monkeypatch.setenv("DIDA365_TOKEN", "bad")
    with pytest.raises(MCPProtocolError) as ei:
        dida365.Client()
    assert ei.value.code == 500


def test_repr_does_not_leak_token(fake_session, monkeypatch):
    monkeypatch.setenv("DIDA365_TOKEN", "secret-token-xxxxxxxx")
    client = dida365.Client()
    text = repr(client) + repr(client._transport)
    assert "secret-token-xxxxxxxx" not in text
    assert "secr***" in repr(client._transport)


def test_context_manager_closes_session(fake_session, monkeypatch):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    with dida365.Client() as c:
        assert isinstance(c, dida365.Client)
    fake_session.close.assert_called()


def test_call_tool_raises_on_null_result(monkeypatch, initialize_response, tools_list_response):
    sess = MagicMock()
    sess.headers = {}
    sess.post.side_effect = post_sequence(
        make_resp(initialize_response),
        make_resp(None, text=""),
        make_resp(tools_list_response),
        make_resp({"jsonrpc": "2.0", "id": 3, "result": None}),
    )
    monkeypatch.setattr("dida365._transport.MCPTransport._build_session", lambda *_: sess)
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    with pytest.raises(MCPProtocolError):
        client.call_tool("list_projects")


def test_protocol_version_header_added_after_initialize(fake_session, monkeypatch, tool_call_response_bare):
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    fake_session.post.side_effect = post_sequence(make_resp(tool_call_response_bare))
    client.call_tool("create_project", name="x")
    headers = fake_session.post.call_args.kwargs.get("headers") or {}
    assert headers.get("MCP-Protocol-Version") == "2024-11-05"


def test_session_id_round_trip(monkeypatch, initialize_response, tools_list_response, tool_call_response_bare):
    """If the server sets `Mcp-Session-Id` we must echo it on follow-ups."""

    def make_resp_with_sid(payload, *, sid=None, **kw):
        r = make_resp(payload, **kw)
        if sid:
            r.headers["Mcp-Session-Id"] = sid
        return r

    sess = MagicMock()
    sess.headers = {}
    sess.post.side_effect = post_sequence(
        make_resp_with_sid(initialize_response, sid="sess-42"),
        make_resp(None, text=""),
        make_resp(tools_list_response),
        make_resp(tool_call_response_bare),
    )
    monkeypatch.setattr("dida365._transport.MCPTransport._build_session", lambda *_: sess)
    monkeypatch.setenv("DIDA365_TOKEN", "test-token")
    client = dida365.Client()
    client.call_tool("create_project", name="x")
    # Find the call that issued tools/call and verify session header.
    last_call_headers = sess.post.call_args.kwargs.get("headers") or {}
    assert last_call_headers.get("Mcp-Session-Id") == "sess-42"
