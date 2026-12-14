"""estimate_summary's stub flag agrees with its stub_lines count on every path (Michael 2026-12-03, bug 9: stub:true
beside stub_lines 0). stub means a line carries a sample rate; a price source that is the sample book with no line at
a sample rate says so apart."""
import agent_tools

PRICED = {"lines": [{"id": "l1", "item": "Fictional LVT", "role": "material", "matched_by": "book", "extended": None}],
          "totals": {}, "stub": True, "stub_lines": 0, "source": "stub", "rev": 1}


def test_line_pages_and_the_summary_agree_with_stub_lines():
    page = agent_tools._view_priced_summary(PRICED, {"line_limit": 1})
    assert page["stub"] is False and page["stub_lines"] == 0 and page["price_source_is_sample"] is True
    summary = agent_tools._view_priced_summary(PRICED, {})
    assert summary["stub"] is False and summary["stub_lines"] == 0


def test_a_sample_rate_line_is_stub_on_both_paths():
    data = {**PRICED, "stub_lines": 1, "lines": [{**PRICED["lines"][0], "matched_by": "stub", "extended": 1.0}]}
    assert agent_tools._view_priced_summary(data, {"line_limit": 1})["stub"] is True
    out = agent_tools._view_priced_summary(data, {})
    assert out["stub"] is True and out["stub_lines"] == 1
