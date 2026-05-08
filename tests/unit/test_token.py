"""Token-resolution rules.

Process env: only `DIDA365_TOKEN`.
.env file:    `DIDA365_TOKEN` first, then `TOKEN` for backward compat.
"""

from __future__ import annotations

import pytest

from dida365.client import _resolve_token
from dida365.exceptions import DidaError


def test_explicit_wins(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DIDA365_TOKEN", "from-env")
    (tmp_path / ".env").write_text("DIDA365_TOKEN=from-dotenv\n")
    assert _resolve_token("explicit") == "explicit"


def test_env_variable(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DIDA365_TOKEN", "from-env")
    assert _resolve_token(None) == "from-env"


def test_generic_token_in_env_is_ignored(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DIDA365_TOKEN", raising=False)
    monkeypatch.setenv("TOKEN", "from-other-tool")
    monkeypatch.setenv("DIDA_TOKEN", "from-other-tool-2")
    with pytest.raises(DidaError):
        _resolve_token(None)


def test_dotenv_dida_token(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DIDA365_TOKEN", raising=False)
    (tmp_path / ".env").write_text("DIDA365_TOKEN=from-dotenv-1\n")
    assert _resolve_token(None) == "from-dotenv-1"


def test_dotenv_token_fallback(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DIDA365_TOKEN", raising=False)
    (tmp_path / ".env").write_text("TOKEN=from-dotenv-2\n")
    assert _resolve_token(None) == "from-dotenv-2"


def test_dotenv_dida_token_takes_precedence_over_token(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DIDA365_TOKEN", raising=False)
    (tmp_path / ".env").write_text("TOKEN=fallback\nDIDA365_TOKEN=preferred\n")
    assert _resolve_token(None) == "preferred"


def test_no_source_raises(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DIDA365_TOKEN", raising=False)
    with pytest.raises(DidaError):
        _resolve_token(None)
