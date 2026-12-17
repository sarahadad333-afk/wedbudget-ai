"""
יוצר את הנתונים הסינתטיים של WedBudget AI.

הרצה:  python data/generate.py
הסקריפט דטרמיניסטי (seed קבוע), כך שכל הרצה יוצרת בדיוק את אותם קבצים.
הרצה מחדש גם בונה מחדש את data/wedbudget.db מהקבצים (מוחקת החלטות שנרשמו מהאפליקציה).
קבצי ה-CSV הם נתוני הזרע; האפליקציה עובדת מול בסיס הנתונים (ראו db.py).

קבצים שנוצרים בתיקייה data/:
  budget_plan.csv     - תקציב מתוכנן לכל קטגוריה
  vendors_market.csv  - ספקים בשוק (מחיר, אזור, ביקורות)
  expenses.csv        - הוצאות שכבר סוכמו

מקרים שהוכנסו בכוונה (planted cases), כדי שיהיה לסוכן מה למצוא:
  1. DJ-003: דיג'יי זול במרכז עם 3 ביקורות בלבד, כולן חיוביות -> low_confidence.
  2. DJ-004: דיג'יי זול מאוד במרכז עם אחוז ביקורות חיוביות נמוך (33%).
  3. venue: קטגוריה שכבר בחריגה מהתקציב (נחתם אולם ב-52,000 מול 45,000 מתוכנן).
     photographer: קטגוריה שכבר סגורה (צלם חתום).
  4. magnets: אין אף ספק באזור דרום.
  5. catering: רוב הספקים מתמחרים לפי מנה (per_guest), כך שצריך מספר אורחים.
  6. DJ-001 "די ג'יי רון לוי" (מרכז) ו-DJ-009 "די.ג'יי רון לוי" (צפון): שם כמעט זהה,
     כדי לבדוק שהסוכן עובד לפי vendor_id.
  7. DJ-006: מחיר של בדיוק 8,000 ש"ח, על גבול max_price=8000 (צריך להיכלל, כי הכלל הוא <=).
"""
from __future__ import annotations

import csv
import random
import sys
from pathlib import Path

SEED = 42
DATA_DIR = Path(__file__).resolve().parent

REGIONS = ["north", "haifa", "center", "jerusalem", "south"]

# category -> (planned budget in ILS, id prefix, typical price, price_type)
CATEGORIES = {
    "venue":          (45000, "VEN", 46000, "fixed"),
    "catering":       (55000, "CAT", 220,   "per_guest"),
    "dj":             (8000,  "DJ",  8000,  "fixed"),
    "photographer":   (12000, "PHO", 11500, "fixed"),
    "videographer":   (9000,  "VID", 8500,  "fixed"),
    "bridal_dress":   (10000, "DRS", 9000,  "fixed"),
    "groom_suit":     (3000,  "SUT", 2500,  "fixed"),
    "makeup":         (3000,  "MKP", 2600,  "fixed"),
    "hair":           (2500,  "HAI", 2000,  "fixed"),
    "magnets":        (4000,  "MAG", 3800,  "fixed"),
    "flowers_design": (12000, "FLW", 11000, "fixed"),
    "invitations":    (2000,  "INV", 1800,  "fixed"),
}

NAME_PREFIX = {
    "venue": ["אולמי", "גני", "אחוזת", "חוות", "טרקלין"],
    "catering": ["קייטרינג", "מטבחי", "שף"],
    "photographer": ["סטודיו", "צילום"],
    "videographer": ["וידאו", "הפקות"],
    "bridal_dress": ["בית האופנה", "סטודיו כלות", "שמלות"],
    "groom_suit": ["חליפות", "האחים", "סטייל"],
    "makeup": ["איפור", "סטודיו יופי"],
    "hair": ["עיצוב שיער", "תסרוקות"],
    "magnets": ["מגנטים", "פוטו-בוט"],
    "flowers_design": ["פרחי", "עיצוב אירועים"],
    "invitations": ["הזמנות", "דפוס"],
}
NAME_SUFFIX = ["אורן", "הגליל", "הים", "שקד", "ברקת", "גפן", "הדר", "יסמין", "כרמל",
               "לבנה", "מור", "נוף", "סהר", "עדן", "פז", "צור", "רימון", "שחר", "תמר", "אלון"]

# The DJ category is fully hand-made so the demo scenario is stable:
# "we got a quote from DJ Ron for 9,500 in the center, should we sign?"
DJS = [
    # id, name, region, price, review_count, positive_reviews, package
    ("DJ-001", "די ג'יי רון לוי", "center", 9500, 140, 118, "5 שעות, הגברה ותאורה בסיסית"),
    ("DJ-002", "די ג'יי מאיה ביטון", "center", 7200, 210, 196, "5 שעות, הגברה, תאורה ומסך"),
    ("DJ-003", "די ג'יי נועם קפלן", "center", 4500, 3, 3, "4 שעות, הגברה"),               # planted 1
    ("DJ-004", "דיג'יי בזול", "center", 3900, 120, 40, "4 שעות, הגברה"),                  # planted 2
    ("DJ-005", "די ג'יי עידו שמש", "center", 7800, 95, 88, "6 שעות, הגברה ותאורה"),
    ("DJ-006", "די ג'יי שירן אדרי", "center", 8000, 60, 55, "5 שעות, הגברה ותאורה"),      # planted 7
    ("DJ-007", "די ג'יי טל חזן", "center", 6900, 41, 33, "5 שעות, הגברה"),
    ("DJ-008", "די ג'יי גיא פרץ", "haifa", 7400, 88, 80, "5 שעות, הגברה ותאורה"),
    ("DJ-009", "די.ג'יי רון לוי", "north", 6500, 22, 19, "5 שעות, הגברה"),                # planted 6
    ("DJ-010", "די ג'יי אור דהן", "jerusalem", 7600, 130, 117, "5 שעות, הגברה ותאורה"),
    ("DJ-011", "די ג'יי ליאור כהן", "south", 6200, 57, 50, "5 שעות, הגברה"),
]


def _round_to(x: float, step: int) -> int:
    return int(round(x / step) * step)


def generate_vendors(rng: random.Random) -> list[dict]:
    vendors: list[dict] = []
    for vid, name, region, price, rc, pos, pkg in DJS:
        vendors.append(dict(vendor_id=vid, name=name, category="dj", region=region, price=price,
                            price_type="fixed", review_count=rc, positive_reviews=pos, package_desc=pkg))

    for cat, (_, prefix, typical, ptype) in CATEGORIES.items():
        if cat == "dj":
            continue
        n = rng.randint(8, 11)
        used_names: set[str] = set()
        for i in range(1, n + 1):
            region = REGIONS[(i - 1) % len(REGIONS)] if i <= len(REGIONS) else rng.choice(REGIONS)
            if cat == "magnets" and region == "south":          # planted 4: no magnets in the south
                region = rng.choice(["north", "haifa", "center", "jerusalem"])
            while True:
                name = f"{rng.choice(NAME_PREFIX[cat])} {rng.choice(NAME_SUFFIX)}"
                if name not in used_names:
                    used_names.add(name)
                    break
            step = 5 if ptype == "per_guest" else 100
            price = _round_to(typical * rng.uniform(0.65, 1.45), step)
            review_count = max(5, int(rng.lognormvariate(3.8, 0.8)))
            positive_rate = min(0.98, max(0.55, rng.gauss(0.85, 0.08)))
            positive = int(round(review_count * positive_rate))
            this_type = ptype
            if cat == "catering" and i in (2, 7):                 # a couple of fixed-price catering packages
                this_type, price = "fixed", _round_to(typical * 250 * rng.uniform(0.8, 1.2), 500)
            vendors.append(dict(vendor_id=f"{prefix}-{i:03d}", name=name, category=cat, region=region,
                                price=price, price_type=this_type, review_count=review_count,
                                positive_reviews=positive, package_desc=_package(cat, this_type)))
    return vendors


def _package(cat: str, ptype: str) -> str:
    return {
        "venue": "אולם וגן, עד 300 אורחים",
        "catering": "מנה ראשונה, עיקרית וקינוח" if ptype == "per_guest" else "חבילה ל-250 אורחים",
        "photographer": "צלם ראשי ועוזר, אלבום",
        "videographer": "צלם וידאו, קליפ וסרט מלא",
        "bridal_dress": "תפירה אישית ושתי מדידות",
        "groom_suit": "חליפה מחויטת וחולצה",
        "makeup": "איפור כלה וניסיון",
        "hair": "תסרוקת כלה וניסיון",
        "magnets": "4 שעות, הדפסות ללא הגבלה",
        "flowers_design": "חופה, מרכזי שולחן וזר כלה",
        "invitations": "300 הזמנות מודפסות",
    }[cat]


def generate_expenses() -> list[dict]:
    return [
        # planted 3: venue already over budget (52,000 vs 45,000 planned)
        dict(expense_id="EXP-001", category="venue", vendor_id="VEN-003", amount=52000, date="2026-09-14", status="signed"),
        # planted 3: photographer already closed
        dict(expense_id="EXP-002", category="photographer", vendor_id="PHO-002", amount=11500, date="2026-10-02", status="signed"),
        dict(expense_id="EXP-003", category="bridal_dress", vendor_id="DRS-001", amount=4000, date="2026-10-20", status="deposit"),
        dict(expense_id="EXP-004", category="invitations", vendor_id="INV-004", amount=1800, date="2026-11-05", status="paid"),
        dict(expense_id="EXP-005", category="makeup", vendor_id="MKP-002", amount=300, date="2026-11-18", status="deposit"),
        dict(expense_id="EXP-006", category="groom_suit", vendor_id="SUT-001", amount=1500, date="2026-11-25", status="deposit"),
    ]


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    rng = random.Random(SEED)
    budget = [dict(category=c, planned_amount=v[0]) for c, v in CATEGORIES.items()]
    vendors = generate_vendors(rng)
    expenses = generate_expenses()
    write_csv(DATA_DIR / "budget_plan.csv", budget)
    write_csv(DATA_DIR / "vendors_market.csv", vendors)
    write_csv(DATA_DIR / "expenses.csv", expenses)
    total = sum(b["planned_amount"] for b in budget)
    print(f"budget_plan.csv: {len(budget)} categories, total {total:,} ILS")
    print(f"vendors_market.csv: {len(vendors)} vendors")
    print(f"expenses.csv: {len(expenses)} expenses")
    sys.path.insert(0, str(DATA_DIR.parent))
    import db  # noqa: E402
    print(f"rebuilt {db.build(DATA_DIR, reset=True).name} from the CSV files")


if __name__ == "__main__":
    main()
