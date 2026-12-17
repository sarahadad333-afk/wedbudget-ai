"""
בדיקות ללולאת הסוכן עם מודל מזויף (בלי מפתח API ובלי רשת).
המודל המזויף מחזיר רצף קבוע של תשובות, וכך בודקים את הלולאה, את אישור הכתיבה ואת הודעות השגיאה.
"""
import json

import httpx
import openai
from openai.types.chat import ChatCompletion

import agent
import tools


def _completion(content=None, calls=None):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = [{"id": f"call_{i}", "type": "function",
                              "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
                             for i, (n, a) in enumerate(calls)]
    return ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": "fake",
        "choices": [{"index": 0, "finish_reason": "stop", "message": msg}]})


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _factory(client):
    return lambda key: (client, "fake-model")


def test_quote_flow_runs_three_tools():
    client = FakeClient([
        _completion(calls=[("get_budget_status", {"category": "dj"}),
                           ("rank_vendors", {"category": "dj", "region": "center", "quote_vendor_name": "רון"}),
                           ("calculate_budget_impact", {"category": "dj", "price": 9500})]),
        _completion("<think>...</think>ההצעה חורגת ב-1,500 ₪."),
    ])
    res = agent.run_agent("קיבלנו הצעה", [], "Qwen (Groq)", (0.5, 0.5), client_factory=_factory(client))
    assert res.error is None
    assert [s["tool"] for s in res.steps] == ["get_budget_status", "rank_vendors", "calculate_budget_impact"]
    assert res.answer == "ההצעה חורגת ב-1,500 ₪."        # <think> removed
    assert res.requests == 2
    assert res.steps[1]["args"]["w_price"] == 0.5            # weights injected from the slider
    assert client.calls[0]["tools"] == tools.TOOL_SCHEMAS


def test_write_tool_waits_for_approval(fresh_data):
    client = FakeClient([
        _completion(calls=[("record_expense_decision", {"category": "dj", "vendor_id": "DJ-002", "final_price": 7200})]),
        _completion("לחצו אשר כדי לרשום."),
    ])
    def expense_rows():
        return tools._select("SELECT * FROM expenses ORDER BY expense_id")

    before = expense_rows()
    res = agent.run_agent("תרשמי את מאיה", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.pending_action["args"]["vendor_id"] == "DJ-002"
    assert expense_rows() == before                                               # nothing written yet
    assert res.steps[0]["result"]["status"] == "pending_user_approval"

    _, _, out = agent.apply_decision(res.pending_action, False, res.history)      # reject
    assert out is None and expense_rows() == before

    text, hist, out = agent.apply_decision(res.pending_action, True, res.history)  # approve
    assert out["recorded"] is True and "נרשם" in text


def test_rate_limit_gives_hebrew_message():
    req = httpx.Request("POST", "https://example.invalid")
    err = openai.RateLimitError("rate", response=httpx.Response(429, request=req), body=None)
    res = agent.run_agent("שאלה", [], "Qwen (Groq)", client_factory=_factory(FakeClient([err])))
    assert "429" in res.error and "Traceback" not in res.error


def test_missing_key_message(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    res = agent.run_agent("שאלה", [], "Qwen (Groq)")
    assert "GROQ_API_KEY" in res.error


def test_bad_json_arguments_return_error_to_model():
    bad = _completion(calls=[("rank_vendors", {})])
    bad.choices[0].message.tool_calls[0].function.arguments = "{not json"
    client = FakeClient([bad, _completion("סליחה")])
    res = agent.run_agent("שאלה", [], "Qwen (Groq)", client_factory=_factory(client))
    assert "error" in res.steps[0]["result"] and res.answer == "סליחה"
