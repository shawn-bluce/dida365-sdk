"""Transport-level tests: SSE parsing and retry adapter wiring."""

from __future__ import annotations

import json

from dida365._transport import _iter_sse_events


class _FakeResp:
    def __init__(self, lines):
        self._lines = lines

    def iter_lines(self, decode_unicode=False):
        return iter(self._lines)


def test_sse_single_event():
    payload = {"jsonrpc": "2.0", "id": 1, "result": {"x": 1}}
    resp = _FakeResp([f"data: {json.dumps(payload)}", ""])
    events = list(_iter_sse_events(resp))
    assert events == [payload]


def test_sse_multiple_events():
    p1 = {"jsonrpc": "2.0", "method": "notifications/log", "params": {"msg": "hi"}}
    p2 = {"jsonrpc": "2.0", "id": 7, "result": {"ok": True}}
    resp = _FakeResp(
        [
            f"data: {json.dumps(p1)}",
            "",
            f"data: {json.dumps(p2)}",
            "",
        ]
    )
    events = list(_iter_sse_events(resp))
    assert events == [p1, p2]


def test_sse_skips_comments_and_done():
    payload = {"jsonrpc": "2.0", "id": 1, "result": {}}
    resp = _FakeResp(
        [
            ": heartbeat",
            f"data: {json.dumps(payload)}",
            "",
            "data: [DONE]",
            "",
        ]
    )
    assert list(_iter_sse_events(resp)) == [payload]


def test_sse_multiline_data():
    payload = {"jsonrpc": "2.0", "id": 1, "result": [1, 2, 3]}
    text = json.dumps(payload, indent=2)
    lines = ["data: " + line for line in text.splitlines()]
    resp = _FakeResp([*lines, ""])
    assert list(_iter_sse_events(resp)) == [payload]


def test_retry_adapter_mounted_with_backoff():
    """A bare `MCPTransport` should mount the urllib3 retry adapter."""
    import requests

    from dida365._transport import MCPTransport

    t = MCPTransport("https://example.test", token="x", max_retries=4)
    adapter = t._session.get_adapter("https://example.test")
    assert isinstance(adapter, requests.adapters.HTTPAdapter)
    retry = adapter.max_retries
    assert retry.total == 4
    assert 429 in retry.status_forcelist
    assert 500 in retry.status_forcelist
    assert retry.respect_retry_after_header is True
