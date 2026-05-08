"""Synchronous Streamable HTTP MCP transport.

The dida365 MCP server (https://mcp.dida365.com) implements the Streamable
HTTP variant of the Model Context Protocol. Each JSON-RPC call is a POST
authenticated with a Bearer token; the response is either
`application/json` or `text/event-stream`.

This module hides those details behind `MCPTransport`. The transport
owns a `requests.Session` configured with retry/backoff, Bearer auth,
and the protocol-version header. SSE responses are streamed and parsed
event-by-event, matching JSON-RPC results to outgoing request ids.
"""

from __future__ import annotations

import itertools
import json
import logging
import threading
import time
from collections.abc import Iterator
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .exceptions import AuthenticationError, MCPProtocolError

logger = logging.getLogger("dida365")

PROTOCOL_VERSION = "2024-11-05"


class MCPTransport:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float | tuple[float, float] = 30.0,
        max_retries: int = 3,
        session: requests.Session | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self._token = token
        self.timeout = timeout
        self.max_retries = max_retries
        self._ids = itertools.count(1)
        self._id_lock = threading.Lock()
        self._session_id: str | None = None
        self._session = session or self._build_session(max_retries)
        self._session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
        )

    @staticmethod
    def _build_session(max_retries: int) -> requests.Session:
        s = requests.Session()
        retry = Retry(
            total=max_retries,
            connect=max_retries,
            read=max_retries,
            status=max_retries,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "POST", "DELETE"]),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        return s

    # ---- public ----

    def __repr__(self) -> str:
        masked = (self._token[:4] + "***") if self._token else "***"
        return f"MCPTransport(url={self.url!r}, token={masked!r})"

    def close(self) -> None:
        # Best-effort DELETE to terminate the MCP session, then close pool.
        if self._session_id:
            try:
                self._session.delete(
                    self.url,
                    headers={"Mcp-Session-Id": self._session_id},
                    timeout=self.timeout,
                )
            except requests.RequestException:
                pass
            self._session_id = None
        self._session.close()

    def next_id(self) -> int:
        with self._id_lock:
            return next(self._ids)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send a JSON-RPC notification (no response expected)."""
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        self._post(body, expect_id=None)

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send a JSON-RPC request and return the parsed `result`."""
        rid = self.next_id()
        body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        msg = self._post(body, expect_id=rid)
        if msg is None:
            raise MCPProtocolError(f"empty response for {method!r}")
        if "error" in msg:
            err = msg["error"]
            raise MCPProtocolError(
                err.get("message", "unknown error"),
                code=err.get("code"),
                data=err.get("data"),
            )
        return msg.get("result")

    # ---- internals ----

    def _build_headers(self, *, is_initialize: bool) -> dict[str, str]:
        headers: dict[str, str] = {}
        if not is_initialize:
            headers["MCP-Protocol-Version"] = PROTOCOL_VERSION
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        return headers

    def _post(
        self,
        body: dict[str, Any],
        *,
        expect_id: int | None,
    ) -> dict[str, Any] | None:
        is_initialize = body.get("method") == "initialize"
        headers = self._build_headers(is_initialize=is_initialize)
        started = time.monotonic()
        try:
            resp = self._session.post(
                self.url,
                data=json.dumps(body),
                headers=headers or None,
                timeout=self.timeout,
                stream=True,
            )
        except requests.RequestException as e:
            logger.debug("transport network error for %r: %s", body.get("method"), e)
            raise MCPProtocolError(f"network error talking to MCP: {e}") from e
        elapsed_ms = (time.monotonic() - started) * 1000
        logger.debug(
            "MCP %s -> %s in %.0fms",
            body.get("method"),
            resp.status_code,
            elapsed_ms,
        )
        if resp.status_code in (401, 403):
            text = resp.text[:500]
            resp.close()
            raise AuthenticationError(
                f"HTTP {resp.status_code} from MCP server: token rejected",
                code=resp.status_code,
                data=text,
            )
        if resp.status_code >= 400:
            text = resp.text[:500]
            resp.close()
            raise MCPProtocolError(
                f"HTTP {resp.status_code} from MCP server: {text}",
                code=resp.status_code,
                data=text,
            )
        # Capture session id from the FIRST response that carries it (per spec,
        # this is set by the server on `initialize`).
        sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
        if sid and not self._session_id:
            self._session_id = sid
        return self._consume(resp, expect_id=expect_id)

    def _consume(
        self,
        resp: requests.Response,
        *,
        expect_id: int | None,
    ) -> dict[str, Any] | None:
        ctype = resp.headers.get("Content-Type", "")
        try:
            if "text/event-stream" in ctype:
                for msg in _iter_sse_events(resp):
                    if expect_id is None:
                        return msg
                    if msg.get("id") == expect_id:
                        return msg
                    # Notifications / unrelated messages — log and keep reading.
                    logger.debug(
                        "MCP unrelated SSE event method=%r id=%r",
                        msg.get("method"),
                        msg.get("id"),
                    )
                return None
            body = resp.text
            if not body:
                return None
            return json.loads(body)
        finally:
            resp.close()


def _iter_sse_events(resp: requests.Response) -> Iterator[dict[str, Any]]:
    """Yield parsed JSON objects from a Server-Sent Events stream.

    Per the SSE spec, an event ends at a blank line; multiple `data:` lines
    in one event are concatenated with newlines. Anything that isn't a JSON
    object (heartbeats, comment lines starting with `:`, `[DONE]` sentinel)
    is skipped.
    """
    buffer: list[str] = []
    for raw in resp.iter_lines(decode_unicode=True):
        if raw is None:
            continue
        if raw == "":
            data = "\n".join(buffer)
            buffer.clear()
            if not data or data == "[DONE]":
                continue
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                logger.debug("dropping non-JSON SSE event: %r", data[:120])
            continue
        if raw.startswith(":"):
            continue  # comment / heartbeat
        if raw.startswith("data:"):
            buffer.append(raw[5:].lstrip())
        # `event:` and `id:` lines exist but we don't need them for JSON-RPC
    # Trailing event without final blank line.
    if buffer:
        data = "\n".join(buffer)
        if data and data != "[DONE]":
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                pass
