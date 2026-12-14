"""Electrical branch wiring by circuit (owner 2026-12-04, Pizza Hut Fox Lake E2.0)."""
from procedures import circuits as C


def test_circuit_tags_are_circuits_and_equipment_tags_are_not():
    marks = {"EF-2"}
    assert C.circuit_of("A-12") == "A-12" and C.circuit_of("B-26/28") == "B-26/28"
    assert C.circuit_of("C-951") is None and C.circuit_of("U-904") is None        # three digits: equipment
    assert C.circuit_of("EF-2", lambda t: t in marks) is None                     # a scheduled mark
    assert C.norm_spec('2#12, 1#12G; 3/4"C') == '2#12, 1#12G; 3/4"C'


def test_one_home_run_per_circuit_under_its_callout_schedule_rows_skipped():
    lines = [("A-12", [.50, .30, .52, .31]), ("A-12", [.60, .30, .62, .31]), ("C-951", [.4, .4, .42, .41]),
             ('2#10, 1#10G; 3/4"C', [.70, .50, .74, .51]), ("B-32/34", [.70, .52, .72, .53]),
             # an equipment connection schedule: three callouts in one column, a circuit in each row
             ("B-8", [.10, .80, .12, .81]), ('2#12, 1#12G; 3/4"C', [.2, .80, .25, .81]),
             ('3#12, 1#12G; 3/4"C', [.2, .82, .25, .83]), ('2#12, 1#12G; 3/4"C', [.2, .84, .25, .85])]
    co = C.wiring_callouts(lines)
    got = {h["circuit"]: h["spec"] for h in C.homeruns(lines, None, co)}
    assert got == {"A-12": '2#12, 1#12G; 3/4"C', "B-32/34": '2#10, 1#10G; 3/4"C'}
