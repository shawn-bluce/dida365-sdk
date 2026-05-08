# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-05-08

### Added
- Initial release.
- Synchronous `Client` and asynchronous `AsyncClient` for the dida365
  (TickTick) MCP server at `https://mcp.dida365.com`.
- Coverage of all 32 server-advertised tools, dispatched dynamically by name.
- Generated type stubs (`.pyi`) and `TypedDict` payload types in
  `dida365.types`.
- Bearer-token resolution from `DIDA365_TOKEN` env var or `./.env` file.
- Configurable retry policy (5xx / 429 / connection errors with exponential
  backoff, honoring `Retry-After`).
- `AuthenticationError` for HTTP 401 / 403.
- Logging via the `dida365` logger (request method + duration + status, no
  token leakage).
- MCP spec compliance: protocol-version header, session-id round-trip when
  the server provides one, DELETE on close, multi-event SSE parsing.
- `with` / `async with` context-manager support.
- Repr masking that hides the bearer token.

[Unreleased]: https://github.com/shawn-bluce/dida365-sdk/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/shawn-bluce/dida365-sdk/releases/tag/v0.1.0
