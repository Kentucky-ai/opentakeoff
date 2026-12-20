"""Correctness cases independent of the immutable legacy pricing fixtures."""
import io
import json

import openpyxl
import pytest
from fastapi.testclient import TestClient

import company_library as lib
import main
import pricing
import readiness
import settings
import store
from modules.estimator_guide import export, pipeline
from modules.estimator_guide.engines import takeoff
from modules.estimator_guide.model import BuildupComponent, EstimateLine, Measure, ScopeItem, WorksheetModel


def test_standard_template_changes_no_rates_or_rounding():
    model = WorksheetModel(project_id='p', labor_margin_pct=25, material_margin_pct=35,
                           tax_rate_pct=7, freight_rate_pct=4, overhead_pct=3, round_to=50)
    plan = lib.estimate_plan(model, lib.builtin_template('estimate'))
    assert plan['markups'] == [] and lib.estimate_decisions(plan) == []
    saved = lib._normalize_template('estimate', {'name': 'Only overhead', 'markups': {'overhead_pct': 5}})
    assert saved['markups'] == {'overhead_pct': 5} and saved['rounding'] == {}


def test_template_formula_follows_live_takeoff_and_falls_back():
    model = WorksheetModel(project_id='p', scope_items=[ScopeItem(id='s', measure=Measure(area_sf=100))])
    plan = lib.estimate_plan(model, {'items': [{'name': 'Supervision', 'qty_formula': 'ceil(area_sf/100)', 'unit_cost': 5}]})
    for decision in lib.estimate_decisions(plan):
        pipeline._dispatch_decision(model, decision)
    assert pricing.price_model(model, pricing.STUB)['lines'][0]['extended'] == 5
    model.scope_items[0].measure.area_sf = 201
    assert pricing.price_model(model, pricing.STUB)['lines'][0]['extended'] == 15
    assert model.addons[0].qty == 1
    model.addons[0].qty_formula = 'unknown'
    assert pricing.price_model(model, pricing.STUB)['lines'][0]['extended'] == 5


def test_percentage_waste_has_visible_note():
    row = BuildupComponent(item='Material', role='finish', unit='sf', waste_pct=10)
    assert row.waste_pct == 0.1 and '10%' in row.waste_note
    model = WorksheetModel(project_id='p', scope_items=[ScopeItem(id='s', measure=Measure(area_sf=100), buildup=[row])])
    takeoff.run_takeoff(model)
    assert model.estimate_lines[0].qty == 110
    assert any('interpreted' in note for note in model.estimate_lines[0].notes)


def test_percent_waste_flags_model_once_and_1_5_is_one_point_five_percent(caplog):
    row = BuildupComponent(item='Material', role='finish', unit='sf', waste_pct=1.5)
    assert row.waste_pct == 0.015
    model = WorksheetModel(project_id='p', scope_items=[ScopeItem(id='s', measure=Measure(area_sf=100), buildup=[row])])
    with caplog.at_level('WARNING'):
        takeoff.run_takeoff(model)
        takeoff.run_takeoff(model)
    flags = [f for f in model.flags if f.id.startswith('waste-pct-')]
    assert len(flags) == 1 and '1.5' in flags[0].why_out_of_bounds and flags[0].status == 'needs_review'
    assert len([r for r in caplog.records if 'interpreted' in r.getMessage()]) == 1
    assert model.estimate_lines[0].qty == pytest.approx(101.5)


def test_supporting_waste_backend_unchanged_until_company_opts_in():
    model = WorksheetModel(project_id='p', scope_items=[ScopeItem(id='s', measure=Measure(area_sf=1000), buildup=[
        {'item': 'Material', 'role': 'finish', 'unit': 'sf', 'waste_pct': .1},
        {'item': 'Glue', 'role': 'adhesive', 'unit': 'gal', 'coverage': 250}])])
    takeoff.run_takeoff(model)
    assert next(line for line in model.estimate_lines if line.role == 'adhesive').qty == 4
    settings.update_settings(supporting_waste='finish')
    takeoff.run_takeoff(model)
    assert next(line for line in model.estimate_lines if line.role == 'adhesive').qty == 5


def test_readiness_uses_priced_lines_and_both_margins():
    model = WorksheetModel(project_id='p', margin_pct=80, labor_margin_pct=0,
                           material_margin_pct=30, scope_items=[ScopeItem(id='s')])
    price = {'stub': True, 'stub_lines': 1, 'lines': [
        {'id': '1', 'item': 'Missing', 'extended': None},
        {'id': '2', 'item': 'Owner', 'extended': None, 'by_owner': True}]}
    result = readiness.compute(model, pricing=price)
    checks = {check['key']: check for check in result['checks']}
    assert result['level'] == 'block' and checks['margin']['status'] == 'warn'
    assert 'Missing' in checks['unpriced']['detail'] and 'Owner' not in checks['unpriced']['detail']
    assert checks['pricing_stub']['status'] == 'warn'
    assert 'pricing_stub' not in {c['key'] for c in readiness.compute(model, pricing={'stub': True, 'stub_lines': 0})['checks']}


def test_placeholder_is_opt_in_and_overrides_still_price(monkeypatch):
    # an unknown price is unpriced and adds nothing to the bid unless the company chose the $1.00 placeholder
    # (live test 2026-12-14: an "unpriced" line carried $1/unit into the Bid total)
    monkeypatch.delenv('SPLINE_PRICING_URL', raising=False)
    monkeypatch.setenv('SPLINE_PRICING_FILE', '/nonexistent')
    model = WorksheetModel(project_id='p', estimate_lines=[EstimateLine(id='l', item='Labor', role='labor', qty=100)])
    out = pricing.price_model(model)
    assert out['totals']['unpriced'] == 1 and out['totals']['labor_cost'] == 0 and out['stub_lines'] == 0
    assert out['totals']['bid_total'] == 0
    settings.update_settings(stub_mode='flat')
    assert pricing.price_model(model)['totals']['labor_cost'] == 100
    settings.update_settings(stub_mode='unpriced')
    model.labor_rate_overrides = {'labor': 5}
    out = pricing.price_model(model)
    assert out['totals']['labor_cost'] == 500 and out['stub_lines'] == 0


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path)
    monkeypatch.setenv('SPLINE_PRICING_FILE', '/nonexistent')
    monkeypatch.delenv('SPLINE_PRICING_URL', raising=False)
    (tmp_path / 'p1').mkdir()
    (tmp_path / 'p1' / 'project.json').write_text(json.dumps({'id': 'p1', 'name': 'Fictional', 'status': 'submitted'}))
    model = WorksheetModel(project_id='p1', scope_items=[ScopeItem(id='s')],
                           estimate_lines=[EstimateLine(id='l', item='Widget', role='labor', qty=100)])
    pipeline.save_model('p1', model)
    return TestClient(main.app)


def test_export_after_submit_keeps_status(client, monkeypatch):
    monkeypatch.setattr(export, '_git_commit', lambda _: 'fictitious')
    monkeypatch.setattr(export, '_html_to_pdf', lambda *args: False)
    response = client.post('/api/projects/p1/export')
    assert response.status_code == 200
    assert store.get_project('p1')['status'] == 'submitted'
    assert store.get_project('p1')['latest_version'] == 1


def test_failed_render_publishes_nothing(client, monkeypatch):
    def failed(*args):
        raise ValueError('render failed')
    monkeypatch.setattr(export, 'render_guide_html', failed)
    with pytest.raises(ValueError, match='render failed'):
        export.freeze_version('p1')
    assert 'latest_version' not in store.get_project('p1')
    assert not (store.PROJECTS_DIR / 'p1' / 'versions').exists()


def test_bidsheet_has_placeholder_banner_warnings_and_headers(client):
    settings.update_settings(stub_mode='flat')   # the company chose the $1.00 placeholder
    response = client.get('/api/projects/p1/bidsheet')
    assert response.status_code == 200
    assert response.headers['X-OTP-Stub'] == '1' and response.headers['X-OTP-Unpriced'] == '0'
    wb = openpyxl.load_workbook(io.BytesIO(response.content))
    assert 'Warnings' in wb.sheetnames
    assert any('PLACEHOLDER PRICES' in str(c.value) for row in wb.worksheets[0] for c in row)
    assert wb['Warnings']['A2'].value == 'PLACEHOLDER PRICE'


def test_configured_but_failed_pricing_url_still_warns(client, monkeypatch):
    monkeypatch.setenv('SPLINE_PRICING_URL', 'https://example.invalid/pricing')
    monkeypatch.setattr(pricing, '_load_url', lambda _: None)
    settings.update_settings(stub_mode='flat')   # the company chose the $1.00 placeholder
    response = client.get('/api/projects/p1/readiness')
    assert response.status_code == 200
    assert any(c['key'] == 'pricing_stub' for c in response.json()['checks'])


def test_export_writes_version_files_without_outcomes_or_webhooks(client, monkeypatch):
    # Premium has no outcomes/webhooks modules; main's freeze_version imported them and 500'd.
    import sys
    monkeypatch.setitem(sys.modules, 'outcomes', None)
    monkeypatch.setitem(sys.modules, 'webhooks', None)
    monkeypatch.setattr(export, '_git_commit', lambda _: 'fictitious')
    monkeypatch.setattr(export, '_html_to_pdf', lambda *args: False)
    response = client.post('/api/projects/p1/export')
    assert response.status_code == 200, response.text
    assert response.json()['version'] == 1
    vdir = store.PROJECTS_DIR / 'p1' / 'versions' / 'v1'
    assert (vdir / 'guide.html').is_file() and json.loads((vdir / 'model.json').read_text())['audit']['version'] == 1


def test_readiness_never_fetches_live_pricing(client, monkeypatch):
    monkeypatch.setenv('SPLINE_PRICING_URL', 'https://example.invalid/pricing')
    calls = []
    monkeypatch.setattr(pricing, '_load_url', lambda url: calls.append(url))
    monkeypatch.setattr(pricing.urllib.request, 'urlopen', lambda *a, **k: calls.append('urlopen'))
    assert client.get('/api/projects/p1/readiness').status_code == 200
    assert calls == []


def test_offline_pricing_reads_the_cache_only(tmp_path, monkeypatch):
    cache = tmp_path / 'cache.json'
    cache.write_text(json.dumps({'items': {'widget': 2.0}, 'source': 'url:cached'}))
    monkeypatch.setattr(pricing, '_CACHE_FILE', cache)
    monkeypatch.setenv('SPLINE_PRICING_URL', 'https://example.invalid/pricing')
    monkeypatch.setattr(pricing, '_load_url', lambda url: pytest.fail('live fetch'))
    assert pricing.load_pricing(offline=True)['source'] == 'url:cached'


def test_default_supporting_waste_is_the_row_s_own_and_the_order_report_agrees():
    """Rebar 600 SF at the row's own 10%: the estimate orders 660, and the browser order report's default is the same rule
    (it used 693 by default while the engine only carried finish waste once the company saved the setting)."""
    import settings as s
    assert s.get_settings()["supporting_waste"] == "own" and s.saved_value("supporting_waste") is None
    model = WorksheetModel(project_id='p', scope_items=[ScopeItem(id='s', measure=Measure(area_sf=600), buildup=[
        {'item': 'Fine finish', 'role': 'finish', 'unit': 'sf', 'waste_pct': .05},
        {'item': 'Rebar mesh', 'role': 'material', 'unit': 'sf', 'waste_pct': .1}])])
    takeoff.run_takeoff(model)
    assert next(l for l in model.estimate_lines if l.item == 'Rebar mesh').qty == pytest.approx(660)
