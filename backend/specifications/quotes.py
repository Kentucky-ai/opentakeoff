"""Exact extracted-text citations. Matching text does not certify OCR or meaning."""
from __future__ import annotations

from urllib.parse import quote as urlquote

from fastapi import HTTPException

from .contracts import digest
from .reads import context_ids, serialized_size
from . import storage


def verify(generation, clause_id, text, *, start_offset=None):
    clause = next((c for c in generation.clauses if c.id == clause_id), None)
    if clause is None:
        raise HTTPException(404, 'Source clause not found')
    if not text or len(text) > 4000:
        raise HTTPException(422, 'Quote must contain 1–4000 exact source characters')
    if start_offset is None:
        start_offset = clause.text_raw.find(text)
        if start_offset >= 0 and clause.text_raw.find(text, start_offset + 1) >= 0:
            raise HTTPException(422, 'Quote occurs more than once; provide its Unicode start_offset')
    end = start_offset + len(text)
    if start_offset < 0 or end > len(clause.text_raw) or clause.text_raw[start_offset:end] != text:
        raise HTTPException(422, 'Quote does not exactly match this source clause')
    if ((start_offset and text[0].isalnum() and clause.text_raw[start_offset-1].isalnum()) or
            (end < len(clause.text_raw) and text[-1].isalnum() and clause.text_raw[end].isalnum()) or
            (start_offset >= 2 and text[0].isdigit() and clause.text_raw[start_offset-1] == '.' and clause.text_raw[start_offset-2].isdigit()) or
            (end + 1 < len(clause.text_raw) and text[-1].isdigit() and clause.text_raw[end] == '.' and clause.text_raw[end+1].isdigit())):
        raise HTTPException(422, 'Quote must not cut through a source word or decimal value')
    blocks = {b.id: b for b in generation.blocks}
    citations = [c.model_dump(mode='json') for identifier in clause.block_ids for c in blocks[identifier].citations]
    # These are extracted clause lines, not invented printed-PDF line numbers.
    identity = {'source_sha256': generation.source_sha256, 'generation_id': generation.id,
                'clause_id': clause_id, 'start_offset': start_offset, 'end_offset': end,
                'offset_unit': 'unicode_code_points'}
    return {**identity, 'citation_id': 'spec-quote-' + digest(identity), 'quote': text,
            'verified_against': 'indexed_text', 'source_image_verified': False,
            'extracted_clause_line_start': clause.text_raw.count('\n', 0, start_offset) + 1,
            'extracted_clause_line_end': clause.text_raw.count('\n', 0, end - 1) + 1,
            'line_number_basis': 'extracted_clause_text', 'printed_pdf_lines_known': False,
            'full_clause_quoted': start_offset == 0 and end == len(clause.text_raw),
            'citations': citations, 'highlight_precision': 'source_block',
            'quality_flags': list(clause.quality_flags)}


CONTEXT_CLAUSES = 6
CONTEXT_CHARS = 2500


def read(project_id, sha, generation_id, clause_id, text, *, start_offset=None, budget=12000):
    generation = storage.load(project_id, sha)
    if generation is None or generation.id != generation_id:
        raise HTTPException(409, 'Source generation changed; retrieve current evidence before quoting')
    verified = verify(generation, clause_id, text, start_offset=start_offset)
    row, _ = storage.source(project_id, sha)
    pages = sorted({c['page_ordinal'] for c in verified['citations']})
    verified['source_name'] = row['name']
    verified['source_url'] = f'/api/projects/{urlquote(project_id, safe="")}/specifications/source?source_sha256={sha}#page={pages[0]}'
    context = context_ids(generation, clause_id)
    reply = {'schema': 'opentakeoff.spec_quote.v1',
             'source_sha256': generation.source_sha256, 'generation_id': generation.id,
             'verified_quote': verified,
             'context_clause_ids': context[:20],
             'context_clause_count': len(context),
             'required_context_omitted': bool(context),
             'referenced_sections_not_fully_read': any(r.kind == 'section' for c in generation.clauses if c.id == clause_id for r in c.references),
             'source_coverage': generation.coverage_summary(), 'interpretation_complete': False,
             'absence_claimed': False, 'token_count_method': 'utf8_bytes_upper_bound',
             'token_count_upper_bound': budget}
    # the governing context clauses, verbatim, while they fit: the agent read each one back with read_spec_clause, a
    # round per quote (held-out set 6, 2026-10-26); without room they stay ids only, as before
    clauses = {c.id: c for c in generation.clauses}
    shown, used = [], 0
    for identifier in context[:CONTEXT_CLAUSES]:
        text = clauses[identifier].text_raw if identifier in clauses else ''
        if text and used + len(text) <= CONTEXT_CHARS:
            shown.append({'clause_id': identifier, 'text': text})
            used += len(text)
    if shown:
        # required_context_omitted keeps its meaning (the quote alone leaves governing context out); the clauses
        # themselves ride beside it, and context_clauses_complete says whether all of them fit
        trial = {**reply, 'context_clauses': shown, 'context_clauses_complete': len(shown) == len(context)}
        trial['token_count_upper_bound'] = serialized_size(trial)
        if trial['token_count_upper_bound'] <= budget:
            reply = trial
    reply['token_count_upper_bound'] = serialized_size(reply)
    if reply['token_count_upper_bound'] > budget:
        required = reply['token_count_upper_bound']
        # Provenance and coverage can dominate even a tiny quote. Shortening
        # source words cannot fix that; tell the caller whether an exact retry
        # fits the supported ceiling without dropping any citation metadata.
        raise HTTPException(422, {
            'code': 'spec_quote_budget_exceeded',
            'message': ('Retry this exact quote with a larger response budget.'
                        if required <= 12000 else
                        'This quote and its provenance exceed the supported response budget; read the source clause and original PDF.'),
            'requested_budget': budget, 'required_budget': required,
            'maximum_budget': 12000, 'retryable_with_larger_budget': required <= 12000,
        })
    return reply
