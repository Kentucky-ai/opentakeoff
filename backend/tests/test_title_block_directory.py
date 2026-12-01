"""The cover's project directory and project data, read whole (title_block.directory)."""
import title_block


def line(text, x, y):
    return {"text": text, "bbox": [x, y, x + 0.1, y + 0.01]}


def test_each_role_gets_the_block_under_it_and_a_sheet_index_is_not_a_firm(monkeypatch):
    lines = [line("CIVIL______", 0.70, 0.10), line("RIVER ENGINEERS", 0.70, 0.112), line("12 MAIN ST", 0.70, 0.124),
             line("STRUCTURAL___", 0.70, 0.14), line("BEAM & CO.", 0.70, 0.152), line("PAT LEE", 0.70, 0.164),
             line("SQUARE FOOTAGE: 9,000 SF", 0.05, 0.10), line("OCCUPANCY: B", 0.05, 0.112),
             line("STRUCTURAL", 0.40, 0.50), line("S1.0", 0.40, 0.512), line("S2.0", 0.40, 0.524)]
    monkeypatch.setattr(title_block, "_lines", lambda source, sheet: lines)
    out = title_block.directory(None, ["a.pdf#1"])
    assert [(r["role"], r["lines"]) for r in out["directory"]] == [
        ("CIVIL", ["RIVER ENGINEERS", "12 MAIN ST"]), ("STRUCTURAL", ["BEAM & CO.", "PAT LEE"])]
    assert [(d["label"], d["value"]) for d in out["project_data"]] == [("SQUARE FOOTAGE", "9,000 SF"), ("OCCUPANCY", "B")]


def test_a_one_letter_street_is_a_street():
    assert title_block._address(["ADDRESS: 3410 K STREET BAKER CITY, OR 97814"]) == "3410 K STREET BAKER CITY, OR 97814"
    assert title_block._address(["SEE NOTE 4 ST"]) is None


def test_a_sheet_text_hit_carries_the_text_printed_with_it():
    import pdf_fixtures as fitz
    from sheet_image import _block_text
    blocks = [(946, 1531, 955, 1621, "MAIN OPERATIONS\n"), (961, 1567, 970, 1587, "ACT\n"),
              (976, 1540, 985, 1600, "10'-0\" A.F.F.\n"), (1400, 300, 1500, 310, "FAR AWAY NOTE\n")]
    assert _block_text(blocks, fitz.Rect(946, 1531, 955, 1621)) == "MAIN OPERATIONS / ACT / 10'-0\" A.F.F."


def test_a_matched_line_carries_the_lines_printed_with_it():
    import main
    match = {"text": "MAIN OPERATIONS", "bbox": [0.374, 0.546, 0.409, 0.552]}
    page = [dict(match), {"text": "ACT", "bbox": [0.38, 0.553, 0.39, 0.558]},
            {"text": "10'-0\" A.F.F.", "bbox": [0.375, 0.559, 0.40, 0.564]}, {"text": "FAR NOTE", "bbox": [0.8, 0.1, 0.9, 0.11]}]
    main._with_near_lines([match], page)
    assert match["near"] == "ACT / 10'-0\" A.F.F."


# ── title blocks with no "ARCHITECT:" / "DATE:" / "PROJECT ADDRESS:" label (proposal parity 2026-11-05: Fill from the
# plans wrote nothing on real covers that state all three). Every name, address and number here is fictional.
def _read(monkeypatch, lines):
    monkeypatch.setattr(title_block, "_lines", lambda source, sheet: lines)
    return title_block.read(None, ["set.pdf#1"])


def test_a_side_title_block_gives_the_jobsite_architect_and_set_date(monkeypatch):
    lines = [
        # the architect's office (a phone under it) and the client's office
        line("10 Sample Way", 0.95, 0.060), line("Springfield, Indiana 46000", 0.94, 0.072), line("317.555.0100", 0.96, 0.084),
        line("50 Example Rd.", 0.94, 0.160), line("Suite 2", 0.96, 0.172), line("Springfield, Indiana 46000", 0.94, 0.184),
        line("317.555.0199", 0.96, 0.196),
        # the project block: name and jobsite, no phone
        line("SAMPLE LOFTS", 0.95, 0.417), line("400 E. EXAMPLE STREET", 0.93, 0.520), line("RIVERTON, IN 46999", 0.93, 0.532),
        line("PERMIT SET", 0.958, 0.817), line("SEPTEMBER 18, 2026", 0.933, 0.840),
        # the design team row along the bottom
        line("ARCHITECTURAL/ INTERIORS:", 0.313, 0.884), line("MEP ENGINEER:", 0.40, 0.884),
        line("SAMPLE ARCHITECTURE & PLANNING", 0.312, 0.941), line("P: 317.555.0100", 0.312, 0.962),
        {"text": "Information Contact", "bbox": [0.312, 0.90, 0.315, 0.94]},     # rotated text is never a name
    ]
    got = _read(monkeypatch, lines)
    assert got["address"] == {"value": "400 E. EXAMPLE STREET, RIVERTON, IN 46999", "sheet": "set.pdf#1",
                              "line": "cover sheet project block", "strong": True}
    assert got["architect"]["value"] == "SAMPLE ARCHITECTURE & PLANNING" and got["architect"]["strong"]
    assert got["plan_date"]["value"] == "SEPTEMBER 18, 2026" and got["plan_date"]["strong"]


def test_a_design_team_list_prints_the_firm_over_its_role(monkeypatch):
    lines = [line("SAMPLE DESIGN, INC.", 0.068, 0.515), line("Architect", 0.068, 0.527),
             line("12 Main Street, Suite 100, Lexington, KY 40000", 0.068, 0.537), line("O 859.555.0123", 0.068, 0.548),
             line("1 EXAMPLE ORCHARD ROAD SUITE SUITE 7", 0.36, 0.432), line("SAMPLETOWN, KENTUCKY", 0.40, 0.444),
             line("Issue Date:", 0.949, 0.742), line("AUGUST 2026", 0.947, 0.752)]
    got = _read(monkeypatch, lines)
    assert got["architect"]["value"] == "SAMPLE DESIGN, INC."               # never the phone under it
    assert got["address"]["value"] == "1 EXAMPLE ORCHARD ROAD SUITE 7, SAMPLETOWN, KENTUCKY" and got["address"]["strong"]
    assert got["plan_date"]["value"] == "AUGUST 2026"


def test_two_unlabeled_jobsite_addresses_stay_a_candidate(monkeypatch):
    lines = [line("1 FIRST STREET", 0.5, 0.40), line("TOWN, OH 45000", 0.5, 0.41),
             line("2 SECOND AVENUE", 0.2, 0.70), line("CITY, OH 45001", 0.2, 0.71)]
    assert _read(monkeypatch, lines)["address"]["strong"] is False
