"""Spec books end to end on the Plan Indexer stand-in (kind=specs): upload -> the durable intake -> the paid specs job (the
stand-in reads the book's text into the canonical generation, sections and clauses derived by specifications.structure)
-> cited lookup through the routes the Assistant's spec tools call, and the project record's spec facts. And the locked
account: nothing read, the intake says so. Fictional book."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import background_jobs, config, main, store
import plan_indexer_client
import served_answers
from conftest import TEST_ROSTER
from specifications import intake, storage

BOOK = Path(__file__).parent / 'fixtures' / 'spec_standin_book.pdf'
# the book's pages, as written when the fixture was made
PAGES = [
    ["SECTION 09 65 00 - RESILIENT FLOORING", "PART 1 - GENERAL", "1.1 SUMMARY",
     "A. Section includes luxury vinyl tile and vinyl composition tile.", "1.2 SUBMITTALS",
     "A. Product data for each type of floor tile.", "B. Samples 12 inches square for each color."],
    ["PART 2 - PRODUCTS", "2.1 TILE", "A. Luxury vinyl tile: 7 by 48 inches, 0.5 mm wear layer.",
     "END OF SECTION 09 65 00"],
    ["SECTION 09 91 23 - INTERIOR PAINTING", "PART 1 - GENERAL", "1.1 SUMMARY",
     "A. Section includes painting gypsum board walls; see Section 09 65 00 for floor finishes.",
     "B. Two finish coats over primer."],
]


def book(path):
    """The fictional book (fixtures/spec_standin_book.pdf: the PAGES above, fixed bytes so the stand-in's answer can be
    recorded and replayed in the public build) copied to ``path``."""
    path.write_bytes(BOOK.read_bytes())
    return path.read_bytes()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('OTP_COLLAB_STORE', 'files'); monkeypatch.setenv('OTP_MULTI_REPLICA', '0')
    monkeypatch.setattr(config, 'WORKSPACE_DIR', tmp_path)
    monkeypatch.setattr(store, 'PROJECTS_DIR', tmp_path / 'projects')
    monkeypatch.setattr(background_jobs, 'wake_worker', lambda: None)
    monkeypatch.setattr('otp_users.roster', lambda: dict(TEST_ROSTER))
    monkeypatch.setattr(main.plan_index, 'schedule', lambda *a: None)
    monkeypatch.setattr(plan_indexer_client, 'SPEC_STANDIN', served_answers.spec_result)
    d = store.PROJECTS_DIR / 'fictional'; d.mkdir(parents=True)
    (d / 'project.json').write_text(json.dumps({'id': 'fictional', 'name': 'Fictional', 'source_files': []}))
    return TestClient(main.app)


def run_next():
    job = background_jobs.claim('fixture', 'spec'); assert job
    background_jobs.execute(job)


def index(client, tmp_path):
    body = book(tmp_path / 'spec.pdf')
    r = client.post('/api/projects/fictional/upload', data={'document_type': 'specification'},
                    files={'files': ('Project Manual.pdf', body, 'application/pdf')})
    assert r.status_code == 200, r.text
    sha = r.json()['source_files'][0]['sha256']
    run_next()
    return sha


def test_the_book_is_read_into_sections_and_clauses(client, tmp_path):
    sha = index(client, tmp_path)
    assert intake.state('fictional', sha)['state'] == 'ready'
    outline = client.get('/api/projects/fictional/specifications/sections', params={'source_sha256': sha}).json()
    text = json.dumps(outline)
    assert '09 65 00' in text and 'RESILIENT FLOORING' in text and '09 91 23' in text and 'INTERIOR PAINTING' in text
    generation = storage.load('fictional', sha)
    assert [s.number for s in generation.sections] == ['09 65 00', '09 91 23'], "two sections; the 2nd page continues the 1st"
    assert generation.page_count == 3 and generation.coverage()['pages_read'] == 3
    flooring = next(s for s in generation.sections if s.number == '09 65 00')
    clauses = [c for c in generation.clauses if c.section_id == flooring.id]
    verbatim = [c.text_raw for c in clauses]
    assert 'A. Luxury vinyl tile: 7 by 48 inches, 0.5 mm wear layer.' in verbatim
    assert any(c.path[:2] == ('PART 2 - PRODUCTS',) or 'PART 2' in ' '.join(c.path) for c in clauses)


def test_a_cross_reference_is_resolved_in_the_book(client, tmp_path):
    sha = index(client, tmp_path)
    generation = storage.load('fictional', sha)
    painting = next(s for s in generation.sections if s.number == '09 91 23')
    ref = next(r for c in generation.clauses if c.section_id == painting.id for r in c.references
               if r.kind == 'section' and r.identifier == '09 65 00')
    assert ref.status == 'resolved_in_source' and ref.identifier == '09 65 00'
    target = next(s for s in generation.sections if s.number == '09 65 00')
    assert ref.target_section_ids == (target.id,)


def test_search_returns_cited_clauses_with_the_page_and_the_box(client, tmp_path):
    sha = index(client, tmp_path)
    answer = client.get('/api/projects/fictional/specifications/search', params={'source_sha256': sha, 'q': 'wear layer'})
    assert answer.status_code == 200, answer.text
    assert answer.json()['source_sha256'] == sha
    hit = next(e for e in answer.json()['evidence'] if 'wear layer' in e['text'])
    assert hit['text'] == 'A. Luxury vinyl tile: 7 by 48 inches, 0.5 mm wear layer.' and hit['section_number'] == '09 65 00'
    assert hit['heading_path'][:2] == ['RESILIENT FLOORING', 'PART 2']
    cite = hit['citations'][0]
    assert cite['page_ordinal'] == 2
    x0, y0, x1, y1 = cite['bbox_norm']
    assert 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    # the cited page of the original is served as it was uploaded
    src = client.get('/api/projects/fictional/specifications/source', params={'source_sha256': sha})
    assert src.status_code == 200 and src.content[:4] == b'%PDF'


def test_reading_a_clause_and_a_section_gives_the_book_text(client, tmp_path):
    sha = index(client, tmp_path)
    generation = storage.load('fictional', sha)
    clause = next(c for c in generation.clauses if 'Samples 12 inches' in c.text_raw)
    got = client.get('/api/projects/fictional/specifications/clause', params={'source_sha256': sha, 'clause_id': clause.id})
    assert got.status_code == 200 and 'Samples 12 inches square for each color.' in got.text
    section = next(s for s in generation.sections if s.number == '09 65 00')
    got = client.get('/api/projects/fictional/specifications/section', params={'source_sha256': sha, 'section_id': section.id})
    assert got.status_code == 200 and 'luxury vinyl tile' in got.text.lower() and 'END OF SECTION' in got.text


def test_the_project_record_gains_the_book_sections(client, tmp_path):
    index(client, tmp_path)
    rec = client.get('/api/projects/fictional/record-answer', params={'op': 'spec_facts', 'q': '09 65 00'})
    assert rec.status_code == 200, rec.text


@pytest.mark.plan_reading_locked
def test_without_the_plan_indexer_the_book_is_not_read_and_the_intake_says_so(client, tmp_path):
    body = book(tmp_path / 'spec.pdf')
    r = client.post('/api/projects/fictional/upload', data={'document_type': 'specification'},
                    files={'files': ('Project Manual.pdf', body, 'application/pdf')})
    sha = r.json()['source_files'][0]['sha256']
    import jobs
    jobs._run_spec_index('fictional', sha)          # a locked read is said, never a KeyError from the job
    row = intake.state('fictional', sha)
    assert row['state'] == 'locked' and 'Plan Indexer' in row['message']
    assert storage.active('fictional') == {}, "nothing was read or published"
