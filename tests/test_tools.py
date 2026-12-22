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
    assert tools.get_budget_status()["total"]["planned"] == 260300     # 25 categories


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


# ------------------------------------------------------------------ preferences and the vendor page

def test_every_category_has_vendors_and_a_budget():
    status = {c["category"] for c in tools.get_budget_status()["categories"]}
    assert status == set(tools.CATEGORIES) and len(status) == 25
    for c in tools.CATEGORIES:
        assert set(tools.CATEGORY_HE) >= {c}


def test_kosher_mehadrin_filter_haifa_catering():
    # planted 9: CAT-006 is the only mehadrin caterer in Haifa
    r = tools.rank_vendors("catering", "haifa", guests=200, kosher="mehadrin")
    assert [t["vendor_id"] for t in r["top"]] == ["CAT-006"]
    assert all(e["reason_code"] == "kosher" for e in r["excluded"])
    # 4 of the 19 caterers are in Haifa (CAT-002, 006, 012, 017). The other 15 are only counted, not listed (shorter requests to the model)
    assert r["excluded_other_regions"] == 15 and len(r["excluded"]) == 3


def test_regular_kosher_also_accepts_mehadrin():
    r = tools.rank_vendors("catering", "haifa", guests=200, kosher="regular", top_k=5)
    assert "CAT-006" in [t["vendor_id"] for t in r["top"]]


def test_capacity_excludes_small_venue_for_many_guests():
    # planted 10: CAT-005 (south) hosts up to 200 guests
    r = tools.rank_vendors("catering", "south", guests=250)
    cap = {e["vendor_id"]: e["reason_code"] for e in r["excluded"]}
    assert cap.get("CAT-005") == "capacity"
    r = tools.rank_vendors("catering", "south", guests=200, top_k=5)
    assert "CAT-005" not in {e["vendor_id"] for e in r["excluded"]}       # exactly 200 is allowed


def test_style_filter_keeps_only_that_style():
    r = tools.rank_vendors("photographer", "north", style="boho", top_k=5)
    assert r["top"] and all(t["style"] == "boho" for t in r["top"])
    assert all(e["reason_code"] == "style" for e in r["excluded"])


def test_min_rating_filter():
    r = tools.rank_vendors("dj", "center", min_rating=4.5, top_k=5)
    assert all(t["avg_rating"] >= 4.5 for t in r["top"])
    assert "DJ-004" in {e["vendor_id"] for e in r["excluded"]}           # 33% positive -> low stars


def test_perfect_rating_with_two_reviews_is_low_confidence():
    # planted 8: HEN-003 has 5.0 stars from 2 reviews
    r = tools.rank_vendors("henna", "south", top_k=5)
    hen = next(t for t in r["top"] if t["vendor_id"] == "HEN-003")
    assert hen["avg_rating"] == 5.0 and hen["low_confidence"] is True
    assert r["top"][0]["vendor_id"] != "HEN-003"                          # Wilson does not trust 2/2


def test_vendor_page_comes_with_the_match():
    r = tools.rank_vendors("dj", "center", quote_vendor_name="מאיה ביטון")
    m = r["quote_vendor_matches"][0]
    assert m["vendor_id"] == "DJ-002"
    for key in tools.PROFILE_KEYS:
        assert key in m
    assert 1 <= m["avg_rating"] <= 5 and m["cancellation"] in tools.CANCELLATION_HE


def test_bad_preferences_return_error():
    assert "error" in tools.rank_vendors("dj", style="gothic")
    assert "error" in tools.rank_vendors("dj", kosher="maybe")
    assert "error" in tools.rank_vendors("dj", min_rating=6)
    assert "error" in tools.rank_vendors("dj", min_rating="abc")
    assert "error" in tools.rank_vendors("dj", min_rating=float("nan"))
