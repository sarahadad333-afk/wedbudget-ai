"""
מנקד מחדש תשובות שמורות עם הבדיקות שבקובץ cases.py, בלי לפנות למודלים.

    python evaluation/rescore.py evaluation/results/final_f3e8541/rows_gemini.jsonl

התשובות עצמן לא משתנות. תוצאות הכלים לא נשמרות בקובץ, ולכן כל כלי מופעל שוב עם אותם ארגומנטים על נתוני הזרע
(הכלים דטרמיניסטיים). הניקוד המקורי נשאר בקובץ, והסקריפט מדפיס רק את השאלות שהניקוד שלהן השתנה.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "evaluation")]

import tools  # noqa: E402
from agent import AgentResult  # noqa: E402
from cases import CASES, is_correct  # noqa: E402

BY_ID = {c.id: c for c in CASES}


def rescore(row: dict) -> tuple[bool, list[str]]:
    steps = [{**s, "result": {} if s["tool"] in tools.WRITE_TOOLS or not isinstance(s["args"], dict)
              else tools.run_tool(s["tool"], s["args"])} for s in row["tools"]]
    pending = {"args": row["pending_action"]} if row["pending_action"] else None
    return is_correct(BY_ID[row["id"]], AgentResult(answer=row["answer"], error=row["error"], steps=steps,
                                                    pending_action=pending))


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wedbudget_rescore_"))
    for f in (ROOT / "data").glob("*.csv"):
        shutil.copy(f, tmp / f.name)
    tools.DATA_DIR = tmp
    sys.stdout.reconfigure(encoding="utf-8")
    for path in sys.argv[1:]:
        rows = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line]
        new = {r["id"]: rescore(r) for r in rows}
        for r in rows:
            ok, failed = new[r["id"]]
            if ok != r["correct"] or failed != r["failed"]:
                print(f"{r['id']}: {r['correct']} -> {ok}  before: {r['failed']}  now: {failed}")
        print(f"{path}: {sum(r['correct'] for r in rows)}/{len(rows)} -> {sum(ok for ok, _ in new.values())}/{len(rows)}")


if __name__ == "__main__":
    main()
