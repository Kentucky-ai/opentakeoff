"""Flooring-only scope: a flooring contractor bids flooring, so paint and the other
trades' rows must never reach the takeoff. One rule in modules/estimator_guide/trade.py;
these tests pin every surface that used to leak another trade's rows at the estimator:

- crossref graded paint "scheduled_not_scoped" — the SAME amber "Not in takeoff"
  bucket as genuinely missed flooring, with an add-as-condition affordance;
- reconciliation raised a real high RFI asking the architect to confirm scope the
  contractor deliberately excludes;
- the zero-scope-items TOTAL rescue minted scope for any room-placed tag whose
  exclusion lived in its TEXT (prefix-excluded tags were already filtered);
- nothing stated the deduction: the bid carried no by-others exclusion lines.
"""
from modules.estimator_guide import pipeline as P
from modules.estimator_guide import trade
from modules.estimator_guide.engines import crossref, verification
from modules.estimator_guide.model import (
    RFI, FinishScheduleRow, FlooringType, RFIPriority, Room, ScopeItem, WorksheetModel,
)

_PDFS = [{"name": "a.pdf", "kind": "plan", "sha256": "x"}]


def _fs(tag, desc="", **kw):
    return FinishScheduleRow(id=f"FS-{tag}", tag=tag, description=desc, **kw)


def _model(schedule=(), scope=(), rooms=()):
    m = WorksheetModel(project_id="p")
    m.finish_schedule = list(schedule)
    m.scope_items = list(scope)
    m.rooms = list(rooms)
    return m


# ── the vocabulary itself ─────────────────────────────────────────────────────

def test_pipeline_reexport_is_the_same_rule():
    """pipeline._is_excluded / EXCLUDED_* are re-exports of trade.py — one rule, one
    file. If these fork, every surface disagrees about whose trade a row is."""
    assert P._is_excluded is trade.is_excluded
    assert set(P.EXCLUDED_KEYWORDS) == set(trade.EXCLUDED_KEYWORDS)
    assert P.EXCLUDED_TAG_PREFIXES is trade.EXCLUDED_TAG_PREFIXES
    # every trade group survived the flat-tuple → per-trade-dict restructure
    for sentinel in ("paint", "ceiling grid", "wallcovering", "frp", "drywall",
                     "decking", "corner guard", "casework", "hollow metal",
                     "roller shade", "markerboard", "toilet partition"):
        assert sentinel in trade.EXCLUDED_KEYWORDS, sentinel


def test_wall_base_is_ours():
    """The WB/wall-base vs WC/wall-cladding collision, pinned: ALL wall base is
    Division 9 scope; wall covering / panels are not. "wall cladding" must never
    substring-catch "wall base"."""
    for tag, desc in (("WB-1", 'Rubber Wall Base 4"'), ("RB-1", "Vinyl Wall Base"),
                      ("SIL-B", "Cove Base"), ("TB-1", "Tile Base w/ corners")):
        assert trade.row_scope(_fs(tag, desc)) == trade.SCOPE_FLOORING, tag
    assert trade.row_scope(_fs("WC-1", "Vinyl Wallcovering Type II")) == trade.SCOPE_OTHER_TRADE
    assert trade.row_scope(_fs("AC-1", "Acrylic Wall Panel")) == trade.SCOPE_OTHER_TRADE


def test_armstrong_alone_never_hides_a_row():
    """Armstrong sells BOTH ceiling tile and flooring — the manufacturer name alone
    must never classify. Only the product/description text can."""
    assert trade.row_scope(_fs("LVT-3", "Vinyl Composition Tile", manufacturer="Armstrong")) \
        == trade.SCOPE_FLOORING
    assert trade.row_scope(_fs("XCT-2", "Acoustical Ceiling Tile 2x2", manufacturer="Armstrong")) \
        == trade.SCOPE_OTHER_TRADE


def test_an_unclassifiable_row_is_never_auto_hidden():
    """Negative test only: a row nothing can classify (ZZ-9, blank description) is
    still OURS — visible and estimator-dismissible, never silently folded away."""
    assert trade.row_scope(_fs("ZZ-9")) == trade.SCOPE_FLOORING
    assert trade.row_trade(_fs("ZZ-9")) == ""


def test_estimator_verdict_outranks_the_vocabulary():
    row = _fs("PNT-1", "Interior Latex, Eggshell")
    row.scope = "flooring"          # "this is ours" — resurrects a vocabulary hit
    assert trade.row_scope(row) == trade.SCOPE_FLOORING
    row2 = _fs("CPT-9", "Carpet Tile")
    row2.scope = "other_trade"      # "not ours" — dismisses a row the rule keeps
    assert trade.row_scope(row2) == trade.SCOPE_OTHER_TRADE


def test_category_field_classifies_like_the_topup_does():
    """The extraction's controlled-vocab `type` names the trade even when the text
    doesn't — mirrors _trade_flooring_type's category check so the two agree."""
    assert trade.row_trade(_fs("X-1", "Sherwood", type="paint")) == "paint"
    assert trade.row_trade(_fs("X-2", "", type="wall-panel")) == "wall panels"
    assert trade.row_trade(_fs("X-3", "", type="wall-covering")) == "wall covering"


# ── crossref: the Finish Schedule / AddConditionDialog surface ────────────────

def test_crossref_grades_other_trade_and_never_amber():
    m = _model(schedule=[
        _fs("PNT-1", "Interior Latex Paint, Eggshell"),
        _fs("ACT-1", "Acoustical Ceiling Tile 2x2"),
        _fs("WC-1", "Vinyl Wallcovering"),
        _fs("CPT-1", "Carpet Tile"),
    ], scope=[ScopeItem(id="s1", finish_tag="CPT-1", flooring_type=FlooringType.carpet_tile)])
    xref = crossref.build_cross_reference(m)
    by_tag = {t["tag"]: t for t in xref["tags"]}
    for tag, label in (("PNT-1", "paint"), ("ACT-1", "acoustical ceiling"), ("WC-1", "wall covering")):
        assert by_tag[tag]["status"] == "other_trade", tag
        assert by_tag[tag]["scope"] == "other_trade"
        assert by_tag[tag]["trade"] == label
    assert by_tag["CPT-1"]["status"] == "ok" and by_tag["CPT-1"]["scope"] == "flooring"
    c = xref["counts"]
    assert c["other_trade"] == 3
    assert c["scheduled_not_scoped"] == 0    # paint is NOT a missed-scope gap


def test_an_adopted_other_trade_row_is_never_hidden():
    """If an ACTIVE scope item exists the estimator is bidding it — crossref must
    never hide something that's in the bid, vocabulary or not."""
    m = _model(schedule=[_fs("PNT-1", "Paint")],
               scope=[ScopeItem(id="s1", finish_tag="PNT-1")])
    t = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "PNT-1")
    assert t["status"] == "ok"
    assert t["trade"] == "paint"             # the vocabulary's read is still reported


def test_a_removed_scope_item_folds_back_into_other_trades():
    m = _model(schedule=[_fs("PNT-1", "Paint")],
               scope=[ScopeItem(id="s1", finish_tag="PNT-1", excluded=True,
                                exclude_reason="removed — not in this bid")])
    t = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "PNT-1")
    assert t["status"] == "other_trade"


def test_a_bare_room_placed_other_trade_tag_is_not_a_reverse_gap():
    """No schedule row at all: a room-placed P-1 used to grade scoped_not_scheduled
    (blue "Not on schedule") — classify from the bare tag instead."""
    m = _model(rooms=[Room(id="r1", number="101", name="A", finish_tags=["P-1"])])
    t = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "P-1")
    assert t["status"] == "other_trade"


def test_estimator_verdict_flows_through_crossref():
    m = _model(schedule=[_fs("PNT-1", "Paint")])
    m.finish_schedule[0].scope = "flooring"
    t = next(t for t in crossref.build_cross_reference(m)["tags"] if t["tag"] == "PNT-1")
    assert t["status"] == "scheduled_not_scoped"   # visible again, gradable as a gap


# ── reconciliation: the Decision surface (never an RFI on its own, 2026-10-21) ─

def test_reconcile_raises_no_decision_for_other_trades():
    m = _model(schedule=[
        _fs("PNT-1", "Interior Latex Paint"),
        _fs("XCT-1", "Acoustical Ceiling Tile"),
        _fs("CW-1", "Plastic Laminate Casework"),
        _fs("CPT-1", "Carpet Tile"),          # genuinely missed flooring
    ])
    missing = verification.reconcile_finish_schedule(m)
    assert missing == ["CPT-1"]
    assert not m.rfis and len(m.questions) == 1
    assert "CPT-1" in m.questions[0].context
    for t in ("PNT-1", "XCT-1", "CW-1"):
        assert t not in m.questions[0].context


def test_reconcile_prunes_a_stale_paint_rfi():
    """A project parsed under the old rule carries a reconciliation RFI listing paint.
    The next reconcile run (parse, ingest, or re-assess) deletes it — the surface
    heals without a manual dismiss."""
    m = _model(schedule=[_fs("PNT-1", "Interior Latex Paint"),
                         _fs("CPT-1", "Carpet Tile")],
               scope=[ScopeItem(id="s1", finish_tag="CPT-1")])
    m.rfis.append(RFI(id="RFI-stale", priority=RFIPriority.high, source="reconciliation",
                      title="Scheduled finish(es) not in takeoff — 1 tag(s)",
                      rationale="…PNT-1…"))
    assert verification.reconcile_finish_schedule(m) == []
    assert not [r for r in m.rfis if r.source == "reconciliation"]


def test_reconcile_keeps_a_still_valid_decision_and_its_id():
    """A real gap keeps its content-keyed id across runs, so an answer still binds —
    the prune only withdraws questions whose tag set no longer holds."""
    m = _model(schedule=[_fs("CPT-1", "Carpet Tile")])
    verification.reconcile_finish_schedule(m)
    first = [q.id for q in m.questions if q.source == "engine:reconciliation"]
    verification.reconcile_finish_schedule(m)
    again = [q.id for q in m.questions if q.source == "engine:reconciliation"]
    assert len(first) == 1 and first == again


def test_estimator_dismissal_clears_the_decision_on_the_next_run():
    m = _model(schedule=[_fs("MYS-1", "Mystery Finish")])
    verification.reconcile_finish_schedule(m)
    assert [q for q in m.questions if q.source == "engine:reconciliation"]
    m.finish_schedule[0].scope = "other_trade"     # the not_ours verdict, projected
    assert verification.reconcile_finish_schedule(m) == []
    assert not [q for q in m.questions if q.source == "engine:reconciliation"]


def test_a_sent_reconciliation_rfi_from_before_is_kept():
    """An engine RFI from before 2026-10-21 that a person emailed is theirs now: a re-run never deletes it."""
    m = _model(schedule=[_fs("CPT-1", "Carpet Tile")], scope=[ScopeItem(id="s1", finish_tag="CPT-1")])
    m.rfis.append(RFI(id="RFI-old", source="reconciliation", title="old", sent_at="2026-10-01T00:00:00Z"))
    m.rfis.append(RFI(id="RFI-unsent", source="reconciliation", title="unsent"))
    assert verification.reconcile_finish_schedule(m) == []
    assert [r.id for r in m.rfis] == ["RFI-old"]


# ── derived exclusion lines: the bid states the deduction ─────────────────────

def test_exclusion_lines_group_by_trade_and_dedupe():
    m = _model(schedule=[
        _fs("PNT-1", "Paint"), _fs("PNT-2", "Paint"), _fs("PNT-3", "Paint"),
        _fs("ACT-1", "Acoustical Ceiling Tile"),
        _fs("CPT-1", "Carpet Tile"),
    ])
    added = verification.derive_trade_exclusions(m)
    assert "PNT-1, PNT-2, PNT-3 — paint, by others" in added
    assert "ACT-1 — acoustical ceiling, by others" in added
    assert len(added) == 2 and m.exclusions == added
    # idempotent: a second run appends nothing
    assert verification.derive_trade_exclusions(m) == []
    assert len(m.exclusions) == 2
    # case-insensitive dedupe against an estimator-authored line
    m2 = _model(schedule=[_fs("PNT-1", "Paint")])
    m2.exclusions = ["pnt-1 — Paint, By Others"]
    assert verification.derive_trade_exclusions(m2) == []


def test_exclusion_lines_cap_the_tag_list():
    m = _model(schedule=[_fs(f"PNT-{i}", "Paint") for i in range(1, 12)])
    (line,) = verification.derive_trade_exclusions(m)
    assert line.endswith("+3 more — paint, by others")
    assert line.count(",") == 8                     # 7 separators between 8 tags + ", by others"


# ── the TOTAL rescue: text-based exclusion now applies ────────────────────────

def test_total_rescue_never_mints_another_trade():
    """Zero extracted scope items: room tags mint (unknown types included — the DD-set
    rule), but a tag whose TEXT reads as another trade does not. CT-1's prefix says
    carpet_tile; its schedule row says ceiling."""
    m = P.assemble({
        "rooms": [{"number": "101", "name": "A",
                   "finish_tags": ["LVT-1", "CT-1", "ZZ-9"]}],
        "products": [],
        "scope_items": [],
        "finish_schedule": [
            {"tag": "CT-1", "type": "other", "description": "Acoustical Ceiling Tile 2x2"},
        ],
    }, "p", "P", _PDFS)
    tags = {s.finish_tag for s in m.scope_items}
    assert tags == {"LVT-1", "ZZ-9"}                # ZZ-9 unclassifiable = still ours
    notes = " ".join(m.parse_meta.notes)
    assert "CT-1" in notes and "adoption" in notes


def test_a_flooring_category_outranks_a_brand_smear():
    """A live parse once smeared manufacturer "Sherwin Williams" across EVERY
    schedule row, and the brand keyword folded "4A · Rubber Base" — category
    `base`, squarely flooring scope — into the paint group. The extractor's own affirmative flooring category outranks any
    keyword lurking in the row's text or manufacturer."""
    row = _fs("4A", "Rubber Base", type="base",
              manufacturer="Sherwin Williams", product='Cove Base 4"')
    assert trade.row_scope(row) == trade.SCOPE_FLOORING
    # …and a row that IS paint by its own text still folds, smear or no smear
    assert trade.row_scope(_fs("1B", "Wall Paint", type="paint",
                               manufacturer="Sherwin Williams")) == trade.SCOPE_OTHER_TRADE


def test_brand_names_classify_from_text_never_from_the_manufacturer_field():
    """The Armstrong principle, extended to paint brands: a manufacturer column
    alone never classifies a row (extraction smears manufacturers); the brand
    in the row's own description/product still reads as paint."""
    assert trade.row_scope(_fs("X-1", "Decorative Wood Trim",
                               manufacturer="Sherwin Williams")) == trade.SCOPE_FLOORING
    assert trade.row_scope(_fs("X-2", "Sherwin Williams ProMar 200")) == trade.SCOPE_OTHER_TRADE
    assert trade.exclusion_hit("X-2", "Benjamin Moore Regal Select") == "paint"
    # non-brand TRADE keywords still read the manufacturer field — "Trex" IS decking
    assert trade.exclusion_hit("X-3", "Deck Board", "Trex") == "decking"
