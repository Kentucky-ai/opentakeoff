"""Printed drawing ↔ specification section links, resolved against the current specification generations.

The drawing index records what a sheet prints ("REFERENCE SPEC SECTION 223100"); it never sees the specification book,
which may be uploaded, reindexed or revised later. Resolution therefore happens whenever the links are read, against the
generations that are current right then. A match names the section to read; it is not applicability, scope acceptance
or proof that the cited requirement governs. A cited number missing from the indexed books stays unresolved, with any
nearby numbers offered only as candidates to confirm: a renumbered or mistyped citation is a question for the design
team, never a silent substitution.
"""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import re

from fastapi import HTTPException

from . import storage

_TITLE_CHARS = 160
_CANDIDATES = 5
_DIVISION_SECTIONS = 12


def compact(number):
    return re.sub(r'[^0-9.]', '', str(number or ''))


def _directory_path(project_id, generation_id):
    return storage.root(project_id) / 'section_directory' / (generation_id + '.json')


def _build_directory(generation):
    pages = {block.id: block.citations[0].page_ordinal for block in generation.blocks if block.citations}
    rows = []
    for section in generation.sections:
        ordinals = [pages[b] for b in section.block_ids if b in pages]
        rows.append({'section_id': section.id, 'number': section.number, 'title': section.title[:_TITLE_CHARS],
                     'boundary_status': section.boundary_status,
                     'first_page': min(ordinals) if ordinals else None, 'last_page': max(ordinals) if ordinals else None})
    return {'schema': 'opentakeoff.spec_section_directory.v1', 'generation_id': generation.id,
            'source_sha256': generation.source_sha256, 'sections': rows}


def directory(project_id):
    """Every current specification source's section numbers. A generation is content-addressed, so its directory is a
    rebuildable cache that can never describe another generation; reading a section still verifies the source bytes."""
    from collab import workspace
    sources = {row['sha256']: row for row in storage.source_entries(project_id)}
    pointers = storage.active(project_id)
    books, pending = [], []
    for sha, row in sources.items():
        pointer = pointers.get(sha)
        if not pointer:
            from .roles import describe
            if describe(row)['role'] in ('specification', 'mixed'):
                pending.append({'source_sha256': sha, 'name': row['name']})
            continue
        generation_id = pointer.get('generation_id', '')
        if not storage.GENERATION.fullmatch(generation_id):
            pending.append({'source_sha256': sha, 'name': row['name'], 'reason': 'invalid_generation_pointer'})
            continue
        path = _directory_path(project_id, generation_id)
        cached = workspace.read_json(path, None)
        if not (isinstance(cached, dict) and cached.get('generation_id') == generation_id
                and cached.get('source_sha256') == sha and isinstance(cached.get('sections'), list)):
            try:
                generation = storage.load(project_id, sha)
            except HTTPException as error:
                pending.append({'source_sha256': sha, 'name': row['name'], 'reason': str(error.detail)})
                continue
            if generation is None or generation.id != generation_id:
                pending.append({'source_sha256': sha, 'name': row['name'], 'reason': 'generation_changed'})
                continue
            cached = _build_directory(generation)
            workspace.write_json(path, cached)
        coverage = pointer.get('coverage') or {}
        books.append({'source_sha256': sha, 'name': row['name'], 'revision': row.get('rev', 1),
                      'generation_id': generation_id, 'sections': cached['sections'],
                      'source_read_complete': bool(coverage.get('source_read_complete'))})
    return {'books': books, 'pending': pending}


def _target(book, section):
    return {'source_sha256': book['source_sha256'], 'source_name': book['name'], 'generation_id': book['generation_id'],
            'section_id': section['section_id'], 'number': section['number'], 'title': section['title'],
            'first_page': section.get('first_page'), 'last_page': section.get('last_page'),
            'next_tool': {'name': 'read_spec_section',
                          'arguments': {'source_sha256': book['source_sha256'], 'section_id': section['section_id']}}}


def _not_found(books, pending):
    if not books and not pending:
        return {'unresolved_reason': 'no_specification_indexed',
                'next': 'No specification book is indexed for this project. Ask for the book or confirm the cited '
                        'section with the design team; the citation does not establish its contents.'}
    if not books:
        return {'unresolved_reason': 'specification_index_pending', 'pending_sources': pending[:5],
                'next': 'A specification source is not indexed yet. Index it (get_spec_index / index_specification), '
                        'then read these links again.'}
    reason = {'unresolved_reason': 'cited_section_not_in_indexed_specifications',
              'searched_sources': [{'source_sha256': b['source_sha256'], 'name': b['name'],
                                    'source_read_complete': b['source_read_complete']} for b in books[:5]],
              'absence_claimed': False,
              'next': 'The cited number is not a section heading in the indexed books. It may be renumbered, mistyped '
                      'or in an unindexed book. Treat any candidate as a question for the design team (RFI), not as '
                      'the cited section, and keep the discrepancy visible in scope and pricing.'}
    if pending:
        reason['pending_sources'] = pending[:5]
    return reason


def resolve_section(index, number):
    """Exact number match across the current books. One match resolves; several (two books, a revision kept beside its
    original) stay ambiguous with every candidate; none stays unresolved with same-group candidates to confirm."""
    books, pending = index['books'], index['pending']
    wanted = compact(number)
    base = wanted.split('.')[0]
    exact, parents, nearby = [], [], []
    for book in books:
        for section in book['sections']:
            have = compact(section['number'])
            if not have:
                continue
            if have == wanted:
                exact.append(_target(book, section))
            elif (have == base if '.' in wanted else have.split('.')[0] == base):
                parents.append(_target(book, section))
            elif len(base) == 6 and len(have) >= 6 and have[:3] == base[:3]:
                nearby.append((abs(int(have[:6]) - int(base)), _target(book, section)))
    if exact:
        note = {}
        if len(exact) > 1:
            # T2147-01 prints 03 30 00 CAST-IN-PLACE CONCRETE and 03 30 00 ... (ALTERNATE #1): which governs depends
            # on the alternates taken, never on which heading came first.
            same_book = len({t['source_sha256'] for t in exact}) == 1
            note = {'next': ('This book prints this section number more than once (' +
                             '; '.join(t['title'] for t in exact[:4]) + '). Confirm which applies, for example base '
                             'bid or an accepted alternate, before relying on one.') if same_book else
                            'Several current books print this section. Name the governing book before relying on one.'}
        return {'status': 'resolved' if len(exact) == 1 else 'ambiguous', 'spec_targets': exact,
                'resolution': 'exact_section_number', 'spec_target_count': len(exact), **note}
    if parents:
        return {'status': 'ambiguous', 'spec_targets': parents[:_CANDIDATES], 'spec_target_count': len(parents),
                'resolution': 'related_level_section',
                'next': 'Only a parent or sub-level section matches this number. Confirm which level the drawing means.'}
    group = _masterformat_group(books, base)
    if group:
        return group
    nearby.sort(key=lambda item: item[0])
    return {'status': 'unresolved', 'spec_targets': [], 'resolution': 'no_matching_section',
            **({'spec_candidates': [t for _, t in nearby[:_CANDIDATES]], 'spec_candidate_count': len(nearby),
                'candidate_basis': 'same_masterformat_group_unconfirmed'} if nearby else {}),
            **_not_found(books, pending)}


def _masterformat_group(books, base):
    """A group-level number names the sections beneath it: NN NN 00 (07 41 00 Roof Panels) holds NN NN xx, NN N0 00
    (08 30 00 Specialty Doors) holds NN Nx xx, NN 00 00 holds the division. CSI keynotes cite these levels
    (T2147-01: 07 41 00 -> 07 41 13). A group with nothing beneath it in the books stays unresolved."""
    if len(base) != 6 or base[4:] != '00':
        return None
    prefix = base[:2] if base[2:4] == '00' else base[:3] if base[3] == '0' else base[:4]
    children = [(book, s) for book in books for s in book['sections']
                if compact(s['number']).startswith(prefix) and compact(s['number']).split('.')[0] != base]
    if not children:
        return None
    return {'status': 'resolved', 'resolution': 'masterformat_group', 'target_semantics': 'group',
            'spec_targets': [{'number': s['number'], 'title': s['title'][:80], 'section_id': s['section_id'],
                              'source_sha256': b['source_sha256']} for b, s in children[:_DIVISION_SECTIONS]],
            'spec_target_count': len(children), 'spec_targets_has_more': len(children) > _DIVISION_SECTIONS,
            'next': 'The drawing cites a MasterFormat group; these are the sections beneath it in the current books. '
                    'Read the one that matches the drawing item.'}


def resolve_division(index, division, equivalents=None):
    """The sections a division reference points into, compactly: a division names who furnishes or specifies work,
    so its useful answer is which sections exist, each readable with its source_sha256 and section_id. A 1995-edition
    division (15, 16) is answered with its 2004 successors' sections, labelled as an edition mapping."""
    books, pending = index['books'], index['pending']
    divisions = set(equivalents or [division])
    sections = [(book, s) for book in books for s in book['sections']
                if compact(s['number'])[:2] in divisions and len(compact(s['number']).split('.')[0]) == 6]
    if not sections:
        found = _not_found(books, pending)
        if found['unresolved_reason'] == 'cited_section_not_in_indexed_specifications':
            found.update(unresolved_reason='division_not_in_indexed_specifications',
                         next='The indexed books have no section in this division. Its work may be specified elsewhere '
                              '(another book, the drawings, an owner contract); confirm before pricing it.')
        return {'status': 'unresolved', 'spec_targets': [], 'resolution': 'no_section_in_division', **found}
    mapped = {'resolution': 'legacy_division_equivalent', 'equivalent_divisions': sorted(divisions),
              'edition_note': f'Division {division} is the 1995 MasterFormat numbering; its work is now specified in '
                              f'Divisions {", ".join(sorted(divisions))}. Confirm which section the drawing means.'} if equivalents else {}
    return {'status': 'resolved', 'resolution': 'division_sections', 'target_semantics': 'division', **mapped,
            'spec_targets': [{'number': s['number'], 'title': s['title'][:80], 'section_id': s['section_id'],
                              'source_sha256': b['source_sha256']} for b, s in sections[:_DIVISION_SECTIONS]],
            'spec_target_count': len(sections), 'spec_targets_has_more': len(sections) > _DIVISION_SECTIONS,
            'next': 'A division reference names who furnishes or specifies work, not one requirement. Read the sections '
                    'that apply with read_spec_section(source_sha256, section_id); get_spec_sections lists the rest.'}


def _relationship_groups(reply):
    for entry in reply.get('entries') or []:
        yield entry.get('relationships') or []
    for match in reply.get('matches') or []:
        yield (match.get('row') or {}).get('source_links') or []


def annotate(project_id, reply):
    """Resolve every printed specification citation in a drawing-links or schedule reply, in place."""
    links = [link for group in _relationship_groups(reply) for link in group
             if link.get('kind') in ('spec_reference', 'spec_division_reference')]
    if not links:
        return reply
    try:
        index = directory(project_id)
    except (HTTPException, OSError, ValueError):
        for link in links:
            link.update(status='unresolved', resolution='specification_lookup_failed',
                        next='Specification evidence could not be read now; the citation stays open.')
        return reply
    cache = {}
    for link in links:
        if link.get('source_unverified'):
            # The drawing that prints this citation failed its own source check: it may be replaced or stale,
            # so its citation is not a lead into the specifications.
            link.update(status='unresolved', resolution='drawing_source_unverified', spec_targets=[])
            continue
        key = (link['kind'], link.get('label', ''))
        if key not in cache:
            cache[key] = (resolve_section(index, link.get('label', '')) if link['kind'] == 'spec_reference'
                          else resolve_division(index, link.get('division', ''), link.get('equivalent_divisions')))
        link.update(deepcopy(cache[key]))
    reply['specification_links'] = {'books_indexed': len(index['books']), 'books_pending': len(index['pending']),
                                    'meaning': 'Printed citations matched to current section headings; not applicability.'}
    return reply


@lru_cache(maxsize=16)
def _citation_map(graph_path, signature):
    """Number -> citing drawing roots for one graph file version (path, size, mtime): small, and rebuilt on change."""
    import plan_index
    from reading.source_links import canonical
    graph = plan_index._read_json(Path(graph_path), gz=True) or {}
    graph = graph.get('graph') or {}
    index = graph.get('source_links') or {}
    nodes = {n['id']: n for n in index.get('nodes', [])}
    sheet_numbers = {s['key']: s.get('sheet_no') for s in graph.get('sheets', [])}
    found = {}
    for link in index.get('links', []):
        node = nodes.get(link['source'])
        if link.get('kind') != 'spec_reference' or not node:
            continue
        if node['kind'] == 'row' and link.get('basis') != 'csi_keynote_number':
            continue   # a row repeats its own cell's citation; a CSI keynote's number is the row's own
        roots = found.setdefault(canonical(link.get('label')), {})
        roots.setdefault(node['id'], {'node_id': node['id'], 'kind': node['kind'], 'sheet': node['sheet'],
            'sheet_number': sheet_numbers.get(node['sheet']), 'text': node['text'][:240],
            'text_truncated': len(node['text']) > 240, 'source_sha256': node.get('source_sha256')})
    return {key: tuple(value.values()) for key, value in found.items()}


def drawing_citations(project_id, number, *, limit=8):
    """Drawing roots that print this section number, from the current drawing index. Only the relationship graph is
    read; roots from a replaced or superseded drawing are left out."""
    import plan_index
    import store
    from reading.source_links import canonical
    project = store.PROJECTS_DIR / project_id
    path = plan_index._graph_path(project)
    try:
        stat = path.stat()
    except OSError:
        return {'state': 'drawing_index_unavailable', 'count': 0, 'absence_claimed': False}
    current = {f['sha256'] for f in plan_index.plan_files(project, store.get_project(project_id) or {})
               if not f.get('superseded_by')}
    roots = [c for c in _citation_map(str(path), (stat.st_size, stat.st_mtime_ns)).get(canonical(number), ())
             if c.get('source_sha256') in current]
    return {'state': 'available', 'count': len(roots), 'citations': [dict(c) for c in roots[:limit]],
            'has_more': len(roots) > limit,
            'next_tool': {'name': 'read_drawing_links', 'arguments': {'tag': number, 'limit': 30}},
            'absence_claimed': False,
            'meaning': 'Drawings that print this section number. Not applicability; read the cited drawing text.'}
