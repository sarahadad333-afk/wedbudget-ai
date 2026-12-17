"""
WedBudget AI - ממשק Gradio בעברית.

הרצה מקומית:  python app.py   (ואז לפתוח http://127.0.0.1:7860)
ב-Hugging Face Spaces הקובץ הזה רץ אוטומטית (app_file: app.py ב-README).
"""
from __future__ import annotations

import html
import json
import logging
import os

import gradio as gr
import plotly.graph_objects as go
from dotenv import load_dotenv

load_dotenv()  # API keys come only from environment variables / .env (never from code)

import agent  # noqa: E402  (after load_dotenv)
import tools  # noqa: E402
from config import DEFAULT_MODEL, MODELS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

EXAMPLES = [
    "קיבלנו הצעה מדי ג'יי רון לוי ב-9,500 ₪ במרכז. לסגור איתו או שיש משהו טוב יותר?",
    "מחפשים צלם בסגנון בוהו בצפון, עם דירוג גבוה. מה יש?",
    "מה מצב התקציב שלנו?",
    "כמה יעלה קייטרינג ל-250 אורחים במרכז?",
    "מי עושה חינה בירושלים? ספרו לי על האפשרות הכי טובה",
]

# Colors from the validated reference palette (categorical slots 1-2, status critical)
C_PLANNED, C_SPENT, C_CRITICAL = "#257de0", "#f47230", "#dc3c3d"  # over budget is marked by "⚠️ חריגה" text

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Rubik:wght@400;500;700&family=Frank+Ruhl+Libre:wght@500;700&display=swap');
/* wedding palette: ivory white, blush pink, champagne gold */
:root { --wb-ivory: #fffdf9; --wb-blush: #f8e1e7; --wb-rose: #b5546f; --wb-rose-dark: #8e3553;
  --wb-gold: #c9a24b; --wb-gold-soft: #ead9b0; }
body, gradio-app { background: var(--wb-ivory) !important; }
.gradio-container { direction: rtl; font-family: 'Rubik', 'Assistant', Arial, sans-serif !important;
  font-size: 22px; max-width: 1200px !important; margin: 0 auto; position: relative;
  background: radial-gradient(circle at 15% 0%, #fdeef2 0%, rgba(253,238,242,0) 45%),
              radial-gradient(circle at 85% 10%, #fbf3e1 0%, rgba(251,243,225,0) 40%),
              var(--wb-ivory) !important; }
.gradio-container .prose, .gradio-container label, .gradio-container textarea,
.gradio-container input { direction: rtl; text-align: right; }
.gradio-container .prose { font-size: 22px; line-height: 1.6; }
.gradio-container textarea, .gradio-container input { font-size: 22px !important; }
.gradio-container button { font-size: 21px !important; border-radius: 12px !important; }

:root, .gradio-container { --text-xxs: 14px; --text-xs: 16px; --text-sm: 18px; --text-md: 20px;
  --text-lg: 22px; --text-xl: 26px; --text-xxl: 30px; }
/* header: white card with a double gold frame, like a wedding invitation */
.wb-hero { text-align: center !important; padding: 34px 20px 24px !important; margin-bottom: 10px;
  border-radius: 24px !important; background: #fff !important; border: 2px solid var(--wb-gold-soft) !important;
  box-shadow: 0 6px 24px rgba(181, 84, 111, 0.12); }
.wb-hero > div, .wb-hero .prose { border: none !important; box-shadow: none !important; background: transparent !important; }
.wb-hero .wb-rings { font-size: 46px !important; letter-spacing: -10px; margin: 0 0 2px !important; }
.wb-hero h1 { font-family: 'Frank Ruhl Libre', 'Rubik', serif !important; font-size: 56px !important;
  color: var(--wb-rose-dark) !important; margin: 0 0 6px !important; letter-spacing: 1px; }
.wb-hero .wb-divider { color: var(--wb-gold) !important; font-size: 22px !important; letter-spacing: 6px;
  margin: 0 0 10px !important; }
.wb-hero p { font-size: 24px !important; color: #5b4048 !important; max-width: 760px; margin: 0 auto !important; }

/* falling snowflakes (decoration only, does not block clicks) */
.wb-snow { position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden; }
.wb-snow span { position: absolute; top: -80px; color: #d4849b; opacity: 0.95;
  text-shadow: 0 0 6px rgba(255,255,255,0.9); user-select: none;
  animation: wb-fall linear infinite; }
.wb-snow span:nth-child(3n) { color: #d6b25e; }
@keyframes wb-fall { 0% { transform: translateY(0) rotate(0deg); }
  100% { transform: translateY(110vh) rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .wb-snow { display: none; } }
.gradio-container > * { position: relative; z-index: 1; }

/* buttons: blush and gold */
.gradio-container button.primary { background: linear-gradient(135deg, #c96a85 0%, var(--wb-rose) 100%) !important;
  border: none !important; color: #fff !important; box-shadow: 0 3px 10px rgba(181,84,111,0.25); }
.gradio-container button.primary:hover { filter: brightness(1.06); }
.gradio-container button.secondary { background: #fff !important; border: 1px solid var(--wb-gold-soft) !important;
  color: var(--wb-rose-dark) !important; }

/* chat */
.wb-chat { border-radius: 22px !important; border: 1px solid #f3dde3 !important; background: #fff !important;
  box-shadow: 0 4px 16px rgba(181,84,111,0.08); }
.wb-chat .message, .wb-chat .message * { font-size: 22px !important; line-height: 1.65; }
.wb-examples button { background: #fff !important; border: 1px solid var(--wb-gold-soft) !important;
  color: var(--wb-rose-dark) !important; white-space: normal !important; font-size: 19px !important;
  border-radius: 999px !important; padding: 10px 18px !important; }
.wb-examples button:hover { background: var(--wb-blush) !important; border-color: #e7b9c6 !important; }
.wb-section-title { font-family: 'Frank Ruhl Libre', 'Rubik', serif; font-size: 25px; font-weight: 700;
  color: var(--wb-rose-dark); margin-top: 12px; }

.steps pre, .steps code { direction: ltr !important; text-align: left !important; font-size: 17px !important; }

/* tables and cards */
.wb-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 20px; direction: rtl;
  border-radius: 14px; overflow: hidden; box-shadow: 0 2px 10px rgba(0,0,0,0.06); background: #fff; }
.wb-table th, .wb-table td { padding: 10px 12px; border-bottom: 1px solid #f1e4e7; text-align: right; }
.wb-table th { background: var(--wb-rose); color: #fff; font-weight: 600; border-bottom: 2px solid var(--wb-gold); }
.wb-table tbody tr:nth-child(even) td { background: #fffafb; }
.wb-table tr.excluded td { color: #9a9a9a; background: #f6f6f6 !important; }
.wb-table tr.quoted td { background: #fff1db !important; }
.wb-table tr.top1 td { font-weight: 700; background: #e9f7ee !important; }
.wb-note { font-size: 20px; color: #5b4048; margin: 10px 0; line-height: 1.6; }
.wb-card { border: 1px solid #f3dde3; border-radius: 18px; padding: 18px; direction: rtl; background: #fff;
  box-shadow: 0 4px 14px rgba(181,84,111,0.08); font-size: 21px; }
.wb-card .big { font-size: 32px; font-weight: 700; margin: 8px 0 12px; }
.approval { border: 3px solid #f2a600 !important; border-radius: 16px !important; padding: 14px !important;
  background: #fffaf0 !important; }
.approval .prose { font-size: 23px; }
"""

THEME = gr.themes.Soft(
    primary_hue="rose", secondary_hue="amber", neutral_hue="stone",
    text_size=gr.themes.sizes.text_lg, radius_size=gr.themes.sizes.radius_lg,
    font=[gr.themes.GoogleFont("Rubik"), "Arial", "sans-serif"],
).set(body_background_fill="#fffdf9", block_background_fill="#ffffff", block_border_color="#f3dde3")

# decorative falling snowflakes: (left %, size px, fall seconds, delay seconds)
_FLAKES = [(4, 40, 14, 0), (12, 30, 18, 4), (20, 51, 16, 9), (29, 33, 20, 2), (37, 44, 15, 11),
           (46, 30, 19, 6), (54, 48, 17, 1), (63, 36, 21, 8), (71, 46, 16, 13), (79, 30, 18, 3),
           (87, 40, 15, 10), (95, 33, 20, 5), (8, 56, 22, 15), (33, 39, 17, 7), (58, 56, 23, 12),
           (83, 36, 19, 16), (50, 40, 21, 14), (24, 36, 16, 12)]
SNOW_HTML = "<div class='wb-snow' aria-hidden='true'>" + "".join(
    f"<span style='left:{x}%;font-size:{s}px;animation-duration:{d}s;animation-delay:-{dl}s'>❄</span>"
    for x, s, d, dl in _FLAKES) + "</div>"


# ------------------------------------------------------------------ rendering helpers

def _ils(x) -> str:
    # wrapped in a left-to-right isolate so "-1,500 ₪" is not flipped by the RTL layout
    return f"\u2066{x:,.0f} ₪\u2069" if isinstance(x, (int, float)) else "-"


def _he_cat(c: str) -> str:
    return tools.CATEGORY_HE.get(c, c)


def _he_region(r: str | None) -> str:
    return tools.REGION_HE.get(r, r or "-")


def _he_style(s: str | None) -> str:
    return tools.STYLE_HE.get(s, s or "")


def render_rank_table(res: dict) -> str:
    """HTML table: top vendors with per-criterion scores, the quoted vendor, and excluded vendors in grey."""
    if not res or "error" in res:
        return ""
    f = res["filters"]
    w = res["weights"]
    title = f"<b>דירוג ספקים: {_he_cat(res['category'])}</b>"
    filt = [f"אזור: {_he_region(f['region'])}" if f["region"] else "כל האזורים"]
    if f["max_price"]:
        filt.append(f"עד {_ils(f['max_price'])}")
    if f["guests"]:
        filt.append(f"{f['guests']} אורחים")
    if f.get("style"):
        filt.append(f"סגנון {tools.STYLE_HE.get(f['style'], f['style'])}")
    if f.get("kosher"):
        filt.append(tools.KOSHER_HE.get(f["kosher"], f["kosher"]))
    if f.get("min_rating"):
        filt.append(f"דירוג {f['min_rating']}⭐ ומעלה")
    head = (f"<div class='wb-note'>{title} · {' · '.join(filt)} · משקלים: מחיר {w['w_price']}, "
            f"איכות {w['w_quality']}</div>")
    cols = ["#", "ספק", "מזהה", "אזור", "מחיר כולל", "⭐ דירוג", "ביקורות", "% חיוביות", "סגנון", "מה כלול",
            "ציון מחיר", "ציון איכות (וילסון)", "ציון כולל", "הערה"]
    rows = []
    top_ids = {v["vendor_id"] for v in res["top"]}
    for v in res["top"]:
        note = "⚠️ מעט ביקורות, הציון לא אמין" if v.get("low_confidence") else ""
        price = _ils(v["total_price"]) + (f" ({v['price']} ₪ למנה)" if v["price_type"] == "per_guest" else "")
        cls = "top1" if v["rank"] == 1 else ""
        rows.append(_row(cls, [v["rank"], v["name"], v["vendor_id"], _he_region(v["region"]), price,
                               v.get("avg_rating", ""), v["review_count"], f"{v['positive_rate']:.0%}",
                               _he_style(v.get("style")), v.get("includes", ""), v["price_score"],
                               v["quality_score"], v["total_score"], note]))
    for m in res.get("quote_vendor_matches", []):
        if m["vendor_id"] in top_ids:
            continue
        if m.get("status") == "candidate":
            rows.append(_row("quoted", [m["rank"], m["name"], m["vendor_id"], _he_region(m["region"]),
                                        _ils(m["total_price"]), m.get("avg_rating", ""), m["review_count"],
                                        f"{m['positive_rate']:.0%}", _he_style(m.get("style")),
                                        m.get("includes", ""), m["price_score"], m["quality_score"],
                                        m["total_score"], "📌 הספק ששאלתם עליו"]))
    reasons = {"region": lambda e: f"נפסל: האזור {_he_region(e['region'])}",
               "max_price": lambda e: f"נפסל: המחיר מעל {_ils(f['max_price'])}",
               "capacity": lambda e: f"נפסל: לא מתאים ל-{f['guests']} אורחים",
               "style": lambda e: "נפסל: סגנון אחר",
               "kosher": lambda e: "נפסל: רמת כשרות",
               "min_rating": lambda e: "נפסל: דירוג נמוך מהמבוקש"}
    # the region filter usually excludes most of the market: show only vendors excluded for another reason
    shown = [e for e in res["excluded"] if e["reason_code"] != "region"]
    hidden = len(res["excluded"]) - len(shown)
    for e in shown:
        reason = reasons.get(e["reason_code"], lambda e: "נפסל")(e)
        rows.append(_row("excluded", ["-", e["name"], e["vendor_id"], _he_region(e["region"]),
                                      _ils(e["total_price"]), "", "", "", "", "", "", "", "", reason]))
    if not res["top"]:
        head += "<div class='wb-note'>❗ אין אף ספק שעומד בסינון הזה.</div>"
    table = ("<table class='wb-table'><thead><tr>" + "".join(f"<th>{c}</th>" for c in cols) +
             "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
    if hidden:
        head += f"<div class='wb-note'>{hidden} ספקים מאזורים אחרים לא מוצגים.</div>"
    foot = ("<div class='wb-note'>ציון מחיר = המחיר הזול ביותר חלקי מחיר הספק. ציון איכות = החסם התחתון של "
            "רווח וילסון 95% על אחוז הביקורות החיוביות. ציון כולל = משקל מחיר × ציון מחיר + משקל איכות × ציון איכות. "
            "אפשר לשנות את המשקלים בסרגל הצד.</div>")
    return head + table + foot


def _row(cls: str, cells: list) -> str:
    return f"<tr class='{cls}'>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in cells) + "</tr>"


def render_budget_chart(res: dict):
    """Horizontal grouped bars: planned vs spent per category."""
    if not res or "error" in res:
        return None
    cats = res["categories"]
    labels = [_he_cat(c["category"]) + (" ⚠️ חריגה" if c["over_budget"] else "") for c in cats]
    fig = go.Figure()
    fig.add_bar(y=labels, x=[c["planned"] for c in cats], name="מתוכנן", orientation="h",
                marker_color=C_PLANNED, hovertemplate="%{y}<br>מתוכנן: %{x:,.0f} ₪<extra></extra>")
    fig.add_bar(y=labels, x=[c["spent"] for c in cats], name="הוצא / נסגר", orientation="h",
                marker_color=C_SPENT,
                hovertemplate="%{y}<br>הוצא: %{x:,.0f} ₪<extra></extra>")
    title = "מתוכנן מול הוצא לפי קטגוריה"
    if "total" in res:
        t = res["total"]
        title += f" · סה\"כ נשאר {t['remaining']:,} ₪ מתוך {t['planned']:,} ₪"
    fig.update_layout(title=title, barmode="group", bargap=0.25, bargroupgap=0.05,
                      height=max(260, 42 * len(cats) + 120), margin=dict(l=10, r=10, t=50, b=30),
                      legend=dict(orientation="h", y=-0.12), plot_bgcolor="white",
                      xaxis=dict(gridcolor="#e7e7e7", tickformat=",.0f", ticksuffix=" ₪"),
                      yaxis=dict(autorange="reversed", side="right"))
    return fig


def render_impact_card(res: dict) -> str:
    if not res or "error" in res:
        return ""
    over = res["over_budget_after"]
    verdict = (f"<span style='color:{C_CRITICAL}'>❗ חריגה של {_ils(res['overrun_amount'])} "
               f"({res['overrun_pct_of_planned']}% מהמתוכנן)</span>" if over
               else f"✅ בתוך התקציב, יישארו {_ils(res['remaining_after'])}")
    warn = (f"<div class='wb-note'>⚠️ בקטגוריה הזו כבר יש ספק חתום ({html.escape(res['signed_vendor_id'])}), "
            "אז הסכום הזה יהיה הוצאה נוספת.</div>" if res.get("signed_vendor_id") else "")
    return (f"<div class='wb-card'><div><b>השפעה על התקציב: {_he_cat(res['category'])} ב-{_ils(res['price'])}</b></div>"
            f"<div class='big'>{verdict}</div>"
            f"<table class='wb-table'><tr><th>מתוכנן</th><th>הוצא עד עכשיו</th><th>יתרה לפני</th>"
            f"<th>יתרה אחרי</th><th>יתרה כוללת אחרי</th></tr>"
            f"<tr><td>{_ils(res['planned'])}</td><td>{_ils(res['spent_before'])}</td>"
            f"<td>{_ils(res['remaining_before'])}</td><td>{_ils(res['remaining_after'])}</td>"
            f"<td>{_ils(res['total_remaining_after'])}</td></tr></table>{warn}</div>")


def render_steps(steps: list[dict], requests: int, model_key: str) -> str:
    if not steps:
        return f"לא הופעלו כלים בשאלה האחרונה. (בקשות למודל: {requests}, מודל: {model_key})"
    parts = [f"**מודל:** {model_key} · **בקשות למודל בשאלה הזו (M):** {requests} · **קריאות לכלים:** {len(steps)}\n"]
    for i, s in enumerate(steps, 1):
        ok = "❌ שגיאה" if isinstance(s["result"], dict) and "error" in s["result"] else "✅"
        args = json.dumps(s["args"], ensure_ascii=False)
        parts.append(f"**{i}. `{s['tool']}`** {ok}\n\nארגומנטים:\n```json\n{args}\n```\n"
                     f"<details><summary>תוצאה (JSON)</summary>\n\n```json\n"
                     f"{json.dumps(s['result'], ensure_ascii=False, indent=1)}\n```\n</details>\n")
    return "\n".join(parts)


def tool_error_notes(steps: list[dict]) -> str:
    """Hebrew status lines for tools that failed (details stay in the steps expander)."""
    notes = []
    for s in steps:
        r = s["result"]
        if isinstance(r, dict) and "error" in r and not str(r["error"]).startswith("missing_guests"):
            notes.append(f"⚠️ הכלי `{s['tool']}` החזיר שגיאה, והסוכן קיבל את ההסבר. הפרטים בצעדי הסוכן.")
    return "\n\n".join(notes)


# ------------------------------------------------------------------ event handlers

def respond(user_text, chat, history, model_key, w_price, pending, last_rank):
    """Generator: shows a loading message first, then the agent's answer and results."""
    user_text = (user_text or "").strip()
    no = gr.update()
    if not user_text:
        yield (no,) * 11
        return
    if pending:
        gr.Warning("יש רישום שממתין לאישור. לחצו 'אשר' או 'דחה' לפני שאלה חדשה.")
        yield (no,) * 11
        return

    chat = list(chat or []) + [{"role": "user", "content": user_text},
                               {"role": "assistant", "content": "⏳ הסוכן עובד: בודק תקציב, ספקים וחישובים..."}]
    yield (chat, "", "⏳ הסוכן עובד...", no, no, no, no, no, no, no, no)

    weights = (float(w_price), round(1 - float(w_price), 2))
    res = agent.run_agent(user_text, history or [], model_key, weights)

    if res.error:
        chat[-1] = {"role": "assistant", "content": f"⚠️ {res.error}"}
        # keep the previous history so the user can simply retry
        yield (chat, "", f"⚠️ {res.error}", history, pending, last_rank, no, no, no,
               render_steps(res.steps, res.requests, model_key), gr.update(visible=False))
        return

    chat[-1] = {"role": "assistant", "content": res.answer}

    rank_html, chart, impact_html = no, no, no
    for s in res.steps:
        r = s["result"]
        if not isinstance(r, dict) or "error" in r:
            continue
        if s["tool"] == "rank_vendors":
            rank_html = gr.update(value=render_rank_table(r), visible=True)
            last_rank = {k: v for k, v in s["args"].items() if k not in ("w_price", "w_quality")}
        elif s["tool"] == "get_budget_status":
            chart = gr.update(value=render_budget_chart(r), visible=True)
        elif s["tool"] == "calculate_budget_impact":
            impact_html = gr.update(value=render_impact_card(r), visible=True)

    status = tool_error_notes(res.steps)
    # the approval box appears only when the agent asked for a write action
    approval = gr.update(visible=bool(res.pending_action))
    yield (chat, "", status, res.history, res.pending_action, last_rank, rank_html, chart, impact_html,
           render_steps(res.steps, res.requests, model_key), approval)


def decide(approved: bool, chat, history, pending):
    if not pending:
        return chat, history, None, gr.update(visible=False), "", gr.update()
    text, history, out = agent.apply_decision(pending, approved, history or [])
    chat = list(chat or []) + [{"role": "assistant", "content": text}]
    chart = gr.update()
    if approved and out and "error" not in out:
        chart = gr.update(value=render_budget_chart(tools.get_budget_status()), visible=True)
    return chat, history, None, gr.update(visible=False), "", chart


def rerank(w_price, last_rank):
    """Slider moved: recompute the ranking instantly with the same filters (no model call)."""
    label = f"מחיר {float(w_price):.1f} · איכות {1 - float(w_price):.1f}"
    if not last_rank:
        return gr.update(), label
    r = tools.rank_vendors(**last_rank, w_price=float(w_price), w_quality=round(1 - float(w_price), 2))
    return gr.update(value=render_rank_table(r), visible=True), label


def new_chat():
    hidden = gr.update(value=None, visible=False)
    return ([], [], None, None, "", "", gr.update(value="", visible=False), hidden,
            gr.update(value="", visible=False), "עדיין לא הופעלו כלים.", gr.update(visible=False))


# ------------------------------------------------------------------ layout

def build_ui() -> gr.Blocks:
    with gr.Blocks(title="WedBudget AI") as demo:
        history = gr.State([])       # model-format messages
        pending = gr.State(None)     # write action waiting for approval
        last_rank = gr.State(None)   # filters of the last ranking (for the weights slider)

        with gr.Sidebar(position="right", label="הגדרות", width=380):
            gr.Markdown("### ⚙️ הגדרות")
            model_dd = gr.Dropdown(choices=list(MODELS), value=DEFAULT_MODEL, label="מודל",
                                   info="החלפת מודל היא שינוי בהגדרה בלבד (config.py)")
            w_slider = gr.Slider(0, 1, value=0.5, step=0.1, label="משקל המחיר בדירוג",
                                 info="משקל האיכות = 1 פחות משקל המחיר")
            w_label = gr.Markdown("מחיר 0.5 · איכות 0.5")
            new_btn = gr.Button("🗑️ שיחה חדשה", variant="secondary")
            gr.Markdown("הנתונים סינתטיים, לצורך פרויקט בקורס.\n\n"
                        "בשכבה החינמית האפליקציה \"נרדמת\" אחרי זמן בלי שימוש, והטעינה הראשונה יכולה "
                        "לקחת עשרות שניות.")

        gr.HTML(SNOW_HTML, padding=False)
        gr.HTML("<p class='wb-rings'>💍💍</p><h1>WedBudget AI</h1><p class='wb-divider'>✦ ─── ♡ ─── ✦</p>"
                "<p>קיבלתם הצעת מחיר מספק? הסוכן בודק אותה מול התקציב, מדרג את הספקים "
                "החלופיים וממליץ על 3 הטובים ביותר. רישום הוצאה מתבצע רק אחרי שתאשרו.</p>",
                elem_classes="wb-hero")

        chatbot = gr.Chatbot(label="שיחה", rtl=True, height=520, layout="bubble", elem_classes="wb-chat",
                             feedback_options=None, reasoning_tags=[("<think>", "</think>")],
                             placeholder="שאלו על הצעת מחיר, על ספקים או על התקציב. אפשר להתחיל מכפתור למטה.")
        with gr.Row():
            msg = gr.Textbox(placeholder="למשל: קיבלנו הצעה מצלם ב-12,000 ₪ בצפון, לסגור?", show_label=False,
                             rtl=True, scale=5, autofocus=True)
            send = gr.Button("שליחה", variant="primary", scale=1)

        gr.Markdown("💡 שאלות לדוגמה:", elem_classes="wb-section-title")
        with gr.Row(elem_classes="wb-examples"):
            example_btns = [gr.Button(q, size="sm") for q in EXAMPLES]

        status = gr.Markdown("")

        with gr.Group(visible=False, elem_classes="approval") as approval_box:
            approval_md = gr.Markdown()
            with gr.Row():
                approve_btn = gr.Button("✅ אשר ורשום", variant="primary")
                reject_btn = gr.Button("❌ דחה", variant="stop")

        rank_html = gr.HTML(visible=False)
        impact_html = gr.HTML(visible=False)
        budget_plot = gr.Plot(visible=False, label="מצב התקציב")

        with gr.Accordion("🔍 צעדי הסוכן: איזה כלי הופעל, עם אילו ארגומנטים ומה החזיר", open=False):
            steps_md = gr.Markdown("עדיין לא הופעלו כלים.", elem_classes="steps")

        # --- wiring
        outputs = [chatbot, msg, status, history, pending, last_rank, rank_html, budget_plot, impact_html,
                   steps_md, approval_box]
        inputs = [msg, chatbot, history, model_dd, w_slider, pending, last_rank]

        def show_approval_text(p):
            if not p:
                return gr.update()
            a = p["args"]
            return (f"### ✋ אישור לפני רישום\nהסוכן מבקש לרשום הוצאה:\n\n"
                    f"- **ספק:** {p['vendor_name']} ({a['vendor_id']}, {_he_region(p['region'])})\n"
                    f"- **קטגוריה:** {_he_cat(a['category'])}\n- **סכום:** {_ils(float(a['final_price']))}\n\n"
                    "שום דבר לא נכתב עד שתלחצו **אשר**.")

        for trigger in (msg.submit, send.click):
            trigger(respond, inputs, outputs, show_progress="minimal").then(
                show_approval_text, pending, approval_md)
        for b, q in zip(example_btns, EXAMPLES):
            b.click(lambda q=q: q, None, msg).then(
                respond, inputs, outputs, show_progress="minimal").then(show_approval_text, pending, approval_md)

        decide_out = [chatbot, history, pending, approval_box, status, budget_plot]
        approve_btn.click(lambda c, h, p: decide(True, c, h, p), [chatbot, history, pending], decide_out)
        reject_btn.click(lambda c, h, p: decide(False, c, h, p), [chatbot, history, pending], decide_out)

        w_slider.change(rerank, [w_slider, last_rank], [rank_html, w_label])
        new_btn.click(new_chat, None, [chatbot, history, pending, last_rank, msg, status, rank_html,
                                       budget_plot, impact_html, steps_md, approval_box])
    return demo


demo = build_ui()

if __name__ == "__main__":
    demo.queue(default_concurrency_limit=4).launch(css=CSS, theme=THEME, show_error=False,
        # temporary public link (gradio.live) only when asked: WEDBUDGET_SHARE=1 python app.py
        share=os.getenv("WEDBUDGET_SHARE") == "1")
