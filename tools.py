"""
ארבעת הכלים של WedBudget AI.

כל כלי הוא פונקציה דטרמיניסטית של Python שמחזירה dict (שנשלח למודל כ-JSON).
כל חישוב נעשה כאן, לא במודל. בשגיאה הכלי מחזיר {"error": "..."} ולא זורק חריגה.

הכלים:
  get_budget_status(category=None)
  rank_vendors(category, region=None, max_price=None, guests=None, w_price=0.5, w_quality=0.5,
               top_k=3, quote_vendor_name=None, style=None, kosher=None, min_rating=None, other_style=None,
               combine_with=None, total_budget=None)
      <- עם combine_with: 3 שילובים של ספק אחד מכל קטגוריה (למשל אולם + קייטרינג + די ג'יי) מול תקציב כולל.
  calculate_budget_impact(category, price)
  record_expense_decision(category, vendor_id=None, final_price, vendor_name=None)
      <- כותב. רק אחרי לחיצה על "אשר". vendor_id לספק מהמאגר, או vendor_name לספק שהזוג מצא בעצמו.
"""
from __future__ import annotations

import itertools
import math
import os
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from pathlib import Path
from typing import Any

import db

DATA_DIR = Path(os.getenv("WEDBUDGET_DATA_DIR", Path(__file__).resolve().parent / "data"))

# the folder of the visitor whose request is running now (None = DATA_DIR: tests, evaluation, scripts)
_visitor_dir: ContextVar[Path | None] = ContextVar("visitor_dir", default=None)


@contextmanager
def visitor_data(visitor_id: str):
    """Inside this block every tool reads and writes the visitor's own database, not the shared one."""
    token = _visitor_dir.set(db.visitor_dir(DATA_DIR, visitor_id))
    try:
        yield
    finally:
        _visitor_dir.reset(token)


def data_dir() -> Path:
    return _visitor_dir.get() or DATA_DIR

CATEGORIES = ["venue", "catering", "dj", "photographer", "videographer", "bridal_dress",
              "groom_suit", "makeup", "hair", "magnets", "flowers_design", "invitations",
              # the events around the wedding and more vendor types
              "engagement", "henna", "rings", "guest_favors", "cake_desserts", "bar", "band",
              "lighting_decor", "transport", "bridal_suite", "wedding_planner", "rabbi", "bachelorette"]
REGIONS = ["north", "haifa", "center", "jerusalem", "south"]

CATEGORY_HE = {
    "venue": "אולם", "catering": "קייטרינג", "dj": "דיג'יי", "photographer": "צלם",
    "videographer": "וידאו", "bridal_dress": "שמלת כלה", "groom_suit": "חליפת חתן",
    "makeup": "איפור", "hair": "תסרוקת", "magnets": "מגנטים", "flowers_design": "פרחים ועיצוב",
    "invitations": "הזמנות", "engagement": "אירוסין", "henna": "חינה", "rings": "טבעות",
    "guest_favors": "מתנות לאורחים", "cake_desserts": "עוגה וקינוחים", "bar": "בר אלכוהול",
    "band": "להקה ונגנים", "lighting_decor": "עיצוב ותאורה", "transport": "הסעות",
    "bridal_suite": "סוויטת כלולות", "wedding_planner": "מפיקת אירועים", "rabbi": "רב / עורך טקס",
    "bachelorette": "מסיבת רווקות",
}
REGION_HE = {"north": "צפון", "haifa": "חיפה", "center": "מרכז", "jerusalem": "ירושלים", "south": "דרום"}
STYLES = ["classic", "modern", "boho", "rustic", "luxury", "minimalist", "mediterranean"]
STYLE_HE = {"classic": "קלאסי", "modern": "מודרני", "boho": "בוהו", "rustic": "כפרי", "luxury": "יוקרתי",
            "minimalist": "מינימליסטי", "mediterranean": "ים תיכוני"}
KOSHER_LEVELS = ["regular", "mehadrin"]           # a filter: "regular" also accepts mehadrin
KOSHER_HE = {"none": "לא כשר", "regular": "כשר (רבנות)", "mehadrin": "כשר למהדרין", "not_relevant": "לא רלוונטי"}
CANCELLATION_HE = {"flexible": "גמישה (החזר מלא עד חודש לפני)", "moderate": "בינונית (החזר חלקי)",
                   "strict": "קשוחה (המקדמה לא חוזרת)"}

LOW_CONFIDENCE_REVIEWS = 10
WILSON_Z = 1.96  # 95%
# parts of the rank_vendors result that only the app's table uses. agent.py does not send them to the model: they cost
# tokens, and the model read "15 vendors in other regions" as 15 vendors that fit the couple
APP_ONLY_KEYS = {"other_partial_matches", "excluded_other_regions"}


def for_model(result: Any) -> Any:
    """The tool result as the model gets it: without the app-only parts and without empty or not_relevant fields."""
    if isinstance(result, list):
        return [for_model(x) for x in result]
    if isinstance(result, dict):
        return {k: for_model(v) for k, v in result.items()
                if k not in APP_ONLY_KEYS and v is not None and v != "not_relevant"}
    return result


NO_PREFERENCE = {"", "0", "any", "all", "none", "null", "not_relevant"}   # what models write for "doesn't matter"
SIGNED_STATUSES = {"signed", "approved_by_user"}


# ---------------------------------------------------------------- helpers

def _select(sql: str, params: tuple = ()) -> list[dict]:
    """Read query on a READ-ONLY connection (the read tools can never change the data)."""
    return db.select(data_dir(), sql, params)


def all_vendors() -> list[dict]:
    return _select("SELECT * FROM vendors ORDER BY rowid")


def get_vendor(vendor_id: Any) -> dict | None:
    rows = _select("SELECT * FROM vendors WHERE vendor_id = ?", (str(vendor_id),))
    return rows[0] if rows else None


def _check_category(category: Any) -> str | None:
    if category not in CATEGORIES:
        return f"Unknown category '{category}'. Valid values: {', '.join(CATEGORIES)}"
    return None


def _to_number(value: Any, field: str) -> tuple[float | None, str | None]:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None, f"'{field}' must be a number, got {value!r}"
    if math.isnan(x) or x <= 0:
        return None, f"'{field}' must be a positive number, got {value!r}"
    return x, None


def _or_none(value: Any) -> Any:
    """0, "" or "any" in an optional filter means "no preference". Models send these instead of leaving it out."""
    return None if value == 0 or str(value).strip().lower() in NO_PREFERENCE else value


def wilson_interval(successes: int, n: int, z: float = WILSON_Z) -> tuple[float, float]:
    """95% Wilson score interval for a proportion successes/n."""
    if n <= 0:
        return 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _spent_by_category() -> dict[str, float]:
    spent = {c: 0.0 for c in CATEGORIES}
    for row in _select("SELECT category, SUM(amount) AS total FROM expenses GROUP BY category"):
        spent[row["category"]] = float(row["total"])
    return spent


def _signed_vendor(category: str) -> str | None:
    """vendor_id of the signed vendor, or the name of a vendor the couple added themselves."""
    marks = ", ".join("?" for _ in SIGNED_STATUSES)
    rows = _select(f"SELECT vendor_id, external_vendor FROM expenses WHERE category = ? AND status IN ({marks}) "
                   "ORDER BY rowid LIMIT 1", (category, *sorted(SIGNED_STATUSES)))
    if not rows:
        return None
    return rows[0]["vendor_id"] or rows[0]["external_vendor"]


def _normalize_name(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum()).lower()


# the vendor page: details the agent can tell the couple about a vendor (all from the database)
PROFILE_KEYS = ["avg_rating", "years_experience", "style", "kosher", "max_guests", "deposit_pct",
                "cancellation", "includes", "highlight"]


def _profile(v: dict) -> dict:
    return {
        "avg_rating": float(v["avg_rating"]), "years_experience": int(v["years_experience"]),
        "style": v["style"], "kosher": v["kosher"],
        "max_guests": int(v["max_guests"]) if v.get("max_guests") is not None else None,
        "deposit_pct": int(v["deposit_pct"]), "cancellation": v["cancellation"],
        "includes": v["includes"], "highlight": v["highlight"],
    }


def _exclusion(v: dict, item: dict, region, max_price, kosher, guests) -> tuple[str, str] | None:
    """The first must-have filter this vendor fails, as (reason_code, reason), or None if it can be offered."""
    if region and v["region"] != region:
        return "region", f"region is {v['region']}, not {region}"
    if max_price is not None and item["total_price"] > max_price:
        return "max_price", f"total price {item['total_price']} > max_price {round(max_price)}"
    if guests is not None and item["max_guests"] is not None and guests > item["max_guests"]:
        return "capacity", f"hosts up to {item['max_guests']} guests, fewer than {guests}"
    if kosher == "mehadrin" and v["kosher"] != "mehadrin":
        return "kosher", f"kosher level is {v['kosher']}, not mehadrin"
    if kosher == "regular" and v["kosher"] not in ("regular", "mehadrin"):
        return "kosher", f"kosher level is {v['kosher']}"
    return None


def _not_ideal(item: dict, styles: list[str], min_rating) -> list[str]:
    """
    What the couple asked for and this vendor does not have, in Hebrew. Style and rating are a matter of taste:
    they never remove a vendor, they only put it after the full matches, with this note.
    """
    notes = []
    if styles and item["style"] not in (*styles, "not_relevant"):   # a rabbi or a bus has no style
        notes.append(f"סגנון {STYLE_HE[item['style']]} ולא {' או '.join(STYLE_HE[s] for s in styles)}")
    if min_rating is not None and item["avg_rating"] < min_rating:
        notes.append(f"דירוג {item['avg_rating']:g}, מתחת ל-{min_rating:g}")
    return notes


def _excluded_summary(excluded: list[dict]) -> str:
    """Ready Hebrew text with the number of excluded vendors per reason, so the model does not count by itself."""
    texts = {"max_price": "מעל המחיר המקסימלי", "capacity": "בקיבולת קטנה ממספר האורחים",
             "kosher": "ברמת כשרות אחרת"}
    codes = [e["reason_code"] for e in excluded]
    return ", ".join(f"{codes.count(c)} {text}" for c, text in texts.items() if c in codes)


def kosher_relevant(category: str) -> bool:
    """True for categories where kosher matters (food, venues, events); False for DJ, photographer..."""
    return bool(_select("SELECT 1 FROM vendors WHERE category = ? AND kosher != 'not_relevant' LIMIT 1", (category,)))


def style_relevant(category: str) -> bool:
    """False for categories where style says nothing (rabbi, transport)."""
    return bool(_select("SELECT 1 FROM vendors WHERE category = ? AND style != 'not_relevant' LIMIT 1", (category,)))


# ---------------------------------------------------------------- tool 1

def get_budget_status(category: str | None = None) -> dict:
    """Planned, spent and remaining budget per category (or one category)."""
    try:
        if category is not None:
            err = _check_category(category)
            if err:
                return {"error": err}
        plan = {r["category"]: float(r["planned_amount"])
                for r in _select("SELECT category, planned_amount FROM budget_plan")}
        spent = _spent_by_category()
        cats = [category] if category else CATEGORIES
        rows = []
        for c in cats:
            planned = plan.get(c, 0.0)
            s = spent.get(c, 0.0)
            rows.append({
                "category": c,
                "planned": round(planned),
                "spent": round(s),
                "remaining": round(planned - s),
                "over_budget": s > planned,
                "signed_vendor_id": _signed_vendor(c),
            })
        result: dict = {"categories": rows}
        if category is None:
            total_planned = sum(plan.values())
            total_spent = sum(spent.values())
            result["total"] = {
                "planned": round(total_planned),
                "spent": round(total_spent),
                "remaining": round(total_planned - total_spent),
            }
        return result
    except Exception as e:  # never crash the agent
        return {"error": f"get_budget_status failed: {e}"}


# ---------------------------------------------------------------- tool 2

def rank_vendors(category: str, region: str | None = None, max_price: float | None = None,
                 guests: int | None = None, w_price: float = 0.5, w_quality: float = 0.5,
                 top_k: int = 3, quote_vendor_name: str | None = None, style: str | None = None,
                 kosher: str | None = None, min_rating: float | None = None, other_style: str | None = None,
                 combine_with: list[str] | None = None, total_budget: float | None = None) -> dict:
    """One category: the top vendors (_rank_category). With combine_with: the top combinations (_rank_combinations)."""
    try:
        if isinstance(combine_with, str):
            combine_with = [c.strip() for c in combine_with.split(",")]
        others = [c for c in dict.fromkeys(combine_with or []) if c and c != category]
        filters = dict(region=region, guests=guests, w_price=w_price, w_quality=w_quality, style=style, kosher=kosher,
                       min_rating=min_rating, other_style=other_style)
        if others:
            return _rank_combinations([category, *others], _or_none(total_budget) or _or_none(max_price), filters)
        try:
            top_k = max(1, min(int(top_k), 5))
        except (TypeError, ValueError):
            return {"error": "top_k must be an integer"}
        return _rank_category(category, top_k=top_k, max_price=max_price, quote_vendor_name=quote_vendor_name, **filters)
    except Exception as e:
        return {"error": f"rank_vendors failed: {e}"}


MAX_COMBINED_CATEGORIES = 4


def _rank_combinations(categories: list[str], total_budget, filters: dict) -> dict:
    """
    One vendor from each category, for a couple that plans several categories in one budget. Vendors with very few
    reviews are left out, and so is a vendor the couple already signed with (it is already in the budget plan).
    Order: combinations within the budget first, then fewer "not ideal" vendors, then
      score = w_price * budget_fit + w_quality * average quality_score,
    where budget_fit is 1 when the total cost is exactly the budget (the couple wants to use the budget, not to save).
    """
    if len(categories) > MAX_COMBINED_CATEGORIES:
        return {"error": f"combine_with: at most {MAX_COMBINED_CATEGORIES} categories together"}
    pools, signed, few_reviews = [], [], 0
    for c in categories:
        r = _rank_category(c, top_k=10_000, **filters)
        if "error" in r:
            return r
        signed_vendor = _signed_vendor(c)
        few_reviews += sum(v["low_confidence"] for v in r["top"])
        pool = [{**v, "category": c} for v in r["top"] if not v["low_confidence"] and v["vendor_id"] != signed_vendor]
        if not pool:
            return {"categories": categories, "combinations": [], "missing_category": c,
                    "message": f"No {c} vendor passes the filters, so there is no full combination. Say so and suggest "
                               "relaxing a filter or ranking the other categories."}
        pools.append(pool)
        if signed_vendor:
            signed.append({"category": c, "signed_vendor": signed_vendor})
    if total_budget is None:
        total_budget = sum(max(0, get_budget_status(c)["categories"][0]["remaining"]) for c in categories)
        source = "what is left in the couple's budget plan for these categories"
        if total_budget == 0:
            return {"error": "Nothing is left in the budget plan for these categories. Ask the couple for total_budget."}
    else:
        total_budget, err = _to_number(total_budget, "total_budget")
        if err:
            return {"error": err}
        source = "given by the couple"
    weights = r["weights"]

    def order(combo: tuple) -> tuple:
        cost = sum(v["total_price"] for v in combo)
        fit = min(cost, total_budget) / max(cost, total_budget)
        quality = sum(v["quality_score"] for v in combo) / len(combo)
        score = weights["w_price"] * fit + weights["w_quality"] * quality
        return cost > total_budget, sum("not_ideal" in v for v in combo), -round(score, 9), cost

    best = sorted(itertools.product(*pools), key=lambda combo: (*order(combo), [v["vendor_id"] for v in combo]))[:3]
    keys = ["category", "vendor_id", "name", "total_price", "price", "price_type", "avg_rating", "review_count", "style",
            "kosher", "max_guests", "quality_score", "not_ideal", "includes"]
    signed_he = ", ".join(CATEGORY_HE[s["category"]] for s in signed)
    combinations = []
    for i, combo in enumerate(best, start=1):
        cost = sum(v["total_price"] for v in combo)
        combinations.append({
            "rank": i, "total_cost": cost, "over_budget": cost > total_budget,
            "overrun": round(max(0, cost - total_budget)), "left": round(max(0, total_budget - cost)),
            "score": round(-order(combo)[2], 3),
            "vendors": [{k: v[k] for k in keys if k in v} for v in combo]})
    return {
        "categories": categories, "total_budget": round(total_budget), "budget_source": source,
        "filters": {**r["filters"], "kosher": filters["kosher"]}, "weights": weights, "combinations": combinations,
        "left_out_few_reviews": few_reviews, "already_signed": signed,
        "message": "Present all the combinations in this order, short (up to 120 words in all). Per combination: the "
                   "vendor names with prices, then total_cost, and left or overrun exactly as given (do not compute). "
                   "Give a vendor's rating, and why it is not_ideal, only the first time it appears. "
                   + (f"Say kindly that ONLY this category already has a signed vendor: {signed_he}. Another one there is "
                      "an additional expense. The other categories have no signed vendor." if signed else ""),
    }


def _rank_category(category: str, region: str | None = None, max_price: float | None = None,
                   guests: int | None = None, w_price: float = 0.5, w_quality: float = 0.5,
                   top_k: int = 3, quote_vendor_name: str | None = None, style: str | None = None,
                   kosher: str | None = None, min_rating: float | None = None, other_style: str | None = None) -> dict:
    """
    Filter vendors by the must-haves (region, max total price, kosher level, capacity for the number of guests),
    then score them:
      price_score   = cheapest remaining total price / vendor total price   (cheapest = 1)
      quality_score = Wilson 95% lower bound of positive_reviews / review_count
      total_score   = w_price * price_score + w_quality * quality_score
    Ties: more reviews first, then vendor_id.
    Style and minimum star rating are preferences: vendors that meet them come first, and the best of the others
    complete the top list with a "not_ideal" note, so the couple always gets top_k options when they exist.
    """
    try:
        err = _check_category(category)
        if err:
            return {"error": err}
        region, max_price, guests = _or_none(region), _or_none(max_price), _or_none(guests)
        style, kosher, min_rating = _or_none(style), _or_none(kosher), _or_none(min_rating)
        other_style = _or_none(other_style)
        if region is not None and region not in REGIONS:
            return {"error": f"Unknown region '{region}'. Valid values: {', '.join(REGIONS)}"}
        if max_price is not None:
            max_price, err = _to_number(max_price, "max_price")
            if err:
                return {"error": err}
        if guests is not None:
            g, err = _to_number(guests, "guests")
            if err:
                return {"error": err}
            guests = int(g)
        styles = [s for s in (style, other_style) if s is not None]
        for s in styles:
            if s not in STYLES:
                return {"error": f"Unknown style '{s}'. Valid values: {', '.join(STYLES)}"}
        if kosher is not None and kosher not in KOSHER_LEVELS:
            return {"error": f"Unknown kosher level '{kosher}'. Valid values: {', '.join(KOSHER_LEVELS)}"}
        if kosher is not None and not kosher_relevant(category):
            kosher = None     # a DJ has no kosher level, so the filter would remove every DJ
        if min_rating is not None:
            min_rating, err = _to_number(min_rating, "min_rating")
            if err:
                return {"error": err}
            if min_rating > 5:
                return {"error": "'min_rating' is a star rating between 1 and 5"}
        try:
            w_price, w_quality = float(w_price), float(w_quality)
        except (TypeError, ValueError):
            return {"error": "w_price and w_quality must be numbers"}
        if w_price < 0 or w_quality < 0 or w_price + w_quality == 0:
            return {"error": "Weights must be non-negative and not both zero"}
        s = w_price + w_quality
        w_price, w_quality = w_price / s, w_quality / s  # weights always sum to 1

        vendors = _select("SELECT * FROM vendors WHERE category = ? ORDER BY rowid", (category,))
        if any(v["price_type"] == "per_guest" for v in vendors) and guests is None:
            return {"error": "missing_guests: some vendors in this category price per guest. "
                             "Ask the user for the number of guests and call again with 'guests'."}

        candidates, excluded = [], []
        for v in vendors:
            price = float(v["price"])
            total_price = price * guests if v["price_type"] == "per_guest" else price
            item = {
                "vendor_id": v["vendor_id"], "name": v["name"], "region": v["region"],
                "price": round(price), "price_type": v["price_type"], "total_price": round(total_price),
                "review_count": int(v["review_count"]), "positive_reviews": int(v["positive_reviews"]),
                "package_desc": v["package_desc"], **_profile(v),
            }
            reason = _exclusion(v, item, region, max_price, kosher, guests)
            if reason:
                excluded.append({**item, "reason_code": reason[0], "reason": reason[1]})
            else:
                candidates.append(item)

        if candidates:
            cheapest = min(c["total_price"] for c in candidates)
            for c in candidates:
                n, pos = c["review_count"], c["positive_reviews"]
                lo, _ = wilson_interval(pos, n)
                c["positive_rate"] = round(pos / n, 3) if n else 0.0
                c["price_score"] = round(cheapest / c["total_price"], 3)
                c["quality_score"] = round(lo, 3)
                c["_raw_score"] = w_price * cheapest / c["total_price"] + w_quality * lo
                c["total_score"] = round(c["_raw_score"], 3)
                c["low_confidence"] = n < LOW_CONFIDENCE_REVIEWS
                missing = _not_ideal(c, styles, min_rating)
                c["match"] = "partial" if missing else "full"
                if missing:
                    c["not_ideal"] = ", ".join(missing)
                c["_missing"] = len(missing)
            candidates.sort(key=lambda c: (c["_missing"], -round(c["_raw_score"], 9), -c["review_count"], c["vendor_id"]))
            for i, c in enumerate(candidates, start=1):
                c["rank"] = i

        def compact(c: dict) -> dict:
            keys = ["rank", "match", "not_ideal", "vendor_id", "name", "region", "price", "price_type", "total_price",
                    "review_count", "positive_rate", "price_score", "quality_score", "total_score",
                    "low_confidence", "package_desc", *PROFILE_KEYS]
            return {k: c[k] for k in keys if k in c}

        result: dict = {
            "category": category,
            "filters": {"region": region, "max_price": max_price, "guests": guests, "style": style,
                        "other_style": other_style, "kosher": kosher, "min_rating": min_rating},
            "weights": {"w_price": round(w_price, 3), "w_quality": round(w_quality, 3)},
            "candidates_count": len(candidates),
            "full_matches_count": sum(c["match"] == "full" for c in candidates),
            "top": [compact(c) for c in candidates[:top_k]],
            # vendors from other regions are only counted: listing them all would make every request much
            # longer (the free tiers limit tokens per minute) and they are not relevant to the couple
            "excluded_other_regions": sum(e["reason_code"] == "region" for e in excluded),
            "excluded": [{"vendor_id": e["vendor_id"], "name": e["name"], "region": e["region"],
                          "total_price": e["total_price"], "reason_code": e["reason_code"], "reason": e["reason"]}
                         for e in excluded if e["reason_code"] != "region"],
        }
        if result["excluded"]:
            result["excluded_summary"] = _excluded_summary(excluded)
        if not candidates:
            result["message"] = "No vendors match these filters."
        elif result["top"][-1]["match"] == "partial":
            result["message"] = (
                f"{result['full_matches_count']} vendors have everything the couple asked for. The vendors with "
                "match='partial' complete the list: present every vendor in 'top', and next to each partial one say why "
                "it is not ideal (its not_ideal text). Do not say that you changed or lowered a requirement.")
        result["other_partial_matches"] = [compact(c) for c in candidates[top_k:] if c["match"] == "partial"]

        if quote_vendor_name:
            q = _normalize_name(quote_vendor_name)
            matches = []
            for c in candidates:
                if q and q in _normalize_name(c["name"]):
                    matches.append({**compact(c), "status": "candidate"})
            for e in excluded:
                if q and q in _normalize_name(e["name"]):
                    matches.append({**{k: e[k] for k in ("vendor_id", "name", "region", "price", "price_type",
                                                          "total_price", "review_count", "package_desc",
                                                          *PROFILE_KEYS)},
                                    "status": "excluded", "reason": e["reason"]})
            result["quote_vendor_matches"] = matches
            if not matches:
                result["quote_vendor_note"] = f"No vendor named like '{quote_vendor_name}' in this category."
            elif len(matches) > 1:
                result["quote_vendor_note"] = "Several vendors match this name. Use vendor_id and region to tell them apart."
        return result
    except Exception as e:
        return {"error": f"rank_vendors failed: {e}"}


# ---------------------------------------------------------------- tool 3

def calculate_budget_impact(category: str, price: float) -> dict:
    """What happens to the category and total budget if we pay `price` in `category`."""
    try:
        err = _check_category(category)
        if err:
            return {"error": err}
        price, err = _to_number(price, "price")
        if err:
            return {"error": err}
        status = get_budget_status()
        if "error" in status:
            return status
        row = next(r for r in status["categories"] if r["category"] == category)
        remaining_after = row["remaining"] - price
        result = {
            "category": category,
            "price": round(price),
            "planned": row["planned"],
            "spent_before": row["spent"],
            "remaining_before": row["remaining"],
            "remaining_after": round(remaining_after),
            "over_budget_after": remaining_after < 0,
            "overrun_amount": round(max(0.0, -remaining_after)),
            "overrun_pct_of_planned": round(100 * max(0.0, -remaining_after) / row["planned"], 1) if row["planned"] else None,
            "saving_vs_remaining": round(max(0.0, remaining_after)),
            "total_remaining_before": status["total"]["remaining"],
            "total_remaining_after": round(status["total"]["remaining"] - price),
        }
        if row["signed_vendor_id"]:
            result["signed_vendor_id"] = row["signed_vendor_id"]
            result["warning"] = (f"Category already has a signed vendor ({row['signed_vendor_id']}). "
                                 "This price would be an additional expense.")
        return result
    except Exception as e:
        return {"error": f"calculate_budget_impact failed: {e}"}


# ---------------------------------------------------------------- tool 4 (write)

MAX_VENDOR_NAME = 60


def check_expense(category: Any, final_price: Any, vendor_id: Any = None, vendor_name: Any = None) -> dict:
    """
    Validate a write request WITHOUT writing. Used before showing the Approve button and again when writing.
    Returns {"error": ...} or the normalized values:
      {"category", "final_price", "vendor_id" or None, "vendor_name", "region" or None, "external": bool}
    A vendor the couple found themselves (vendor_name, not in the data) is allowed, unless the name is exactly
    a vendor that IS in the data: then the agent must use its vendor_id.
    """
    err = _check_category(category)
    if err:
        return {"error": err}
    price, err = _to_number(final_price, "final_price")
    if err:
        return {"error": err}
    if vendor_id not in (None, ""):
        vendor = get_vendor(vendor_id)
        if vendor is None:
            return {"error": f"Unknown vendor_id '{vendor_id}'. For a vendor the couple found themselves "
                             "(not in the data), call again with vendor_name instead of vendor_id."}
        if vendor["category"] != category:
            return {"error": f"Vendor {vendor['vendor_id']} is in category '{vendor['category']}', not '{category}'"}
        return {"category": category, "final_price": price, "vendor_id": vendor["vendor_id"],
                "vendor_name": vendor["name"], "region": vendor["region"], "external": False}
    name = " ".join(str(vendor_name or "").split())
    if not name:
        return {"error": "Give vendor_id (a vendor from the data) or vendor_name (a vendor the couple found themselves)."}
    if len(name) > MAX_VENDOR_NAME:
        return {"error": f"vendor_name is too long (max {MAX_VENDOR_NAME} characters)"}
    same = [v for v in _select("SELECT vendor_id, name FROM vendors WHERE category = ?", (category,))
            if _normalize_name(v["name"]) == _normalize_name(name)]
    if same:
        return {"error": f"'{name}' is in the data as {same[0]['vendor_id']}. Use vendor_id='{same[0]['vendor_id']}'."}
    return {"category": category, "final_price": price, "vendor_id": None, "vendor_name": name,
            "region": None, "external": True}


def record_expense_decision(category: str, vendor_id: str | None = None, final_price: float | None = None,
                            vendor_name: str | None = None) -> dict:
    """
    Insert an approved expense into the expenses table (wedbudget.db): with a vendor_id from the data, or with
    vendor_name for a vendor the couple found themselves (stored in expenses.external_vendor).
    The agent NEVER calls this directly: the app runs it only after the user clicks "אשר".
    """
    try:
        c = check_expense(category, final_price, vendor_id, vendor_name)
        if "error" in c:
            return c
        # the ONLY write in the project: a separate read-write connection, used after the user clicked "אשר"
        con = db.connect_write(data_dir())
        try:
            n = con.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
            row = {"expense_id": f"EXP-{n + 1:03d}", "category": category, "vendor_id": c["vendor_id"],
                   "external_vendor": c["vendor_name"] if c["external"] else None,
                   "amount": round(c["final_price"]), "date": date.today().isoformat(), "status": "approved_by_user"}
            con.execute("INSERT INTO expenses (expense_id, category, vendor_id, external_vendor, amount, date, status) "
                        "VALUES (:expense_id, :category, :vendor_id, :external_vendor, :amount, :date, :status)", row)
            con.commit()
        except sqlite3.IntegrityError as e:   # the database rejected the row (constraint)
            return {"error": f"The database rejected this expense: {e}"}
        finally:
            con.close()
        return {"recorded": True, "expense": row, "vendor_name": c["vendor_name"], "external": c["external"]}
    except Exception as e:
        return {"error": f"record_expense_decision failed: {e}"}


# ---------------------------------------------------------------- registry + JSON schemas

TOOL_FUNCTIONS = {
    "get_budget_status": get_budget_status,
    "rank_vendors": rank_vendors,
    "calculate_budget_impact": calculate_budget_impact,
    "record_expense_decision": record_expense_decision,
}

# Tools that write. The agent loop does not run them; it asks the UI for approval.
WRITE_TOOLS = {"record_expense_decision"}

_category = {"type": "string", "enum": CATEGORIES, "description": "Vendor category (English code)."}

TOOL_SCHEMAS = [
    {"type": "function", "function": {
        "name": "get_budget_status",
        "description": "Get planned, spent and remaining budget. Without category returns all categories and totals. "
                       "Also shows if a category is over budget or already has a signed vendor.",
        "parameters": {"type": "object", "properties": {"category": _category}, "required": []},
    }},
    {"type": "function", "function": {
        "name": "rank_vendors",
        "description": "Filter vendors in a category (region, max price, kosher, capacity) and rank them by price and "
                       "reviews. Style and minimum rating are preferences: vendors that do not meet them come last, with "
                       "a not_ideal note. Returns the top vendors with their full vendor page, low_confidence flags, and "
                       "excluded vendors with reasons (excluded_summary has the counts in Hebrew: do not count). "
                       "For several categories in one budget (for example venue + catering + DJ together), call it ONCE "
                       "with combine_with and total_budget: it returns the 3 best combinations with their total cost.",
        "parameters": {"type": "object", "properties": {
            "category": _category,
            "region": {"type": "string", "enum": REGIONS, "description": "Region filter."},
            "max_price": {"type": "number", "description": "Maximum total price in ILS."},
            "guests": {"type": "integer", "description": "Number of guests. Required for catering (per-guest prices)."},
            "top_k": {"type": "integer", "description": "How many top vendors to return (default 3, max 5)."},
            "quote_vendor_name": {"type": "string", "description": "Name (or part of it) of a specific vendor: the one "
                                  "the user got a quote from, or the one they want to know everything about. "
                                  "The match comes back with the full vendor page."},
            "style": {"type": "string", "enum": STYLES, "description": "Style the couple wants. If they accept "
                      "two styles (A או B), give the second one in other_style. classic=קלאסי, "
                      "modern=מודרני, boho=בוהו, rustic=כפרי, luxury=יוקרתי, minimalist=מינימליסטי, "
                      "mediterranean=ים תיכוני."},
            "kosher": {"type": "string", "enum": KOSHER_LEVELS, "description": "Minimum kosher level: regular=כשר, "
                       "mehadrin=כשר למהדרין. Only for food, venues and events."},
            "other_style": {"type": "string", "enum": STYLES, "description": "The second style when the couple accepts "
                            "two ('classic or minimalist')."},
            "combine_with": {"type": "array", "items": {"type": "string"}, "description": "Up to 3 more category codes "
                             "to combine with 'category'."},
            "total_budget": {"type": "number", "description": "Only with combine_with: budget in ILS for all of them."},
            "min_rating": {"type": "number", "description": "Minimum star rating (1-5), only if the couple asks "
                           "for one. 'High rating' without a number = 4.5: tell them you looked for 4.5 or more. If they "
                           "only say that ratings matter to them, leave it out."},
        }, "required": ["category"]},
    }},
    {"type": "function", "function": {
        "name": "calculate_budget_impact",
        "description": "Compute the effect of paying a price in a category: remaining budget after, overrun in ILS "
                       "and %, and total remaining budget.",
        "parameters": {"type": "object", "properties": {
            "category": _category,
            "price": {"type": "number", "description": "Total price in ILS."},
        }, "required": ["category", "price"]},
    }},
    {"type": "function", "function": {
        "name": "record_expense_decision",
        "description": "Record a decision to sign with a vendor in the expenses table. This is a WRITE action: "
                       "it only runs after the user clicks the Approve button in the app. Call it only when the user "
                       "explicitly chose a specific vendor and price. Give vendor_id for a vendor from the data, or "
                       "vendor_name for a vendor the couple found themselves that is not in the data.",
        "parameters": {"type": "object", "properties": {
            "category": _category,
            "final_price": {"type": "number", "description": "Agreed total price in ILS."},
            "vendor_id": {"type": "string", "description": "vendor_id from rank_vendors, e.g. DJ-002."},
            "vendor_name": {"type": "string", "description": "Only for a vendor that is NOT in the data: its name "
                            "as the user wrote it, e.g. 'DJ דני'."},
        }, "required": ["category", "final_price"]},
    }},
]


def run_tool(name: str, args: dict) -> dict:
    """Dispatch a tool call by name. Unknown tools and bad arguments return {"error": ...}."""
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"Unknown tool '{name}'"}
    if not isinstance(args, dict):
        return {"error": "Tool arguments must be a JSON object"}
    try:
        return fn(**args)
    except TypeError as e:  # unexpected / missing argument names
        return {"error": f"Bad arguments for {name}: {e}"}
