"""
בודק שהמספרים בדוח יוצאים מהנתונים, ולא מחישוב "בראש" של מודל שפה.

    python evaluation/verify_report.py                   # התוצאות ב-evaluation/results/final_f3e8541
    python evaluation/verify_report.py --rows <תיקייה>    # תיקייה אחרת עם rows_gemini.jsonl ו-rows_groq.jsonl

מה נבדק:
  1. c/R    כל תשובה שמורה מנוקדת מחדש עם הכללים שב-cases.py. סוגי השאלות חייבים להסתכם ב-R.
  2. וילסון  מחושב כאן מהנוסחה, בנפרד מהקוד של ההערכה, ומושווה אליו (וגם ל-scipy, אם הוא מותקן).
  3. M      סכום הבקשות למודל חלקי מספר השאלות, מתוך הלוג של ההרצה.
  4. S_i    סכום המכפלות משקל כפול ציון בטבלת בחירת המודל.
  5. תקציב   סכום budget_plan.csv, ומספר הקטגוריות, הספקים וההוצאות.

המספרים שכתובים בדוח נמצאים ב-REPORT. None = עדיין "[להשלים]" בדוח: הערך המחושב מודפס, ואין השוואה.
קוד היציאה הוא 1 אם יש אי-התאמה, או אם ההרצה של אחד המודלים עוד לא הושלמה.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import tempfile
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from statistics import NormalDist, median

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation")]

import tools  # noqa: E402
from agent import AgentResult  # noqa: E402
from cases import CASES, is_correct  # noqa: E402

TYPES = {"regular": "רגילות", "edge": "מקרי קצה", "refuse": "סירוב / הבהרה / אישור"}

# ---------------------------------------------------------------- המספרים כפי שהם כתובים בדוח
REPORT = {
    "questions": {"total": 41, "regular": 15, "edge": 15, "refuse": 11},
    "budget": {"סך התקציב": 260300, "קטגוריות": 25, "ספקים": 475, "הוצאות קיימות": 6},
    "models": {
        "gemini": {"total": "40/41", "wilson": "[0.87, 1.00]", "regular": "15/15", "edge": "14/15",
                   "refuse": "11/11", "requests": 98, "M": "2.39", "median_seconds": "6.7", "no_error": "41/41"},
        "groq": {"total": "39/41", "wilson": "[0.84, 0.99]", "regular": "15/15", "edge": "14/15",
                 "refuse": "10/11", "requests": 79, "M": "1.93", "median_seconds": "5.4", "no_error": "41/41"},
    },
}
# טבלת בחירת המודל: (קריטריון, משקל, ציון Gemini, ציון Qwen). המשקלים והציונים הם החלטה שלנו.
CHOICE = [
    ("אמינות tool calling", "0.4", 5, 5),
    ("מכסה חינמית ליום", "0.2", 4, 3),
    ("איכות העברית", "0.2", 4, 3),
    ("יציבות המודל אצל הספק", "0.1", 5, 2),
    ("זמן חציוני לשאלה", "0.1", 4, 4),
]
CHOICE_TOTAL = {"gemini": "4.5", "groq": "3.8"}

problems: list[str] = []
pending: list[str] = []


def check(label: str, computed, reported) -> None:
    if reported is None:
        print(f"  ..  {label}: {computed}   (בדוח עוד לא מולא)")
    elif str(computed) == str(reported):
        print(f"  OK  {label}: {computed}")
    else:
        print(f"  XX  {label}: מחושב {computed}, בדוח {reported}")
        problems.append(label)


def fixed(x, digits: int) -> str:
    """עיגול רגיל (חצי כלפי מעלה)."""
    return str(Decimal(repr(x)).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP))


def wilson(c: int, n: int) -> tuple[float, float]:
    """הקצוות הם שני הפתרונות של (p - c/n)^2 = z^2 * p * (1 - p) / n, המשוואה שמגדירה את רווח וילסון."""
    z2 = NormalDist().inv_cdf(0.975) ** 2
    a, b, k = 1 + z2 / n, -(2 * c / n + z2 / n), (c / n) ** 2
    root = max(0.0, b * b - 4 * a * k) ** 0.5
    return (-b - root) / (2 * a), (-b + root) / (2 * a)


def wilson_text(c: int, n: int) -> str:
    lo, hi = wilson(c, n)
    others = {"הקוד של ההערכה": tools.wilson_interval(c, n)}
    try:
        from scipy.stats import binomtest
        ci = binomtest(c, n).proportion_ci(confidence_level=0.95, method="wilson")
        others["scipy"] = (ci.low, ci.high)
    except ImportError:
        pass
    for name, (lo2, hi2) in others.items():
        if abs(lo - lo2) > 1e-4 or abs(hi - hi2) > 1e-4:
            problems.append(f"וילסון {c}/{n}: שונה מ-{name}")
    return f"[{fixed(lo, 2)}, {fixed(hi, 2)}]"


def rescore(row: dict) -> tuple[bool, list[str]]:
    """תוצאות הכלים לא שמורות בלוג, ולכן כל כלי קריאה מופעל שוב עם אותם ארגומנטים על אותם נתונים."""
    steps = [{**s, "result": {} if s["tool"] in tools.WRITE_TOOLS or not isinstance(s["args"], dict)
              else tools.run_tool(s["tool"], s["args"])} for s in row["tools"]]
    waiting = {"args": row["pending_action"]} if row["pending_action"] else None
    case = next(c for c in CASES if c.id == row["id"])
    return is_correct(case, AgentResult(answer=row["answer"], error=row["error"], steps=steps, pending_action=waiting))


def check_questions() -> None:
    print("\n1. סט השאלות")
    count = Counter(c.type for c in CASES)
    for t, name in TYPES.items():
        check(name, count[t], REPORT["questions"][t])
    check("סך השאלות", len(CASES), REPORT["questions"]["total"])
    parts = [REPORT["questions"][t] for t in TYPES]
    check(f"סכום הסוגים בדוח ({' + '.join(map(str, parts))})", sum(parts), REPORT["questions"]["total"])


def check_model(short: str, path: Path) -> None:
    print(f"\n2. {short}")
    said = REPORT["models"][short]
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)) or set(ids) - {c.id for c in CASES}:
        problems.append(f"{short}: שאלה כפולה או לא מוכרת בלוג")
    if set(ids) != {c.id for c in CASES}:
        print(f"  ההרצה עוד לא הושלמה: {len(set(ids))} מתוך {len(CASES)} שאלות. אין מה להשוות לדוח.")
        pending.append(short)
        return
    kind = {c.id: c.type for c in CASES}            # הסוג נלקח מסט השאלות ולא מהלוג
    scored = {r["id"]: rescore(r) for r in rows}
    c, n = sum(ok for ok, _ in scored.values()), len(rows)
    check("c/R", f"{c}/{n}", said["total"])
    check("רווח וילסון 95%", wilson_text(c, n), said["wilson"])
    lo, hi = wilson(c, n)
    print(f"      בלי עיגול: {lo:.4f} עד {hi:.4f}")
    by_type = {}
    for t, name in TYPES.items():
        oks = [scored[i][0] for i in ids if kind[i] == t]
        by_type[t] = (sum(oks), len(oks))
        check(name, f"{sum(oks)}/{len(oks)}", said[t])
        print(f"      וילסון: {wilson_text(sum(oks), len(oks))}")
    if (sum(x for x, _ in by_type.values()), sum(x for _, x in by_type.values())) != (c, n):
        problems.append(f"{short}: סוגי השאלות לא מסתכמים ב-c/R")
    requests = sum(r["requests"] for r in rows)
    check("סך הבקשות למודל", requests, said["requests"])
    check(f"M = {requests}/{n}", fixed(requests / n, 2), said["M"])
    check("זמן חציוני לשאלה (שניות)", fixed(median(r["seconds"] for r in rows), 1), said["median_seconds"])
    check("ריצות בלי שגיאה", f"{sum(not r['error'] for r in rows)}/{n}", said["no_error"])
    for i, (ok, failed) in scored.items():
        if not ok:
            print(f"      נכשלה {i}: {'; '.join(failed)}")
    old = sum(r["correct"] for r in rows)
    if old != c:
        print(f"      הניקוד הראשון, לפני תיקון הבדיקות: {old}/{n}, {wilson_text(old, n)}")


def check_choice() -> None:
    print("\n3. הציון המשוקלל")
    weights = [Decimal(w) for _, w, _, _ in CHOICE]
    check("סכום המשקלים", sum(weights), "1.0")
    for col, short in ((2, "gemini"), (3, "groq")):
        scores = [row[col] for row in CHOICE]
        if None in scores:
            print(f"  ..  {short}: חסרים ציונים בטבלה")
            continue
        text = " + ".join(f"{w}*{s}" for w, s in zip(weights, scores))
        check(f"{short}: {text}", sum(w * s for w, s in zip(weights, scores)), CHOICE_TOTAL[short])


def check_budget() -> None:
    print("\n4. תקציב החתונה והנתונים")

    def read(name: str) -> list[dict]:
        with open(ROOT / "data" / name, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    plan, spent = read("budget_plan.csv"), read("expenses.csv")
    said = REPORT["budget"]
    planned = sum(Decimal(r["planned_amount"]) for r in plan)
    check("סך התקציב", planned, said["סך התקציב"])
    check("קטגוריות", len({r["category"] for r in plan}), said["קטגוריות"])
    check("ספקים", len({r["vendor_id"] for r in read("vendors_market.csv")}), said["ספקים"])
    check("הוצאות קיימות", len(spent), said["הוצאות קיימות"])
    used = sum(Decimal(r["amount"]) for r in spent)
    print(f"      הוצא {used:,}, נשאר {planned - used:,}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=Path, default=ROOT / "evaluation" / "results" / "final_f3e8541")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="wedbudget_verify_"))     # עותק, כדי לא לגעת ב-data
    for f in (ROOT / "data").glob("*.csv"):
        shutil.copy(f, tmp / f.name)
    tools.DATA_DIR = tmp

    check_questions()
    for short in REPORT["models"]:
        check_model(short, args.rows / f"rows_{short}.jsonl")
    check_choice()
    check_budget()

    shutil.rmtree(tmp, ignore_errors=True)
    print("\nאי-התאמות: " + ("; ".join(problems) if problems else "אין"))
    if pending:
        print("עוד לא הושלם: " + ", ".join(pending))
    return 1 if problems or pending else 0


if __name__ == "__main__":
    raise SystemExit(main())
