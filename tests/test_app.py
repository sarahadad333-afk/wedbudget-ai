"""בדיקות לתצוגה: טבלת הדירוג והודעות על שגיאות בכלים."""
import app
import tools


def test_table_shows_full_data_and_a_note_for_partial_matches():
    html = app.render_rank_table(tools.rank_vendors("dj", "center", style="classic"))
    assert html.count("לא בדיוק מה שביקשתם") == 6            # 7 DJs in the center, one of them is classic
    assert "נפסל" not in html
    assert html.index("DJ-005") < html.index("DJ-002")


def test_quoted_vendor_appears_once():
    html = app.render_rank_table(tools.rank_vendors("dj", "center", style="classic", quote_vendor_name="רון לוי"))
    assert html.count("DJ-001") == 1 and html.count("📌") == 1


def test_error_is_shown_only_if_the_agent_did_not_recover():
    bad = {"tool": "rank_vendors", "result": {"error": "bad style"}}
    good = {"tool": "rank_vendors", "result": {"top": []}}
    assert app.tool_error_notes([bad, good]) == ""
    assert "rank_vendors" in app.tool_error_notes([good, bad])
