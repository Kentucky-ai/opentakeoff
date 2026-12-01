"""Terrazzo must keep its system identity and unresolved purchasing inputs."""
import pytest
from doc_conditions_api import labor_rows
from modules.estimator_guide import doc_conditions as D
from modules.estimator_guide.model import WorksheetModel, FlooringType, ScopeItem, Measure, BuildupComponent
from modules.estimator_guide.engines.takeoff import run_takeoff
from proposal_export import _client_item
import estimate_matching


def test_terrazzo_classification_and_document_family():
    from modules.estimator_guide.pipeline import _flooring_type, _flooring_from_tag
    assert FlooringType('terrazzo').value == 'terrazzo'
    assert _flooring_from_tag("TERRAZZO-1") == FlooringType.terrazzo
    assert _flooring_type("Epoxy terrazzo") == FlooringType.terrazzo
    assert _flooring_type("Precast terrazzo") == FlooringType.terrazzo
    assert D.family_of('terrazzo') == 'terrazzo'
    assert D.section_family('09 66 23 - Resinous Matrix Terrazzo Flooring') == 'terrazzo'
    assert D.section_family('09 30 00 - Tiling') == 'tile'
    assert estimate_matching.kind_of('Epoxy terrazzo placement labor') == 'terrazzo'
    assert estimate_matching.labor_conflict('Tile Labor', ['Epoxy terrazzo'])
    assert not estimate_matching.labor_conflict('Epoxy terrazzo placement labor', ['Epoxy terrazzo'])


@pytest.mark.parametrize('system,needs,labor_count', [
    ('', {'terrazzo_system'}, 1), ('epoxy', {'divider', 'sealer'}, 2),
    ('cementitious', {'divider', 'sealer'}, 2), ('precast', {'mortar', 'grout'}, 1),
])
def test_system_specific_labor_and_missing_materials(system, needs, labor_count):
    labor = labor_rows('terrazzo', system)
    assert len(labor) == labor_count
    built = D.build(WorksheetModel(project_id='fictional'), 'TZ-1', 'terrazzo',
                    labor_class=system, labor_rows=labor)
    assert {r['need'] for r in built['rows'] if r.get('needs_product')} == needs
    assert built.get('tile_spec') is None
    # Purchasing inputs do not silently derive strip LF or sealer gallons from floor area.
    pending = [r for r in built['rows'] if r.get('needs_product')]
    assert all(r['basis'] == 'manual' and r.get('manual_qty') is None for r in pending)
    scope = ScopeItem(id='tz', finish_tag='TZ-1', flooring_type=FlooringType.terrazzo,
                      labor_class=system, measure=Measure(area_sf=100),
                      buildup=[BuildupComponent(**r) for r in built['rows']])
    model = WorksheetModel(project_id='fictional', scope_items=[scope])
    run_takeoff(model)
    assert all(l.qty == 100 for l in model.estimate_lines if l.role == 'labor')
    assert all(l.needs_qty and l.qty is None for l in model.estimate_lines if l.item in {r['item'] for r in pending})


def test_proposal_uses_plain_selection_wording_without_changing_internal_identity():
    original = 'Adhesive — not named in reviewed condition evidence'
    assert _client_item(original) == 'Adhesive — product to be selected'
    assert _client_item('Contractor supplied adhesive') == 'Contractor supplied adhesive'
    assert original.endswith('condition evidence')
