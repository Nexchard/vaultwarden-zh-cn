import json

import pytest

import llm

ITEMS = [
    {"i": 0, "file": "a.hbs", "kind": "text", "ctx": "", "src": "Hello ⟦0⟧world⟦1⟧.", "slots": ["<b>", "</b>"]},
    {"i": 1, "file": "a.hbs", "kind": "text", "ctx": "", "src": "Plain text", "slots": []},
]
GOOD = {"0": "你好⟦0⟧世界⟦1⟧。", "1": "纯文本"}


def test_parse_object_and_fenced():
    assert llm.parse_json_object('{"0":"a"}', 1) == {"0": "a"}
    assert llm.parse_json_object('```json\n{"0":"a"}\n```', 1) == {"0": "a"}
    assert llm.parse_json_object('["a","b"]', 2) == {"0": "a", "1": "b"}
    with pytest.raises(ValueError):
        llm.parse_json_object('["a"]', 2)


def test_batch_ok(monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *a, **k: json.dumps(GOOD, ensure_ascii=False))
    assert llm.translate_batch(ITEMS, "sys") == GOOD


def test_missing_key_retries_then_raises(monkeypatch):
    n = {"calls": 0}

    def fake(*a, **k):
        n["calls"] += 1
        return '{"0": "你好⟦0⟧世界⟦1⟧。"}'

    monkeypatch.setattr(llm, "chat", fake)
    with pytest.raises(llm.BadBatch):
        llm.translate_batch(ITEMS, "sys")
    assert n["calls"] == 2


def test_slot_violation_reports_bad_items(monkeypatch):
    bad = {"0": "你好⟦0⟧世界。", "1": "纯文本"}
    monkeypatch.setattr(llm, "chat", lambda *a, **k: json.dumps(bad, ensure_ascii=False))
    with pytest.raises(llm.BadBatch) as ei:
        llm.translate_batch(ITEMS, "sys")
    assert [it["i"] for it in ei.value.bad_items] == [0]


def test_newline_rejected(monkeypatch):
    bad = {"0": "你好⟦0⟧世界⟦1⟧。\n", "1": "纯文本"}
    monkeypatch.setattr(llm, "chat", lambda *a, **k: json.dumps(bad, ensure_ascii=False))
    with pytest.raises(llm.BadBatch):
        llm.translate_batch(ITEMS, "sys")


def test_no_key_raises(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    with pytest.raises(llm.LLMError):
        llm.chat([{"role": "user", "content": "hi"}])
