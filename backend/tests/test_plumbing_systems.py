"""Plumbing piping by system + size, and its check (owner 2026-12-04, Pizza Hut Fox Lake P2.0)."""
from agent_core import review
from procedures import assign, measure
from procedures.trades.plumbing import PLUMBING_PIPING


def test_every_named_piping_system_has_a_condition_name():
    for abbr in ("SS", "V", "CW", "HW", "HWR", "HWC", "GAS", "CD"):
        assert measure.PIPE_SYSTEMS[abbr]
    assert PLUMBING_PIPING.params["pipe_systems"]


def test_a_run_is_booked_under_its_system_and_size_never_a_question():
    a = assign.assign(None, {"pipe_system": "VENT", "size": '2"'})
    assert a["status"] == "booked" and a["condition_label"] == '2" VENT' and a["model_class"]


def test_the_plumbing_check_covers_every_system_and_connection_tag():
    assert review.trade_of("plumbing water and gas takeoff") == "plumbing"
    body = review.CHECK["plumbing"]
    for w in ("VENT", "HWR", "GAS", "BFP", "WH-1/2", "RCP", "system + size"):
        assert w in body


def test_pipe_sizes_read_as_printed_lost_fraction_bars_restored():
    assert [measure.pipe_size(v) for v in ("pipe:2", "pipe:0.75", "pipe:12", "pipe:114", "unsized", "pipe:1.5")] == \
        ['2"', '3/4"', '1/2"', '1-1/4"', "", '1-1/2"']
    assert measure._pipe_system("HW") == "DOMESTIC HOT WATER" and measure._pipe_system("Domestic Hot Water")
    assert measure._pipe_system("C-951") == ""


def test_a_split_fixture_mark_is_not_a_legend_entry_or_a_run_label():
    import linear_networks as ln
    assert ln._legend_name("HWC 1") is None and ln._mark_tag("HWC-1") and ln._mark_tag("MV 1")
    assert not ln._mark_tag('2" V') and not ln._mark_tag("HWR - HOT WATER RETURN")
    assert ln._legend_name("HWR - HOT WATER RETURN") == "HWR"


def test_a_stacked_fraction_whose_bar_is_a_line_reads_as_the_fraction():
    import linear_networks as ln
    assert ln._join_fractions(["3", '4"CW']) == ['3/4"CW'] and ln._join_fractions(["1", '2"HW']) == ['1/2"HW']
    assert ln._join_fractions(["2", '1/2"']) == ['2 1/2"'] and ln._join_fractions(["3", '2"']) == ["3", '2"']
