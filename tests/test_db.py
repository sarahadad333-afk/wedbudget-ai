"""
בדיקות לבסיס הנתונים: אילוצים, חיבור קריאה בלבד, ומקרי קצה בכלים.
הערכים הצפויים חושבו ביד מהנתונים (ראו ההערות), לא הועתקו מהפלט של הקוד.
"""
import math
import sqlite3

import pytest

import db
import tools


def test_database_is_built_from_seed_files(fresh_data):
    assert not (fresh_data / "wedbudget.db").exists()
    assert len(tools.all_vendors()) == 475          # same as the seed CSV (25 categories x 19 vendors)
    assert (fresh_data / "wedbudget.db").exists()


def test_read_connection_cannot_write(fresh_data):
    con = db.connect_readonly(fresh_data)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        con.execute("DELETE FROM expenses")
    con.close()
    assert len(tools._select("SELECT * FROM expenses")) == 6


def _vendor_row(price=100, region="'center'", reviews="1,1", rating=4.5, style="'modern'", kosher="'not_relevant'",
                guests="NULL", deposit=20, cancel="'flexible'") -> str:
    return (f"INSERT INTO vendors VALUES ('DJ-900','x','dj',{region},{price},'fixed',{reviews},'',{rating},3,"
            f"{style},{kosher},{guests},{deposit},{cancel},'','')")


def test_a_good_vendor_row_is_accepted(fresh_data):
    con = db.connect_write(fresh_data)
    con.execute(_vendor_row())
    con.close()


@pytest.mark.parametrize("sql", [
    "INSERT INTO expenses (expense_id, category, vendor_id, amount, date, status) VALUES ('EXP-900','dj','DJ-002',-100,'2026-12-01','signed')",      # negative amount
    "INSERT INTO expenses (expense_id, category, vendor_id, amount, date, status) VALUES ('EXP-900','dj','NO-SUCH',100,'2026-12-01','signed')",      # unknown vendor
    "INSERT INTO expenses (expense_id, category, vendor_id, amount, date, status) VALUES ('EXP-900','dj','DJ-002',100,'2026-12-01','maybe')",        # unknown status
    "INSERT INTO expenses (expense_id, category, vendor_id, amount, date, status) VALUES ('EXP-001','dj','DJ-002',100,'2026-12-01','signed')",       # duplicate id
    "INSERT INTO expenses (expense_id, category, amount, date, status) VALUES ('EXP-900','dj',100,'2026-12-01','signed')",   # no vendor at all
    "INSERT INTO expenses (expense_id, category, vendor_id, external_vendor, amount, date, status) "
    "VALUES ('EXP-900','dj','DJ-002','DJ דני',100,'2026-12-01','signed')",                         # both kinds of vendor
    "INSERT INTO expenses (expense_id, category, external_vendor, amount, date, status) "
    "VALUES ('EXP-900','dj','   ',100,'2026-12-01','signed')",                                     # blank name
    _vendor_row(price=0),                                   # price 0
    _vendor_row(region="'mars'"),                           # unknown region
    _vendor_row(reviews="3,5"),                             # positive > total
    _vendor_row(rating=6),                                  # more than 5 stars
    _vendor_row(rating=0.5),                                # less than 1 star
    _vendor_row(style="'gothic'"),                          # unknown style
    _vendor_row(kosher="'maybe'"),                          # unknown kosher level
    _vendor_row(guests=0),                                  # capacity 0
    _vendor_row(deposit=120),                               # deposit over 100%
    _vendor_row(cancel="'never'"),                          # unknown cancellation policy
])
def test_constraints_reject_bad_rows(fresh_data, sql):
    con = db.connect_write(fresh_data)
    with pytest.raises(sqlite3.IntegrityError):
        con.execute(sql)
    con.close()


def test_rank_score_matches_hand_calculation():
    # DJ center, weights 0.5/0.5. Cheapest candidate in the center is DJ-004 (3,900).
    # DJ-002: price 7,200, 196 positive of 210 reviews.
    p, n, z = 196 / 210, 210, 1.96
    wilson_low = (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / (1 + z * z / n)
    expected = 0.5 * 3900 / 7200 + 0.5 * wilson_low      # = 0.716
    r = tools.rank_vendors("dj", "center")
    dj002 = next(v for v in r["top"] if v["vendor_id"] == "DJ-002")
    assert dj002["price_score"] == 0.542                   # 3,900 / 7,200
    assert dj002["total_score"] == pytest.approx(expected, abs=0.001)


def test_budget_impact_hand_values():
    # DJ: planned 8,000, nothing spent. A quote of 9,500 -> remaining -1,500, overrun 18.75% -> 18.8
    r = tools.calculate_budget_impact("dj", 9500)
    assert (r["remaining_after"], r["overrun_amount"], r["overrun_pct_of_planned"]) == (-1500, 1500, 18.8)
    # exactly the remaining budget: not over budget, nothing left
    r = tools.calculate_budget_impact("dj", 8000)
    assert r["over_budget_after"] is False and r["remaining_after"] == 0


@pytest.mark.parametrize("bad", [0, -1, "abc", None, float("nan")])
def test_bad_prices_return_error(bad):
    assert "error" in tools.calculate_budget_impact("dj", bad)
    assert "error" in tools.record_expense_decision("dj", "DJ-002", bad)
    assert "error" in tools.rank_vendors("dj", max_price=bad) or bad in (None, 0)   # 0 = no price limit


def test_bad_weights_return_error():
    assert "error" in tools.rank_vendors("dj", w_price=0, w_quality=0)
    assert "error" in tools.rank_vendors("dj", w_price=-1, w_quality=1)


def test_record_rejects_vendor_from_other_category(fresh_data):
    out = tools.record_expense_decision("dj", "PHO-001", 5000)
    assert "error" in out
    assert len(tools._select("SELECT * FROM expenses")) == 6        # nothing was written


def test_record_gets_next_id_and_status(fresh_data):
    out = tools.record_expense_decision("dj", "DJ-002", 7200)
    assert out["expense"]["expense_id"] == "EXP-007" and out["expense"]["status"] == "approved_by_user"


def test_outside_vendor_is_recorded_without_vendor_id(fresh_data):
    out = tools.record_expense_decision("dj", final_price=5200, vendor_name="  DJ   דני ")
    assert out["recorded"] is True and out["external"] is True
    row = tools._select("SELECT * FROM expenses WHERE expense_id = ?", (out["expense"]["expense_id"],))[0]
    assert row["vendor_id"] is None and row["external_vendor"] == "DJ דני" and row["amount"] == 5200


def test_outside_vendor_name_that_is_in_the_data_must_use_its_id(fresh_data):
    name = tools.get_vendor("DJ-002")["name"]
    out = tools.record_expense_decision("dj", final_price=7200, vendor_name=name)
    assert "error" in out and "DJ-002" in out["error"]
    assert "error" in tools.record_expense_decision("dj", final_price=5200)                    # no vendor at all
    assert "error" in tools.record_expense_decision("dj", final_price=5200, vendor_name="x" * 61)
    assert len(tools._select("SELECT * FROM expenses")) == 6                                   # nothing written


def test_database_from_an_older_version_is_rebuilt(fresh_data):
    path = db.build(fresh_data)
    con = sqlite3.connect(path)
    con.execute("PRAGMA user_version = 1")
    con.close()
    db.build(fresh_data)
    assert db._version(path) == db.SCHEMA_VERSION
    assert "external_vendor" in {r["name"] for r in tools._select("PRAGMA table_info(expenses)")}
