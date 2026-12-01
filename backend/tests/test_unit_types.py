"""Unit types and their instances — the repetitive-building problem (2026-08-03).

Everett Station parsed twice and gave 185 rooms one run and 18 the next. Both runs answered the
prompt honestly: an apartment project draws ONE of each unit and stamps it forty times, so
"Two Bed Unit (typical — Living/Kitchen/Bdrm/Bath/Closets)" is a fair reading. The swing made the
model useless for counts, and the 18-room run left the 2nd floor out entirely.

Two things had to be separated:
  · a "typical unit" row is NOT a room — no number, an area covering the whole unit, several
    finishes at once. Stored in `rooms` it pollutes the roster and double-counts area.
  · when the documents state the instances ("A101-A105 / A201-A205"), the roster is DERIVABLE
    from the one exemplar unit the extraction did enumerate. No second model call, no guess.

And when the instances are not stated, nothing is invented — the gap is named instead.
"""
import pytest

from modules.estimator_guide import unit_types as U


# ── the instance spec ────────────────────────────────────────────────────────

@pytest.mark.parametrize("spec,expect", [
    ("A101-A105 / A201-A205", ["A101", "A102", "A103", "A104", "A105",
                               "A201", "A202", "A203", "A204", "A205"]),
    ("A106 / A108 / A206 / A208", ["A106", "A108", "A206", "A208"]),
    ("A107 / A207", ["A107", "A207"]),
    ("A101–A104", ["A101", "A102", "A103", "A104"]),        # en dash
    ("101 to 105", ["101", "102", "103", "104", "105"]),
    ("B101 thru B103", ["B101", "B102", "B103"]),
    ("A101, A103 and A105", ["A101", "A103", "A105"]),
    ("Two Bed Unit", []),                                    # prose names no instances
    ("", []),
])
def test_instance_specs_parse(spec, expect):
    assert U.parse_instances(spec) == expect


@pytest.mark.parametrize("spec", [
    "A101-B105",        # ranges must not cross buildings
    "A105-A101",        # backwards
    "A101-A999",        # 899 units from one hyphen — refuse rather than invent
])
def test_untrustworthy_ranges_are_refused(spec):
    assert U.parse_instances(spec) == []


def test_unit_and_suffix_split():
    assert U.unit_of("A101G") == "A101" and U.suffix_of("A101G") == "G"
    assert U.unit_of("101") == "101" and U.suffix_of("101") == ""
    assert U.unit_of("B208N") == "B208" and U.suffix_of("B208N") == "N"
    assert U.unit_of("Two Bed Unit") == ""


# ── classifying a row ────────────────────────────────────────────────────────

@pytest.mark.parametrize("row", [
    {"number": "Two Bed Unit", "name": "Two Bed Unit (typical - Living/Kitchen/Bdrm/Bath)"},
    {"number": "A101-A105 / A201-A205", "name": "ONE BED UNIT TYPE (representative units)"},
    {"room_number": "A101", "name": "One Bed Unit, typical"},
])
def test_type_rows_are_recognised(row):
    assert U.is_type_row(row) is True


@pytest.mark.parametrize("row", [
    {"room_number": "A101G", "name": "BATH"},
    {"room_number": "101", "name": "LOBBY"},
    {"room_number": "B208N", "name": "BATH"},
    {"number": "2-114A", "name": "CORRIDOR"},
])
def test_real_rooms_are_not_mistaken_for_types(row):
    assert U.is_type_row(row) is False


# ── expansion ────────────────────────────────────────────────────────────────

def _unit(prefix, spaces):
    return [{"room_number": f"{prefix}{s}", "name": n, "finish_tags": [t]} for s, n, t in spaces]

_ONE_BED = [("A", "KITCHEN", "LVT"), ("B", "LIVING", "LVT"), ("G", "BATH", "SHEET VINYL"),
            ("H", "BDRM", "CARPET")]


def test_a_typical_row_is_kept_out_of_the_roster():
    """The 18-room Everett shape: prose type rows, no instances. The roster must lose them, and
    the unit count must be reported as unknown rather than assumed."""
    rows = _unit("A101", _ONE_BED) + [
        {"number": "Two Bed Unit", "name": "Two Bed Unit (typical - Living/Kitchen/Bdrm/Bath)",
         "area_sf": 950},
    ]
    r = U.expand(rows)
    assert len(r["rooms"]) == 4, "the typical row is not a room"
    assert all(U.unit_of(x["room_number"]) == "A101" for x in r["rooms"])
    assert r["expanded"] == 0
    assert len(r["unit_types"]) == 1 and r["unit_types"][0]["instances"] == []
    assert any("unit count is unknown" in n for n in r["notes"])
    # its area never reaches the roster, so nothing can double-count it
    assert not any(x.get("area_sf") for x in r["rooms"])


def test_stated_instances_derive_the_roster_from_the_exemplar():
    """The 185-room Everett shape: the instance list was there all along and was ignored, which
    is why that model had no 2nd floor at all."""
    rows = _unit("A101", _ONE_BED) + [
        {"number": "A101-A103 / A201-A203", "name": "ONE BED UNIT TYPE (representative units)"},
    ]
    r = U.expand(rows)
    nums = sorted(x["room_number"] for x in r["rooms"])
    assert len(r["unit_types"][0]["instances"]) == 6
    # A101 was already enumerated and must not be duplicated; the other five are derived
    assert r["expanded"] == 5 * 4
    assert len({U.unit_of(n) for n in nums}) == 6
    assert "A203G" in nums and "A201H" in nums, "the 2nd floor is in the roster now"
    assert sum(1 for n in nums if n == "A101G") == 1, "no duplicate of the exemplar's rooms"
    # finishes travel, so the derived rooms carry real scope
    bath = next(x for x in r["rooms"] if x["room_number"] == "A202G")
    assert bath["name"] == "BATH" and bath["finish_tags"] == ["SHEET VINYL"]
    assert bath["derived_from"] == "A101G", "provenance, so a derived room is never mistaken for traced"
    # measured figures are NOT cloned — an area copied 40 times is a fabricated quantity
    assert "area_sf" not in bath


def test_a_borrowed_exemplar_says_so():
    """Cloning a one-bed exemplar onto three-bed instances gets the unit COUNT right and the room
    set wrong (one bath where the plans show two). The count is documented; the rooms are an
    assumption, and it has to be stated."""
    rows = _unit("A101", _ONE_BED) + [
        {"number": "A106 / A108", "name": "THREE BED UNIT TYPE (representative units)"},
    ]
    r = U.expand(rows)
    t = r["unit_types"][0]
    assert t["exemplar"] == "A101" and t["expanded"] == 8
    assert any("took its room set from unit A101" in n for n in r["notes"])
    assert any("Verify the room count per unit" in n for n in r["notes"])


def test_a_cross_building_exemplar_is_flagged_as_such():
    rows = _unit("A101", _ONE_BED) + [
        {"number": "B101-B102", "name": "ONE BED UNIT TYPE (representative units)"},
    ]
    r = U.expand(rows)
    assert r["unit_types"][0].get("exemplar_borrowed") is True
    assert any("in building B" in n for n in r["notes"])
    assert {U.unit_of(x["room_number"]) for x in r["rooms"]} == {"A101", "B101", "B102"}


def test_a_same_building_exemplar_is_preferred_over_a_richer_other_building_one():
    rows = (_unit("A101", _ONE_BED + [("I", "CLO", "CARPET"), ("J", "LIN", "LVT")])
            + _unit("B101", _ONE_BED)
            + [{"number": "B102-B103", "name": "ONE BED UNIT TYPE (representative units)"}])
    r = U.expand(rows)
    t = r["unit_types"][0]
    assert t["exemplar"] == "B101", "same building beats a richer exemplar elsewhere"
    assert not t.get("exemplar_borrowed")
    assert t["expanded"] == 2 * 4


def test_instances_already_enumerated_are_never_duplicated():
    rows = _unit("A101", _ONE_BED) + _unit("A102", _ONE_BED) + [
        {"number": "A101-A103", "name": "ONE BED UNIT TYPE (representative units)"},
    ]
    r = U.expand(rows)
    nums = [x["room_number"] for x in r["rooms"]]
    assert len(nums) == len(set(nums)), "no duplicates"
    assert r["expanded"] == 4, "only A103 was missing"


def test_a_type_with_instances_but_nothing_to_clone_reports_it():
    rows = [{"number": "A101-A105", "name": "ONE BED UNIT TYPE (representative units)"}]
    r = U.expand(rows)
    assert r["rooms"] == [] and r["expanded"] == 0
    assert any("no unit was enumerated to clone from" in n for n in r["notes"])


def test_no_rows_is_not_an_error():
    r = U.expand([])
    assert r == {"rooms": [], "unit_types": [], "expanded": 0, "notes": []}
    assert U.expand(None)["rooms"] == []


def test_a_project_with_no_type_rows_is_untouched():
    """The common case — a plain building whose rooms are all enumerated — must pass through
    byte-for-byte, or this feature would perturb every non-repetitive project."""
    rows = _unit("101", [("A", "LOBBY", "LVT"), ("B", "OFFICE", "CARPET")])
    r = U.expand(rows)
    assert r["rooms"] == rows and r["unit_types"] == [] and r["notes"] == []


# ── persistence: the table survives assemble() ───────────────────────────────

def test_assemble_persists_unit_types_and_room_provenance():
    """The takeoff side reads the STATED instance count as a condition multiplier (measure the
    exemplar once, ×N) — so the table must land on the model, not evaporate into notes, and a
    cloned room must say which exemplar room it came from."""
    from modules.estimator_guide import pipeline as P
    raw = {"rooms": _unit("A101", _ONE_BED) + [
        {"number": "A101-A103", "name": "ONE BED UNIT TYPE (representative units)"},
    ]}
    m = P.assemble(raw, "p", "P", [{"name": "a.pdf", "kind": "plan", "sha256": "x"}])
    assert len(m.unit_types) == 1
    t = m.unit_types[0]
    assert t.instances == ["A101", "A102", "A103"] and t.exemplar == "A101"
    assert t.member_count == 4 and t.expanded == 8 and not t.exemplar_borrowed
    clones = [r for r in m.rooms if r.derived_from]
    assert len(clones) == 8
    assert all(c.unit_type == t.name for c in clones)
    assert {c.number for c in clones if c.derived_from == "A101G"} == {"A102G", "A103G"}
    enumerated = [r for r in m.rooms if not r.derived_from]
    assert all(r.unit_type == "" for r in enumerated)


def test_assemble_without_type_rows_has_no_unit_types():
    from modules.estimator_guide import pipeline as P
    raw = {"rooms": [{"room_number": "101", "name": "LOBBY", "finish_tags": ["LVT-1"]}]}
    m = P.assemble(raw, "p", "P", [{"name": "a.pdf", "kind": "plan", "sha256": "x"}])
    assert m.unit_types == []
