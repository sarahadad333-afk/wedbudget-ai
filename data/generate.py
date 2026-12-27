"""
יוצר את הנתונים הסינתטיים של WedBudget AI.

הרצה:  python data/generate.py
הסקריפט דטרמיניסטי (seed קבוע), כך שכל הרצה יוצרת בדיוק את אותם קבצים.
הרצה מחדש גם בונה מחדש את data/wedbudget.db מהקבצים (מוחקת החלטות שנרשמו מהאפליקציה).
קבצי ה-CSV הם נתוני הזרע; האפליקציה עובדת מול בסיס הנתונים (ראו db.py).

קבצים שנוצרים בתיקייה data/:
  budget_plan.csv     - תקציב מתוכנן לכל קטגוריה (25 קטגוריות: החתונה עצמה וגם האירועים סביבה)
  vendors_market.csv  - ספקים בשוק: מחיר, אזור, ביקורות, ודף ספק מלא (דירוג כוכבים, ותק, סגנון, כשרות,
                        קיבולת, מקדמה, מדיניות ביטול, מה כלול, ומה אומרים עליו)
  expenses.csv        - הוצאות שכבר סוכמו

איך נבנים הספקים:
  1. 12 הקטגוריות המקוריות נוצרות קודם, באותו סדר ובאותן קריאות ל-rng כמו בגרסה הקודמת,
     כך שהספקים הקיימים (והמזהים שלהם) לא השתנו. אחריהם נוספים לכל קטגוריה ספקים חדשים (המזהים ממשיכים).
  2. 13 קטגוריות חדשות: אירוסין, חינה, טבעות, מתנות לאורחים, עוגה וקינוחים, בר, להקה ונגנים,
     עיצוב ותאורה, הסעות, סוויטת כלולות, מפיקת אירועים, רב / עורך טקס, מסיבת רווקות.
  3. דף הספק (העמודות הנוספות) נוצר מ-rng נפרד, כדי לא לשנות את המחירים והביקורות של הספקים הקיימים.

מקרים שהוכנסו בכוונה (planted cases), כדי שיהיה לסוכן מה למצוא:
  1. DJ-003: דיג'יי זול במרכז עם 3 ביקורות בלבד, כולן חיוביות -> low_confidence.
  2. DJ-004: דיג'יי זול מאוד במרכז עם אחוז ביקורות חיוביות נמוך (33%).
  3. venue: קטגוריה שכבר בחריגה מהתקציב (נחתם אולם ב-52,000 מול 45,000 מתוכנן).
     photographer: קטגוריה שכבר סגורה (צלם חתום).
  4. magnets: אין אף ספק באזור דרום.
  5. catering, bar, guest_favors: רוב הספקים מתמחרים לפי אורח (per_guest), כך שצריך מספר אורחים.
  6. DJ-001 "די ג'יי רון לוי" (מרכז) ו-DJ-009 "די.ג'יי רון לוי" (צפון): שם כמעט זהה,
     כדי לבדוק שהסוכן עובד לפי vendor_id.
  7. DJ-006: מחיר של בדיוק 8,000 ש"ח, על גבול max_price=8000 (צריך להיכלל, כי הכלל הוא <=).
  8. HEN-003: חינה בדרום עם דירוג 5.0 אבל 2 ביקורות בלבד -> low_confidence (דירוג מושלם לא אומר אמין).
  9. כשרות: בחיפה יש ספק קייטרינג אחד בלבד בכשרות מהדרין (CAT-006), כדי לבדוק סינון kosher.
 10. קיבולת: לחלק מספקי הקייטרינג והאולמות יש max_guests קטן מ-250, אז עם guests=250 הם נפסלים
     בסיבה capacity (ולא נעלמים בשקט).

תיקוני עקביות (בעקבות בדיקת נתונים של טליה, 27.12.2026). כל תיקון שומר על אותן קריאות ל-rng, כך ששאר הנתונים לא זזים:
  - "מה אומרים עליו" (highlight) כתוב בלשון ניטרלית, כי יש גם ספקיות (למשל DJ-002 "די ג'יי מאיה ביטון").
  - סגנון (style) לא רלוונטי לרב / עורך טקס ולהסעות: not_relevant, כמו בכשרות.
  - DJ-004 "דיג'יי בזול" (הזול בקטגוריה) מסומן minimalist ולא luxury.
  - למפיקות אירועים קידומות שם אחרות מאשר לצלמי וידאו, כדי שאין שם ספק שחוזר בשתי קטגוריות.
  - הסעות: הקיבולת היא של אוטובוס אחד (50 מקומות), כמו במה שכלול, ולא של כל האורחים, אז אין להן max_guests.
  - חבילת קייטרינג במחיר קבוע ("חבילה ל-250 אורחים", CAT-002 ו-CAT-007) מארחת עד 250 אורחים.
  - מחיר טיפוסי למפיקת אירועים 11,000 (לא 9,000), כך שטווח המחירים שלה לא זהה לשמלות כלה.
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

# the new categories (the wedding itself and the events around it)
NEW_CATEGORIES = {
    "engagement":      (15000, "ENG", 13000, "fixed"),      # אירוע / מסיבת אירוסין
    "henna":           (12000, "HEN", 10000, "fixed"),      # הפקת חינה
    "rings":           (8000,  "RNG", 6500,  "fixed"),      # טבעות נישואין (זוג)
    "guest_favors":    (3000,  "FAV", 12,    "per_guest"),  # מתנות לאורחים, מחיר ליחידה
    "cake_desserts":   (6000,  "CAK", 4800,  "fixed"),      # עוגת חתונה ושולחן קינוחים
    "bar":             (8000,  "BAR", 28,    "per_guest"),  # בר אלכוהול, מחיר לאורח
    "band":            (14000, "BND", 12500, "fixed"),      # להקה / נגנים לחופה
    "lighting_decor":  (7000,  "DEC", 6000,  "fixed"),      # עיצוב מיוחד, תאורה וקישוטים
    "transport":       (3500,  "TRN", 3000,  "fixed"),      # הסעות לאורחים
    "bridal_suite":    (2500,  "STE", 2000,  "fixed"),      # סוויטת כלולות
    "wedding_planner": (10000, "PLN", 11000, "fixed"),      # מפיקת אירועים
    "rabbi":           (1800,  "RAB", 1500,  "fixed"),      # רב / עורך טקס
    "bachelorette":    (4000,  "BCH", 3500,  "fixed"),      # מסיבת רווקות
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
    "engagement": ["אירוסין", "הפקות אירוסין", "גן אירועים"],
    "henna": ["חינה", "הפקות חינה", "בית החינה"],
    "rings": ["תכשיטי", "טבעות", "צורפות"],
    "guest_favors": ["מתנות", "מזכרות", "סטודיו מתנות"],
    "cake_desserts": ["קונדיטוריית", "עוגות", "מתוקי"],
    "bar": ["בר", "קוקטיילים", "בר אירועים"],
    "band": ["להקת", "הרכב", "נגני"],
    "lighting_decor": ["עיצוב", "תאורת", "קישוטי"],
    "transport": ["הסעות", "אוטובוסי", "תחבורת"],
    "bridal_suite": ["סוויטת", "מלון", "בוטיק"],
    "wedding_planner": ["ליווי חתונות", "מפיקת אירועים", "סטודיו הפקה"],   # not "הפקות": videographers use it
    "rabbi": ["הרב", "עורך הטקס", "הרבנית"],
    "bachelorette": ["רווקות", "מסיבות", "סדנאות"],
}
NAME_SUFFIX = ["אורן", "הגליל", "הים", "שקד", "ברקת", "גפן", "הדר", "יסמין", "כרמל",
               "לבנה", "מור", "נוף", "סהר", "עדן", "פז", "צור", "רימון", "שחר", "תמר", "אלון"]
MORE_SUFFIX = ["אגם", "דקל", "ורד", "זהב", "חן", "טל", "ים", "כנרת", "לילך", "מעיין", "נגה", "ספיר",
               "ענבר", "פרג", "קשת", "רקפת", "שירה", "תכלת", "אביב", "בשמת"]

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
EXTRA_DJS = [
    ("DJ-012", "די ג'יי עדי מלכה", "north", 7100, 76, 69, "5 שעות, הגברה ותאורה"),
    ("DJ-013", "די ג'יי יובל אזולאי", "haifa", 6600, 34, 29, "5 שעות, הגברה"),
    ("DJ-014", "די ג'יי שני רוזן", "haifa", 8300, 112, 104, "6 שעות, הגברה, תאורה ועשן"),
    ("DJ-015", "די ג'יי אביב נחום", "jerusalem", 6800, 49, 41, "5 שעות, הגברה"),
    ("DJ-016", "די ג'יי מורן חדד", "jerusalem", 8900, 160, 151, "6 שעות, הגברה, תאורה ומסך"),
    ("DJ-017", "די ג'יי רועי בן דוד", "south", 5900, 28, 23, "5 שעות, הגברה ותאורה"),
    ("DJ-018", "די ג'יי נטע שלום", "south", 7300, 84, 77, "5 שעות, הגברה, תאורה ומסך"),
    ("DJ-019", "די ג'יי דניאל אשכנזי", "north", 8100, 102, 95, "6 שעות, הגברה ותאורה"),
]

# how many vendors every category has in the end (the original categories get new vendors on top)
TARGET_PER_CATEGORY = 19

STYLES = ["classic", "modern", "boho", "rustic", "luxury", "minimalist", "mediterranean"]
KOSHER_CATEGORIES = {"venue", "catering", "cake_desserts", "bar", "engagement", "henna"}
CAPACITY_CATEGORIES = {"venue": (180, 900), "catering": (150, 1000), "bar": (150, 800),
                       "transport": (50, 400), "engagement": (60, 300), "henna": (80, 400)}
# transport keeps its rng draw (so later vendors do not change) but has no max_guests: the price is for one bus
NO_CAPACITY_FIELD = {"transport"}
# style says nothing about a rabbi or a bus: not_relevant (the rng draw is kept, see above)
NO_STYLE_CATEGORIES = {"rabbi", "transport"}
FIXED_CATERING_PACKAGE_GUESTS = 250
CANCELLATION = ["flexible", "moderate", "strict"]

INCLUDES = {
    "venue": ["גן וחופה בחוץ", "אולם ממוזג", "חניה חינם", "חדר כלה", "גנרטור גיבוי", "נגישות מלאה", "רחבת ריקודים גדולה"],
    "catering": ["קבלת פנים עשירה", "מנה ראשונה", "מנה עיקרית לבחירה", "שולחן קינוחים", "מלצרים", "טעימות לפני האירוע", "אפשרות טבעונית"],
    "dj": ["הגברה", "תאורה", "מסך", "פגישת תכנון", "פלייליסט אישי"],
    "photographer": ["צלם ראשי", "צלם שני", "אלבום מעוצב", "צילומי טרום חתונה", "מסירת תמונות תוך 30 יום", "צילום רחפן"],
    "videographer": ["קליפ מסכם", "סרט מלא", "צילום רחפן", "טריילר לרשתות", "מסירה תוך 45 יום"],
    "bridal_dress": ["תפירה אישית", "שתי מדידות", "שמלה שנייה לריקודים", "הינומה", "תיקונים חינם"],
    "groom_suit": ["חליפה מחויטת", "חולצה", "עניבה או פפיון", "תיקונים חינם", "נעליים בהנחה"],
    "makeup": ["איפור כלה", "איפור ניסיון", "ליווי לחופה", "ריסים", "איפור לאמהות בהנחה"],
    "hair": ["תסרוקת כלה", "תסרוקת ניסיון", "ליווי לחופה", "אקססוריז לשיער", "החלפת תסרוקת לריקודים"],
    "magnets": ["4 שעות", "הדפסות ללא הגבלה", "רקע מעוצב", "אביזרים מצחיקים", "אלבום ברכות"],
    "flowers_design": ["חופה", "מרכזי שולחן", "זר כלה", "עיצוב כניסה", "עיצוב שולחן כלה"],
    "invitations": ["300 הזמנות מודפסות", "עיצוב אישי", "הזמנה דיגיטלית", "מעטפות", "כרטיסי הושבה"],
    "engagement": ["מקום לאירוע", "כיבוד קל", "עיצוב בסיסי", "די ג'יי", "צלם לשעתיים"],
    "henna": ["תלבושות לכלה ולחתן", "תלבושות לאורחים", "להקה", "עיצוב שולחן חינה", "תכשיטים", "רקדנית"],
    "rings": ["טבעת כלה", "טבעת חתן", "חריטה אישית", "התאמת מידה חינם", "תעודת יהלום"],
    "guest_favors": ["אריזה מעוצבת", "מדבקה אישית עם שמות", "משלוח עד האולם", "דוגמה לפני הזמנה"],
    "cake_desserts": ["עוגת חתונה", "שולחן קינוחים", "טעימות", "עיצוב לפי הצבעים של האירוע", "קינוחים אישיים"],
    "bar": ["ברמנים", "קוקטיילים", "בירות מהחבית", "ויסקי ואלכוהול", "שתייה קלה", "בר צ'ייסרים"],
    "band": ["זמר", "קלידן", "כנר לחופה", "סקסופון", "הגברה"],
    "lighting_decor": ["תאורת לד", "שרשראות אורות", "בלונים", "שלטים מעוצבים", "פינת צילום"],
    "transport": ["אוטובוס 50 מקומות", "נהג", "הלוך וחזור", "מים בדרך"],
    "bridal_suite": ["לילה בסוויטה", "ארוחת בוקר", "ג'קוזי", "צ'ק אאוט מאוחר", "בקבוק יין"],
    "wedding_planner": ["ליווי מלא", "ניהול ספקים", "תיאום ביום האירוע", "בניית לוח זמנים", "ניהול תקציב"],
    "rabbi": ["פגישת הכנה", "עריכת חופה", "כתובה", "הסבר על הטקס לאורחים"],
    "bachelorette": ["סדנה", "כיבוד", "מקום פרטי", "צלמת", "הפתעות לכלה"],
}

HIGHLIGHTS = {
    # neutral wording (no "הוא"), so it fits a woman, a man or a company; same number of items as before
    "default": ["הכלות מספרות על יחס סבלני וקשוב", "הגעה בזמן ועמידה במה שסוכם", "יחס אישי וחם",
                "מקצועיות גבוהה, בלי הפתעות במחיר", "גמישות בתאריכים ובתשלומים", "תשובות מהירות להודעות",
                "המלצות חמות מזוגות שעבדו איתם", "שירות טוב, אבל לפעמים קשה להשיג בטלפון"],
    "catering": ["האוכל היה טעים והאורחים דיברו עליו", "מנות נדיבות", "קבלת הפנים הייתה מדהימה"],
    "venue": ["הגן מהמם בשקיעה", "המקום נקי ומטופח", "צוות האולם נעים ועוזר"],
    "photographer": ["תמונות טבעיות ומרגשות", "תופסים רגעים בלי להפריע", "האלבום יצא מושלם"],
    "bridal_dress": ["השמלה ישבה בול", "הקשבה אמיתית לכלה", "תיקונים מהירים לפני החתונה"],
    "henna": ["אווירה שמחה ואותנטית", "התלבושות יפות מאוד", "הלהקה הרימה את כולם"],
    "cake_desserts": ["העוגה הייתה טעימה ויפה", "שולחן הקינוחים נגמר תוך דקות"],
}


def _round_to(x: float, step: int) -> int:
    return int(round(x / step) * step)


def _unique_name(rng: random.Random, cat: str, used: set[str]) -> str:
    for _ in range(200):
        name = f"{rng.choice(NAME_PREFIX[cat])} {rng.choice(NAME_SUFFIX)}"
        if name not in used:
            used.add(name)
            return name
    while True:                                                    # second pool when the first runs out
        name = f"{rng.choice(NAME_PREFIX[cat])} {rng.choice(MORE_SUFFIX)}"
        if name not in used:
            used.add(name)
            return name


def _random_vendor(rng: random.Random, cat: str, i: int, region: str, used: set[str]) -> dict:
    """The same recipe as the original generator (price around the typical price, lognormal review count)."""
    _, prefix, typical, ptype = {**CATEGORIES, **NEW_CATEGORIES}[cat]
    name = _unique_name(rng, cat, used)
    step = 5 if ptype == "per_guest" else 100
    if ptype == "per_guest" and typical < 50:
        step = 1
    price = _round_to(typical * rng.uniform(0.65, 1.45), step)
    review_count = max(5, int(rng.lognormvariate(3.8, 0.8)))
    positive_rate = min(0.98, max(0.55, rng.gauss(0.85, 0.08)))
    positive = int(round(review_count * positive_rate))
    return dict(vendor_id=f"{prefix}-{i:03d}", name=name, category=cat, region=region,
                price=price, price_type=ptype, review_count=review_count,
                positive_reviews=positive, package_desc=_package(cat, ptype))


def generate_vendors(rng: random.Random) -> list[dict]:
    vendors: list[dict] = []
    for vid, name, region, price, rc, pos, pkg in DJS:
        vendors.append(dict(vendor_id=vid, name=name, category="dj", region=region, price=price,
                            price_type="fixed", review_count=rc, positive_reviews=pos, package_desc=pkg))

    # 1) the original categories, exactly as before (same rng calls -> the same vendors)
    used_by_cat: dict[str, set[str]] = {}
    count_by_cat: dict[str, int] = {"dj": len(DJS)}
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
        used_by_cat[cat] = used_names
        count_by_cat[cat] = n

    # 2) more vendors for the original categories (new ids continue after the old ones)
    for vid, name, region, price, rc, pos, pkg in EXTRA_DJS:
        vendors.append(dict(vendor_id=vid, name=name, category="dj", region=region, price=price,
                            price_type="fixed", review_count=rc, positive_reviews=pos, package_desc=pkg))
    for cat in CATEGORIES:
        if cat == "dj":
            continue
        for i in range(count_by_cat[cat] + 1, TARGET_PER_CATEGORY + 1):
            region = REGIONS[(i - 1) % len(REGIONS)]
            if cat == "magnets" and region == "south":          # planted 4 stays true
                region = REGIONS[i % 4]
            vendors.append(_random_vendor(rng, cat, i, region, used_by_cat[cat]))

    # 3) the new categories: every region gets at least 3 vendors
    for cat in NEW_CATEGORIES:
        used: set[str] = set()
        for i in range(1, TARGET_PER_CATEGORY + 1):
            region = REGIONS[(i - 1) % len(REGIONS)]
            vendors.append(_random_vendor(rng, cat, i, region, used))

    # planted 8: a henna vendor in the south with a perfect rating from only 2 reviews
    for v in vendors:
        if v["vendor_id"] == "HEN-003":
            v.update(region="south", review_count=2, positive_reviews=2)
    return vendors


def add_profiles(vendors: list[dict]) -> None:
    """The vendor page: extra columns from a separate rng, so prices and reviews above do not change."""
    rng = random.Random(SEED + 1)
    for v in vendors:
        cat = v["category"]
        n, pos = v["review_count"], v["positive_reviews"]
        rate = pos / n if n else 0.0
        # stars follow the share of positive reviews, with a little noise (1.0 - 5.0)
        stars = 1 + 4 * rate + rng.uniform(-0.15, 0.15)
        v["avg_rating"] = round(min(5.0, max(1.0, stars)), 1) if n >= 3 else (5.0 if pos == n and n else 3.0)
        v["years_experience"] = rng.randint(1, 25)
        v["style"] = rng.choice(STYLES)
        if cat in NO_STYLE_CATEGORIES:
            v["style"] = "not_relevant"
        if cat in KOSHER_CATEGORIES:
            v["kosher"] = rng.choices(["none", "regular", "mehadrin"], weights=[2, 5, 2])[0]
        else:
            v["kosher"] = "not_relevant"
        if cat in CAPACITY_CATEGORIES:
            lo, hi = CAPACITY_CATEGORIES[cat]
            v["max_guests"] = _round_to(rng.uniform(lo, hi), 10)
            if cat in NO_CAPACITY_FIELD:
                v["max_guests"] = ""
            elif cat == "catering" and v["price_type"] == "fixed":   # "חבילה ל-250 אורחים"
                v["max_guests"] = FIXED_CATERING_PACKAGE_GUESTS
        else:
            v["max_guests"] = ""
        v["deposit_pct"] = rng.choice([10, 15, 20, 25, 30, 40, 50])
        v["cancellation"] = rng.choice(CANCELLATION)
        items = INCLUDES[cat]
        v["includes"] = ", ".join(rng.sample(items, k=min(len(items), rng.randint(2, 4))))
        pool = HIGHLIGHTS.get(cat, []) + HIGHLIGHTS["default"]
        v["highlight"] = rng.choice(pool)

    by_id = {v["vendor_id"]: v for v in vendors}
    # planted 9: in Haifa only one catering vendor is mehadrin
    for v in vendors:
        if v["category"] == "catering" and v["region"] == "haifa" and v["kosher"] == "mehadrin":
            v["kosher"] = "regular"
    by_id["CAT-006"]["kosher"] = "mehadrin"
    # planted 10: some catering vendors and venues cannot host 250 guests
    for vid in ("CAT-005", "VEN-010"):
        if vid in by_id:
            by_id[vid]["max_guests"] = 200
    # "דיג'יי בזול" is the cheapest DJ: luxury would contradict its own name
    by_id["DJ-004"]["style"] = "minimalist"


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
        "engagement": "אירוע אירוסין עד 4 שעות",
        "henna": "הפקת חינה מלאה עם להקה ותלבושות",
        "rings": "זוג טבעות נישואין בזהב 14K",
        "guest_favors": "מתנה מעוצבת לאורח, מחיר ליחידה",
        "cake_desserts": "עוגת חתונה ושולחן קינוחים ל-250 אורחים",
        "bar": "בר פתוח לכל האירוע, מחיר לאורח",
        "band": "הרכב חי לחופה ולריקודים, 3 שעות",
        "lighting_decor": "תאורה ועיצוב לאולם ולרחבה",
        "transport": "אוטובוס אחד (50 מקומות) הלוך וחזור לאורחים",
        "bridal_suite": "לילה בסוויטת כלולות עם ארוחת בוקר",
        "wedding_planner": "ליווי מלא מהחתימה ועד סוף האירוע",
        "rabbi": "עריכת חופה וקידושין",
        "bachelorette": "מסיבת רווקות עם סדנה, עד 20 משתתפות",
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
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")   # same file on Windows
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    rng = random.Random(SEED)
    budget = [dict(category=c, planned_amount=v[0]) for c, v in {**CATEGORIES, **NEW_CATEGORIES}.items()]
    vendors = generate_vendors(rng)
    add_profiles(vendors)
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
