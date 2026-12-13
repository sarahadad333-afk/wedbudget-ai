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
    err = tools._check_category(args.get("category"))
    if err:
        return {"error": err}
    price, err = tools._to_number(args.get("final_price"), "final_price")
    if err:
        return {"error": err}
    vendor = next((v for v in tools._read_csv("vendors_market.csv")
                   if v["vendor_id"] == args.get("vendor_id")), None)
    if vendor is None:
        return {"error": f"Unknown vendor_id '{args.get('vendor_id')}'"}
    if vendor["category"] != args["category"]:
        return {"error": f"Vendor {vendor['vendor_id']} is in category '{vendor['category']}', not '{args['category']}'"}
    return {"vendor_name": vendor["name"], "region": vendor["region"]}


# ------------------------------------------------------------------ the loop

def run_agent(user_text: str, history: list[dict], model_key: str,
              weights: tuple[float, float] = (0.5, 0.5),
              client_factory: Callable[[str], tuple[Any, str]] | None = None) -> AgentResult:
    """Run one user turn. Never raises: errors come back in AgentResult.error (Hebrew)."""
    result = AgentResult(history=list(history))
    result.history.append({"role": "user", "content": user_text})
    model_name = MODELS.get(model_key, {}).get("model", model_key)

    try:
        client, model_name = (client_factory or make_client)(model_key)
    except AgentError as e:
        result.error = str(e)
        return result

    for _ in range(MAX_STEPS):
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "system", "content": SYSTEM_PROMPT}] + result.history,
                tools=tools.TOOL_SCHEMAS,
                tool_choice="auto",
                temperature=TEMPERATURE,
            )
            result.requests += 1
        except Exception as e:  # provider/network errors -> Hebrew message, details only in the log
            log.warning("model request failed: %r", e)
            result.error = friendly_api_error(e, model_name)
            return result

        msg = response.choices[0].message
        tool_calls = msg.tool_calls or []
        result.history.append(_assistant_message(msg))

        if not tool_calls:
            result.answer = clean_text(msg.content) or "לא התקבלה תשובה מהמודל. נסו לנסח את השאלה מחדש."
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
                if name == "rank_vendors":
                    args["w_price"], args["w_quality"] = weights  # weights come from the UI slider
                output = tools.run_tool(name, args)
            result.steps.append({"tool": name, "args": args if args is not None else call.function.arguments,
                                 "result": output})
            result.history.append({"role": "tool", "tool_call_id": call.id,
                                   "content": json.dumps(output, ensure_ascii=False)})

    result.answer = ("הסוכן הגיע למספר הצעדים המקסימלי בלי תשובה סופית. "
                     "נסו לשאול שאלה ממוקדת יותר.")
    return result


# ------------------------------------------------------------------ approval (called by the UI)

def apply_decision(pending: dict, approved: bool, history: list[dict]) -> tuple[str, list[dict], dict | None]:
    """Run (or cancel) the pending write action. Returns (message, new history, tool result)."""
    history = list(history)
    args = pending["args"]
    if not approved:
        text = (f"בוטל. לא נרשמה הוצאה עבור {pending.get('vendor_name', args.get('vendor_id'))}.")
        history.append({"role": "assistant", "content": text + " (המשתמש לחץ 'דחה')"})
        return text, history, None
    out = tools.record_expense_decision(**args)
    if "error" in out:
        text = f"הרישום נכשל: {out['error']}"
    else:
        e = out["expense"]
        text = (f"נרשם ✅ {out['vendor_name']} ({e['vendor_id']}) בסך {e['amount']:,} ₪ "
                f"בקטגוריה {tools.CATEGORY_HE.get(e['category'], e['category'])}. מספר הוצאה: {e['expense_id']}.")
    history.append({"role": "assistant", "content": text + " (המשתמש לחץ 'אשר')"})
    return text, history, out
