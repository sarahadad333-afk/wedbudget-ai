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


# ------------------------------------------------------------------ malformed tool calls (Groq tool_use_failed)

def _tool_use_failed(failed_generation):
    req = httpx.Request("POST", "https://example.invalid")
    body = {"message": "Failed to call a function. Please adjust your prompt.", "type": "invalid_request_error",
            "code": "tool_use_failed", "failed_generation": failed_generation}
    return openai.BadRequestError("Error code: 400 - tool_use_failed", response=httpx.Response(400, request=req),
                                  body=body)


def test_malformed_tool_call_is_repaired_from_failed_generation():
    raw = '<tool_call>{"name": "get_budget_status", "parameters": {"category": "dj"}}</tool_call>'
    client = FakeClient([_tool_use_failed(raw), _completion("נשארו 8,000 ₪.")])
    res = agent.run_agent("כמה נשאר לדיג'יי?", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.error is None and res.answer == "נשארו 8,000 ₪."
    assert res.steps[0]["tool"] == "get_budget_status" and "categories" in res.steps[0]["result"]
    assert res.recovered == 1 and len(client.calls) == 2
    # the repaired call is in the history in the standard format, followed by its tool result
    assert res.history[1]["tool_calls"][0]["function"]["name"] == "get_budget_status"
    assert res.history[2]["role"] == "tool" and res.history[2]["tool_call_id"] == res.history[1]["tool_calls"][0]["id"]


def test_unusable_tool_call_is_retried_with_a_nudge():
    client = FakeClient([_tool_use_failed("I will call rank_vendors with dj..."), _completion("הנה התשובה")])
    res = agent.run_agent("שאלה", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.error is None and res.answer == "הנה התשובה" and res.recovered == 1
    assert client.calls[1]["messages"][-1]["content"] == agent.NUDGE        # the retry asks for a valid call
    assert all(m.get("content") != agent.NUDGE for m in res.history)        # the nudge is not kept in the chat


def test_repeated_malformed_calls_end_with_a_hebrew_message():
    client = FakeClient([_tool_use_failed("bad")] * (agent.MAX_REPAIRS + 1))
    res = agent.run_agent("שאלה", [], "Qwen (Groq)", client_factory=_factory(client))
    assert "קריאה לא תקינה" in res.error and len(client.calls) == agent.MAX_REPAIRS + 1


def test_salvage_ignores_unknown_tools_and_bad_json():
    assert agent.salvage_tool_calls(_tool_use_failed('{"name": "delete_everything", "arguments": {}}')) is None
    assert agent.salvage_tool_calls(_tool_use_failed('{"name": "rank_vendors", "arguments": "{oops"}')) is None
    calls = agent.salvage_tool_calls(_tool_use_failed(
        '[{"name": "rank_vendors", "arguments": {"category": "dj"}}, '
        '{"type": "function", "function": {"name": "calculate_budget_impact", "arguments": "{\\"category\\": \\"dj\\", \\"price\\": 9500}"}}]'))
    assert [c["function"]["name"] for c in calls] == ["rank_vendors", "calculate_budget_impact"]


# ------------------------------------------------------------------ the couple's preferences

def test_preferences_fill_rank_vendors_but_the_chat_wins():
    client = FakeClient([_completion(calls=[("rank_vendors", {"category": "photographer", "region": "north"})]),
                         _completion("הנה 3 צלמים")])
    prefs = {"region": "center", "style": "boho", "min_rating": 4.0, "kosher": "mehadrin", "guests": 0}
    res = agent.run_agent("צלם בצפון", [], "Qwen (Groq)", client_factory=_factory(client), prefs=prefs)
    args = res.steps[0]["args"]
    assert args["region"] == "north"                       # what the user asked in the chat wins
    assert args["min_rating"] == 4.0                        # filled from the preferences
    assert "kosher" not in args                             # kosher does not apply to photographers
    assert "guests" not in args                             # 0 = not set
    assert res.steps[0]["model_args"] == {"category": "photographer", "region": "north"}
    assert "COUPLE PREFERENCES" in client.calls[0]["messages"][0]["content"]


def test_kosher_preference_applies_to_catering():
    args, notes = agent.apply_preferences({"category": "catering"}, {"kosher": "mehadrin", "guests": 200})
    assert args["kosher"] == "mehadrin" and args["guests"] == 200 and set(notes) == {"kosher", "guests"}
    r = tools.rank_vendors(**args)
    assert all(t["kosher"] == "mehadrin" for t in r["top"])


def test_the_model_does_not_get_the_parts_that_only_the_table_uses():
    client = FakeClient([_completion(calls=[("rank_vendors", {"category": "dj", "region": "center", "style": "classic"})]),
                         _completion("הנה 3 דיג'ייז")])
    res = agent.run_agent("דיג'יי קלאסי במרכז", [], "Qwen (Groq)", client_factory=_factory(client))
    sent = json.loads(res.history[2]["content"])
    assert len(sent["top"]) == 3 and not tools.APP_ONLY_KEYS & set(sent)
    assert len(res.steps[0]["result"]["other_partial_matches"]) == 4      # 7 DJs in the center, 3 in the top list


def test_no_preferences_means_no_change():
    assert agent.apply_preferences({"category": "dj"}, {}) == ({"category": "dj"}, [])
    assert agent.prefs_text({}) == ""
    assert agent.clean_prefs({"region": "mars", "style": "", "guests": None, "hack": 1}) == {}


# ------------------------------------------------------------------ a vendor the couple found themselves

def test_outside_vendor_waits_for_approval_then_is_recorded(fresh_data):
    client = FakeClient([
        _completion(calls=[("record_expense_decision", {"category": "dj", "vendor_name": "DJ דני", "final_price": 5200})]),
        _completion("לחצו אשר כדי לרשום."),
    ])
    res = agent.run_agent("סגרנו עם DJ דני ב-5,200", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.pending_action["external"] is True and res.pending_action["vendor_name"] == "DJ דני"
    before = tools.get_budget_status("dj")["categories"][0]
    text, _, out = agent.apply_decision(res.pending_action, True, res.history)
    assert out["recorded"] is True and out["expense"]["external_vendor"] == "DJ דני" and "בעצמכם" in text
    after = tools.get_budget_status("dj")["categories"][0]
    assert after["spent"] == before["spent"] + 5200 and after["signed_vendor_id"] == "DJ דני"


# --- answers that did not come from the data

def test_invented_vendors_are_discarded_and_a_tool_is_forced():
    invented = "SoundWave (DJ-001), מחיר: 6,500 ₪, דירוג: 4.8 ⭐"
    client = FakeClient([_completion(invented),
                         _completion(calls=[("rank_vendors", {"category": "dj", "region": "north"})]),
                         _completion("הנה האפשרויות מהנתונים, החל מ-6,500 ₪.")])
    res = agent.run_agent("מחפשים תקליטן", [], "Qwen (Groq)", client_factory=_factory(client))
    assert [c["tool_choice"] for c in client.calls] == ["auto", "required", "auto"]
    assert [s["tool"] for s in res.steps] == ["rank_vendors"]
    assert "SoundWave" not in res.answer and "SoundWave" not in json.dumps(res.history, ensure_ascii=False)
    assert agent.GROUNDING_NUDGE not in json.dumps(res.history, ensure_ascii=False)


def test_repeated_invention_ends_with_an_honest_message():
    client = FakeClient([_completion("DJ-001 ב-6,500 ₪")] * 2)
    res = agent.run_agent("מחפשים תקליטן", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.answer == agent.UNGROUNDED_MESSAGE and res.steps == [] and res.requests == 2


def test_small_talk_and_questions_need_no_tool():
    client = FakeClient([_completion("מזל טוב! 💍 כמה אורחים אתם מתכננים?")])
    res = agent.run_agent("היי", [], "Qwen (Groq)", client_factory=_factory(client))
    assert res.requests == 1 and res.answer.startswith("מזל טוב")


# ------------------------------------------------------------------ answers that are too long or garbled

def test_only_the_model_with_a_cap_gets_max_tokens():
    for key, cfg in agent.MODELS.items():
        client = FakeClient([_completion("שלום")])
        agent.run_agent("היי", [], key, client_factory=_factory(client))
        assert client.calls[0].get("max_tokens") == cfg.get("max_tokens")


def test_garbled_answer_is_written_again_once():
    client = FakeClient([_completion("לק러스 הצלם"), _completion("הצלם מעולה")])
    res = agent.run_agent("היי", [], "Gemini (Google)", client_factory=_factory(client))
    assert res.answer == "הצלם מעולה" and res.requests == 2
    assert "러" not in json.dumps(res.history, ensure_ascii=False)
    client = FakeClient([_completion("צلم"), _completion("צلم")])            # still garbled: show it, no endless loop
    assert agent.run_agent("היי", [], "Gemini (Google)", client_factory=_factory(client)).requests == 2


def test_cut_answer_says_so():
    cut = _completion("שלושת השילובים")
    cut.choices[0].finish_reason = "length"
    res = agent.run_agent("היי", [], "Qwen (Groq)", client_factory=_factory(FakeClient([cut])))
    assert res.answer.startswith("שלושת השילובים") and "נקטעה" in res.answer


def test_second_style_is_added_when_the_model_forgets_it():
    both = "מחפשים אולם בסגנון קלאסי או מינימליסטי במרכז"
    assert agent.add_second_style({"style": "classic"}, both) == {"style": "classic", "other_style": "minimalist"}
    assert agent.add_second_style({"style": "minimalist"}, both)["other_style"] == "classic"
    assert agent.add_second_style({"style": "boho"}, both) == {"style": "boho"}
    assert agent.add_second_style({}, both) == {}
    assert agent.add_second_style({"style": "classic"}, "סגנון קלאסי, לא מודרני") == {"style": "classic"}
    client = FakeClient([_completion(calls=[("rank_vendors", {"category": "dj", "region": "center", "style": "classic"})]),
                         _completion("הנה 3 דיג'ייז")])
    res = agent.run_agent("דיג'יי קלאסי או מינימליסטי במרכז", [], "Gemini (Google)", client_factory=_factory(client))
    assert res.steps[0]["result"]["full_matches_count"] == 4 and res.steps[0]["model_args"]["other_style"] == "minimalist"
