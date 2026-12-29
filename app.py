"""
WedBudget AI - ממשק Gradio בעברית.

הרצה מקומית:  python app.py   (ואז לפתוח http://127.0.0.1:7860)
האתר החי רץ ב-Render עם אותה פקודה (ראו "פריסה ל-Render" ב-README).
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import unicodedata
import uuid

import gradio as gr
import plotly.graph_objects as go
from dotenv import load_dotenv

load_dotenv()  # API keys come only from environment variables / .env (never from code)

import agent  # noqa: E402  (after load_dotenv)
import tools  # noqa: E402
from config import DEFAULT_MODEL, MODELS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("wedbudget.app")

EXAMPLES = [
    "קיבלנו הצעה מדי ג'יי רון לוי ב-9,500 ₪ במרכז. לסגור איתו או שיש משהו טוב יותר?",
    "מחפשים צלם בסגנון בוהו בצפון, עם דירוג גבוה. מה יש?",
    "מה מצב התקציב שלנו?",
    "כמה יעלה קייטרינג ל-250 אורחים במרכז?",
    "מי עושה חינה בירושלים? ספרו לי על האפשרות הכי טובה",
]

# the couple's preferences panel: (label, value); "" = doesn't matter
REGION_CHOICES = [("לא משנה", "")] + [(tools.REGION_HE[r], r) for r in tools.REGIONS]
STYLE_CHOICES = [("לא משנה", "")] + [(tools.STYLE_HE[x], x) for x in tools.STYLES]
KOSHER_CHOICES = [("לא משנה", ""), ("כשר", "regular"), ("כשר למהדרין", "mehadrin")]


def prefs_of(region, guests, style, kosher, min_rating) -> dict:
    """The preferences panel as a dict for the agent (empty values are dropped by agent.clean_prefs)."""
    try:
        g = int(guests) if guests not in (None, "") and float(guests) > 0 else None
    except (TypeError, ValueError):
        g = None
    return agent.clean_prefs({"region": region or None, "guests": g, "style": style or None,
                              "kosher": kosher or None, "min_rating": float(min_rating or 0) or None})


# Colors from the validated reference palette (categorical slots 1-2, status critical)
C_PLANNED, C_SPENT, C_CRITICAL = "#257de0", "#f47230", "#dc3c3d"  # over budget is marked by "⚠️ חריגה" text

CSS = """
@import url('https://fonts.googleapis.com/css2?family=Rubik:wght@400;500;700&family=Frank+Ruhl+Libre:wght@500;700&display=swap');
/* wedding palette: ivory white, blush pink, champagne gold */
:root { --wb-ivory: #fffdf9; --wb-blush: #f8e1e7; --wb-rose: #b5546f; --wb-rose-dark: #8e3553;
  --wb-gold: #c9a24b; --wb-gold-soft: #ead9b0; }
body, gradio-app { background: var(--wb-ivory) !important; }
.gradio-container { direction: rtl; font-family: 'Rubik', 'Assistant', Arial, sans-serif !important;
  font-size: 15px; max-width: 804px !important; margin: 0 auto; position: relative;
  background: radial-gradient(circle at 15% 0%, #fdeef2 0%, rgba(253,238,242,0) 45%),
              radial-gradient(circle at 85% 10%, #fbf3e1 0%, rgba(251,243,225,0) 40%),
              var(--wb-ivory) !important; }
.gradio-container .prose, .gradio-container label, .gradio-container textarea,
.gradio-container input { direction: rtl; text-align: right; }
/* sliders: Gradio prints min on the left and max on the right, so the handle must run the same way */
.gradio-container input[type="range"] { direction: ltr; }
/* labels and titles: the question mark and the emoji belong on the Hebrew side */
.gradio-container [data-testid="block-info"], .gradio-container .label-wrap > span:first-child { direction: rtl; }
.gradio-container fieldset label { gap: 6px; }
/* dropdowns: Gradio puts the arrow on the right, on top of the Hebrew text, so it moves to the left */
.gradio-container .wrap-inner .icon-wrap { right: auto !important; left: 10px !important; }
.gradio-container .wrap-inner input { padding-left: 32px !important; }
.gradio-container .prose { font-size: 15px; line-height: 1.6; }
.gradio-container textarea, .gradio-container input { font-size: 15px !important; }
.gradio-container button { font-size: 14px !important; border-radius: 8px !important; }

:root, .gradio-container { --text-xxs: 9px; --text-xs: 11px; --text-sm: 12px; --text-md: 13px;
  --text-lg: 15px; --text-xl: 17px; --text-xxl: 20px; }
/* header: white card with a double gold frame, like a wedding invitation */
.wb-hero { text-align: center !important; padding: 23px 13px 16px !important; margin-bottom: 7px;
  border-radius: 16px !important; background: #fff !important; border: 2px solid var(--wb-gold-soft) !important;
  box-shadow: 0 4px 16px rgba(181, 84, 111, 0.12); }
.wb-hero > div, .wb-hero .prose { border: none !important; box-shadow: none !important; background: transparent !important; }
.wb-hero .wb-rings { font-size: 31px !important; letter-spacing: -7px; margin: 0 0 2px !important; }
.wb-hero h1 { font-family: 'Frank Ruhl Libre', 'Rubik', serif !important; font-size: 38px !important;
  color: var(--wb-rose-dark) !important; margin: 0 0 4px !important; letter-spacing: 1px; }
.wb-hero .wb-divider { color: var(--wb-gold) !important; font-size: 15px !important; letter-spacing: 4px;
  margin: 0 0 7px !important; }
.wb-hero p { font-size: 16px !important; color: #5b4048 !important; max-width: 509px; margin: 0 auto !important; }

/* falling snowflakes (decoration only, does not block clicks) */
.wb-snow { position: fixed; inset: 0; pointer-events: none; z-index: 0; overflow: hidden; }
.wb-snow span { position: absolute; top: -54px; color: #d4849b; opacity: 0.95;
  text-shadow: 0 0 4px rgba(255,255,255,0.9); user-select: none;
  animation: wb-fall linear infinite; }
.wb-snow span:nth-child(3n) { color: #d6b25e; }
@keyframes wb-fall { 0% { transform: translateY(0) rotate(0deg); }
  100% { transform: translateY(110vh) rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .wb-snow { display: none; } }
.gradio-container > * { position: relative; z-index: 1; }

/* buttons: blush and gold */
.gradio-container button.primary { background: linear-gradient(135deg, #c96a85 0%, var(--wb-rose) 100%) !important;
  border: none !important; color: #fff !important; box-shadow: 0 3px 7px rgba(181,84,111,0.25); }
.gradio-container button.primary:hover { filter: brightness(1.06); }
.gradio-container button.secondary { background: #fff !important; border: 1px solid var(--wb-gold-soft) !important;
  color: var(--wb-rose-dark) !important; }

/* chat */
.wb-chat { min-height: 350px; border-radius: 15px !important; border: 1px solid #f3dde3 !important; background: #fff !important;
  box-shadow: 0 4px 11px rgba(181,84,111,0.08); }
.gradio-container button.wb-expand { flex-grow: 0; width: fit-content; align-self: flex-start; }
.wb-chat .message, .wb-chat .message * { font-size: 15px !important; line-height: 1.65; }
.wb-examples button { background: #fff !important; border: 1px solid var(--wb-gold-soft) !important;
  color: var(--wb-rose-dark) !important; white-space: normal !important; font-size: 13px !important;
  border-radius: 669px !important; padding: 7px 12px !important; }
.wb-examples button:hover { background: var(--wb-blush) !important; border-color: #e7b9c6 !important; }
.wb-section-title { font-family: 'Frank Ruhl Libre', 'Rubik', serif; font-size: 17px; font-weight: 700;
  color: var(--wb-rose-dark); margin-top: 8px; }

.steps pre, .steps code { direction: ltr !important; text-align: left !important; font-size: 11px !important; }

/* tables and cards */
.wb-scroll { overflow-x: auto; max-width: calc(100vw - 48px); }   /* a phone scrolls the table sideways; a laptop shows all of it */
.wb-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13px; direction: rtl;
  border-radius: 9px; overflow: hidden; box-shadow: 0 2px 7px rgba(0,0,0,0.06); background: #fff; }
.gradio-container .wb-table th, .gradio-container .wb-table td { padding: 7px 8px; border: none;
  border-bottom: 1px solid #f1e4e7; text-align: right; line-height: 1.45; vertical-align: middle; }
.gradio-container .wb-table th { background: var(--wb-rose); color: #fff; font-weight: 600;
  border-bottom: 2px solid var(--wb-gold); }
.wb-table small { display: block; font-size: 11.5px; font-weight: 400; color: #7d6a70; }
.wb-table th small { color: #fbe9ee; }
.wb-table .nw { white-space: nowrap; }
.wb-table tr.excluded td { color: #8a8a8a; background: #f6f6f6 !important; }
.wb-table tr.partial td { color: #7d6a70; }
.wb-table tr.quoted td { background: #fff1db !important; }
.wb-table tr.top1 td { font-weight: 700; background: #e9f7ee !important; }
/* a note is a full-width line under its vendor, so it is never cut */
.gradio-container .wb-table tr.noted td { border-bottom: none; padding-bottom: 2px; }
.gradio-container .wb-table tr.note td { font-weight: 400; color: var(--wb-rose-dark); padding-top: 0; }
.wb-note { font-size: 13px; color: #5b4048; margin: 7px 0; line-height: 1.6; }
.wb-card { border: 1px solid #f3dde3; border-radius: 12px; padding: 12px; direction: rtl; background: #fff;
  box-shadow: 0 4px 9px rgba(181,84,111,0.08); font-size: 14px; }
.wb-card .big { font-size: 21px; font-weight: 700; margin: 5px 0 8px; }
.approval { border: 3px solid #f2a600 !important; border-radius: 11px !important; padding: 9px !important;
  background: #fffaf0 !important; }
.approval .prose { font-size: 15px; }
"""

THEME = gr.themes.Soft(
    primary_hue="rose", secondary_hue="amber", neutral_hue="stone",
    text_size=gr.themes.sizes.text_md, radius_size=gr.themes.sizes.radius_lg,
    spacing_size=gr.themes.sizes.spacing_sm,
    font=[gr.themes.GoogleFont("Rubik"), "Arial", "sans-serif"],
).set(body_background_fill="#fffdf9", block_background_fill="#ffffff", block_border_color="#f3dde3")

# The page is designed only for a light background. Gradio follows the visitor's system, and in dark mode the text of
# our white tables was almost invisible, so the "dark" class is removed whenever Gradio adds it.
LIGHT_ONLY_HEAD = """
<script>
(() => {
  const light = () => document.body.classList.contains("dark") && document.body.classList.remove("dark");
  light();
  new MutationObserver(light).observe(document.body, { attributes: true, attributeFilter: ["class"] });
})();
</script>
"""

# decorative falling snowflakes: (left %, size px, fall seconds, delay seconds)
_FLAKES = [(4, 27, 14, 0), (12, 20, 18, 4), (20, 34, 16, 9), (29, 22, 20, 2), (37, 29, 15, 11),
           (46, 20, 19, 6), (54, 32, 17, 1), (63, 24, 21, 8), (71, 31, 16, 13), (79, 20, 18, 3),
           (87, 27, 15, 10), (95, 22, 20, 5), (8, 38, 22, 15), (33, 26, 17, 7), (58, 38, 23, 12),
           (83, 24, 19, 16), (50, 27, 21, 14), (24, 24, 16, 12)]
SNOW_HTML = "<div class='wb-snow' aria-hidden='true'>" + "".join(
    f"<span style='left:{x}%;font-size:{s}px;animation-duration:{d}s;animation-delay:-{dl}s'>❄</span>"
    for x, s, d, dl in _FLAKES) + "</div>"


# ------------------------------------------------------------------ rendering helpers

def _ils(x) -> str:
    # wrapped in a left-to-right isolate so "-1,500 ₪" is not flipped by the RTL layout
    return f"\u2066{x:,.0f} ₪\u2069" if isinstance(x, (int, float)) else "-"


def _is_foreign(ch: str) -> bool:
    """A letter (or a vowel mark) that is neither Hebrew nor Latin. Digits, punctuation, ₪ and emoji are not letters."""
    return unicodedata.category(ch)[0] in "LM" and not unicodedata.name(ch, "").startswith(
        ("HEBREW", "LATIN", "COMBINING", "VARIATION SELECTOR", "INFORMATION SOURCE"))     # the last three: emoji parts


def without_foreign_letters(text: str) -> str:
    """The answer without stray letters that models sometimes mix into a Hebrew word (e.g. a Georgian one)."""
    foreign = sum(map(_is_foreign, text))
    hebrew = sum("\u05d0" <= ch <= "\u05ea" for ch in text)
    if foreign >= hebrew:        # nothing to clean, or an answer that is really in another language
        return text
    return "".join(ch for ch in text if not _is_foreign(ch))


def _he_cat(c: str) -> str:
    return tools.CATEGORY_HE.get(c, c)


def _he_region(r: str | None) -> str:
    return tools.REGION_HE.get(r, r or "-")


def _he_style(s: str | None) -> str:
    return "-" if s == "not_relevant" else tools.STYLE_HE.get(s, s or "")   # rabbi, transport


def render_combinations(res: dict) -> str:
    """HTML table: one block per combination (e.g. venue + catering + DJ) with its total against the budget."""
    head = f"<div class='wb-note'><b>שילובים: {' + '.join(map(_he_cat, res['categories']))}</b>"
    if not res["combinations"]:
        return head + f" · ❗ אין ספק מתאים בקטגוריה {_he_cat(res['missing_category'])}.</div>"
    guests = res["filters"]["guests"]
    head += f" · תקציב כולל {_ils(res['total_budget'])}" + (f" · {guests} אורחים" if guests else "") + "</div>"
    rows = []
    for c in res["combinations"]:
        verdict = f"❗ חריגה של {_ils(c['overrun'])}" if c["over_budget"] else f"✅ נשאר {_ils(c['left'])}"
        rows.append(_row("top1" if c["rank"] == 1 else "quoted",
                         [f"שילוב {c['rank']}", "", _nw(_ils(c["total_cost"])), "", _nw(verdict)]))
        for v in c["vendors"]:
            note = f"לא בדיוק מה שביקשתם: {v['not_ideal']}" if v.get("not_ideal") else ""
            rows.append(_row("", [_two_lines(_he_cat(v["category"]), _venue_capacity(v)), _vendor_cell(v), _price_cell(v),
                                  _nw(f"{v['avg_rating']} ⭐", f"{v['review_count']} ביקורות"), note]))
    cols = ["קטגוריה", "ספק", "מחיר כולל", "דירוג", "הערה"]
    foot = ("<div class='wb-note'>קודם שילובים בתוך התקציב, אחר כך מי שהכי מתאים למה שביקשתם, ואז ציון: משקל מחיר × "
            "קרבה לתקציב + משקל איכות × ממוצע ציוני האיכות. ספקים עם מעט ביקורות לא נכללים.</div>")
    return head + _table(cols, rows) + foot


def render_rank_table(res: dict) -> str:
    """HTML table: top vendors with per-criterion scores, the quoted vendor, and excluded vendors in grey."""
    if not res or "error" in res:
        return ""
    if "combinations" in res:
        return render_combinations(res)
    f = res["filters"]
    w = res["weights"]
    title = f"<b>דירוג ספקים: {_he_cat(res['category'])}</b>"
    filt = [f"אזור: {_he_region(f['region'])}" if f["region"] else "כל האזורים"]
    if f["max_price"]:
        filt.append(f"עד {_ils(f['max_price'])}")
    if f["guests"]:
        filt.append(f"{f['guests']} אורחים")
    if f.get("style"):
        filt.append("סגנון " + " או ".join(tools.STYLE_HE[s] for s in (f["style"], f.get("other_style")) if s))
    if f.get("kosher"):
        filt.append(tools.KOSHER_HE.get(f["kosher"], f["kosher"]))
    if f.get("min_rating"):
        filt.append(f"דירוג {f['min_rating']}⭐ ומעלה")
    head = (f"<div class='wb-note'>{title} · {' · '.join(filt)} · משקלים: מחיר {w['w_price']}, "
            f"איכות {w['w_quality']}</div>")
    cols = ["#", "ספק", "מחיר כולל", "דירוג", "מה כלול", "ציון מחיר", _two_lines("ציון איכות", "וילסון"), "ציון כולל"]
    show_region = not f["region"]        # with a region filter all the rows are from the same region
    rows = []
    top_ids = {v["vendor_id"] for v in res["top"]}
    quoted_ids = {m["vendor_id"] for m in res.get("quote_vendor_matches", [])}
    quoted = [m for m in res.get("quote_vendor_matches", []) if m.get("status") == "candidate"]
    shown = set()
    for v in res["top"] + quoted + res.get("other_partial_matches", []):
        if v["vendor_id"] in shown:
            continue
        shown.add(v["vendor_id"])
        in_top = v["vendor_id"] in top_ids
        notes = ["📌 הספק ששאלתם עליו"] if v["vendor_id"] in quoted_ids and not in_top else []
        if v.get("not_ideal"):
            notes.append(f"לא בדיוק מה שביקשתם: {v['not_ideal']}")
        if v.get("low_confidence"):
            notes.append("⚠️ מעט ביקורות, הציון לא אמין")
        cls = ("top1" if v["rank"] == 1 else "") if in_top else "quoted" if v["vendor_id"] in quoted_ids else "partial"
        rows.append(_row(cls, [v["rank"], _vendor_cell(v, show_region), _price_cell(v),
                               _nw(f"{v.get('avg_rating', '')} ⭐", f"{v['review_count']} ביקורות",
                                   f"{v['positive_rate']:.0%} חיוביות"),
                               _includes_cell(v), v["price_score"], v["quality_score"], v["total_score"]],
                         " · ".join(notes)))
    reasons = {"region": lambda e: f"נפסל: האזור {_he_region(e['region'])}",
               "max_price": lambda e: f"נפסל: המחיר מעל {_ils(f['max_price'])}",
               "capacity": lambda e: f"נפסל: לא מתאים ל-{f['guests']} אורחים",
               "kosher": lambda e: "נפסל: רמת כשרות"}
    hidden = res.get("excluded_other_regions", 0)        # vendors from other regions are only counted
    for e in res["excluded"]:
        reason = reasons.get(e["reason_code"], lambda e: "נפסל")(e)
        rows.append(_row("excluded", ["-", _vendor_cell(e, show_region), _nw(_ils(e["total_price"])),
                                      "", "", "", "", ""], reason))
    if not res["top"]:
        head += "<div class='wb-note'>❗ אין אף ספק שעומד בסינון הזה.</div>"
    if hidden:
        head += f"<div class='wb-note'>{hidden} ספקים מאזורים אחרים לא מוצגים.</div>"
    foot = ("<div class='wb-note'>ציון מחיר = המחיר הזול ביותר חלקי מחיר הספק. ציון איכות = החסם התחתון של "
            "רווח וילסון 95% על אחוז הביקורות החיוביות. ציון כולל = משקל מחיר × ציון מחיר + משקל איכות × ציון איכות. "
            "סגנון ודירוג מינימלי לא פוסלים ספק: מי שלא מתאים בדיוק מופיע אחרי המתאימים, עם הערה. "
            "אפשר לשנות את המשקלים בחלונית \"מה חשוב לנו\".</div>")
    return head + _table(cols, rows) + foot


class _Html(str):
    """A table cell that is already escaped HTML."""


def _two_lines(main, *small) -> _Html:
    """A main line, with smaller lines under it."""
    return _Html(html.escape(str(main)) + "".join(f"<small>{html.escape(str(x))}</small>" for x in small if x))


def _nw(main, *small) -> _Html:
    return _Html(f"<div class='nw'>{_two_lines(main, *small)}</div>")


def _vendor_cell(v: dict, show_region: bool = False) -> _Html:
    details = [_he_region(v["region"]) if show_region else "", _he_style(v.get("style")).strip("-")]
    return _two_lines(v["name"], v["vendor_id"], " · ".join(d for d in details if d))


def _venue_capacity(v: dict) -> str:
    """The real number of guests a venue can host ("" for the other categories)."""
    is_venue = (v.get("vendor_id") or "").startswith("VEN-")
    return f"עד {v['max_guests']} אורחים" if is_venue and v.get("max_guests") else ""


def _includes_cell(v: dict) -> _Html:
    """The package, and under it the extras that the package text does not already mention."""
    package = v.get("package_desc") or ""
    if _venue_capacity(v):       # the data has one fixed text, "עד 300 אורחים", for all the venues (see the README)
        package = re.sub(r"עד \d+ אורחים", _venue_capacity(v), package)
    extras = [x for x in (v.get("includes") or "").split(", ") if x and x not in package]
    if not package:
        return _two_lines(", ".join(extras))
    return _two_lines(package, f"ועוד: {', '.join(extras)}" if extras else "")


def _price_cell(v: dict) -> _Html:
    return _nw(_ils(v["total_price"]), f"{v['price']} ₪ למנה" if v["price_type"] == "per_guest" else "")


def _cell(c) -> str:
    return c if isinstance(c, _Html) else html.escape(str(c))


def _table(cols: list, rows: list[str]) -> str:
    return ("<div class='wb-scroll'><table class='wb-table'><thead><tr>" + "".join(f"<th>{_cell(c)}</th>" for c in cols) +
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")


def _row(cls: str, cells: list, note: str = "") -> str:
    """One table row, and under it a full-width line for the note, if there is one."""
    row = f"<tr class='{cls}{' noted' if note else ''}'>" + "".join(f"<td>{_cell(c)}</td>" for c in cells) + "</tr>"
    if note:
        row += f"<tr class='{cls} note'><td></td><td colspan='{len(cells) - 1}'>{html.escape(note)}</td></tr>"
    return row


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
    title = "מתוכנן מול הוצא לפי קטגוריה"           # shown right to left, or the last ₪ jumps to the wrong side
    if "total" in res:
        t = res["total"]
        title += f" · סה\"כ נשאר {_ils(t['remaining'])} מתוך {_ils(t['planned'])}"
    fig.update_layout(title=f"\u2067{title}\u2069", barmode="group", bargap=0.25, bargroupgap=0.05,
                      height=max(270, 42 * len(cats) + 150), margin=dict(l=30, r=10, t=85, b=30),
                      font=dict(family="Rubik, Arial, sans-serif", size=13),
                      # above the bars: under them its white box covered the numbers of the axis
                      legend=dict(orientation="h", y=1, yanchor="bottom", x=1, xanchor="right"), plot_bgcolor="white",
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


def render_steps(steps: list[dict], requests: int, model_key: str, recovered: int = 0) -> str:
    fixed = (f"\n\n🔧 המודל כתב {recovered} קריאות לא תקינות לכלי, והסוכן תיקן אותן לבד." if recovered else "")
    if not steps:
        return f"לא הופעלו כלים בשאלה האחרונה. (בקשות למודל: {requests}, מודל: {model_key}){fixed}"
    parts = [f"**מודל:** {model_key} · **בקשות למודל בשאלה הזו (M):** {requests} · **קריאות לכלים:** {len(steps)}{fixed}\n"]
    for i, s in enumerate(steps, 1):
        ok = "❌ שגיאה" if isinstance(s["result"], dict) and "error" in s["result"] else "✅"
        args = json.dumps(s["args"], ensure_ascii=False)
        parts.append(f"**{i}. `{s['tool']}`** {ok}\n\nארגומנטים:\n```json\n{args}\n```\n"
                     f"<details><summary>תוצאה (JSON)</summary>\n\n```json\n"
                     f"{json.dumps(s['result'], ensure_ascii=False, indent=1)}\n```\n</details>\n")
    return "\n".join(parts)


def tool_error_notes(steps: list[dict]) -> str:
    """Hebrew status lines for tools that failed and were not fixed by a later call (details stay in the steps)."""
    notes = []
    for i, s in enumerate(steps):
        r = s["result"]
        if any(x["tool"] == s["tool"] and "error" not in x["result"] for x in steps[i + 1:]):
            continue     # the agent corrected the call by itself, so the couple has nothing to do about it
        if isinstance(r, dict) and "error" in r and not str(r["error"]).startswith("missing_guests"):
            notes.append(f"⚠️ הכלי `{s['tool']}` החזיר שגיאה, והסוכן קיבל את ההסבר. הפרטים בצעדי הסוכן.")
    return "\n\n".join(notes)


# ------------------------------------------------------------------ event handlers

def visitor_id(request: gr.Request | None) -> str:
    """Each open page has its own session id, so each visitor gets their own budget (a refresh starts a clean one)."""
    # no session id (a direct API call): a one-time budget, never one that is shared with others
    return (request.session_hash if request else None) or uuid.uuid4().hex


def start_question(text, running, pending):
    """Runs before every question. Returns (the question or "", the text box, running).
    A question that cannot be sent now is refused with a message, and stays in the text box."""
    text = (text or "").strip()
    if not text:
        return "", gr.update(), running
    if running:
        gr.Warning("הסוכן עדיין עונה על השאלה הקודמת. חכו לתשובה, או לחצו 'שיחה חדשה'.")
        return "", gr.update(), running
    if pending:
        gr.Warning("יש רישום שממתין לאישור. לחצו 'אשר' או 'דחה' לפני שאלה חדשה.")
        return "", gr.update(), running
    return text, "", True


def respond(user_text, chat, history, model_key, w_price, pending, last_rank,
            region, guests, style, kosher, min_rating, request: gr.Request = None):
    """Generator: shows a loading message first, then the agent's answer and results.
    It never touches the text box, so what the visitor types while waiting is kept."""
    no = gr.update()
    if not user_text:            # start_question refused it
        yield (no,) * 11
        return

    chat = list(chat or []) + [{"role": "user", "content": user_text},
                               {"role": "assistant", "content": "⏳ הסוכן עובד: בודק תקציב, ספקים וחישובים..."}]
    yield (chat, "⏳ הסוכן עובד...", no, no, no, no, no, no, no, no, True)

    weights = (float(w_price), round(1 - float(w_price), 2))
    try:
        with tools.visitor_data(visitor_id(request)):
            res = agent.run_agent(user_text, history or [], model_key, weights,
                                  prefs=prefs_of(region, guests, style, kosher, min_rating))
    except Exception:            # a safety net: without it the chat would stay on "working" forever
        logger.exception("run_agent failed")
        res = agent.AgentResult(error="משהו השתבש והתשובה לא הושלמה. נסו לשאול שוב, אפשר בניסוח אחר.")

    if res.error:
        chat[-1] = {"role": "assistant", "content": f"⚠️ {res.error}"}
        # keep the previous history so the user can simply retry
        yield (chat, f"⚠️ {res.error}", history, pending, last_rank, no, no, no,
               render_steps(res.steps, res.requests, model_key, res.recovered), gr.update(visible=False), False)
        return

    chat[-1] = {"role": "assistant", "content": without_foreign_letters(res.answer)}

    rank_html, chart, impact_html = no, no, no
    for s in res.steps:
        r = s["result"]
        if not isinstance(r, dict) or "error" in r:
            continue
        if s["tool"] == "rank_vendors":
            rank_html = gr.update(value=render_rank_table(r), visible=True)
            # the model's own arguments: preferences and weights are re-applied when the couple changes them
            last_rank = {k: v for k, v in s.get("model_args", s["args"]).items() if k not in ("w_price", "w_quality")}
        elif s["tool"] == "get_budget_status":
            chart = gr.update(value=render_budget_chart(r), visible=True)
        elif s["tool"] == "calculate_budget_impact":
            impact_html = gr.update(value=render_impact_card(r), visible=True)

    status = tool_error_notes(res.steps)
    # the approval box appears only when the agent asked for a write action
    approval = gr.update(visible=bool(res.pending_action))
    yield (chat, status, res.history, res.pending_action, last_rank, rank_html, chart, impact_html,
           render_steps(res.steps, res.requests, model_key, res.recovered), approval, False)


def decide(approved: bool, chat, history, pending, request: gr.Request = None):
    if not pending:
        return chat, history, None, gr.update(visible=False), "", gr.update()
    chart = gr.update()
    with tools.visitor_data(visitor_id(request)):
        text, history, out = agent.apply_decision(pending, approved, history or [])
        if approved and out and "error" not in out:
            chart = gr.update(value=render_budget_chart(tools.get_budget_status()), visible=True)
    chat = list(chat or []) + [{"role": "assistant", "content": text}]
    return chat, history, None, gr.update(visible=False), "", chart


def approve(chat, history, pending, request: gr.Request):
    return decide(True, chat, history, pending, request)


def reject(chat, history, pending, request: gr.Request):
    return decide(False, chat, history, pending, request)


def rerank_error(error: str) -> str:
    """The new settings cannot be ranked: say why in Hebrew, instead of an empty table."""
    if error.startswith("missing_guests"):
        text = "המחיר בקטגוריה הזו הוא לפי אורח. כתבו מספר אורחים בחלונית \"מה חשוב לנו\", והדירוג יחזור."
    elif error.startswith("Nothing is left in the budget plan"):
        text = "לא נשאר תקציב בקטגוריות האלה. כתבו לסוכן בצ'אט מה התקציב הכולל שלכם לשילוב."
    else:
        text = "לא הצלחנו לעדכן את הדירוג. שאלו את הסוכן שוב בצ'אט."
    return f"<div class='wb-note'>⚠️ {text}</div>"


def rerank(w_price, last_rank, region, guests, style, kosher, min_rating, request: gr.Request = None):
    """Weights or preferences changed: recompute the last ranking instantly (no model call).
    A combinations ranking also reads the budget that is left and the signed vendors, so it needs the visitor's data."""
    label = f"מחיר {float(w_price):.1f} · איכות {1 - float(w_price):.1f}"
    if not last_rank:
        return gr.update(), label
    args, _ = agent.apply_preferences(last_rank, prefs_of(region, guests, style, kosher, min_rating))
    with tools.visitor_data(visitor_id(request)):
        r = tools.rank_vendors(**args, w_price=float(w_price), w_quality=round(1 - float(w_price), 2))
    table = rerank_error(r["error"]) if "error" in r else render_rank_table(r)
    return gr.update(value=table, visible=True), label


def new_chat():
    hidden = gr.update(value=None, visible=False)
    return ([], [], None, None, "", "", gr.update(value="", visible=False), hidden,
            gr.update(value="", visible=False), "עדיין לא הופעלו כלים.", gr.update(visible=False), "", False)


CHAT_HEIGHT = 350
EXPAND_LABEL, SHRINK_LABEL = "🔍 הגדלת השיחה", "🔍 הקטנת השיחה"


def toggle_chat(expanded: bool):
    """Switch between the short chat window (it scrolls) and one as tall as the whole conversation."""
    expanded = not expanded
    return (expanded, gr.update(height="auto" if expanded else CHAT_HEIGHT),
            gr.update(value=SHRINK_LABEL if expanded else EXPAND_LABEL))


# ------------------------------------------------------------------ layout

def build_ui() -> gr.Blocks:
    with gr.Blocks(title="WedBudget AI") as demo:
        history = gr.State([])       # model-format messages
        pending = gr.State(None)     # write action waiting for approval
        question = gr.State("")      # the question that was sent
        running = gr.State(False)    # the agent is answering now
        last_rank = gr.State(None)   # filters of the last ranking (for the weights slider)

        with gr.Sidebar(position="right", label="הגדרות", width=255):
            gr.Markdown("### ⚙️ הגדרות")
            # radio, not a dropdown: a key press in a dropdown filters the list and hid the second model
            model_dd = gr.Radio(choices=list(MODELS), value=DEFAULT_MODEL, label="מודל",
                                   info="החלפת מודל היא שינוי בהגדרה בלבד (config.py)")
            side_new_btn = gr.Button("✨ שיחה חדשה", variant="secondary")
            gr.Markdown("הנתונים סינתטיים, לצורך פרויקט בקורס.\n\n"
                        "🔒 התקציב כאן הוא רק שלכם: מה שתאשרו לא יופיע אצל אף אחד אחר. "
                        "רענון הדף מתחיל מחדש עם תקציב נקי.\n\n"
                        "בשכבה החינמית האפליקציה \"נרדמת\" אחרי זמן בלי שימוש, והטעינה הראשונה יכולה "
                        "לקחת עשרות שניות.")

        gr.HTML(SNOW_HTML, padding=False)
        gr.HTML("<p class='wb-rings'>💍💍</p><h1>WedBudget AI</h1><p class='wb-divider'>✦ ─── ♡ ─── ✦</p>"
                "<p>קיבלתם הצעת מחיר מספק? הסוכן בודק אותה מול התקציב, מדרג את הספקים "
                "החלופיים וממליץ על 3 הטובים ביותר. רישום הוצאה מתבצע רק אחרי שתאשרו.</p>",
                elem_classes="wb-hero")

        with gr.Accordion("💕 מה חשוב לנו? הסוכן ידרג את הספקים לפי זה", open=True, elem_classes="wb-prefs"):
            with gr.Row():
                region_dd = gr.Dropdown(REGION_CHOICES, value="", label="אזור")
                guests_nb = gr.Number(value=None, label="מספר אורחים", precision=0, minimum=0)
                style_dd = gr.Dropdown(STYLE_CHOICES, value="", label="סגנון")
                kosher_dd = gr.Dropdown(KOSHER_CHOICES, value="", label="כשרות",
                                        info="רק לאוכל, אולמות ואירועים")
            with gr.Row():
                rating_sl = gr.Slider(0, 5, value=0, step=0.5, label="דירוג מינימלי (כוכבים)",
                                      info="0 = לא משנה")
                w_slider = gr.Slider(0, 1, value=0.5, step=0.1, label="מה חשוב יותר: מחיר או איכות?",
                                     info="ימינה = המחיר חשוב יותר")
            w_label = gr.Markdown("מחיר 0.5 · איכות 0.5")
            gr.Markdown("אפשר גם לכתוב לסוכן בצ'אט מה חשוב לכם. מה שכתוב בצ'אט קובע. "
                        "רוצים ספק אחר מהרשימה, או ספק שמצאתם בעצמכם? פשוט כתבו לסוכן, למשל: "
                        "\"סגרנו עם DJ דני ב-5,200 ₪\".", elem_classes="wb-note")
        prefs_in = [region_dd, guests_nb, style_dd, kosher_dd, rating_sl]

        expanded = gr.State(False)   # is the chat window as tall as the whole conversation
        expand_btn = gr.Button(EXPAND_LABEL, variant="secondary", size="sm", elem_classes="wb-expand")
        chatbot = gr.Chatbot(label="שיחה", rtl=True, height=CHAT_HEIGHT, layout="bubble", elem_classes="wb-chat",
                             feedback_options=None, reasoning_tags=[("<think>", "</think>")],
                             placeholder="שאלו על הצעת מחיר, על ספקים או על התקציב. אפשר להתחיל מכפתור למטה.")
        with gr.Row():
            msg = gr.Textbox(placeholder="למשל: קיבלנו הצעה מצלם ב-12,000 ₪ בצפון, לסגור?", show_label=False,
                             rtl=True, scale=5, autofocus=True)
            send = gr.Button("שליחה", variant="primary", scale=1)
            new_btn = gr.Button("✨ שיחה חדשה", variant="secondary", scale=1)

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
        outputs = [chatbot, status, history, pending, last_rank, rank_html, budget_plot, impact_html,
                   steps_md, approval_box, running]
        inputs = [question, chatbot, history, model_dd, w_slider, pending, last_rank, *prefs_in]

        def show_approval_text(p):
            if not p:
                return gr.update()
            a = p["args"]
            who = (f"{p['vendor_name']} (ספק שמצאתם בעצמכם, לא מהמאגר)" if p.get("external")
                   else f"{p['vendor_name']} ({a['vendor_id']}, {_he_region(p['region'])})")
            return (f"### ✋ אישור לפני רישום\nהסוכן מבקש לרשום הוצאה:\n\n"
                    f"- **ספק:** {who}\n"
                    f"- **קטגוריה:** {_he_cat(a['category'])}\n- **סכום:** {_ils(float(a['final_price']))}\n\n"
                    "שום דבר לא נכתב עד שתלחצו **אשר**.")

        sent = [question, msg, running]
        starts = [gr.on([msg.submit, send.click], start_question, [msg, running, pending], sent, show_progress="hidden")]
        for b, q in zip(example_btns, EXAMPLES):         # an example leaves what is typed in the text box
            starts.append(b.click(lambda running, pending, q=q: start_question(q, running, pending)[::2],
                                  [running, pending], [question, running], show_progress="hidden"))
        answers = [s.then(respond, inputs, outputs, show_progress="minimal") for s in starts]
        for a in answers:
            a.then(show_approval_text, pending, approval_md)

        decide_out = [chatbot, history, pending, approval_box, status, budget_plot]
        approve_btn.click(approve, [chatbot, history, pending], decide_out)
        reject_btn.click(reject, [chatbot, history, pending], decide_out)

        for comp in (w_slider, *prefs_in):
            comp.change(rerank, [w_slider, last_rank, *prefs_in], [rank_html, w_label])
        clear_out = [chatbot, history, pending, last_rank, msg, status, rank_html,
                     budget_plot, impact_html, steps_md, approval_box, question, running]
        expand_btn.click(toggle_chat, expanded, [expanded, chatbot, expand_btn], show_progress="hidden")
        for b in (new_btn, side_new_btn):
            b.click(new_chat, None, clear_out, cancels=answers)     # an answer in progress must not come back
        # the chat's own 🗑 button must also clear what the model remembers, not only the screen
        chatbot.clear(new_chat, None, clear_out, cancels=answers)
    return demo


demo = build_ui()

if __name__ == "__main__":
    demo.queue(default_concurrency_limit=4).launch(css=CSS, theme=THEME, head=LIGHT_ONLY_HEAD, show_error=False,
        # temporary public link (gradio.live) only when asked: WEDBUDGET_SHARE=1 python app.py
        share=os.getenv("WEDBUDGET_SHARE") == "1")
