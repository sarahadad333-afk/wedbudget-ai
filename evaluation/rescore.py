"""
מנקד מחדש תשובות שמורות עם הבדיקות שבקובץ cases.py, בלי לפנות למודלים.

    python evaluation/rescore.py evaluation/results/final_f3e8541     # תיקייה: גם כותב בה summary.md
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
import run_eval  # noqa: E402
from cases import CASES, is_correct  # noqa: E402

ORDER = [c.id for c in CASES]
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
    folder = Path(sys.argv[1]) if len(sys.argv) == 2 and Path(sys.argv[1]).is_dir() else None
    paths = [folder / f"rows_{m}.jsonl" for m in ("gemini", "groq")] if folder else map(Path, sys.argv[1:])
    summaries, rows_by_model, before = {}, {}, []
    for path in paths:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        rows.sort(key=lambda r: ORDER.index(r["id"]))
        new = []
        for r in rows:
            ok, failed = rescore(r)
            if ok != r["correct"] or failed != r["failed"]:
                print(f"{r['id']}: {r['correct']} -> {ok}  before: {r['failed']}  now: {failed}")
            new.append({**r, "correct": ok, "failed": failed})
        c0, c1 = (sum(r["correct"] for r in rs) for rs in (rows, new))
        print(f"{path}: {c0}/{len(rows)} -> {c1}/{len(rows)}")
        if folder:
            key = run_eval.model_key_for(path.stem.split("_")[1])
            rows_by_model[key], summaries[key] = new, run_eval.summarize(new)
            changed = ", ".join(n["id"] for r, n in zip(rows, new) if r["correct"] != n["correct"]) or "אין"
            before.append(f"- **{key}:** {c0}/{len(rows)} לפני תיקון הבדיקות, {c1}/{len(rows)} אחריו. השתנו: {changed}")
    if folder:
        out = folder / "summary.md"
        run_eval.write_markdown(out, summaries, rows_by_model, folder.name)
        text = out.read_text(encoding="utf-8").rstrip() + "\n\n## הניקוד לפני תיקון הבדיקות\n\n" + "\n".join(before) + "\n"
        out.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
