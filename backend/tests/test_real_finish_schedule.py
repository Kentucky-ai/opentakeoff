"""Regression from the unchanged released SET04 A601, not an authored plan."""
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import agent_tools
import config
import main
import sheet_image
import store

NAME = '004_MO_SET04_03_Interior_and_Exterior_Renovation.pdf'
SHA = 'e3d0cc1bc22fd82445079c068872f2877a6c2c9bd37cca59b0b727b1adb8816f'
CROP = dict(zip(('x0', 'y0', 'x1', 'y1'), (.43, .30, .88, .62)))
ROOT = Path(os.environ.get('REAL_PDF_CORPUS', '/workspace/shared/campaign-recovery/real-source-corpus/opentakeoff-corpus/raw'))
ORACLE = Path(__file__).resolve().parents[2] / 'docs/plans/evidence/2026-10-16-pr300-validation/a601-source-census.json'


@pytest.mark.parametrize('engine', ('pdfium', 'pymupdf'))
def test_original_a601_full_census_literals_boxes_and_lossless_paging(tmp_path, monkeypatch, engine):
    monkeypatch.setenv('OTP_PDF_ENGINE', engine)
    original = ROOT / NAME
    if not original.is_file():
        pytest.skip('Requires original released SET04 PDF in REAL_PDF_CORPUS')
    assert hashlib.sha256(original.read_bytes()).hexdigest() == SHA
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path)
    monkeypatch.setattr(config, 'AGENT_TOKEN', 'schedule-test-token')
    src = tmp_path / 'p1/source'
    src.mkdir(parents=True)
    (src / NAME).symlink_to(original)
    (tmp_path / 'p1/project.json').write_text(json.dumps({'id': 'p1', 'name': 'Original A601 regression'}))
    sheet = NAME + '#18'
    client = TestClient(main.app)
    client.cookies.clear()
    route = '/api/projects/p1/canvas/room-finish-schedule'
    headers = {'X-Spline-Agent-Token': 'schedule-test-token'}
    response = client.post(route, headers=headers, json={'sheet_id': sheet, 'crop': CROP})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['source_identity']['source_sha256'] == SHA
    assert not data.get('warnings') and not data.get('truncated')
    rooms = data['tables'][0]['rooms']
    census = json.loads(ORACLE.read_text())['rows']
    assert len(rooms) == len(census) == 30
    for room, expected in zip(rooms, census):
        for actual_field, oracle_field in [('number', 'number'), ('name', 'name'),
                                          ('floor', 'flooring_material'), ('base', 'wall_base')]:
            assert room['as_written'][actual_field] == expected[oracle_field]
        for field, oracle_field in [('number', 'number'), ('name', 'name'),
                                     ('floor', 'flooring_material'), ('base', 'wall_base')]:
            # Both readers round normalized boxes to six decimals; joining
            # source spans can move that rounding by one final decimal.
            assert room['cells_norm'][field] == pytest.approx(expected['source_cells'][oracle_field]['bbox'], abs=1.1e-6)
    by_number = {r['number']: r for r in rooms}
    for number in ('106', '107'):
        assert by_number[number]['base'] == []
        assert by_number[number]['as_written']['base'] == 'TBD'
        assert by_number[number]['remarks'] == 'LVT TO BE COLOR MATCHED TO EXISTING WOOD TONE.'
    assert by_number['111']['remarks'] == ('STAIR 111 AND RELATED COMPONENTS TO BE SEALED. '
        'SEE ABATEMENT SPEC FOR APPLICATION DETAILS,')
    for number in ('111', '112', '128', '129'):
        assert by_number[number]['as_written']['ceiling'].endswith('METAL DECK')
    finishes = {f['tag']: f for f in data['finishes']}
    assert 'TBD' not in finishes
    assert finishes['EP-1']['rooms_by_surface'] == {'floor': 25, 'base': 8}
    assert finishes['VB-1']['rooms_by_surface'] == {'base': 17}

    # Independently replay each complete cell box against the native source,
    # including sparse remarks and wrapped ceiling continuations.
    native = sheet_image.extract_sheet_text(ROOT, sheet, crop=tuple(CROP.values()), split_columns=True)['lines']
    for room in rooms:
        for field, box in room['cells_norm'].items():
            contained = [line for line in native if all((
                line['bbox'][0] >= box[0] - 1e-6, line['bbox'][1] >= box[1] - 1e-6,
                line['bbox'][2] <= box[2] + 1e-6, line['bbox'][3] <= box[3] + 1e-6))]
            contained.sort(key=lambda line: (line['bbox'][1], line['bbox'][0]))
            assert ' '.join(line['text'] for line in contained) == room['as_written'][field], (room['number'], field)

    baseline = copy.deepcopy(data)
    args = {'sheet_id': sheet, 'crop': CROP, 'limit': 100}
    recovered = []
    pages = 0
    while True:
        view = agent_tools._view_room_finish_schedule(data, args)
        rendered = agent_tools.result_text(view, 16000)
        assert json.loads(rendered) == view  # generic result sampling must never run
        assert len(rendered) <= 16000
        recovered.extend(r for table in view['tables'] for r in table['rooms'])
        pages += 1
        if not view['has_more']:
            break
        args = view['next_tool']['args']
        assert args['expected_source_sha256'] == SHA and args['crop'] == CROP
    assert pages > 1 and recovered == rooms and data == baseline
    wrong = client.post(route, headers=headers, json={**args, 'expected_source_sha256': '0' * 64})
    assert wrong.status_code == 409
    old_engine = main._room_schedule_engine
    def replace_during_read(payload):
        out = old_engine(payload)
        (src / NAME).unlink()
        (src / NAME).write_bytes(b'replacement after the original read')
        return out
    monkeypatch.setattr(main, '_room_schedule_engine', replace_during_read)
    assert client.post(route, headers=headers, json={'sheet_id': sheet, 'crop': CROP}).status_code == 409


def test_oversized_schedule_row_never_advances_past_unread_evidence():
    payload = {'sheet_id': 'source.pdf', 'tables': [{'headers': ['ROOM', 'REMARKS'], 'rooms': [
        {'number': '1', 'as_written': {'remarks': 'qualifier ' * 3000}, 'cells_norm': {'remarks': [.1, .2, .8, .3]}},
        {'number': '2', 'as_written': {'remarks': 'Later row'}}]}], 'note': '2 room rows'}
    view = agent_tools._view_room_finish_schedule(payload, {'sheet_id': 'source.pdf'})
    assert view['tables'] == [] and view['has_more']
    assert view['blocked_room_offset'] == 0 and view['next_offset'] is None
    assert view['next_tool'] == {'name': 'read_sheet_text', 'args': {
        'sheet_id': 'source.pdf', 'crop': {'x0': .1, 'y0': .2, 'x1': .8, 'y1': .3}}}
    assert 'No row was skipped' in view['note']
