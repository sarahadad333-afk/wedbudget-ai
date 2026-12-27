"""בדיקות לתקציב נפרד לכל מבקר: אישור הוצאה אצל מבקר אחד לא משפיע על אחרים ולא על הנתונים המשותפים."""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

import agent
import app
import db
import tools

DJ_002 = {"tool": "record_expense_decision", "vendor_name": "מאיה ביטון",
          "args": {"category": "dj", "vendor_id": "DJ-002", "final_price": 7200}}


@pytest.fixture(autouse=True)
def fresh_visitors(monkeypatch):
    monkeypatch.setattr(db, "_visitors_root", None)


def _visitor(session_hash):
    return SimpleNamespace(session_hash=session_hash)


def _dj_spent(session_hash=None):
    if session_hash is None:
        return tools.get_budget_status("dj")["categories"][0]["spent"]
    with tools.visitor_data(session_hash):
        return tools.get_budget_status("dj")["categories"][0]["spent"]


def test_approval_affects_only_the_visitor_who_approved():
    chat = app.approve([], [], DJ_002, _visitor("sarah"))[0]
    assert "נרשם ✅" in chat[-1]["content"]
    assert _dj_spent("sarah") == 7200
    assert _dj_spent("talia") == 0
    assert _dj_spent() == 0                      # the shared data did not change either


def test_the_same_visitor_keeps_their_expenses_between_questions():
    app.approve([], [], DJ_002, _visitor("sarah"))
    app.approve([], [], {**DJ_002, "args": {**DJ_002["args"], "final_price": 100}}, _visitor("sarah"))
    assert _dj_spent("sarah") == 7300


def test_reject_writes_nothing():
    app.reject([], [], DJ_002, _visitor("sarah"))
    assert _dj_spent("sarah") == 0


def test_agent_reads_the_budget_of_the_visitor_who_asks(monkeypatch):
    seen = []

    def fake_run_agent(*args, **kwargs):
        seen.append(tools.get_budget_status("dj")["categories"][0]["spent"])
        return agent.AgentResult(answer="ok")

    monkeypatch.setattr(agent, "run_agent", fake_run_agent)
    app.approve([], [], DJ_002, _visitor("sarah"))
    for who in ("sarah", "talia"):
        list(app.respond("מה המצב?", [], [], "m", 0.5, None, None, "", None, "", "", 0, _visitor(who)))
    assert seen == [7200, 0]
    assert tools.data_dir() == tools.DATA_DIR    # nothing is left switched on after the request


def test_request_without_a_session_does_not_share_a_budget():
    app.approve([], [], DJ_002, _visitor(None))
    assert app.visitor_id(_visitor(None)) != app.visitor_id(_visitor(None))
    assert _dj_spent() == 0


def test_visitor_id_cannot_choose_a_path():
    folder = db.visitor_dir(tools.DATA_DIR, "../../etc/passwd")
    assert folder.parent == db.visitor_dir(tools.DATA_DIR, "sarah").parent


def test_visitors_at_the_same_time_do_not_mix():
    def work(i):
        who = f"visitor-{i % 8}"
        with tools.visitor_data(who):
            return tools.record_expense_decision("dj", vendor_id="DJ-002", final_price=100 + i % 8)

    with ThreadPoolExecutor(16) as pool:
        assert all("error" not in r for r in pool.map(work, range(8)))
        assert list(pool.map(lambda i: _dj_spent(f"visitor-{i}"), range(8))) == [100 + i for i in range(8)]
        folders = set(pool.map(lambda _: db.visitor_dir(tools.DATA_DIR, "same"), range(16)))   # built only once
    assert len(folders) == 1


def test_idle_visitors_are_deleted_and_active_ones_stay():
    old, active = db.visitor_dir(tools.DATA_DIR, "old"), db.visitor_dir(tools.DATA_DIR, "active")
    past = time.time() - db.VISITOR_IDLE_SECONDS - 60
    os.utime(old, (past, past))
    db.visitor_dir(tools.DATA_DIR, "new")
    assert not old.exists() and active.exists()
