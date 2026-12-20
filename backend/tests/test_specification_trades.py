"""Trade, article and topic views of an indexed specification (specifications/trades.py), through the real API."""
import hashlib
import json

from fastapi.testclient import TestClient
import pytest

import main
import store
from specifications import storage, trades
from specifications.contracts import Generation
from specifications.structure import build
from test_specification_structure import source

BOOK = [
    'SECTION 01 33 00 - SUBMITTAL PROCEDURES', 'PART 1 - GENERAL', '1.1 SUMMARY', 'A. Submit through the portal.',
    '1.2 SUBMITTAL SCHEDULE', 'A. Submit within 30 days of award.',
    'SECTION 01 78 36 - WARRANTIES', 'PART 1 - GENERAL', '1.1 WARRANTY REQUIREMENTS', 'A. Warranties start at Substantial Completion.',
    'SECTION 09 65 13 - RESILIENT BASE AND ACCESSORIES', 'PART 1 - GENERAL', '1.1 SUMMARY', 'A. Section includes rubber base.',
    '1.2 SUBMITTALS', 'A. Product data for each type per Section 01 33 00.', 'B. Samples 6 inches long.',
    '1.3 WARRANTY', 'A. Manufacturer warranty of five years.',
    'PART 2 - PRODUCTS', '2.1 RUBBER BASE', 'A. Height 4 inches, coved.', 'B. Seal joints per Section 07 92 00.',
    'PART 3 - EXECUTION', '3.1 INSTALLATION', 'A. Install with adhesive.',
    'SECTION 07 92 00 - JOINT SEALANTS', 'PART 2 - PRODUCTS', '2.1 SILICONE SEALANT', 'A. ASTM C920, Type S.',
    'SECTION 26 05 19 - CONDUCTORS', 'PART 2 - PRODUCTS', '2.1 CONDUCTORS', 'A. Provide copper conductors.',
]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv('OTP_COLLAB_STORE', 'files')
    monkeypatch.setenv('OTP_MULTI_REPLICA', '0')
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    folder = store.PROJECTS_DIR / 'fictional'
    (folder / 'source').mkdir(parents=True)
    data = b'%PDF-fictional spec book for trade views'
    sha = hashlib.sha256(data).hexdigest()
    (folder / 'source' / 'book.pdf').write_bytes(data)
    (folder / 'project.json').write_text(json.dumps({'id': 'fictional', 'name': 'Fictional', 'owner': 'Pat Manager',
        'source_files': [{'name': 'book.pdf', 'sha256': sha, 'bytes': len(data), 'kind': 'spec'}]}))
    payload = build(source(BOOK)).model_dump()
    payload['source_sha256'] = sha
    payload['source_bytes'] = len(data)
    for block in payload['blocks']:
        for cite in block['citations']:
            cite['source_sha256'] = sha
    generation = Generation.model_validate(payload)
    storage.publish('fictional', generation)
    return sha, generation


def test_sections_file_under_trades_by_number_then_title():
    assert trades.trades_of('09 65 13') == ['flooring']
    assert 'electrical' in trades.trades_of('26 05 19')
    assert set(trades.trades_of('07 21 00')) >= {'insulation'}
    assert trades.trades_of('', 'CARPET TILE') == ['flooring']
    assert trades.trades_of('00 41 13', 'BID FORM') == []


def test_articles_carry_topics_and_part_defaults(project):
    _, generation = project
    base = next(s for s in generation.sections if s.number == '09 65 13')
    arts = {a['article']: a for a in trades.section_articles(generation, base.id)}
    assert set(arts) == {'1.1', '1.2', '1.3', '2.1', '3.1'}
    assert arts['1.2']['topics'] == ['submittals'] and arts['1.3']['topics'] == ['warranty']
    assert 'products' in arts['2.1']['topics'] and 'installation' in arts['3.1']['topics']
    assert arts['1.2']['title'] == 'SUBMITTALS'


def test_trade_packet_gathers_own_referenced_and_division_01(project):
    sha, _ = project
    client = TestClient(main.app)
    r = client.get('/api/projects/fictional/specifications/trade', params={'trade': 'LVT'}).json()   # alias
    assert r['trade'] == 'flooring'
    roles = {(row['role'], row['number']) for row in r['rows']}
    assert ('trade_section', '09 65 13') in roles
    assert ('referenced_section', '07 92 00') in roles          # "Seal joints per Section 07 92 00"
    assert ('general_requirement', '01 33 00') in roles and ('general_requirement', '01 78 36') in roles
    assert not any(n == '26 05 19' for _, n in roles)

    w = client.get('/api/projects/fictional/specifications/trade', params={'trade': 'flooring', 'topic': 'warranty'}).json()
    own = next(row for row in w['rows'] if row['role'] == 'trade_section')
    assert [a['article'] for a in own['articles']] == ['1.3']
    assert [row['number'] for row in w['rows'] if row['role'] == 'general_requirement'] == ['01 78 36']
    assert client.get('/api/projects/fictional/specifications/trade', params={'trade': 'flooring', 'topic': 'nope'}).status_code == 422
    assert client.get('/api/projects/fictional/specifications/trade', params={'trade': 'underwater basket'}).status_code == 422


def test_read_article_returns_every_clause_of_it(project):
    sha, generation = project
    base = next(s for s in generation.sections if s.number == '09 65 13')
    client = TestClient(main.app)
    r = client.get('/api/projects/fictional/specifications/article',
                   params={'source_sha256': sha, 'section_id': base.id, 'article': '1.2'}).json()
    texts = [c['text'] for c in r['clauses']]
    assert texts[0].startswith('1.2 SUBMITTALS') and 'B. Samples 6 inches long.' in texts
    assert all(c['citations'] for c in r['clauses']) and r['next_offset'] is None
    missing = client.get('/api/projects/fictional/specifications/article',
                         params={'source_sha256': sha, 'section_id': base.id, 'article': '9.9'})
    assert missing.status_code == 404 and '1.2' in missing.json()['detail']


def test_trade_overview_and_trade_scoped_search(project):
    sha, _ = project
    client = TestClient(main.app)
    o = client.get('/api/projects/fictional/specifications/trades').json()
    by = {t['trade']: t for t in o['trades']}
    assert by['flooring']['sections'] == ['09 65 13'] and 'electrical' in by
    s = client.get('/api/projects/fictional/specifications/search',
                   params={'source_sha256': sha, 'q': 'copper conductors', 'trade': 'flooring'}).json()
    assert s['search_scope']['trade'] == 'flooring'
    assert not any('copper' in e['text'] for e in s['evidence'])
    s = client.get('/api/projects/fictional/specifications/search',
                   params={'source_sha256': sha, 'q': 'silicone sealant', 'trade': 'flooring'}).json()
    assert any('SILICONE' in e['text'] or 'C920' in e['text'] for e in s['evidence'])   # referenced section is in scope
    s = client.get('/api/projects/fictional/specifications/search',
                   params={'source_sha256': sha, 'q': 'portal', 'trade': 'flooring'}).json()
    assert not any(e['section_number'] == '01 33 00' for e in s['evidence'])   # cited Division 01 stays out
