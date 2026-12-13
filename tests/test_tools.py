"""בדיקות לכלים: מריצים בלי מפתח API.   python -m pytest -q"""
import tools


def test_wilson_small_sample_is_wide():
    lo3, _ = tools.wilson_interval(3, 3)
    lo400, _ = tools.wilson_interval(368, 400)
    assert lo3 < 0.5 < lo400          # 3/3 is much less certain than 368/400


def test_budget_status_planted_cases():
    venue = tools.get_budget_status("venue")["categories"][0]
    assert venue["over_budget"] is True and venue["remaining"] == -7000
    photo = tools.get_budget_status("photographer")["categories"][0]
    assert photo["signed_vendor_id"] == "PHO-002"
    assert tools.get_budget_status()["total"]["planned"] == 165500


def test_rank_dj_center_top3_and_low_confidence():
    r = tools.rank_vendors("dj", "center", top_k=5)
    ids = [v["vendor_id"] for v in r["top"]]
    assert ids[:3] == ["DJ-002", "DJ-005", "DJ-006"]
    low = {v["vendor_id"]: v["low_confidence"] for v in r["top"]}
    assert low["DJ-003"] is True      # 3 reviews only


def test_rank_weights_change_order():
    cheap_first = tools.rank_vendors("dj", "center", w_price=0.8, w_quality=0.2)
    assert cheap_first["top"][0]["vendor_id"] == "DJ-004"


def test_max_price_boundary_is_inclusive():
    r = tools.rank_vendors("dj", "center", max_price=8000, top_k=5)
    assert "DJ-006" in [v["vendor_id"] for v in r["top"]]          # exactly 8,000
    assert "DJ-001" in [v["vendor_id"] for v in r["excluded"]]     # 9,500


def test_no_magnets_in_south():
    r = tools.rank_vendors("magnets", "south")
    assert r["top"] == [] and r["candidates_count"] == 0


def test_catering_needs_guests():
    assert tools.rank_vendors("catering")["error"].startswith("missing_guests")
    r = tools.rank_vendors("catering", guests=250)
    assert r["top"][0]["total_price"] > 0


def test_similar_names_are_both_reported():
    r = tools.rank_vendors("dj", "center", quote_vendor_name="רון לוי")
    ids = {m["vendor_id"] for m in r["quote_vendor_matches"]}
    assert ids == {"DJ-001", "DJ-009"}


def test_budget_impact_overrun():
    r = tools.calculate_budget_impact("dj", 9500)
    assert r["overrun_amount"] == 1500 and r["over_budget_after"] is True


def test_errors_do_not_raise():
    assert "error" in tools.rank_vendors("pizza")
    assert "error" in tools.rank_vendors("dj", region="mars")
    assert "error" in tools.calculate_budget_impact("dj", "abc")
    assert "error" in tools.calculate_budget_impact("dj", -5)
    assert "error" in tools.record_expense_decision("dj", "VEN-001", 100)
    assert "error" in tools.run_tool("no_such_tool", {})
    assert "error" in tools.run_tool("rank_vendors", {"bad_arg": 1})


def test_record_expense_writes_row():
    before = tools.get_budget_status("dj")["categories"][0]["spent"]
    out = tools.record_expense_decision("dj", "DJ-002", 7200)
    assert out["recorded"] is True
    after = tools.get_budget_status("dj")["categories"][0]
    assert after["spent"] == before + 7200 and after["signed_vendor_id"] == "DJ-002"
