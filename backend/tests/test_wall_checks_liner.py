"""wall_checks liner split: a stud liner drawn tight against an exterior wall (a third wall-pen face a stud depth beyond
the wall's two faces) is booked as its own run; a wall with no third face, a thin middle line inside the wall, a short
equipment block and a wall between two liners are not split. Page points at 1/4" = 1'-0" (18 pt per foot, 1.5 pt/in)."""
import wall_checks as WC

FPP = 1 / 18.0
PENS = [{"width_pt": 1.08}, {"width_pt": 0.6}]


def _page(monkeypatch, segs):
    import linear_networks
    # a few long partitions in the wall pen so the sheet's wall pen reads 1.08
    walls = [(100, 1000 + 20 * k, 900, 1000 + 20 * k, 0) for k in range(2)] + [(100, 1006 + 20 * k, 900, 1006 + 20 * k, 0) for k in range(2)]
    pg = {"W": 2000.0, "H": 1400.0, "segs": segs + walls, "words": [], "pens": PENS}
    monkeypatch.setattr(linear_networks, "read_page", lambda path, page: pg)


def _ext(y, x0=100, x1=820):
    # exterior wall: faces at y and y + 9 pt (6")
    return [(x0, y, x1, y, 0), (x0, y + 9, x1, y + 9, 0)]


def test_liner_tight_against_the_wall_is_its_own_run(monkeypatch):
    liner = [(200, y + 9 + 6.4, 700, y + 9 + 6.4, 0) for y in [240]]          # 3-5/8" stud + board: 4.3"
    _page(monkeypatch, _ext(240) + liner)
    got = WC.liner_runs("x.pdf", 0, FPP, [{"verts": [[100, 246.5], [820, 246.5]], "thickness_in": 7.8}])
    assert len(got[0]) == 1
    p = got[0][0]
    assert abs(p["verts"][0][1] - (249 + 3.2)) < 0.5 and 4.0 <= p["thickness_in"] <= 4.6
    assert 190 <= p["verts"][0][0] <= 210 and 690 <= p["verts"][1][0] <= 710          # only where the liner is drawn


def test_band_over_wall_and_liner_splits_on_the_liner_side(monkeypatch):
    # 6" liner below the wall (A1.0 south wall): band centred between them
    _page(monkeypatch, _ext(709) + [(160, 699, 760, 699, 0)])
    got = WC.liner_runs("x.pdf", 0, FPP, [{"verts": [[100, 710], [820, 710]], "thickness_in": 8.4}])
    assert len(got[0]) == 1 and abs(got[0][0]["verts"][0][1] - 704) < 0.5 and 6.0 <= got[0][0]["thickness_in"] <= 7.0


def test_no_third_face_no_split_and_thin_middle_line_ignored(monkeypatch):
    _page(monkeypatch, _ext(240) + [(100, 244.5, 820, 244.5, 1)])            # a 0.6 pt sheathing line inside the wall
    got = WC.liner_runs("x.pdf", 0, FPP, [{"verts": [[100, 244.5], [820, 244.5]], "thickness_in": 6}])
    assert got == [[]]


def test_short_block_and_two_sided_liners_are_not_split(monkeypatch):
    block = [(300, 255.4, 390, 255.4, 0)]                                      # a 5 ft equipment block's face
    both = [(450, 233.6, 800, 233.6, 0), (450, 255.4, 800, 255.4, 0)]          # a liner on both sides: not read
    _page(monkeypatch, _ext(240) + block + both)
    got = WC.liner_runs("x.pdf", 0, FPP, [{"verts": [[100, 244.5], [820, 244.5]], "thickness_in": 6}])
    assert got == [[]]


def test_liner_items_off_by_default_and_appends_an_interior_run(monkeypatch):
    assert WC.LINER_ON is False
    import plan_models
    _page(monkeypatch, _ext(240) + [(200, 255.4, 700, 255.4, 0)])
    monkeypatch.setattr(plan_models, "cached", lambda pdir, kind: {"a.pdf#1": {"fpp": FPP}})
    items = [{"id": "w1", "sheet_id": "a.pdf#1", "kind": "linear", "model_kind": "exterior", "qty": {"lf": 40.0},
              "verts": [[100 / 2000, 244.5 / 1400], [820 / 2000, 244.5 / 1400]], "wall_band": {"thickness_in": 6}}]
    assert WC.liner_items("p", items) == 1
    ln = items[1]
    assert ln["id"] == "w1:ln0" and ln["liner_of"] == "w1" and ln["model_kind"] == "interior"
    assert 26 <= ln["qty"]["lf"] <= 29 and items[0]["qty"]["lf"] == 40.0


def test_split_liners_note_in_the_receipt(monkeypatch):
    from procedures import measure as M

    class R:
        project_id = "p"
        measure_notes = []

    def fake(pid, items):
        items.append({"id": "w1:ln0", "liner_of": "w1", "qty": {"lf": 29.5}})
        return 1
    monkeypatch.setattr(WC, "liner_items", fake)
    r = R()
    M._split_liners(r, [{"id": "w1", "qty": {"lf": 60}}])
    assert r.measure_notes and "1 stud liner run(s), 29.5 LF" in r.measure_notes[0]
    assert M._liner_default() is WC.LINER_ON
