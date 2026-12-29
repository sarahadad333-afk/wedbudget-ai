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


def test_combinations_table_shows_totals():
    html = app.render_rank_table(tools.rank_vendors("venue", "center", guests=250, kosher="regular", style="classic",
                                                    other_style="minimalist", combine_with=["catering", "dj"],
                                                    total_budget=105000))
    assert html.count("שילוב ") == 3 and "98,100" in html and "6,900" in html
    assert "אין ספק מתאים" in app.render_rank_table(tools.rank_vendors("dj", "south", combine_with=["magnets"]))


def test_table_keeps_the_scores_and_escapes_text():
    r = tools.rank_vendors("dj", "center")
    r["top"][0]["name"] = "<b>x</b>"
    html = app.render_rank_table(r)
    assert all(str(r["top"][0][k]) in html for k in ("price_score", "quality_score", "total_score"))
    assert "<b>x</b>" not in html and "&lt;b&gt;x" in html
    assert "<small>מרכז" not in html                              # the region is in the title
    assert "<small>מרכז" in app.render_rank_table(tools.rank_vendors("dj"))


def test_stray_foreign_letters_are_removed_from_the_answer():
    assert app.without_foreign_letters("מקום 7 מתוך דיג'\u10d4ייז") == "מקום 7 מתוך דיג'ייז"
    assert app.without_foreign_letters("צלם\u0430 ו\u4e2dאלבום") == "צלם ואלבום"
    clean = "💍 1. **די ג'יי** (`DJ-002`) – 7,200 ₪ | 4.8 ⭐️ ⚠️ ℹ️ שָׁלוֹם, café"
    assert app.without_foreign_letters(clean) == clean
    russian = "\u041f\u0440\u0438\u0432\u0435\u0442"               # an answer in another language is not emptied
    assert app.without_foreign_letters(russian) == russian


def test_chat_shows_the_cleaned_answer(monkeypatch):
    result = app.agent.AgentResult(answer="דיג'\u10d4ייז במרכז")
    monkeypatch.setattr(app.agent, "run_agent", lambda *a, **k: result)
    *_, last = app.respond("שאלה", [], [], app.DEFAULT_MODEL, 0.5, None, None, "", None, "", "", 0)
    assert last[0][-1]["content"] == "דיג'ייז במרכז"


def test_included_column_joins_package_and_extras_without_repeating():
    html = app.render_rank_table(tools.rank_vendors("dj", "center"))
    # DJ-002: its extras also list lighting and sound, which the package already has
    assert "5 שעות, הגברה, תאורה ומסך<small>ועוד: פלייליסט אישי, פגישת תכנון</small>" in html
    assert app._includes_cell({"package_desc": "4 שעות, הגברה", "includes": "הגברה"}) == "4 שעות, הגברה"


def test_chart_legend_is_above_the_bars():
    legend = app.render_budget_chart(tools.get_budget_status("dj")).layout.legend
    assert legend.y == 1 and legend.yanchor == "bottom"           # below, it hid the numbers of the axis


def test_chat_window_expands_and_shrinks_back():
    expanded, chat, button = app.toggle_chat(False)
    assert expanded is True and chat["height"] == "auto" and button["value"] == app.SHRINK_LABEL
    expanded, chat, button = app.toggle_chat(expanded)
    assert expanded is False and chat["height"] == app.CHAT_HEIGHT and button["value"] == app.EXPAND_LABEL
