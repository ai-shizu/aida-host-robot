from __future__ import annotations

import pytest

from aida_server.llm import LLMError, parse_json_object


def test_parse_json_object_accepts_plain_json():
    assert parse_json_object('{"ok": true, "score": 0.5}') == {"ok": True, "score": 0.5}


def test_parse_json_object_accepts_code_fence():
    assert parse_json_object('```json\n{"ok": true}\n```') == {"ok": True}


def test_parse_json_object_rejects_non_object():
    with pytest.raises(LLMError):
        parse_json_object("not json")
