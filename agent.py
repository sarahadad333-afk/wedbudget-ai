"""
לולאת הסוכן של WedBudget AI.

בכל בקשה נשלחים למודל: system prompt, היסטוריית השיחה והגדרות 4 הכלים.
אם המודל מבקש כלי, הלולאה מריצה אותו ומחזירה לו את ה-JSON, עד שהמודל עונה בטקסט
(או עד MAX_STEPS). כלי כתיבה (record_expense_decision) לא רץ כאן: הלולאה מחזירה
"pending_action", והממשק מריץ אותו רק אחרי לחיצה על "אשר".
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable

import openai

import tools
from config import MAX_STEPS, MODELS, REQUEST_TIMEOUT, TEMPERATURE
from prompts import SYSTEM_PROMPT

log = logging.getLogger("wedbudget.agent")


class AgentError(Exception):
    """שגיאה עם הודעה בעברית שאפשר להציג למשתמש כמו שהיא."""


@dataclass
class AgentResult:
    answer: str = ""
    history: list[dict] = field(default_factory=list)   # OpenAI-format messages, without the system prompt
    steps: list[dict] = field(default_factory=list)     # [{"tool", "args", "result"}]
    pending_action: dict | None = None                  # write action waiting for approval
    requests: int = 0                                   # M: number of model requests in this run
    error: str | None = None                            # Hebrew message for the user
    recovered: int = 0                                  # malformed tool calls the loop fixed by itself


# ------------------------------------------------------------------ model client

def make_client(model_key: str) -> tuple[Any, str]:
    """Build an OpenAI-compatible client for the chosen model. Raises AgentError in Hebrew."""
    cfg = MODELS.get(model_key)
    if cfg is None:
        raise AgentError(f"המודל '{model_key}' לא מוגדר ב-config.py.")
    api_key = os.getenv(cfg["api_key_env"])
    if not api_key:
        raise AgentError(f"חסר מפתח API עבור {model_key}. הגדירו את {cfg['api_key_env']} "
                         "בקובץ .env (או ב-Secrets של Hugging Face Spaces).")
    client = openai.OpenAI(api_key=api_key, base_url=cfg["base_url"], timeout=REQUEST_TIMEOUT, max_retries=1)
    return client, cfg["model"]


def friendly_api_error(e: Exception, model_name: str) -> str:
    """Turn provider exceptions into a clear Hebrew message (no traceback)."""
    if isinstance(e, openai.RateLimitError):
        return ("הגענו למגבלת הקצב של הספק (שגיאה 429). זה קורה בשכבה החינמית אחרי כמה בקשות ברצף. "
                "חכו כדקה ונסו שוב, או החליפו מודל בסרגל הצד.")
    if isinstance(e, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return "המפתח של הספק לא תקין או שאין לו הרשאה למודל הזה. בדקו את המפתח בקובץ .env."
    if isinstance(e, openai.NotFoundError):
        return f"המודל '{model_name}' לא נמצא אצל הספק. ייתכן ששמו השתנה; עדכנו אותו ב-config.py."
    if isinstance(e, openai.APITimeoutError):
        return "הספק לא ענה בזמן. נסו שוב בעוד רגע."
    if isinstance(e, openai.APIConnectionError):
        return "אין חיבור לספק המודל. בדקו את החיבור לאינטרנט ונסו שוב."
    if isinstance(e, openai.BadRequestError):
        details = f"{e} {getattr(e, 'body', '')}".lower()
        if "api key" in details or "api_key" in details:   # Gemini answers 400 for a bad key
            return "המפתח של הספק לא תקין. בדקו את המפתח בקובץ .env (או ב-Secrets של Hugging Face)."
        if "tool_use_failed" in details or "tool call" in details:
            return "המודל יצר קריאה לא תקינה לכלי. נסו לנסח את השאלה מחדש, או להחליף מודל."
        return "הספק דחה את הבקשה (שגיאה 400). נסו לנסח מחדש או להתחיל שיחה חדשה."
    if isinstance(e, openai.APIStatusError) and e.status_code >= 500:
        return "יש תקלה זמנית אצל ספק המודל. נסו שוב בעוד רגע."
    return "משהו השתבש בפנייה למודל. נסו שוב, או התחילו שיחה חדשה."


# ------------------------------------------------------------------ helpers

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


def clean_text(text: str | None) -> str:
    """Remove reasoning blocks some models (e.g. Qwen) put in the answer."""
    return _THINK_RE.sub("", text or "").strip()


def _assistant_message(msg: Any) -> dict:
    """Keep the assistant message as the provider sent it (Gemini needs extra fields on tool calls)."""
    d = msg.model_dump(exclude_none=True) if hasattr(msg, "model_dump") else dict(msg)
    out: dict = {"role": "assistant", "content": d.get("content") or ""}
    if d.get("tool_calls"):
        # keep only standard fields + Gemini's extra_content (thought signature); drop provider-only fields
        out["tool_calls"] = [
            {k: tc[k] for k in ("id", "type", "function", "extra_content") if k in tc}
            for tc in d["tool_calls"]
        ]
    return out


def _parse_args(raw: str | None) -> tuple[dict | None, str | None]:
    if not raw:
        return {}, None
    try:
        args = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"Arguments are not valid JSON: {e}"
    if not isinstance(args, dict):
        return None, "Arguments must be a JSON object"
    return args, None


def validate_write(args: dict) -> dict:
    """Check a write request before showing it for approval (nothing is written here)."""
    c = tools.check_expense(args.get("category"), args.get("final_price"),
                            args.get("vendor_id"), args.get("vendor_name"))
    if "error" in c:
        return c
    return {"vendor_name": c["vendor_name"], "region": c["region"], "external": c["external"]}


# ------------------------------------------------------------------ the couple's preferences (set in the app)

PREF_KEYS = ("region", "guests", "style", "kosher", "min_rating")


def clean_prefs(prefs: dict | None) -> dict:
    """Keep only preferences that are set and valid (the UI sends None / 0 for "doesn't matter")."""
    out: dict = {}
    for k, v in (prefs or {}).items():
        if k not in PREF_KEYS or v in (None, "", 0, 0.0):
            continue
        if k == "region" and v not in tools.REGIONS or k == "style" and v not in tools.STYLES \
                or k == "kosher" and v not in tools.KOSHER_LEVELS:
            continue
        out[k] = int(v) if k == "guests" else v
    return out


def apply_preferences(args: dict, prefs: dict) -> tuple[dict, list[str]]:
    """
    Fill rank_vendors arguments the model did not give from the couple's preferences.
    What the user asked in the chat wins: an argument the model passed is never overridden.
    Kosher only applies where it matters (not for a DJ), style too (not for a rabbi or transport).
    Returns (args, the preferences that were added).
    """
    args, notes = dict(args), []
    others = args.get("combine_with")
    categories = [args.get("category"), *(others if isinstance(others, list) else [])]
    for k, v in clean_prefs(prefs).items():
        if args.get(k) not in (None, ""):
            continue
        if k == "kosher" and not any(map(tools.kosher_relevant, categories)):
            continue
        if k == "style" and (args.get("other_style") or not any(map(tools.style_relevant, categories))):
            continue
        args[k] = v
        notes.append(k)
    return args, notes


_STYLE_WORDS = "|".join(tools.STYLE_HE.values())
_TWO_STYLES_RE = re.compile(rf"({_STYLE_WORDS})\w*\s+או\s+(?:ב?סגנון\s+)?({_STYLE_WORDS})")


def add_second_style(args: dict, user_text: str) -> dict:
    """The couple wrote "קלאסי או מינימליסטי" but the model passed only one of the two styles: add the other one."""
    found = _TWO_STYLES_RE.search(user_text)
    if not found or args.get("other_style"):
        return args
    codes = {he: code for code, he in tools.STYLE_HE.items()}
    pair = {codes[found[1]], codes[found[2]]}
    return {**args, "other_style": (pair - {args["style"]}).pop()} if args.get("style") in pair and len(pair) == 2 else args


def prefs_text(prefs: dict) -> str:
    p = clean_prefs(prefs)
    if not p:
        return ""
    lines = ", ".join(f"{k}={v}" for k, v in p.items())
    return ("\n\nCOUPLE PREFERENCES (set by the couple in the app): " + lines + ".\n"
            "The app adds them to rank_vendors automatically (kosher only where relevant). Do not ask about them again. "
            "If the user asks for something different in the chat, pass it explicitly: it wins. If a tool result has "
            "'preferences_applied', mention briefly that the list follows their preferences.")


# ------------------------------------------------------------------ recovering from malformed tool calls

NUDGE = ("Your last tool call could not be parsed. Call the tool again: use only the tool names and parameter "
         "names from the schema, put the arguments in a valid JSON object, numbers without quotes or ₪, and no text "
         "inside the arguments.")
MAX_REPAIRS = 2

# An answer with vendor data (price, vendor id, rating) although no tool ran in this turn: the model made it up.
GROUNDING_NUDGE = ("Your last answer was discarded: it contained vendors, prices or ratings, but you did not call any "
                   "tool. Call the right tool now (rank_vendors for vendors) and answer only from its result.")
UNGROUNDED_MESSAGE = "לא הצלחתי לבדוק את זה בנתונים שלנו, ולכן אני לא רוצה לנחש. נסו לשאול שוב, למשל: \"דרגו לי צלמים בצפון\"."
_DATA_CLAIM_RE = re.compile(r"\d\s*(?:₪|ש\"ח|ש״ח|שקל)|₪\s*\d|\b[A-Z]{3,}-\d{2,}\b|⭐|דירוג\W{0,6}\d")


# Letters that never belong in a Hebrew answer (Arabic, Cyrillic, Chinese, Japanese, Korean): small models sometimes
# mix them into a word, so the agent asks for the answer once more.
FOREIGN_NUDGE = ("Your last answer had letters from another alphabet inside Hebrew words. Write the same answer again in "
                 "correct Hebrew only, with the same vendors and numbers.")
_FOREIGN_RE = re.compile(r"[\u0400-\u04FF\u0600-\u06FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]")
CUT_NOTE = "\n\n(התשובה נקטעה כי היא ארוכה מדי למודל הזה. אפשר לכתוב \"תמשיך\".)"


def looks_like_data(text: str | None) -> bool:
    return bool(_DATA_CLAIM_RE.search(text or ""))


_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.DOTALL)


def _is_tool_use_failed(e: Exception) -> bool:
    if not isinstance(e, openai.BadRequestError):
        return False
    details = f"{e} {getattr(e, 'body', '')}".lower()
    return (getattr(e, "code", None) == "tool_use_failed" or "tool_use_failed" in details
            or "failed to call a function" in details)


def salvage_tool_calls(e: Exception) -> list[dict] | None:
    """
    Groq returns 400 tool_use_failed with the model's raw text in 'failed_generation'. Often it is a valid call
    in a slightly wrong wrapper (<tool_call> tags, a list, "parameters" instead of "arguments"). Rebuild it.
    Returns OpenAI-format tool calls, or None if nothing usable was found.
    """
    body = getattr(e, "body", None)
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]
    raw = body.get("failed_generation") if isinstance(body, dict) else None
    if not isinstance(raw, str) or not raw.strip():
        return None
    raw = clean_text(raw)
    chunks = _TOOL_CALL_RE.findall(raw) or [raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```")]
    calls = []
    for chunk in chunks:
        try:
            obj = json.loads(chunk)
        except json.JSONDecodeError:
            return None
        for item in obj if isinstance(obj, list) else [obj]:
            if not isinstance(item, dict):
                return None
            fn = item.get("function") if isinstance(item.get("function"), dict) else item
            name = fn.get("name")
            args = fn.get("arguments", fn.get("parameters", {}))
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    return None
            if name not in tools.TOOL_FUNCTIONS or not isinstance(args, dict):
                return None
            calls.append({"id": f"call_repaired_{len(calls) + 1}", "type": "function",
                          "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}})
    return calls or None


# ------------------------------------------------------------------ the loop

def run_agent(user_text: str, history: list[dict], model_key: str,
              weights: tuple[float, float] = (0.5, 0.5),
              client_factory: Callable[[str], tuple[Any, str]] | None = None,
              prefs: dict | None = None) -> AgentResult:
    """Run one user turn. Never raises: errors come back in AgentResult.error (Hebrew)."""
    result = AgentResult(history=list(history))
    result.history.append({"role": "user", "content": user_text})
    model_name = MODELS.get(model_key, {}).get("model", model_key)
    system = SYSTEM_PROMPT + prefs_text(prefs or {})

    try:
        client, model_name = (client_factory or make_client)(model_key)
    except AgentError as e:
        result.error = str(e)
        return result

    limits = {"max_tokens": MODELS[model_key]["max_tokens"]} if MODELS.get(model_key, {}).get("max_tokens") else {}
    must_use_tool = rewrite = rewritten = False
    for _ in range(MAX_STEPS):
        assistant, tool_calls, repairs, cut = None, [], 0, False
        while assistant is None:
            nudge = [{"role": "user", "content": GROUNDING_NUDGE}] if must_use_tool else []
            nudge += [{"role": "user", "content": NUDGE}] if repairs else []
            nudge += [{"role": "user", "content": FOREIGN_NUDGE}] if rewrite else []
            try:
                response = client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "system", "content": system}] + result.history + nudge,
                    tools=tools.TOOL_SCHEMAS,
                    tool_choice="required" if must_use_tool else "auto",
                    temperature=TEMPERATURE,
                    **limits,
                )
                result.requests += 1
                msg, cut = response.choices[0].message, response.choices[0].finish_reason == "length"
                assistant, tool_calls = _assistant_message(msg), list(msg.tool_calls or [])
            except Exception as e:  # provider/network errors -> Hebrew message, details only in the log
                log.warning("model request failed: %r", e)
                if not _is_tool_use_failed(e):
                    result.error = friendly_api_error(e, model_name)
                    return result
                # the model wrote a malformed tool call: rebuild it if possible, otherwise ask it to try again
                result.requests += 1
                repaired = salvage_tool_calls(e)
                if repaired:
                    result.recovered += 1
                    assistant = {"role": "assistant", "content": "", "tool_calls": repaired}
                    tool_calls = [_Call(c) for c in repaired]
                elif repairs < MAX_REPAIRS:
                    repairs += 1
                    result.recovered += 1
                else:
                    result.error = friendly_api_error(e, model_name)
                    return result

        if not tool_calls and not result.steps and looks_like_data(clean_text(assistant["content"])):
            if not must_use_tool:
                must_use_tool = True      # discard the invented answer (never shown, never kept in history)
                continue
            assistant = {"role": "assistant", "content": UNGROUNDED_MESSAGE}
        if not tool_calls and not rewritten and _FOREIGN_RE.search(clean_text(assistant["content"])):
            rewrite = rewritten = True        # once: the garbled answer is not shown and not kept in history
            continue
        must_use_tool = rewrite = False
        if cut and not tool_calls and assistant["content"]:
            assistant["content"] += CUT_NOTE
        result.history.append(assistant)
        if not tool_calls:
            result.answer = clean_text(assistant["content"]) or "לא התקבלה תשובה מהמודל. נסו לנסח את השאלה מחדש."
            return result

        for call in tool_calls:
            name = call.function.name
            args, parse_err = _parse_args(call.function.arguments)
            if parse_err:
                output = {"error": parse_err}
            elif name in tools.WRITE_TOOLS:
                check = validate_write(args)
                if "error" in check:
                    output = check
                else:
                    result.pending_action = {"tool": name, "args": args, **check}
                    output = {"status": "pending_user_approval",
                              "message": "Not recorded yet. The user must press Approve (אשר) or Reject (דחה) in the app."}
            else:
                notes: list[str] = []
                if name == "rank_vendors":
                    args = add_second_style(args, user_text)
                model_args = dict(args)
                if name == "rank_vendors":
                    args, notes = apply_preferences(args, prefs or {})
                    args["w_price"], args["w_quality"] = weights  # weights come from the UI slider
                output = tools.run_tool(name, args)
                if notes and isinstance(output, dict) and "error" not in output:
                    output["preferences_applied"] = notes
            step = {"tool": name, "args": args if args is not None else call.function.arguments, "result": output}
            if name == "rank_vendors" and args is not None and not parse_err:
                step["model_args"] = model_args      # before the preferences: the app re-applies them on change
            result.steps.append(step)
            result.history.append({"role": "tool", "tool_call_id": call.id,
                                   "content": json.dumps(tools.for_model(output), ensure_ascii=False,
                                                         separators=(",", ":"))})

    result.answer = ("הסוכן הגיע למספר הצעדים המקסימלי בלי תשובה סופית. "
                     "נסו לשאול שאלה ממוקדת יותר.")
    return result


class _Call:
    """A repaired tool call with the same attributes as the SDK's tool call object."""
    def __init__(self, d: dict):
        self.id = d["id"]
        self.function = type("F", (), {"name": d["function"]["name"], "arguments": d["function"]["arguments"]})()


# ------------------------------------------------------------------ approval (called by the UI)

def apply_decision(pending: dict, approved: bool, history: list[dict]) -> tuple[str, list[dict], dict | None]:
    """Run (or cancel) the pending write action. Returns (message, new history, tool result)."""
    history = list(history)
    args = pending["args"]
    if not approved:
        text = (f"בוטל. לא נרשמה הוצאה עבור {pending.get('vendor_name', args.get('vendor_id'))}.")
        history.append({"role": "assistant", "content": text + " (המשתמש לחץ 'דחה')"})
        return text, history, None
    out = tools.record_expense_decision(**{k: args[k] for k in ("category", "final_price", "vendor_id", "vendor_name")
                                           if k in args})
    if "error" in out:
        text = f"הרישום נכשל: {out['error']}"
    else:
        e = out["expense"]
        who = (f"{out['vendor_name']} (ספק שמצאתם בעצמכם)" if out.get("external")
               else f"{out['vendor_name']} ({e['vendor_id']})")
        text = (f"נרשם ✅ {who} בסך {e['amount']:,} ₪ "
                f"בקטגוריה {tools.CATEGORY_HE.get(e['category'], e['category'])}. מספר הוצאה: {e['expense_id']}.")
    history.append({"role": "assistant", "content": text + " (המשתמש לחץ 'אשר')"})
    return text, history, out
