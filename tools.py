"""
ארבעת הכלים של WedBudget AI.

כל כלי הוא פונקציה דטרמיניסטית של Python שמחזירה dict (שנשלח למודל כ-JSON).
כל חישוב נעשה כאן, לא במודל. בשגיאה הכלי מחזיר {"error": "..."} ולא זורק חריגה.

הכלים:
  get_budget_status(category=None)
  rank_vendors(category, region=None, max_price=None, guests=None, w_price=0.5, w_quality=0.5,
               top_k=3, quote_vendor_name=None)
  calculate_budget_impact(category, price)
  record_expense_decision(category, vendor_id, final_price)   <- כותב. רק אחרי לחיצה על "אשר".
"""
from __future__ import annotations

import math
import os
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import db

DATA_DIR = Path(os.getenv("WEDBUDGET_DATA_DIR", Path(__file__).resolve().parent / "data"))

CATEGORIES = ["venue", "catering", "dj", "photographer", "videographer", "bridal_dress",
              "groom_suit", "makeup", "hair", "magnets", "flowers_design", "invitations"]
REGIONS = ["north", "haifa", "center", "jerusalem", "south"]

CATEGORY_HE = {
    "venue": "אולם", "catering": "קייטרינג", "dj": "דיג'יי", "photographer": "צלם",
    "videographer": "וידאו", "bridal_dress": "שמלת כלה", "groom_suit": "חליפת חתן",
    "makeup": "איפור", "hair": "תסרוקת", "magnets": "מגנטים", "flowers_design": "פרחים ועיצוב",
    "invitations": "הזמנות",
}
REGION_HE = {"north": "צפון", "haifa": "חיפה", "center": "מרכז", "jerusalem": "ירושלים", "south": "דרום"}

LOW_CONFIDENCE_REVIEWS = 10
WILSON_Z = 1.96  # 95%
SIGNED_STATUSES = {"signed", "approved_by_user"}


# ---------------------------------------------------------------- helpers

def _select(sql: str, params: tuple = ()) -> list[dict]:
    """Read query on a READ-ONLY connection (the read tools can never change the data)."""
    return db.select(DATA_DIR, sql, params)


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
    marks = ", ".join("?" for _ in SIGNED_STATUSES)
    rows = _select(f"SELECT vendor_id FROM expenses WHERE category = ? AND status IN ({marks}) ORDER BY rowid LIMIT 1",
                   (category, *sorted(SIGNED_STATUSES)))
    return rows[0]["vendor_id"] if rows else None


def _normalize_name(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum()).lower()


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
                 top_k: int = 3, quote_vendor_name: str | None = None) -> dict:
    """
    Filter vendors, then score them:
      price_score   = cheapest candidate total price / vendor total price   (cheapest = 1)
      quality_score = Wilson 95% lower bound of positive_reviews / review_count
      total_score   = w_price * price_score + w_quality * quality_score
    Ties: more reviews first, then vendor_id.
    """
    try:
        err = _check_category(category)
        if err:
            return {"error": err}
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
        try:
            w_price, w_quality = float(w_price), float(w_quality)
            top_k = int(top_k)
        except (TypeError, ValueError):
            return {"error": "w_price, w_quality must be numbers and top_k an integer"}
        if w_price < 0 or w_quality < 0 or w_price + w_quality == 0:
            return {"error": "Weights must be non-negative and not both zero"}
        s = w_price + w_quality
        w_price, w_quality = w_price / s, w_quality / s  # weights always sum to 1
        top_k = max(1, min(top_k, 5))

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
                "package_desc": v["package_desc"],
            }
            if region and v["region"] != region:
                excluded.append({**item, "reason_code": "region", "reason": f"region is {v['region']}, not {region}"})
            elif max_price is not None and total_price > max_price:
                excluded.append({**item, "reason_code": "max_price",
                                 "reason": f"total price {round(total_price)} > max_price {round(max_price)}"})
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
            candidates.sort(key=lambda c: (-round(c["_raw_score"], 9), -c["review_count"], c["vendor_id"]))
            for i, c in enumerate(candidates, start=1):
                c["rank"] = i

        def compact(c: dict) -> dict:
            keys = ["rank", "vendor_id", "name", "region", "price", "price_type", "total_price",
                    "review_count", "positive_rate", "price_score", "quality_score", "total_score",
                    "low_confidence", "package_desc"]
            return {k: c[k] for k in keys if k in c}

        result: dict = {
            "category": category,
            "filters": {"region": region, "max_price": max_price, "guests": guests},
            "weights": {"w_price": round(w_price, 3), "w_quality": round(w_quality, 3)},
            "candidates_count": len(candidates),
            "top": [compact(c) for c in candidates[:top_k]],
            "excluded": [{"vendor_id": e["vendor_id"], "name": e["name"], "region": e["region"],
                          "total_price": e["total_price"], "reason_code": e["reason_code"], "reason": e["reason"]}
                         for e in excluded],
        }
        if not candidates:
            result["message"] = "No vendors match these filters."

        if quote_vendor_name:
            q = _normalize_name(quote_vendor_name)
            matches = []
            for c in candidates:
                if q and q in _normalize_name(c["name"]):
                    matches.append({**compact(c), "status": "candidate"})
            for e in excluded:
                if q and q in _normalize_name(e["name"]):
                    matches.append({"vendor_id": e["vendor_id"], "name": e["name"], "region": e["region"],
                                    "total_price": e["total_price"], "status": "excluded", "reason": e["reason"]})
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

def record_expense_decision(category: str, vendor_id: str, final_price: float) -> dict:
    """
    Insert an approved expense into the expenses table (wedbudget.db).
    The agent NEVER calls this directly: the app runs it only after the user clicks "אשר".
    """
    try:
        err = _check_category(category)
        if err:
            return {"error": err}
        final_price, err = _to_number(final_price, "final_price")
        if err:
            return {"error": err}
        vendor = get_vendor(vendor_id)
        if vendor is None:
            return {"error": f"Unknown vendor_id '{vendor_id}'"}
        if vendor["category"] != category:
            return {"error": f"Vendor {vendor_id} is in category '{vendor['category']}', not '{category}'"}
        # the ONLY write in the project: a separate read-write connection, used after the user clicked "אשר"
        con = db.connect_write(DATA_DIR)
        try:
            n = con.execute("SELECT COUNT(*) FROM expenses").fetchone()[0]
            row = {"expense_id": f"EXP-{n + 1:03d}", "category": category, "vendor_id": vendor_id,
                   "amount": round(final_price), "date": date.today().isoformat(), "status": "approved_by_user"}
            con.execute("INSERT INTO expenses (expense_id, category, vendor_id, amount, date, status) "
                        "VALUES (:expense_id, :category, :vendor_id, :amount, :date, :status)", row)
            con.commit()
        except sqlite3.IntegrityError as e:   # the database rejected the row (constraint)
            return {"error": f"The database rejected this expense: {e}"}
        finally:
            con.close()
        return {"recorded": True, "expense": row, "vendor_name": vendor["name"]}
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
        "description": "Filter vendors in a category (region, max total price) and rank them with a fixed score: "
                       "price score + Wilson lower bound of positive reviews. Returns the top vendors, excluded "
                       "vendors with reasons, and low_confidence flags. Use quote_vendor_name to locate a vendor "
                       "the user got a quote from.",
        "parameters": {"type": "object", "properties": {
            "category": _category,
            "region": {"type": "string", "enum": REGIONS, "description": "Region filter."},
            "max_price": {"type": "number", "description": "Maximum total price in ILS."},
            "guests": {"type": "integer", "description": "Number of guests. Required for catering (per-guest prices)."},
            "top_k": {"type": "integer", "description": "How many top vendors to return (default 3, max 5)."},
            "quote_vendor_name": {"type": "string", "description": "Name (or part of it) of the vendor the user got a quote from."},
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
                       "explicitly chose a specific vendor and price.",
        "parameters": {"type": "object", "properties": {
            "category": _category,
            "vendor_id": {"type": "string", "description": "vendor_id from rank_vendors, e.g. DJ-002."},
            "final_price": {"type": "number", "description": "Agreed total price in ILS."},
        }, "required": ["category", "vendor_id", "final_price"]},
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
