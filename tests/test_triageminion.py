"""Offline unit tests: no model, no network, no API key needed."""
import json

from triageminion.agent import Triage, triage_recall_past
from triageminion.local_model_server import _parse_tool_calls, _tools_system_suffix

TOOLS = [{"type": "function", "function": {
    "name": "triage_fetch_issue", "description": "fetch",
    "parameters": {"type": "object", "properties": {
        "repo": {"type": "string"}, "number": {"type": "integer"}}}}}]


def test_parse_tool_call_text():
    text = ('<tool_call>{"name": "triage_fetch_issue", '
            '"arguments": {"repo": "a/b", "number": 7}}</tool_call>')
    cleaned, calls = _parse_tool_calls(text, TOOLS)
    assert cleaned == ""
    assert calls[0]["function"]["name"] == "triage_fetch_issue"
    assert json.loads(calls[0]["function"]["arguments"]) == {
        "repo": "a/b", "number": 7}


def test_parse_ignores_unknown_tool():
    text = '<tool_call>{"name": "rm_rf", "arguments": {}}</tool_call>'
    _, calls = _parse_tool_calls(text, TOOLS)
    assert calls is None


def test_forced_tool_suffix():
    suffix = _tools_system_suffix(
        TOOLS, {"type": "function",
                "function": {"name": "triage_fetch_issue"}})
    assert "MUST call the tool 'triage_fetch_issue'" in suffix


def test_triage_nulls_coerced():
    t = Triage(category="bug", severity="high", labels=["bug"],
               summary="crash", likely_duplicate_of=None, reply_draft=None)
    assert t.likely_duplicate_of == "" and t.reply_draft == ""


def test_recall_empty_memory(tmp_path, monkeypatch):
    import triageminion.agent as agent
    monkeypatch.setattr(agent, "MEMORY_PATH", tmp_path / "mem.jsonl")
    assert "empty" in triage_recall_past("crash")
