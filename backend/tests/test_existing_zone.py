"""Finds in a plan's existing (E) area are not new work (live 2026-12-01, Baker County EOC A101)."""
import existing_zone


def test_finds_nearer_an_existing_label_than_any_new_room_are_left_out(monkeypatch):
    # page 1000 x 1000 pt: new rooms on the left, "(E) DISPATCH" on the right
    monkeypatch.setattr(existing_zone, "_labels", lambda source, page: ([(800.0, 500.0)], (1000.0, 1000.0)))
    monkeypatch.setattr(existing_zone, "_rooms", lambda pid, key, size: [(200.0, 500.0), (500.0, 500.0)])
    monkeypatch.setattr("page_tools.parse_key", lambda key: ("A.pdf", 1))
    got = existing_zone.flags("p", "A.pdf#1", [[0.82, 0.5], [0.66, 0.5], [0.3, 0.5]])
    # deep in the existing area: out; on the boundary (0.66: 140 pt from (E), 160 from a new room): kept; new: kept
    assert got == [True, False, False]


def test_a_sheet_with_no_existing_label_is_untouched(monkeypatch):
    monkeypatch.setattr(existing_zone, "_labels", lambda source, page: ([], (1000.0, 1000.0)))
    monkeypatch.setattr("page_tools.parse_key", lambda key: ("A.pdf", 1))
    assert existing_zone.flags("p", "A.pdf#1", [[0.9, 0.9], [0.1, 0.1]]) == [False, False]


def test_existing_labels_are_recognised():
    for t in ("(E) DISPATCH", "(E)OFFICE", "EXISTING TRAINING", "(EXISTING) LOBBY", "EXIST. STORAGE"):
        assert existing_zone._EXISTING.match(t), t
    for t in ("EXISTING", "EXIT", "E101", "ELEC"):
        assert not existing_zone._EXISTING.match(t), t


def test_existing_labels_are_placed_on_the_page_as_drawn_on_a_turned_sheet(tmp_path):
    """Baker County EOC A100 is a /Rotate 90 sheet: the text's place is in the unrotated frame and the finds are on the
    page as drawn, so the label is turned onto it (triage 2026-12-02)."""
    import pypdf
    from reportlab.pdfgen import canvas
    src = tmp_path / "a.pdf"
    c = canvas.Canvas(str(src), pagesize=(400, 600))           # unrotated: portrait 400 x 600
    c.drawString(50, 500, "(E) OFFICE")                          # near the top left of the unrotated page
    c.save()
    r = pypdf.PdfReader(str(src))
    w = pypdf.PdfWriter()
    for p in r.pages:
        p.rotate(90)
        w.add_page(p)
    turned = tmp_path / "b.pdf"
    with open(turned, "wb") as f:
        w.write(f)
    (labels, size) = existing_zone._labels(turned, 1)
    assert size == (600.0, 400.0) and len(labels) == 1
    x, y = labels[0]
    # unrotated (about 80, 100 from the top) -> drawn: x = 600 - 100 = 500, y = 80
    assert 470 < x < 520 and 50 < y < 130, labels
    (flat, size0) = existing_zone._labels(src, 1)
    assert size0 == (400.0, 600.0) and 60 < flat[0][0] < 130 and 90 < flat[0][1] < 110
