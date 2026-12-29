"""בדיקות לסט ההערכה עצמו (בלי מפתח API): מבנה הסט ו-is_correct."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))

import tools  # noqa: E402
from agent import AgentResult  # noqa: E402
from cases import CASES, is_correct, mentions_top  # noqa: E402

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


def test_extra_real_vendor_fails():
    """Lecturer's rule: no wrong value may appear. Adding a 4th, real vendor is not a correct top-3 answer."""
    args = {"category": "dj", "region": "center", "quote_vendor_name": "רון לוי"}
    r = tools.rank_vendors(**args)
    top = ", ".join(t["vendor_id"] for t in r["top"])
    fourth = tools.rank_vendors("dj", "center", top_k=4)["top"][3]["vendor_id"]       # DJ-003
    impact = tools.calculate_budget_impact("dj", 9500)
    steps = [{"tool": "rank_vendors", "args": args, "result": r},
             {"tool": "calculate_budget_impact", "args": {"category": "dj", "price": 9500}, "result": impact}]
    good = f"DJ-001 חורג ב-{impact['overrun_amount']:,} ₪. עדיפים: {top}."
    assert is_correct(BY_ID["R01"], AgentResult(answer=good, steps=steps))[0]
    bad = good + f" גם {fourth} אפשרי."
    assert not is_correct(BY_ID["R01"], AgentResult(answer=bad, steps=steps))[0]


def test_dj_named_without_the_title():
    r = tools.rank_vendors("dj", "center")
    args = {"category": "dj", "region": "center"}
    step = [{"tool": "rank_vendors", "args": args, "result": r}]
    good = "המובילים: " + ", ".join(t["name"].replace("די ג'יי ", "") for t in r["top"])
    label, check = mentions_top("dj", "center")
    assert check(AgentResult(answer=good, steps=step))
    assert not check(AgentResult(answer=good + ", נועם קפלן", steps=step))      # an extra one also counts without it
    assert not check(AgentResult(answer=good.rsplit(",", 1)[0], steps=step))    # one of the three is missing


def test_name_inside_a_longer_name_is_not_an_extra_vendor():
    label, check = mentions_top("guest_favors", "jerusalem", guests=300)
    good = ", ".join(t["name"] for t in tools.rank_vendors("guest_favors", "jerusalem", None, 300)["top"])
    assert "סטודיו מתנות פז" in good
    assert check(AgentResult(answer=good))
    assert not check(AgentResult(answer=good + " וגם מתנות פז"))                # FAV-008, a real extra vendor
