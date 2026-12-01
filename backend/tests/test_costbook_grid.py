import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import config
import costbook
import costbook_grid as grid
import company_library as lib
import main
import users
from legacy_spreadsheet_fixtures import ods


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('OTP_PREMIUM_COSTBOOK_GRID', '1')
    monkeypatch.setenv('OTP_MULTI_REPLICA', '0')


def seed(count=3):
    for i in range(count):
        costbook.put('items', f'i{i}', dict(name=f'Fictional item {i}', unit='sf', unit_cost=5))


def packet(changes, **extra):
    return dict(kind='items', revision=costbook.revision(), changes=changes, **extra)


def test_no_live_write_before_review_atomic_commit_and_exact_retry():
    seed()
    before = costbook.load()
    draft = grid.stage(packet([dict(id='i0', fields={'unit_cost': '12.5001'}), dict(id='i2', fields={'unit_cost': '0.125'})]))
    assert draft['valid'] and costbook.load() == before
    token = draft['preview']['preview_id']
    first = grid.commit(token)
    assert first['book']['items'][0]['unit_cost'] == 12.5001
    costbook.put('items', 'i1', dict(name='Fictional later edit', unit_cost=7))
    assert grid.commit(token)['receipt'] == first['receipt']
    audit = grid._record(token)
    assert audit['grid_changes'][0]['fields']['unit_cost'] == '12.5001'
    assert audit['committed_at']


def test_all_invalid_cells_visible_and_nothing_is_staged_or_written():
    seed(20)
    before = costbook.revision()
    draft = grid.stage(packet([dict(id=f'i{i}', fields={'unit_cost': '-1', 'suggested_waste': '110'}) for i in range(20)]))
    assert not draft['valid'] and len(draft['errors']) == 40
    assert {(e['id'], e['field']) for e in draft['errors']} == {(f'i{i}', f) for i in range(20) for f in ('unit_cost', 'suggested_waste')}
    assert costbook.revision() == before and not (lib.root() / 'costbook_imports').exists()


def test_500_cells_allowed_and_501_refused():
    seed(100)
    changes = [dict(id=f'i{i}', fields={'name': f'New {i}', 'unit': 'sf', 'unit_cost': '6', 'code': str(i), 'vendor': 'Fictional'}) for i in range(100)]
    assert grid.stage(packet(changes))['valid']
    changes[0]['fields']['taxable'] = True
    with pytest.raises(lib.LibraryError, match='500'):
        grid.stage(packet(changes))


def test_stale_review_and_stale_apply_preserve_other_writer():
    seed()
    request = packet([dict(id='i0', fields={'unit_cost': '8'})])
    draft = grid.stage(request)
    costbook.put('items', 'i0', dict(name='Newer', unit_cost=9))
    for fn in (lambda: grid.stage(request), lambda: grid.commit(draft['preview']['preview_id'])):
        with pytest.raises(lib.LibraryError) as error:
            fn()
        assert error.value.status == 409
    assert costbook.load()['items']['i0']['unit_cost'] == 9


def test_new_rows_are_explicit_and_same_names_do_not_redirect_ids():
    seed()
    draft = grid.stage(packet([dict(id='new1', create=True, fields={'name': 'Fictional item 0', 'unit_cost': '7'})]))
    grid.commit(draft['preview']['preview_id'])
    assert costbook.load()['items']['i0']['unit_cost'] == 5
    assert costbook.load()['items']['new1']['unit_cost'] == 7
    with pytest.raises(lib.LibraryError):
        grid.stage(packet([dict(id='missing', fields={'unit_cost': '8'})]))


def test_grid_flag_off_refuses_all_uncommitted_paths_but_reconciles_receipt(monkeypatch):
    seed()
    first = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    grid.commit(first)
    pending = grid.stage(packet([dict(id='i1', fields={'unit_cost': '8'})]))['preview']['preview_id']
    monkeypatch.setenv('OTP_PREMIUM_COSTBOOK_GRID', '0')
    assert grid.commit(first)['receipt']['id'] == first
    for fn in (lambda: grid.commit(pending), lambda: costbook.commit(pending), lambda: grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))):
        with pytest.raises(lib.LibraryError):
            fn()
    assert costbook.load()['items']['i1']['unit_cost'] == 5


def test_replica_mode_does_not_offer_grid(monkeypatch):
    monkeypatch.setenv('OTP_MULTI_REPLICA', '1')
    assert not grid.enabled()


def test_two_simultaneous_commits_share_one_receipt():
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    with ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(lambda _: grid.commit(token)['receipt'], range(2)))
    assert receipts[0] == receipts[1]
    assert costbook.load()['items']['i0']['unit_cost'] == 8


def test_authority_is_rechecked_inside_lock():
    seed()
    def revoked():
        raise lib.LibraryError(403, 'revoked')
    with pytest.raises(lib.LibraryError, match='revoked'):
        grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]), authorize=revoked)
    assert costbook.load()['items']['i0']['unit_cost'] == 5


def test_real_routes_refuse_estimator_and_anonymous():
    seed()
    client = TestClient(main.app)
    client.cookies.set('spline_session', users.make_token('Sam Estimator'))
    body = packet([dict(id='i0', fields={'unit_cost': '8'})])
    assert client.post('/api/library/costbook/grid/preview', json=body).status_code == 403
    client.cookies.clear()
    assert client.post('/api/library/costbook/grid/preview', json=body).status_code == 401


def test_revoked_manager_cannot_apply_a_previously_reviewed_draft(monkeypatch):
    seed()
    client = TestClient(main.app)
    response = client.post('/api/library/costbook/grid/preview', json=packet([dict(id='i0', fields={'unit_cost': '8'})]))
    assert response.status_code == 200
    token = response.json()['preview']['preview_id']
    monkeypatch.setitem(config.ROSTER, 'Pat Manager', 'estimator')
    assert client.post('/api/library/costbook/grid/commit', json={'preview_id': token}).status_code == 403
    assert costbook.load()['items']['i0']['unit_cost'] == 5


@pytest.mark.skipif(sys.platform != 'linux', reason='the bounded legacy spreadsheet reader runs only on Linux (legacy_spreadsheets.read)')
def test_batch_import_correction_preserves_original_source_and_supersedes_once(monkeypatch):
    monkeypatch.setenv('OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS', '1')
    data = ods([('Costs', [['Name', 'Price'], ['Fictional A', 5], ['Fictional B', 6]])])
    original = costbook.preview('items', data, 'fictional.ods')
    changes = [dict(id=row['after']['id'], fields={'unit_cost': '7.125'}) for row in original['diff']]
    draft = grid.stage(packet(changes, source_preview_id=original['preview_id']))
    token = draft['preview']['preview_id']
    assert (lib.root() / 'costbook_imports' / token / 'source').read_bytes() == data
    assert len(draft['preview']['corrections']) == 2 and draft['preview']['reader'] == original['reader']
    assert all(row['source_cells'] for row in draft['preview']['diff'])
    assert 'superseded_by' not in grid._record(original['preview_id'])
    grid.commit(token)
    with pytest.raises(lib.LibraryError, match='corrected'):
        costbook.commit(original['preview_id'])
    assert {r['unit_cost'] for r in costbook.load()['items'].values()} == {7.125}


def test_file_lock_serializes_independent_writer_processes():
    root = str(config.WORKSPACE_DIR)
    script = '''import sys,time,costbook
old = costbook.load
def slow():
    value = old()
    time.sleep(.005)
    return value
costbook.load = slow
for i in range(10):
    costbook.put('items', 'w' + sys.argv[1] + str(i), {'name': 'Fictional row', 'unit_cost': i})
'''
    env = {**os.environ, 'SPLINE_WORKSPACE': root, 'OTP_MULTI_REPLICA': '0', 'OTP_COLLAB_STORE': 'files'}
    env.pop('DATABASE_URL', None)
    processes = [subprocess.Popen([sys.executable, '-c', script, str(i)], cwd=Path(costbook.__file__).parent,
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(4)]
    for process in processes:
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, stderr.decode()
    assert len(costbook.load()['items']) == 40


def test_grid_commit_recovers_after_book_write_before_receipt(monkeypatch):
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    original = lib._write_json
    def crash(path, value):
        if path.name == 'preview.json' and value.get('committed_at'):
            raise OSError('simulated worker crash')
        original(path, value)
    with monkeypatch.context() as temporary:
        temporary.setattr(lib, '_write_json', crash)
        with pytest.raises(OSError):
            grid.commit(token)
    assert costbook.load()['items']['i0']['unit_cost'] == 8
    receipt = grid.commit(token)['receipt']
    assert grid.commit(token)['receipt'] == receipt
    assert grid._record(token)['recovered_commit'] is True


def test_next_writer_finishes_pending_receipt_before_advancing_library(monkeypatch):
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    original = lib._write_json
    def crash(path, value):
        if path.name == 'preview.json' and value.get('committed_at'):
            raise OSError('simulated worker crash')
        original(path, value)
    with monkeypatch.context() as temporary:
        temporary.setattr(lib, '_write_json', crash)
        with pytest.raises(OSError):
            grid.commit(token)
    costbook.put('items', 'i1', dict(name='Following writer', unit_cost=9))
    assert grid._record(token)['recovered_commit']
    receipt = grid.commit(token)['receipt']
    assert receipt['revision'] != costbook.revision()
    assert costbook.load()['items']['i1']['unit_cost'] == 9
    assert grid.commit(token)['receipt'] == receipt


def test_actual_worker_exit_releases_lock_and_next_writer_recovers():
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    script = '''import os,sys,costbook_grid,company_library as lib
original = lib._write_json
def crash(path, value):
    if path.name == 'preview.json' and value.get('committed_at'):
        os._exit(17)
    original(path, value)
lib._write_json = crash
costbook_grid.commit(sys.argv[1])
'''
    env = {**os.environ, 'SPLINE_WORKSPACE': str(config.WORKSPACE_DIR), 'OTP_PREMIUM_COSTBOOK_GRID': '1', 'OTP_MULTI_REPLICA': '0', 'OTP_COLLAB_STORE': 'files'}
    env.pop('DATABASE_URL', None)
    result = subprocess.run([sys.executable, '-c', script, token], cwd=Path(costbook.__file__).parent, env=env, capture_output=True, timeout=30)
    assert result.returncode == 17, result.stderr.decode()
    costbook.put('items', 'i1', dict(name='Following writer', unit_cost=9))
    assert grid._record(token)['recovered_commit'] is True
    assert costbook.load()['items']['i0']['unit_cost'] == 8
    assert costbook.load()['items']['i1']['unit_cost'] == 9


def test_corrupt_pending_receipt_blocks_writes_without_replaying_rows():
    seed()
    before = costbook.load()
    (lib.root() / '.costbook.pending.json').write_text('{"preview_id":"missing"}')
    with pytest.raises(lib.LibraryError, match='recovery needs review'):
        costbook.put('items', 'i0', dict(name='Changed', unit_cost=99))
    assert costbook.load() == before


def test_aborted_before_write_cannot_claim_a_later_identical_change(monkeypatch):
    seed()
    original_row = dict(costbook.load()['items']['i0'])
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    original = lib._write_json
    def crash(path, value):
        if path == costbook._path():
            raise OSError('worker died before replacing the book')
        original(path, value)
    with monkeypatch.context() as temporary:
        temporary.setattr(lib, '_write_json', crash)
        with pytest.raises(OSError):
            grid.commit(token)
    # A different authorized writer later makes the same numeric change.
    costbook.put('items', 'i0', {**original_row, 'unit_cost': 8})
    assert grid._record(token).get('aborted_before_write_at')
    assert not grid._record(token).get('committed_at')
    with pytest.raises(lib.LibraryError) as error:
        grid.commit(token)
    assert error.value.status == 409


@pytest.mark.parametrize('phase', ['marker', 'prepare', 'book', 'receipt'])
def test_commit_journal_retries_each_write_boundary(monkeypatch, phase):
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    original = lib._write_json
    def crash(path, value):
        hit = (phase == 'marker' and path.name == '.costbook.pending.json' or
               phase == 'prepare' and path.name == 'preview.json' and value.get('commit_started_at') and not value.get('committed_at') or
               phase == 'book' and path == costbook._path() or
               phase == 'receipt' and path.name == 'preview.json' and value.get('committed_at'))
        if hit:
            raise OSError('simulated write boundary failure')
        original(path, value)
    with monkeypatch.context() as temporary:
        temporary.setattr(lib, '_write_json', crash)
        with pytest.raises(OSError):
            grid.commit(token)
    receipt = grid.commit(token)['receipt']
    assert costbook.load()['items']['i0']['unit_cost'] == 8
    assert grid.commit(token)['receipt'] == receipt
    assert not (lib.root() / '.costbook.pending.json').exists()


def test_aborted_journal_cleanup_is_itself_restartable(monkeypatch):
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    write = lib._write_json
    def fail_book(path, value):
        if path == costbook._path():
            raise OSError('before data')
        write(path, value)
    with monkeypatch.context() as temporary:
        temporary.setattr(lib, '_write_json', fail_book)
        with pytest.raises(OSError):
            grid.commit(token)
    unlink = Path.unlink
    def fail_cleanup(path, *args, **kwargs):
        if path.name == '.costbook.pending.json':
            raise OSError('restart while clearing aborted marker')
        return unlink(path, *args, **kwargs)
    with monkeypatch.context() as temporary:
        temporary.setattr(Path, 'unlink', fail_cleanup)
        with pytest.raises(lib.LibraryError):
            costbook.put('items', 'i1', dict(name='Later writer', unit_cost=9))
    costbook.put('items', 'i1', dict(name='Later writer', unit_cost=9))
    assert costbook.load()['items']['i0']['unit_cost'] == 5
    assert not grid._record(token).get('committed_at')


def test_foreign_preview_id_cannot_cross_tenant(tmp_path, monkeypatch):
    seed()
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '8'})]))['preview']['preview_id']
    monkeypatch.setattr(config, 'WORKSPACE_DIR', tmp_path / 'other-tenant')
    with pytest.raises(lib.LibraryError) as error:
        grid.commit(token)
    assert error.value.status == 404


def test_source_replaced_during_grid_review_conflicts(monkeypatch):
    original = costbook.preview('items', b'Name,Price\nFictional A,5\n', 'fictional.csv')
    row_id = original['diff'][0]['after']['id']
    preview = grid.stage(packet([dict(id=row_id, fields={'unit_cost': '8'})], source_preview_id=original['preview_id']))['preview']
    costbook.correct_preview(original['preview_id'], row_id, {'unit_cost': 9})
    with pytest.raises(lib.LibraryError) as error:
        grid.commit(preview['preview_id'])
    assert error.value.status == 409 and not costbook.load()['items']


@pytest.mark.skipif(sys.platform != 'linux', reason='the bounded legacy spreadsheet reader runs only on Linux (legacy_spreadsheets.read)')
def test_grid_rates_flow_to_saved_estimate_and_frozen_xlsx(tmp_path, monkeypatch):
    import openpyxl
    import store
    import bidsheet_export
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import WorksheetModel, ScopeItem, Measure, BuildupComponent
    from modules.estimator_guide.engines.takeoff import run_takeoff
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    project = store.PROJECTS_DIR / 'p1'
    project.mkdir(parents=True)
    (project / 'project.json').write_text(json.dumps({'id': 'p1', 'name': 'Fictional grid bid', 'status': 'in_review'}))
    monkeypatch.setenv('OTP_PREMIUM_LEGACY_SPREADSHEET_IMPORTS', '1')
    monkeypatch.setenv('OTP_PREMIUM_DIMENSION_SHADOW', '1')
    source = ods([('Costs', [['ID', 'Name', 'Unit', 'Price'], ['i0', 'Fictional item 0', 'sf', 5]])])
    imported = costbook.preview('items', source, 'Fictional integrated costbook.ods')
    costbook.commit(imported['preview_id'])
    model = WorksheetModel(project_id='p1', labor_margin_pct=0, material_margin_pct=0, tax_rate_pct=0, freight_rate_pct=0,
        scope_items=[ScopeItem(id='s', trade='paint', measure=Measure(area_sf=10))])
    client = TestClient(main.app)
    assembly = client.post('/api/library/templates/assembly', json={'name': 'Fictional integrated assembly', 'trade': 'paint', 'measure_kind': 'area',
        'components': [{'cost_item_ref': 'i0', 'role': 'finish', 'basis': 'formula', 'qty_formula': 'area_sf', 'formula_dimension': 'area'}]})
    assert assembly.status_code == 200, assembly.text
    model.scope_items[0].buildup = [BuildupComponent.model_validate(row) for row in assembly.json()['components']]
    run_takeoff(model)
    assert model.estimate_lines[0].qty == 10
    pipeline.save_model('p1', model)
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '7.125'})]))['preview']['preview_id']
    assert client.post('/api/library/costbook/grid/commit', json={'preview_id': token}).status_code == 200
    assert client.post('/api/projects/p1/priced-estimate').json()['totals']['bid_total'] == 71.25
    assert client.post('/api/projects/p1/status', json={'status': 'submitted'}).status_code == 200
    frozen = client.post('/api/projects/p1/priced-estimate').json()
    banked = (project / 'bids' / '1.json').read_bytes()
    path = tmp_path / 'before.xlsx'
    bidsheet_export.export(pipeline.load_model('p1'), str(path))
    def cells(path):
        book = openpyxl.load_workbook(path)
        return {sheet.title: [[cell.value for cell in row] for row in sheet] for sheet in book}
    before = cells(path)
    token = grid.stage(packet([dict(id='i0', fields={'unit_cost': '99', 'unit': 'lf'})]))['preview']['preview_id']
    grid.commit(token)
    assert client.post('/api/projects/p1/priced-estimate').json() == frozen
    assert (project / 'bids' / '1.json').read_bytes() == banked
    path = tmp_path / 'after.xlsx'
    bidsheet_export.export(pipeline.load_model('p1'), str(path))
    assert cells(path) == before


def test_lost_commit_response_is_replayed_by_the_same_preview_over_http():
    # Library › Items › Review changes: the first commit's response is lost after the server applied it; the person's
    # retry posts the same preview_id and gets the applied receipt back, without writing the batch a second time.
    seed()
    client = TestClient(main.app)
    staged = client.post('/api/library/costbook/grid/preview', json=packet([dict(id='i0', fields={'unit_cost': '12.5002'})]))
    assert staged.status_code == 200
    token = staged.json()['preview']['preview_id']
    first = client.post('/api/library/costbook/grid/commit', json={'preview_id': token})
    assert first.status_code == 200 and first.json()['applied'] is True
    revision = costbook.revision()
    retry = client.post('/api/library/costbook/grid/commit', json={'preview_id': token})
    assert retry.status_code == 200
    assert retry.json()['applied'] is False
    assert retry.json()['receipt'] == first.json()['receipt']
    assert costbook.revision() == revision and costbook.load()['items']['i0']['unit_cost'] == 12.5002
