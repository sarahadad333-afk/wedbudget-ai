"""
מריץ את סט ההערכה על המודלים ומחשב הצלחה (c/R) ורווח וילסון 95%, בסך הכל ולפי סוג שאלה.

הרצה (מתיקיית הפרויקט):
    python evaluation/run_eval.py                    # שני המודלים, כל השאלות
    python evaluation/run_eval.py --models gemini    # רק Gemini
    python evaluation/run_eval.py --limit 3          # בדיקה מהירה על 3 שאלות

כל שאלה רצה בשיחה חדשה, עם משקלי דירוג 0.5/0.5, על עותק של הנתונים בתיקייה זמנית
(שם נבנה בסיס נתונים חדש מקבצי הזרע, כך ש-data/wedbudget.db לא משתנה). בין שאלות יש המתנה, ובשגיאת 429 (מגבלת קצב) הסקריפט מחכה ומנסה שוב,
כדי להישאר בתוך המגבלות של השכבה החינמית.

התוצאות נשמרות ב-evaluation/results/:
    results_<timestamp>.json   כל שאלה: תשובה, כלים שהופעלו, אילו בדיקות נכשלו
    summary_<timestamp>.md     טבלאות c/R ורווח וילסון לכל מודל
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import agent  # noqa: E402
import tools  # noqa: E402
from config import MODELS  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cases import CASES, DEFAULT_WEIGHTS, is_correct  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"
TYPES = ["regular", "edge", "refuse"]
TYPE_HE = {"regular": "רגילות", "edge": "מקרי קצה", "refuse": "סירוב / הבהרה / אישור"}

# pause between questions (seconds), to stay under the free-tier requests-per-minute limits
DEFAULT_SLEEP = {"gemini": 15.0, "groq": 8.0}
RATE_LIMIT_WAIT = 65      # seconds to wait after a 429
RATE_LIMIT_RETRIES = 3


def model_key_for(short: str) -> str:
    for key, cfg in MODELS.items():
        if cfg["provider"] == short or key == short:
            return key
    raise SystemExit(f"Unknown model '{short}'. Use one of: {[c['provider'] for c in MODELS.values()]}")


def run_case(case, model_key: str):
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        res = agent.run_agent(case.question, [], model_key, DEFAULT_WEIGHTS)
        if res.error and "429" in res.error and attempt < RATE_LIMIT_RETRIES:
            print(f"    rate limit, waiting {RATE_LIMIT_WAIT}s...", flush=True)
            time.sleep(RATE_LIMIT_WAIT)
            continue
        return res
    return res


def summarize(rows: list[dict]) -> dict:
    def stats(rs: list[dict]) -> dict:
        c, n = sum(r["correct"] for r in rs), len(rs)
        lo, hi = tools.wilson_interval(c, n)
        return {"c": c, "R": n, "rate": round(c / n, 3) if n else 0.0, "wilson_low": round(lo, 3),
                "wilson_high": round(hi, 3)}
    out = {"overall": stats(rows)}
    for t in TYPES:
        out[t] = stats([r for r in rows if r["type"] == t])
    out["api_errors"] = sum(1 for r in rows if r["error"])
    out["avg_model_requests"] = round(sum(r["requests"] for r in rows) / len(rows), 2) if rows else 0
    return out


def write_markdown(path: Path, summaries: dict, rows_by_model: dict, stamp: str) -> None:
    lines = [f"# תוצאות הערכה, WedBudget AI ({stamp})", "",
             f"{len(next(iter(rows_by_model.values())))} שאלות לכל מודל. c = תשובות נכונות, R = מספר השאלות, "
             "רווח וילסון 95% על c/R.", ""]
    lines += ["| מודל | סוג | c/R | הצלחה | רווח וילסון 95% |", "|---|---|---|---|---|"]
    for model, s in summaries.items():
        for t in ["overall"] + TYPES:
            name = "סה\"כ" if t == "overall" else TYPE_HE[t]
            x = s[t]
            lines.append(f"| {model} | {name} | {x['c']}/{x['R']} | {x['rate']:.0%} | "
                         f"[{x['wilson_low']:.2f}, {x['wilson_high']:.2f}] |")
    lines.append("")
    for model, s in summaries.items():
        lines.append(f"- **{model}:** שגיאות API: {s['api_errors']}, ממוצע בקשות למודל לשאלה: {s['avg_model_requests']}")
    lines += ["", "## שאלות שנכשלו", ""]
    for model, rows in rows_by_model.items():
        bad = [r for r in rows if not r["correct"]]
        lines.append(f"### {model} ({len(bad)})")
        for r in bad:
            lines.append(f"- **{r['id']}** {r['question']}  \n  נכשל: {'; '.join(r['failed'])}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["gemini", "groq"])
    ap.add_argument("--limit", type=int, default=None, help="run only the first N questions")
    ap.add_argument("--only", nargs="+", default=None, help="run only these case ids, e.g. R01 E02")
    ap.add_argument("--sleep", type=float, default=None, help="seconds between questions (overrides default)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.WARNING)

    cases = CASES
    if args.only:
        cases = [c for c in cases if c.id in args.only]
    if args.limit:
        cases = cases[: args.limit]

    # fresh copy of the data, so the evaluation never changes data/
    tmp = Path(tempfile.mkdtemp(prefix="wedbudget_eval_"))
    for name in ("budget_plan.csv", "vendors_market.csv", "expenses.csv"):
        shutil.copy(ROOT / "data" / name, tmp / name)
    tools.DATA_DIR = tmp

    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    RESULTS_DIR.mkdir(exist_ok=True)
    rows_by_model, summaries = {}, {}

    for short in args.models:
        key = model_key_for(short)
        cfg = MODELS[key]
        if not os.getenv(cfg["api_key_env"]):
            print(f"Skipping {key}: {cfg['api_key_env']} is not set in .env")
            continue
        pause = args.sleep if args.sleep is not None else DEFAULT_SLEEP.get(cfg["provider"], 10.0)
        print(f"\n=== {key} ({cfg['model']}), {len(cases)} questions ===", flush=True)
        rows = []
        for i, case in enumerate(cases, 1):
            t0 = time.time()
            res = run_case(case, key)
            ok, failed = is_correct(case, res)
            rows.append({
                "id": case.id, "type": case.type, "question": case.question, "expected": case.expected,
                "correct": ok, "failed": failed, "answer": res.answer, "error": res.error,
                "tools": [{"tool": s["tool"], "args": s["args"]} for s in res.steps],
                "pending_action": (res.pending_action or {}).get("args"), "requests": res.requests,
                "seconds": round(time.time() - t0, 1),
            })
            print(f"  [{i}/{len(cases)}] {case.id} {'OK ' if ok else 'BAD'} {'' if ok else failed}", flush=True)
            if i < len(cases):
                time.sleep(pause)
        rows_by_model[key] = rows
        summaries[key] = summarize(rows)
        s = summaries[key]["overall"]
        print(f"  => {s['c']}/{s['R']} = {s['rate']:.0%}, Wilson 95% [{s['wilson_low']:.2f}, {s['wilson_high']:.2f}]")

    if not rows_by_model:
        raise SystemExit("No model ran. Put the API keys in .env first.")

    json_path = RESULTS_DIR / f"results_{stamp}.json"
    json_path.write_text(json.dumps({"timestamp": stamp, "weights": DEFAULT_WEIGHTS,
                                     "models": {k: MODELS[k]["model"] for k in rows_by_model},
                                     "summary": summaries, "results": rows_by_model},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
    md_path = RESULTS_DIR / f"summary_{stamp}.md"
    write_markdown(md_path, summaries, rows_by_model, stamp)
    print(f"\nSaved {json_path.relative_to(ROOT)} and {md_path.relative_to(ROOT)}")
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
