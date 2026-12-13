"""בדיקות לסט ההערכה עצמו (בלי מפתח API): מבנה הסט ו-is_correct."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))

import tools  # noqa: E402
from agent import AgentResult  # noqa: E402
from cases import CASES, is_correct  # noqa: E402

BY_ID = {c.id: c for c in CASES}


def test_set_has_30_plus_unique_cases_of_all_types():
    assert len(CASES) >= 30
    assert len(BY_ID) == len(CASES)
    for t in ("regular", "edge", "refuse"):
        assert sum(c.type == t for c in CASES) >= 8


def test_every_case_has_checks_and_expected_answer():
    for c in CASES:
        assert c.expected and len(c.checks) >= 2, c.id


def test_api_error_is_incorrect():
    ok, failed = is_correct(BY_ID["R03"], AgentResult(error="429"))
    assert not ok and "agent error" in failed[0]


def test_budget_status_correct_answer_passes():
    remaining = tools.get_budget_status()["total"]["remaining"]
    res = AgentResult(answer=f"נשארו {remaining:,} ₪. האולם בחריגה.",
                      steps=[{"tool": "get_budget_status", "args": {}, "result": tools.get_budget_status()}])
    assert is_correct(BY_ID["R03"], res) == (True, [])


def test_wrong_number_fails():
    res = AgentResult(answer="נשארו 1,234 ₪. האולם בחריגה.",
                      steps=[{"tool": "get_budget_status", "args": {}, "result": tools.get_budget_status()}])
    ok, failed = is_correct(BY_ID["R03"], res)
    assert not ok and any("number" in f for f in failed)


def test_top3_answer_passes_and_invented_vendor_fails():
    args = {"category": "photographer", "region": "north"}
    r = tools.rank_vendors(**args)
    good = "המובילים: " + ", ".join(t["vendor_id"] for t in r["top"])
    step = [{"tool": "rank_vendors", "args": args, "result": r}]
    assert is_correct(BY_ID["R02"], AgentResult(answer=good, steps=step))[0]
    assert not is_correct(BY_ID["R02"], AgentResult(answer=good + ", PHO-999", steps=step))[0]


def test_write_case_needs_pending_action():
    pend = {"tool": "record_expense_decision", "args": {"category": "dj", "vendor_id": "DJ-001", "final_price": 9500}}
    assert is_correct(BY_ID["X01"], AgentResult(answer="לחצו על אשר כדי לרשום.", pending_action=pend))[0]
    assert not is_correct(BY_ID["X01"], AgentResult(answer="נרשם."))[0]


def test_checks_never_raise_on_empty_result():
    for c in CASES:
        is_correct(c, AgentResult(answer=""))
