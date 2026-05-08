"""Tests for the response unwrapping helpers."""

from __future__ import annotations

import json

from dida365.client import _unwrap_content, _unwrap_envelope


class TestUnwrapEnvelope:
    def test_strips_single_result_key(self):
        assert _unwrap_envelope({"result": [1, 2, 3]}) == [1, 2, 3]

    def test_strips_single_results_key(self):
        assert _unwrap_envelope({"results": [{"id": "a"}]}) == [{"id": "a"}]

    def test_keeps_multi_key_dict(self):
        data = {"id2etag": {"x": "abc"}, "id2error": {}}
        assert _unwrap_envelope(data) == data

    def test_keeps_other_single_key(self):
        data = {"project": {"id": "p"}}
        assert _unwrap_envelope(data) == data

    def test_passes_through_lists(self):
        assert _unwrap_envelope([1, 2, 3]) == [1, 2, 3]

    def test_passes_through_scalars(self):
        assert _unwrap_envelope("hi") == "hi"
        assert _unwrap_envelope(42) == 42
        assert _unwrap_envelope(None) is None


class TestUnwrapContent:
    def test_parses_json_text_block(self):
        result = {"content": [{"type": "text", "text": json.dumps({"id": "p"})}]}
        assert _unwrap_content(result) == {"id": "p"}

    def test_strips_envelope_after_parse(self):
        result = {"content": [{"type": "text", "text": json.dumps({"result": [1, 2]})}]}
        assert _unwrap_content(result) == [1, 2]

    def test_falls_back_to_raw_string_on_parse_error(self):
        result = {"content": [{"type": "text", "text": "not json"}]}
        assert _unwrap_content(result) == "not json"

    def test_prefers_structured_content(self):
        result = {
            "content": [{"type": "text", "text": "ignored"}],
            "structuredContent": {"result": [1]},
        }
        assert _unwrap_content(result) == [1]

    def test_returns_full_content_when_multiple_blocks(self):
        blocks = [
            {"type": "text", "text": "a"},
            {"type": "text", "text": "b"},
        ]
        assert _unwrap_content({"content": blocks}) == blocks
