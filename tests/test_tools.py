"""בדיקות לכלים: מריצים בלי מפתח API.   python -m pytest -q"""
import pytest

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


def test_other_styles_complete_the_top_3_with_a_note():
    # one classic DJ in the center (DJ-005); without a style the order is DJ-002, DJ-005, DJ-006
    r = tools.rank_vendors("dj", "center", style="classic")
    assert [(t["vendor_id"], t["match"], t.get("not_ideal")) for t in r["top"]] == [
        ("DJ-005", "full", None),
        ("DJ-002", "partial", "סגנון כפרי ולא קלאסי"),
        ("DJ-006", "partial", "סגנון מינימליסטי ולא קלאסי")]
    assert r["full_matches_count"] == 1 and "match='partial'" in r["message"]
    assert r["excluded"] == []                                            # style never disqualifies


def test_preferences_do_not_change_scores():
    plain = {t["vendor_id"]: t["total_score"] for t in tools.rank_vendors("dj", "center", top_k=5)["top"]}
    styled = {t["vendor_id"]: t["total_score"] for t in tools.rank_vendors("dj", "center", style="classic", top_k=5)["top"]}
    assert all(plain[k] == styled[k] for k in plain.keys() & styled.keys())


def test_min_rating_puts_lower_rated_vendors_last():
    r = tools.rank_vendors("dj", "center", min_rating=4.5, top_k=5)
    rated = [t["avg_rating"] >= 4.5 for t in r["top"]]
    assert rated == sorted(rated, reverse=True) and any(rated)
    assert all("4.5" in t["not_ideal"] for t in r["top"] if t["avg_rating"] < 4.5)


def test_must_haves_still_exclude():
    # the only mehadrin caterer in Haifa: nobody completes the list, because kosher is not a matter of taste
    r = tools.rank_vendors("catering", "haifa", guests=200, kosher="mehadrin", style="boho", min_rating=5)
    assert [t["vendor_id"] for t in r["top"]] == ["CAT-006"]


@pytest.mark.parametrize("nothing", [0, "0", "", "any", "none", None])
def test_no_preference_values_are_ignored(nothing):
    r = tools.rank_vendors("photographer", "north", max_price=nothing, guests=nothing, style=nothing,
                           kosher=nothing, min_rating=nothing)
    assert r == tools.rank_vendors("photographer", "north")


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


# data consistency (review of 27.12.2026)
def _vendors():
    import csv
    from pathlib import Path
    with (Path(__file__).resolve().parent.parent / "data" / "vendors_market.csv").open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_vendor_names_are_unique_across_categories():
    names = [v["name"] for v in _vendors()]
    assert len(names) == len(set(names))


def test_highlights_are_gender_neutral():
    assert not [v["vendor_id"] for v in _vendors() if any(w in v["highlight"] for w in ("הוא ", "איתו", "יודע "))]


def test_style_is_not_relevant_for_rabbi_and_transport_and_cheap_dj_is_not_luxury():
    vs = {v["vendor_id"]: v for v in _vendors()}
    assert all(v["style"] == "not_relevant" for v in vs.values() if v["category"] in ("rabbi", "transport"))
    assert vs["DJ-004"]["style"] != "luxury"
    # a style filter does not throw away every rabbi
    assert tools.rank_vendors("rabbi", "center", style="boho")["candidates_count"] == \
        tools.rank_vendors("rabbi", "center")["candidates_count"]


def test_capacity_matches_the_package_text():
    for v in _vendors():
        if v["category"] == "transport":
            assert v["max_guests"] == ""                   # the price is for one bus, not for all guests
        if v["category"] == "catering" and v["price_type"] == "fixed":
            assert int(v["max_guests"]) >= 250             # "חבילה ל-250 אורחים"


def test_planner_and_dress_prices_differ():
    import statistics
    med = lambda c: statistics.median(float(v["price"]) for v in _vendors() if v["category"] == c)
    assert med("wedding_planner") != med("bridal_dress")


def test_boho_photographer_with_a_high_rating_gets_three_options():
    # north has 4 photographers; the only boho one is rated 4.2, so nobody has both
    r = tools.rank_vendors("photographer", "north", style="boho", min_rating=4.5)
    assert r["full_matches_count"] == 0 and len(r["top"]) == 3
    assert all(t["match"] == "partial" and t["not_ideal"] for t in r["top"])
    assert {t["vendor_id"]: t["not_ideal"] for t in r["top"]}["PHO-016"] == "דירוג 4.2, מתחת ל-4.5"


def test_excluded_vendors_are_counted_per_reason():
    r = tools.rank_vendors("dj", "center", max_price=8000)                # DJ-001 costs 9,500
    n = sum(e["reason_code"] == "max_price" for e in r["excluded"])
    assert n >= 1 and r["excluded_summary"] == f"{n} מעל המחיר המקסימלי"


def _talia(**extra):
    return tools.rank_vendors("venue", "center", guests=250, style="classic", other_style="minimalist", kosher="regular",
                              combine_with=["catering", "dj"], total_budget=105000, **extra)


def test_combinations_hand_values():
    # VEN-018 45,100 + CAT-003 180*250 = 45,000 + DJ-006 8,000 = 98,100, so 6,900 of 105,000 is left
    r = _talia()
    assert len(r["combinations"]) == 3
    first = next(c for c in r["combinations"] if [v["vendor_id"] for v in c["vendors"]] == ["VEN-018", "CAT-003", "DJ-006"])
    assert (first["total_cost"], first["left"], first["overrun"], first["over_budget"]) == (98100, 6900, 0, False)
    assert r["already_signed"] == [{"category": "venue", "signed_vendor": "VEN-003"}]
    assert "signed vendor: אולם. " in r["message"]                         # not the catering and the DJ


def test_combinations_keep_the_must_haves():
    vendors = [v for c in _talia()["combinations"] for v in c["vendors"]]
    assert all(v["review_count"] >= tools.LOW_CONFIDENCE_REVIEWS for v in vendors)
    assert all(v["max_guests"] is None or v["max_guests"] >= 250 for v in vendors)
    assert all(v["kosher"] in ("regular", "mehadrin", "not_relevant") for v in vendors)
    assert not any("not_ideal" in v for v in vendors)                     # both styles count as a full match


def test_combinations_over_budget_say_by_how_much():
    r = tools.rank_vendors("venue", "center", guests=250, combine_with=["dj"], total_budget=10000)
    c = r["combinations"][0]
    assert c["over_budget"] and c["overrun"] == c["total_cost"] - 10000 and c["left"] == 0


def test_combinations_edge_cases():
    assert tools.rank_vendors("dj", "south", combine_with=["magnets"], total_budget=9000)["missing_category"] == "magnets"
    assert "missing_guests" in tools.rank_vendors("dj", combine_with=["catering"], total_budget=9000)["error"]
    assert "error" in tools.rank_vendors("dj", combine_with=["fireworks"], total_budget=9000)
    assert "error" in tools.rank_vendors("dj", combine_with=["venue"], guests=100, total_budget=-5)
    assert "error" in tools.rank_vendors("dj", combine_with=["venue", "hair", "makeup", "magnets"], total_budget=9000)
    assert "combinations" not in tools.rank_vendors("dj", combine_with=[])


def test_kosher_does_not_remove_every_dj():
    assert tools.rank_vendors("dj", "center", kosher="regular")["candidates_count"] == 7


def test_combinations_do_not_offer_the_vendor_that_is_already_signed():
    r = tools.rank_vendors("venue", "center", guests=250, style="modern", combine_with=["dj"], total_budget=60000)
    assert r["already_signed"][0]["signed_vendor"] == "VEN-003"           # modern, so it would be first
    assert "VEN-003" not in {v["vendor_id"] for c in r["combinations"] for v in c["vendors"]}


def test_for_model_drops_only_empty_and_app_only_fields():
    sent = tools.for_model(tools.rank_vendors("dj", "center", style="classic"))
    first = sent["top"][0]
    assert not tools.APP_ONLY_KEYS & set(sent) and "kosher" not in first and "max_guests" not in first
    assert first["vendor_id"] == "DJ-005" and first["low_confidence"] is False and first["total_price"] == 7800
