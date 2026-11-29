"""S3.6 (27 Nov 2026): the session plan says why no levels were mapped, never an unexplained empty list."""
from macro_board import session_plan as sp


def test_no_instruments_carries_a_reason(monkeypatch):
    monkeypatch.setattr(sp, "current_market", lambda payload, focus: {"status": "UNAVAILABLE", "rows": {}, "segment": "CLOSED"})
    status = sp.instruments_status({}, sp.current_market({}, ["SPY"]), ["SPY", "QQQ"])
    assert status["status"] == "NONE_MAPPED"
    assert "UNAVAILABLE" in status["reason"] and "live quotes" in status["reason"]


def test_mapped_instruments_report_their_count():
    status = sp.instruments_status({"SPY": {}}, {"status": "HISTORICAL", "rows": {}}, ["SPY", "QQQ"])
    assert status == {"status": "MAPPED", "mapped": 1, "focus": 2, "reason": None}
