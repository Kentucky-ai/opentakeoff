"""The anonymous estimate total is sent for a really-priced estimate, though the sample list is still the price source."""
import app_events
import main


def _sent(monkeypatch, stub_lines):
    calls = []
    monkeypatch.setattr(app_events, "estimate_total", lambda pid, total: calls.append(total))
    out = {"stub": True, "stub_lines": stub_lines, "currency": "USD", "totals": {"bid_total": 12000.0},
           "lines": [{"matched_by": "library"}]}
    main._priced_view("p1", out, None, True)
    return calls


def test_sent_when_no_line_uses_a_sample_price(monkeypatch):
    assert _sent(monkeypatch, 0) == [12000.0]


def test_not_sent_while_any_line_uses_a_sample_price(monkeypatch):
    assert _sent(monkeypatch, 1) == []
