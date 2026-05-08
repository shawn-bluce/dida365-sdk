"""Asynchronous Streamable HTTP MCP transport (httpx).

Mirror of `_transport.MCPTransport` for `asyncio` callers. Uses
`httpx.AsyncClient` for HTTP, manual exponential-backoff for retries, and
the same SSE-aware response decoder.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

try:
    import httpx
except ImportError as e:  # pragma: no cover
    raise ImportError(
        "AsyncClient requires httpx. Install with: pip install dida365[async]"
    ) from e

from .exceptions import AuthenticationError, MCPProtocolError

logger = logging.getLogger("dida365")

PROTOCOL_VERSION = "2024-11-05"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class AsyncMCPTransport:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float | tuple[float, float] = 30.0,
        max_retries: int = 3,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self._token = token
        self.max_retries = max_retries
        self._ids = itertools.count(1)
        self._id_lock = asyncio.Lock()
        self._session_id: str | None = None

        if isinstance(timeout, tuple):
            connect, read = timeout
            tmo: httpx.Timeout = httpx.Timeout(connect=connect, read=read, write=read, pool=read)
        else:
            tmo = httpx.Timeout(timeout)
        self._client = client or httpx.AsyncClient(
            timeout=tmo,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )

    def __repr__(self) -> str:
        masked = (self._token[:4] + "***") if self._token else "***"
        return f"AsyncMCPTransport(url={self.url!r}, token={masked!r})"

    async def close(self) -> None:
        if self._session_id:
            try:
                await self._client.delete(
                    self.url,
                    headers={"Mcp-Session-Id": self._session_id},
                )
            except httpx.HTTPError:
                pass
            self._session_id = None
        await self._client.aclose()

    async def next_id(self) -> int:
        async with self._id_lock:
            return next(self._ids)

    async def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        body = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        await self._post(body, expect_id=None)

    async def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        rid = await self.next_id()
        body = {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}
        msg = await self._post(body, expect_id=rid)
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

    def _build_headers(self, *, is_initialize: bool) -> dict[str, str]:
        h: dict[str, str] = {}
        if not is_initialize:
            h["MCP-Protocol-Version"] = PROTOCOL_VERSION
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
        return h

    async def _post(
        self,
        body: dict[str, Any],
        *,
        expect_id: int | None,
    ) -> dict[str, Any] | None:
        is_initialize = body.get("method") == "initialize"
        headers = self._build_headers(is_initialize=is_initialize)

        attempt = 0
        while True:
            started = time.monotonic()
            try:
                resp = await self._client.post(
                    self.url,
                    content=json.dumps(body),
                    headers=headers or None,
                )
            except httpx.HTTPError as e:
                if attempt >= self.max_retries:
                    raise MCPProtocolError(f"network error talking to MCP: {e}") from e
                await asyncio.sleep(0.5 * (2 ** attempt))
                attempt += 1
                continue

            elapsed_ms = (time.monotonic() - started) * 1000
            logger.debug(
                "MCP-async %s -> %s in %.0fms",
                body.get("method"),
                resp.status_code,
                elapsed_ms,
            )

            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After")
                delay = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else 0.5 * (2 ** attempt)
                )
                await resp.aclose()
                await asyncio.sleep(delay)
                attempt += 1
                continue

            if resp.status_code in (401, 403):
                text = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                await resp.aclose()
                raise AuthenticationError(
                    f"HTTP {resp.status_code} from MCP server: token rejected",
                    code=resp.status_code,
                    data=text,
                )
            if resp.status_code >= 400:
                text = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                await resp.aclose()
                raise MCPProtocolError(
                    f"HTTP {resp.status_code} from MCP server: {text}",
                    code=resp.status_code,
                    data=text,
                )

            sid = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
            if sid and not self._session_id:
                self._session_id = sid

            return await self._consume(resp, expect_id=expect_id)

    async def _consume(
        self,
        resp: httpx.Response,
        *,
        expect_id: int | None,
    ) -> dict[str, Any] | None:
        ctype = resp.headers.get("Content-Type", "")
        try:
            if "text/event-stream" in ctype:
                async for msg in _iter_sse_events_async(resp):
                    if expect_id is None:
                        return msg
                    if msg.get("id") == expect_id:
                        return msg
                    logger.debug(
                        "MCP-async unrelated SSE event method=%r id=%r",
                        msg.get("method"),
                        msg.get("id"),
                    )
                return None
            body = await resp.aread()
            text = body.decode("utf-8")
            if not text:
                return None
            return json.loads(text)
        finally:
            await resp.aclose()


async def _iter_sse_events_async(resp: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    buffer: list[str] = []
    async for raw in resp.aiter_lines():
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
            continue
        if raw.startswith("data:"):
            buffer.append(raw[5:].lstrip())
    if buffer:
        data = "\n".join(buffer)
        if data and data != "[DONE]":
            try:
                yield json.loads(data)
            except json.JSONDecodeError:
                pass
