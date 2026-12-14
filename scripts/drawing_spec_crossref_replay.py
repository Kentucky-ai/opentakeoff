#!/usr/bin/env python3
"""Released drawing set + its own specification book → upload → both indexes → authenticated citation reads.

Uploads unedited PDFs through the actual chunk route, builds the drawing index (plan_index) and the specification
index (the real local parser in its own interpreter), then reads every printed specification citation through
/reading/source-links and the reverse summary through /specifications/section. The receipt holds hashes, section
numbers, sheet numbers, statuses and counts only: no source wording, titles or images. No model providers are called.
"""
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import argparse, hashlib, json, os, sys, time

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--drawings', type=Path, required=True)
    parser.add_argument('--specifications', type=Path, required=True)
    parser.add_argument('--drawings-sha256', required=True)
    parser.add_argument('--specifications-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT):
        parser.error('Keep corpus artifacts outside the checkout')
    for path, expected in ((args.drawings, args.drawings_sha256), (args.specifications, args.specifications_sha256)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            parser.error(f'{path.name} does not match its recorded SHA-256; refusing a changed or substituted source')
    os.environ.update(OTP_COLLAB_STORE='files', OTP_MULTI_REPLICA='0')
    os.environ.pop('DATABASE_URL', None)
    sys.path.insert(0, str(ROOT / 'backend'))
    import config, store, users, background_jobs, plan_index, agent_tools
    import main as app
    from fastapi.testclient import TestClient
    from specifications import storage, intake
    args.output.mkdir(parents=True, exist_ok=True)
    config.WORKSPACE_DIR = args.output
    store.PROJECTS_DIR = args.output / 'projects'
    roster = {'Fixture reviewer': 'precon_manager'}
    config.ROSTER = dict(roster)
    project = store.PROJECTS_DIR / 'fixture'
    project.mkdir(parents=True, exist_ok=True)
    (project / 'project.json').write_text(json.dumps({'id': 'fixture', 'name': 'Fictional replay',
                                                      'owner': 'Fixture reviewer', 'source_files': []}))
    client = TestClient(app.app)
    receipt = {'schema': 'opentakeoff.drawing_spec_crossref_replay.v1',
               'sources': {'drawings_sha256': args.drawings_sha256, 'specifications_sha256': args.specifications_sha256},
               'timings_s': {}}
    seats = [{'name': 'Fixture reviewer', 'role': 'precon_manager', 'email': 'reviewer@example.invalid', 'pw': ''}]
    with patch('otp_users.load', return_value=seats), patch.object(background_jobs, 'wake_worker', lambda: None), \
            patch.object(app.plan_index, 'schedule', lambda *a: None):
        client.cookies.set('spline_session', users.make_token('Fixture reviewer'))
        for number, (path, kind) in enumerate(((args.drawings, 'drawing'), (args.specifications, 'specification'))):
            payload = path.read_bytes()
            chunk = 4 * 1024 * 1024
            total = (len(payload) + chunk - 1) // chunk
            for i in range(total):
                client.post('/api/projects/fixture/upload-chunk', data={
                    'upload_id': f'source-{number}', 'name': f'{kind}.pdf', 'index': str(i), 'total': str(total),
                    'document_type': kind}, files={'chunk': ('chunk', payload[i * chunk:(i + 1) * chunk])}).raise_for_status()
        started = time.monotonic()
        state = plan_index.build('fixture')
        receipt['timings_s']['drawing_index'] = round(time.monotonic() - started, 3)
        receipt['drawing_index_state'] = state.get('state')
        started = time.monotonic()
        for lane in ('index', 'spec'):   # specification indexing has its own lane
            while (job := background_jobs.claim('crossref-replay', lane)):
                background_jobs.execute(job)
        receipt['timings_s']['specification_index'] = round(time.monotonic() - started, 3)
        spec_state = intake.state('fixture', args.specifications_sha256)
        receipt['specification_index_state'] = spec_state.get('state')
        generation = storage.load('fixture', args.specifications_sha256)
        receipt['specification_sections'] = len(generation.sections) if generation else 0
        receipt['specification_coverage'] = {k: v for k, v in (generation.coverage_summary() if generation else {}).items()
                                            if not isinstance(v, list)}
        graph = plan_index.graph(project) or {}
        index = graph.get('source_links') or {}
        nodes = {n['id']: n for n in index.get('nodes', [])}
        sheet_numbers = {s['key']: s.get('sheet_no') for s in graph.get('sheets', [])}
        printed = [e for e in index.get('links', []) if e['kind'] in ('spec_reference', 'spec_division_reference')]
        receipt['printed_citations'] = {'links': len(printed), 'labels': sorted({e['label'] for e in printed}),
                                        'by_root_kind': dict(Counter(nodes[e['source']]['kind'] for e in printed))}
        reads = []
        for label in receipt['printed_citations']['labels']:
            reply = client.get('/api/projects/fixture/reading/source-links', params={'tag': label, 'limit': 100})
            reply.raise_for_status()
            body = reply.json()
            links = [e for entry in body['entries'] for e in entry['relationships']
                     if e['kind'] in ('spec_reference', 'spec_division_reference') and e['label'] == label]
            projected = json.loads(agent_tools.result_text(body, 12000))
            reads.append({'label': label, 'roots': len(body['entries']),
                          'sheets': sorted({sheet_numbers.get(nodes.get(e['source'], {}).get('sheet')) or '?' for e in links}),
                          'statuses': dict(Counter(e['status'] for e in links)),
                          'resolutions': dict(Counter(e.get('resolution') for e in links)),
                          'target_numbers': sorted({t['number'] for e in links for t in e.get('spec_targets', [])})[:12],
                          'target_count': max((e.get('spec_target_count', 0) for e in links), default=0),
                          'candidate_numbers': sorted({t['number'] for e in links for t in e.get('spec_candidates', [])}),
                          'unresolved_reasons': sorted({e['unresolved_reason'] for e in links if e.get('unresolved_reason')}),
                          # Every resolved citation on the page the model sees keeps its targets; paged-out
                          # entries are reachable through the page's own continuation.
                          'model_projection_keeps_targets': all(
                              rel.get('spec_targets') for entry in projected.get('entries', [])
                              for rel in entry.get('relationships', [])
                              if rel.get('kind', '').startswith('spec') and rel.get('label') == label
                              and rel.get('status') == 'resolved'),
                          'model_projection_summary_only': bool(projected.get('summary_only'))})
            for e in links:
                for target in e.get('spec_targets', [])[:1]:
                    if e['kind'] != 'spec_reference':
                        continue
                    arguments = (target.get('next_tool') or {}).get('arguments') or {
                        'source_sha256': target['source_sha256'], 'section_id': target['section_id']}
                    section = client.get('/api/projects/fixture/specifications/section', params=arguments)
                    section.raise_for_status()
                    citations = section.json().get('drawing_citations') or {}
                    cited = {node for sheet in citations.get('sheets', []) for node in sheet.get('node_ids', [])}
                    reads[-1]['followed_section'] = {'clauses': len(section.json()['clauses']),
                        'drawing_citations': citations.get('count'),
                        'citing_sheets': sorted(s.get('sheet_number') or '?' for s in citations.get('sheets', [])),
                        'cites_back': e['source'] in cited or nodes.get(e['source'], {}).get('kind') == 'row'}
                    break
        receipt['reads'] = reads
        keyed = [n for n in index.get('nodes', []) if n['kind'] == 'note' and 'KEY' in str(n.get('heading', '')).upper()]
        receipt['tag_definitions'] = dict(Counter(e['status'] for e in index.get('links', []) if e['kind'] == 'tag_definition'))
        receipt['tag_definitions_same_sheet'] = sum(e.get('resolution_basis') == 'same_sheet_definition'
                                                    for e in index.get('links', []) if e['kind'] == 'tag_definition')
        receipt['printed_citations']['by_basis'] = dict(Counter(e['basis'] for e in printed))
        receipt['keyed_notes'] = {'notes': len(keyed), 'sheets': len({n['sheet'] for n in keyed}),
            'bubble_links_resolved': sum(e['kind'] == 'note_reference' and e['basis'] == 'literal_keynote_candidate'
                                         and e['status'] == 'resolved' for e in index.get('links', []))}
    (args.output / 'receipt.json').write_text(json.dumps(receipt, indent=2, sort_keys=True))
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
