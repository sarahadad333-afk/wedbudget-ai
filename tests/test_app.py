"""בדיקות לתצוגה: טבלת הדירוג והודעות על שגיאות בכלים."""
from pathlib import Path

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


def test_venue_tables_show_the_real_capacity():
    ranked = tools.rank_vendors("venue", "south")
    html = app.render_rank_table(ranked)
    assert all(v["max_guests"] != 300 for v in ranked["top"])
    assert all(f"עד {v['max_guests']} אורחים" in html for v in ranked["top"]) and "עד 300 אורחים" not in html
    assert ranked["top"][0]["package_desc"] == "אולם וגן, עד 300 אורחים"      # what the model reads did not change

    combined = tools.rank_vendors("venue", "center", guests=250, combine_with=["catering", "dj"])
    venue = combined["combinations"][0]["vendors"][0]
    assert f"עד {venue['max_guests']} אורחים" in app.render_rank_table(combined)
    assert app._venue_capacity({"vendor_id": "DJ-001", "max_guests": 400}) == ""


def test_question_is_sent_only_when_the_agent_is_free():
    assert app.start_question("  שאלה ", False, None) == ("שאלה", "", True)
    for text, running, pending in (("שאלה", True, None), ("שאלה", False, {"tool": "x"}), ("  ", False, None)):
        question, box, still_running = app.start_question(text, running, pending)
        assert question == "" and "value" not in box and still_running is running       # the typed text stays


def _respond(question="שאלה"):
    return list(app.respond(question, [], [], app.DEFAULT_MODEL, 0.5, None, None, "", None, "", "", 0))


def test_refused_question_changes_nothing():
    assert _respond("") == [(app.gr.update(),) * 11]


def test_unexpected_error_is_shown_and_the_chat_is_free_again(monkeypatch):
    def crash(*args, **kwargs):
        raise TypeError("unhashable type: 'list'")

    monkeypatch.setattr(app.agent, "run_agent", crash)
    first, last = _respond()
    assert first[-1] is True and last[-1] is False                # running, and then not
    assert last[0][-1]["content"].startswith("⚠️ משהו השתבש") and "unhashable" not in str(last)


def test_new_chat_cancels_an_answer_in_progress():
    fns = app.demo.fns.values()
    answers = {f._id for f in fns if f.name == "respond"}
    clears = [f.targets for f in fns if f.name == "new_chat"]
    cancels = [f.targets for f in fns if f.cancels and answers <= set(f.cancels)]
    assert len(answers) == 1 + len(app.EXAMPLES)
    assert len(clears) == 3 and cancels == clears                 # two buttons and the chat's own 🗑
    assert app.new_chat()[-1] is False


def test_page_is_always_light():
    assert 'classList.remove("dark")' in app.LIGHT_ONLY_HEAD and "MutationObserver" in app.LIGHT_ONLY_HEAD
    source = Path(app.__file__).read_text(encoding="utf-8")
    assert "head=LIGHT_ONLY_HEAD" in source.split("__main__")[1]
