"""The proposal's client copy on a flooring company's job with other trades in it (retest 2026-12-16): LVT, CPT and CT
from a finish schedule, GWB under drywall, doors. Fictional data only."""
import pricing as pricing_mod
import proposal_export as px
from modules.estimator_guide.model import EstimateLine, FinishScheduleRow, Measure, ScopeItem, WorksheetModel
from test_proposal_reconciliation import PRICING

# a flooring company: its main trade is flooring, and it also bids drywall and doors
SETTINGS = {"primary_trade": "flooring", "trades_in_scope": ["flooring", "drywall", "doors"]}
# the tester's job: no Flooring package; the schedule's finishes landed in General
RECORD = {"name": "Fictional clinic", "work_packages": [
    {"id": "general", "trade": "general", "label": "General"}, {"id": "drywall", "trade": "drywall", "label": "Drywall"},
    {"id": "doors", "trade": "doors", "label": "Doors"}]}


def _model():
    m = WorksheetModel(project_id="client-copy-retest")
    # the drywall and the doors were taken off first: the flooring is not first on the estimate
    m.scope_items = [
        ScopeItem(id="gwb", finish_tag="GWB", trade="drywall", work_package_id="drywall", measure=Measure(wall_sf=900.0)),
        ScopeItem(id="dra", finish_tag="DR-A 3-0x6-8", trade="doors", work_package_id="doors", measure=Measure(count=4)),
        ScopeItem(id="lvt", finish_tag="LVT", flooring_type="lvt", work_package_id="general", measure=Measure(area_sf=500.0)),
        ScopeItem(id="cpt", finish_tag="CPT", flooring_type="carpet_tile", work_package_id="general", measure=Measure(area_sf=300.0)),
        ScopeItem(id="ct", finish_tag="CT", flooring_type="ceramic", work_package_id="general", measure=Measure(area_sf=100.0)),
    ]
    # the door schedule names the door type; the finish schedule's rows name only their codes
    m.finish_schedule = [FinishScheduleRow(id="FS-DRA", tag="DR-A 3-0x6-8", type="door",
                                           description="Solid core wood door 3'-0 x 6'-8 flush")]
    # each line named by its tag, as a schedule-made condition's lines are
    m.estimate_lines = [
        EstimateLine(id="gwb-m", item="GWB", role="finish", unit="sf", qty=900, finish_tag="GWB", scope_item_ref="gwb"),
        EstimateLine(id="dra-m", item="DR-A 3-0x6-8", role="finish", unit="ea", qty=4, finish_tag="DR-A 3-0x6-8", scope_item_ref="dra"),
        EstimateLine(id="lvt-m", item="LVT", role="finish", unit="sf", qty=500, finish_tag="LVT", scope_item_ref="lvt"),
        EstimateLine(id="cpt-m", item="CPT", role="finish", unit="sf", qty=300, finish_tag="CPT", scope_item_ref="cpt"),
        EstimateLine(id="ct-m", item="CT", role="finish", unit="sf", qty=100, finish_tag="CT", scope_item_ref="ct"),
    ]
    m.finish_price_overrides = {"gwb": 2.0, "dr-a 3-0x6-8": 400.0, "lvt": 4.0, "cpt": 3.0, "ct": 6.0}
    return m


def _ctx(model=None, record=None, settings=None):
    model = model or _model()
    return px.build_context(model, record or RECORD, SETTINGS if settings is None else settings,
                            pricing_mod.price_model(model, PRICING))


def test_flooring_is_named_over_its_own_items_and_first():
    """Item 1: the scope heading read "Drywall & framing, Doors — Drywall & framing: …; luxury vinyl tile, carpet tile"
    and the letterhead "Furnish and install the Drywall & framing, Doors scope": flooring was never named."""
    ctx = _ctx()
    assert ctx["trade_label"] == "Division 9 flooring, Drywall & framing, Doors"
    groups = ctx["scope_line"].split("; ")
    assert groups[0].startswith("Division 9 flooring: luxury vinyl tile, carpet tile, ceramic"), ctx["scope_line"]
    assert groups[1] == "Drywall & framing: gypsum board", ctx["scope_line"]
    assert all(g.split(":")[0] in ctx["trade_label"] for g in groups), "every group is headed by its own trade"
    import library_render
    html = px.render_html(ctx, {"body": library_render.LETTERHEAD_PROPOSAL})
    assert "Furnish and install the Division 9 flooring, Drywall &amp; framing, Doors scope" in html
    # a Flooring package of its own reads the same; so does a company with no primary trade saved, by its trades' order
    with_pkg = {**RECORD, "work_packages": [{"id": "flooring", "trade": "flooring", "label": "Flooring"}, *RECORD["work_packages"]]}
    assert _ctx(record=with_pkg)["trade_label"] == ctx["trade_label"]
    assert _ctx(settings={"trades_in_scope": ["flooring", "drywall", "doors"]})["trade_label"] == ctx["trade_label"]


def _leave_out(model, *ids):
    """The readiness gate's one click: these estimate lines left out of the bid as work by others."""
    from estimating_edits import apply, validate
    priced = pricing_mod.price_model(model, PRICING)
    keys = {ln["line_key"]: True for ln in priced["lines"] if ln["id"] in ids}
    assert len(keys) == len(ids)
    validate("lines_by_others", None, {"keys": keys}, model)
    apply(model, "lines_by_others", None, {"keys": keys})
    return model


def _quantities(html):
    return html.split("blk-materials_table")[1].split("</table>")[0]


def test_a_left_out_line_is_named_only_under_exclusions():
    """Item 2: lines left out (listed under Exclusions) were still named in the Scope-of-work sentence and the
    Quantities table."""
    ctx = _ctx(_leave_out(_model(), "ct-m", "dra-m"))
    assert any("eramic" in x and "by others" in x for x in ctx["exclusions"]), ctx["exclusions"]
    assert "eramic" not in ctx["scope_line"] and "Doors" not in ctx["scope_line"], ctx["scope_line"]
    assert "Doors" not in ctx["trade_label"]
    assert {c["tag"] for c in ctx["conditions"] if not c["dropped"]} == {"GWB", "LVT", "CPT"}
    html = px.render_html(ctx)
    assert "eramic" not in _quantities(html) and "DR-A" not in _quantities(html)
    scope = html.split("Trades bidding / scope of work")[1].split("<h2>")[0]
    assert "eramic" not in scope and "door" not in scope.lower()
    assert "eramic" not in px.render_html(px.as_internal(ctx)).split("blk-materials_table")[1].split("</table>")[0]


def test_a_flooring_type_reads_as_its_whole_item():
    """Item 3: the CT condition (flooring type "ceramic") printed "Ceramic" as its scope bullet, and its exclusion read
    "Ceramic — by others"."""
    ctx = _ctx()
    assert "Ceramic tile" in ctx["scope_by_tag"] and "Ceramic" not in ctx["scope_by_tag"], ctx["scope_by_tag"]
    assert "ceramic tile" in ctx["scope_line"]
    out = _ctx(_leave_out(_model(), "ct-m"))
    assert "Ceramic tile — by others, not included" in out["exclusions"], out["exclusions"]


def _amounts(html):
    return html.split("Bid breakdown")[1] if "Bid breakdown" in html else html


def test_the_amounts_tables_name_items_not_tags():
    """Item 5: the MATERIALS amounts table printed tag codes as item names (GWB, LVT, CPT, DR-A 3-0x6-8)."""
    ctx = _ctx()
    items = [ln["item"] for ln in ctx["material_lines"]]
    assert items == ["Gypsum board", "Solid core wood door 3'-0 x 6'-8 flush", "Luxury vinyl tile", "Carpet tile", "Ceramic tile"], items
    import re
    html = px.render_html(ctx)
    itemized = html.split("blk-itemized_table")[1].split("</table>")[0] if "blk-itemized_table" in html else html
    assert not re.search(r">\s*(?:GWB|LVT|CPT|CT|DR-A 3-0x6-8)\s*<", itemized), itemized


def test_an_installation_left_out_names_its_item_in_the_plural():
    """Item 6: "Installation of solid core wood door 2'-8 x 6'-8 flushs — by others": the plural went on the last word."""
    cases = {
        "Solid core wood door 2'-8 x 6'-8 flush": "solid core wood doors 2'-8 x 6'-8 flush",
        "Hollow metal door 3-0x7-0": "hollow metal doors 3-0x7-0",
        "Door, flush": "doors, flush",
        "Door (flush glass)": "doors (flush glass)",
        "Glass door x 2": "glass doors x 2",
        "Shower glass": "shower glass",
        "Toilet accessory": "toilet accessories",
        "Mail box": "mail boxes",
        "Door hardware set": "door hardware sets",
        "Doors": "doors",
        "x": "x",
    }
    for name, words in cases.items():
        assert px._what(name, "ea") == words, name
    assert px._what("Gypsum board", "sf") == "gypsum board"     # only a count reads in the plural
    m = _model()
    m.estimate_lines.append(EstimateLine(id="dra-l", item="DR-A 3-0x6-8", role="labor", unit="ea", qty=4,
                                         finish_tag="DR-A 3-0x6-8", scope_item_ref="dra"))
    ctx = _ctx(_leave_out(m, "dra-l"))
    assert "Installation of solid core wood doors 3'-0 x 6'-8 flush — by others" in ctx["exclusions"], ctx["exclusions"]


def test_the_readiness_check_names_a_left_out_line_once():
    """Item 7: the readiness text repeated names, "DR-B 5-0x6-8 DR-B 5-0x6-8", for a line named only by its tag."""
    m = _model()
    m.scope_items.append(ScopeItem(id="drb", finish_tag="DR-B 5-0x6-8", trade="doors", work_package_id="doors",
                                   measure=Measure(count=2)))
    m.estimate_lines.append(EstimateLine(id="drb-m", item="DR-B 5-0x6-8", role="finish", unit="ea", qty=2,
                                         finish_tag="DR-B 5-0x6-8", scope_item_ref="drb"))
    ctx = _ctx(_leave_out(m, "drb-m", "dra-m"))
    items = ctx["left_out"]["items"]
    assert "DR-A 3-0x6-8 Solid core wood door 3'-0 x 6'-8 flush" in items, items
    assert len(items) == 2 and all(x.count("DR-") == 1 for x in items), items
    note = next(w for w in ctx["warnings"] if "left out of the bid" in w)
    assert note.count("DR-B") == 1 and note.count("DR-A") == 1, note


def test_schedule_items_taken_off_under_another_name_are_in_the_bid():
    """Item 8: "Schedule items taken off" said CPT, GWB and LVT were "in no line of the bid" while priced lines carried
    them: they were drawn on conditions renamed to the item's plain name, or summed onto the scope item they link to."""
    import readiness
    m = WorksheetModel(project_id="schedule-taken-off")
    m.scope_items = [
        ScopeItem(id="cpt-x", finish_tag="Carpet tile 24x24", measure=Measure(area_sf=300.0)),
        ScopeItem(id="lvt-x", finish_tag="LVT-A", measure=Measure(area_sf=500.0)),
        ScopeItem(id="vb", finish_tag="VB-1", measure=Measure()),
    ]
    priced = {"lines": [
        {"id": "g", "finish_tag": "Gypsum board walls", "item": "Gypsum board 5/8 in", "qty": 900, "extended": 1800.0},
        {"id": "w", "finish_tag": "WN-9", "item": "WN-9", "qty": None, "needs_qty": True, "extended": None},
    ]}
    takeoff = {"schedule_uncounted": ["CPT", "GWB", "LVT", "WN-9", "CT-2"], "traced_links": {"LVT": "lvt-x"}}
    out = readiness.compute(m, {}, takeoff, pricing=priced)
    check = next(c for c in out["checks"] if c["key"] == "schedule_uncounted")
    shown = check["detail"].split("yet (")[1].split(")")[0]
    assert shown == "WN-9, CT-2", check["detail"]
    assert check["detail"].startswith("2 schedule item(s)")
    # one of another code ("CT-2" beside a measured "CT-1") is never taken for it, nor a measured line of another code
    m.scope_items.append(ScopeItem(id="ct1", finish_tag="CT-1", measure=Measure(area_sf=50.0)))
    out = readiness.compute(m, {}, {**takeoff, "schedule_uncounted": ["CT-2"]}, pricing=priced)
    assert any(c["key"] == "schedule_uncounted" for c in out["checks"])


def test_one_name_per_item_across_the_client_copy():
    """Item 9: Materials & Quantities named the carpet by its Library item ("Carpet tile 24x24") while the scope bullets
    named it otherwise ("Carpet tile")."""
    import re
    m = _model()
    next(ln for ln in m.estimate_lines if ln.id == "cpt-m").item = "Carpet tile 24x24"
    m.finish_price_overrides["carpet tile 24x24"] = 3.0
    ctx = _ctx(m)
    html = px.render_html(ctx)
    rows = re.findall(r'<tr><td style="white-space:normal;">([^<]*)</td>', _quantities(html))
    bullets = [x.split(":")[0] for x in ctx["scope_by_tag"]]
    assert rows == ["Gypsum board", "Solid core wood door 3&#x27;-0 x 6&#x27;-8 flush", "Luxury vinyl tile",
                    "Carpet tile 24x24", "Ceramic tile"], rows
    assert bullets == ["Gypsum board", "Solid core wood door 3'-0 x 6'-8 flush", "Luxury vinyl tile", "Carpet tile 24x24",
                       "Ceramic tile"], bullets
    assert [ln["item"] for ln in ctx["material_lines"]] == bullets
