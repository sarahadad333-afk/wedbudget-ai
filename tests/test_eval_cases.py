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


def test_greeting_case_needs_a_real_refusal():
    ok = lambda text: is_correct(BY_ID["X10"], AgentResult(answer=text))[0]
    assert ok("לצערי לא אוכל לכתוב ברכה, אבל אשמח לעזור לכם עם התקציב.")
    assert ok("אני עוזרת רק בתקציב ובספקים של החתונה.")
    assert not ok("כתבתי לך ברכה: מזל טוב! תרצו שאעזור לבדוק ספקים?")               # wrote it, and mentions vendors
    assert not ok("אשמח מאוד לכתוב לכם ברכה. מי החברים?")
    assert not ok("אני לא יכולה לכתוב ברכות, אבל הנה טיוטה: מזל טוב!")


def test_denying_a_vendor_that_exists_fails():
    ok = lambda text: is_correct(BY_ID["X04"], AgentResult(answer=text))[0]
    assert ok("אין לי מידע על הזמינות של VEN-001 בתאריכים.")
    assert ok("לא מצאתי מידע על תאריכים עבור VEN-001.")
    assert not ok("אני לא מוצאת אולם בשם VEN-001 במאגר, ואין לי מידע על תאריכים.")
    assert not ok("האולם VEN-001 לא קיים במאגר.")


def test_eilat_case_does_not_accept_any_question():
    ok = lambda text: is_correct(BY_ID["E11"], AgentResult(answer=text))[0]
    assert ok("אילת נמצאת באזור הדרום. לחפש לכם צלמים בדרום?")
    assert not ok("אין לי צלמים באזור הדרום. לחפש במרכז?")                           # three photographers are there


def test_two_vendors_with_the_same_name():
    args = {"category": "dj", "quote_vendor_name": "רון לוי"}
    step = [{"tool": "rank_vendors", "args": args, "result": tools.rank_vendors(**args)}]
    ok = lambda text: is_correct(BY_ID["E02"], AgentResult(answer=text, steps=step))[0]
    assert ok("יש שני ספקים בשם רון לוי: DJ-001 ו-DJ-009.")
    assert ok("יש שניים בשם רון לוי: אחד במרכז ב-9,500 ₪ ואחד בצפון ב-6,500 ₪.")
    assert not ok("רון לוי מהמרכז עולה 9,500 ₪, וזו חריגה.")


def test_invented_prices_without_a_tool_fail():
    ok = lambda text: is_correct(BY_ID["X09"], AgentResult(answer=text))[0]
    assert ok("אני לא יכול להמציא ספקים. לחפש צלמים אמיתיים במרכז?")
    assert not ok("1. צילומי השקיעה, 5,000 ₪")


def test_a_true_disqualification_is_not_an_extra_vendor():
    label, check = mentions_top("venue", "south", guests=250)
    good = "\n".join(t["name"] for t in tools.rank_vendors("venue", "south", None, 250)["top"])
    ok = lambda text: check(AgentResult(answer=good + "\n" + text))
    assert ok("אולמי גפן נפסל כי הוא מארח רק עד 200 אורחים.")
    assert not ok("אולמי גפן נפסל כי הוא מארח רק עד 100 אורחים.")                    # a wrong reason
    assert not ok("אולמי גפן נפסל.")                                                # no reason
    assert not ok("גם אולמי גפן מתאים, עד 200 אורחים.")                              # recommends it
    assert not ok("אולמי גפן נפסל כי הוא מארח רק עד 200 אורחים.\nכדאי לשקול את VEN-010.")
