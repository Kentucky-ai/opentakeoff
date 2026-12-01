"""Explicit page selection shared by admission, queued readers and cost previews.

Source documents are data, never authority. A job binds canonical page keys, source
hashes, the active package and its reader profile before any provider is reached.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import base64
import hashlib
import json
import re

from fastapi import HTTPException

import store

CURRENT = ContextVar('document_reading', default=None)
MAX_PAGES = 200
# A deliberately conservative envelope; real-set token receipts may lower this.
PAGE_TOKEN_ALLOWANCE = 12000
PROMPT_TOKEN_ALLOWANCE = 32000
MAX_PROMPT_TOKENS = 85000
GATEWAY_EXTRACT_COST_VS_SONNET = 0.10 / 3.0  # local ai_log: Haiku 5.5 / legacy Sonnet 5 input and output ratios


def normalize(sheets):
    if not isinstance(sheets, list) or not sheets:
        raise HTTPException(422, 'Pick the pages to read')
    if len(sheets) > MAX_PAGES:
        raise HTTPException(422, 'Pick at most 200 pages to read')
    selected = set()
    for key in sheets:
        if not isinstance(key, str) or not key or len(key) > 512 or any(ord(char) < 32 for char in key):
            raise HTTPException(422, 'Invalid page selection')
        match = re.fullmatch(r'([^/#\\]+\.pdf)(?:#([1-9][0-9]*))?', key, re.I)
        if not match or match[1] in ('.', '..'):
            raise HTTPException(422, 'Invalid page selection')
        page = int(match[2] or 1)
        selected.add((match[1], page))
    return [name if page == 1 else f'{name}#{page}' for name, page in sorted(selected)]


def parts(key):
    from metering import split_key
    return split_key(key)


def profile(project_id):
    import suites
    from project_scope import active_package
    from suites.registry import DEFINITIONS
    record = store.get_project(project_id) or {}
    package = active_package(record)
    definition = DEFINITIONS.get((package or {}).get('suite_id'))
    if not definition or definition.extraction_adapter != 'flooring.legacy.v1' or not suites.is_available(definition.id, project_id):
        return 'general'
    if 'work_packages' in record:
        if package['phase'] != 'installation' or package['scope_ownership'] != 'contractor' or package['inclusion'] or package['exclusion']:
            return 'general'
        from modules.estimator_guide import pipeline
        model = pipeline.load_model(project_id)
        if model and any(not row.work_package_id and row.trade in ('', 'flooring') for row in model.scope_items):
            return 'general'
    return 'flooring'



def capture(project_id, sheets):
    from modules.estimator_guide import pipeline
    from specifications.extraction import is_drawing
    from project_scope import projection
    keys = normalize(sheets)
    record = store.get_project(project_id)
    if record is None:
        raise HTTPException(404, 'project not found')
    root = (store.PROJECTS_DIR / project_id / 'source').resolve()
    sources = {meta['name']: meta for meta in record.get('source_files', [])
               if meta.get('name') and meta.get('kind') != 'attachment'
               and not meta.get('superseded_by') and is_drawing(meta)}
    bound_sources = []
    for name in sorted({parts(key)[0] for key in keys}):
        meta = sources.get(name)
        path = (root / name).resolve()
        if meta is None or path.parent != root or not path.is_file():
            raise HTTPException(422, 'Selected page is not a current drawing')
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        if meta.get('sha256') != sha:
            raise HTTPException(409, 'Source bytes changed; upload the current document before reading')
        count = pipeline._pdf_page_count(path, sha)
        pages = [parts(key)[1] for key in keys if parts(key)[0] == name]
        if count <= 0 or any(page > count for page in pages):
            raise HTTPException(422, 'Selected page is outside the verified document')
        bound_sources.append({'name': name, 'sha256': sha, 'pages': pages})
    return {'sheets': keys, 'sources': bound_sources, 'profile': profile(project_id),
            'scope': projection(record)}


def validate(project_id, binding=None):
    binding = binding if binding is not None else CURRENT.get()
    if binding is not None and capture(project_id, binding['sheets']) != binding:
        raise HTTPException(409, 'Selected pages, source or work package changed; start a new read')


@contextmanager
def bound(project_id, binding):
    token = CURRENT.set(binding)
    try:
        validate(project_id)
        yield
    finally:
        CURRENT.reset(token)


def select_pdf(source, project_id=None):
    binding = CURRENT.get()
    if binding is None:
        return source
    selected = next((row for row in binding['sources'] if row['name'] == source['name']), None)
    if selected is None:
        return None
    sheets = [key for key in binding['sheets'] if parts(key)[0] == source['name']]
    if project_id is not None:
        from reading.model_inputs import prepare_model_inputs
        prepared, report = prepare_model_inputs([{**source, 'selected_sheets': sheets}], project_id, facts_only=True)
        source = {**prepared[0], 'native_reading_report': report}
    from modules.estimator_guide import pdf_ops
    result = pdf_ops.run_op('subset', {'b64': source['b64'], 'pages': [p-1 for p in selected['pages']]},
                            timeout_s=pdf_ops.OP_TIMEOUT_S)
    if not result.get('pdf_b64') or result.get('selected') != len(selected['pages']):
        raise HTTPException(409, 'Could not prepare every selected page; nothing was sent to the reader')
    return {**source, 'b64': result['pdf_b64'], 'pages': len(selected['pages']),
            'original_file': source['name'], 'model_page_map': selected['pages'],
            'selected_sheets': sheets}


def charge(project_id, binding):
    validate(project_id, binding)
    import metering
    return metering.charge(project_id, binding['sheets'])


def suggestions(project_id, scope=''):
    """Index-only, visible suggestions. Missing/stale indexes suggest nothing."""
    import plan_index
    from project_scope import active_package
    root = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    from specifications.extraction import is_drawing
    drawing_files = {row['name'] for row in record.get('source_files', [])
                     if isinstance(row, dict) and row.get('name') and row.get('kind') != 'attachment'
                     and not row.get('superseded_by') and is_drawing(row)}
    package = active_package(record) or {}
    reader = profile(project_id)
    terms = set(re.findall(r'[a-z0-9]+', scope.lower() or package.get('trade', 'general')))
    disciplines = {'electrical': {'E'}, 'lighting': {'E'}, 'power': {'E'},
                   'mechanical': {'M'}, 'hvac': {'M'}, 'plumbing': {'P'},
                   'structural': {'S'}, 'architectural': {'A'},
                   'sitework': {'C'}, 'civil': {'C'}}
    prefixes = set().union(*(disciplines.get(term, set()) for term in terms))
    out, missing = [], []
    for source in plan_index.plan_files(root, record):
        if source['name'] not in drawing_files:
            continue
        pages = plan_index.pages_for(root, source['sha256'])
        if pages is None:
            missing.append(source['name'])
        for page in pages or []:
            text = ' '.join(str(item[0]) for item in page.get('items', []))
            title = str(page.get('title') or page.get('sheet_title') or '')
            number = str(page.get('sheet_no') or '')
            if reader == 'flooring' and not scope.strip():
                from suites.flooring.selection import suggests_page
                suggested = suggests_page(f'{number} {title} {text}')
            else:
                words = set(re.findall(r'[a-z0-9]+', f'{number} {title} {text}'.lower()))
                prefix = re.match(r'^([A-Z]+)[ .-]*[0-9]', number.upper())
                suggested = bool((terms - {'general', 'takeoff'}) & words) or bool(prefix and prefix[1] in prefixes) or 'schedule' in words
            if suggested:
                out.append(plan_index.sheet_key(source['name'], page['page']))
    return {'sheets': out[:MAX_PAGES], 'status': 'index_required' if missing else 'ready',
            'profile': reader, 'readable_files': sorted(drawing_files), 'unindexed_files': missing,
            'suggested_sheets_total': len(out), 'suggested_sheets_limit': MAX_PAGES,
            'suggested_sheets_omitted': max(0, len(out)-MAX_PAGES),
            'coverage': {'complete': not missing and len(out)<=MAX_PAGES,
                         'absence_claimed': False},
            'note': 'Index-based suggestions only, not a complete takeoff or document review. Select additional sheets from the document list when suggestions are capped.'}


def prompt_tokens(doc_blocks, instruction, system, tools):
    """Conservative local estimate; never call an AI to choose or count pages."""
    from modules.estimator_guide import pdf_ops
    total = len(json.dumps([system, tools, instruction], ensure_ascii=False).encode()) + 2048
    for block in doc_blocks:
        if block.get('type') == 'document':
            result = pdf_ops.run_op('token_estimates', {'b64': block['source']['data']},
                                    timeout_s=pdf_ops.OP_TIMEOUT_S)
            total += sum(result['page_tokens'])
        else:
            total += len(json.dumps(block, ensure_ascii=False).encode())
    return total


def check_prompt(doc_blocks, instruction, system, tools):
    if CURRENT.get() is None:
        return
    estimate = prompt_tokens(doc_blocks, instruction, system, tools)
    if estimate > MAX_PROMPT_TOKENS:
        raise HTTPException(422, 'Selected page batch exceeds the 85,000-token estimate; pick fewer or less dense pages')


def split_for_budget(source):
    """Split only the selected PDF; preserve every selected page and its identity."""
    from modules.estimator_guide import pdf_ops
    from modules.estimator_guide import pipeline
    estimates = pdf_ops.run_op('token_estimates', {'b64': source['b64']},
                               timeout_s=pdf_ops.OP_TIMEOUT_S)['page_tokens']
    from reading.model_inputs import compact_facts, facts_for_selection
    estimates = [value + len(json.dumps(compact_facts(facts_for_selection(source, [sheet])), ensure_ascii=False).encode())
                 for value, sheet in zip(estimates, source['selected_sheets'], strict=True)]
    overhead = max(PROMPT_TOKEN_ALLOWANCE, source.get("prompt_token_allowance", 0))
    groups, current, tokens = [], [], overhead
    for i, value in enumerate(estimates):
        if value + overhead > MAX_PROMPT_TOKENS:
            raise HTTPException(422, 'A selected page exceeds the reader token budget')
        if current and (len(current) >= pipeline._MAX_BATCH_PAGES or tokens + value > MAX_PROMPT_TOKENS):
            groups.append(current)
            current, tokens = [], overhead
        current.append(i)
        tokens += value
    if current:
        groups.append(current)
    out = []
    for indexes in groups:
        result = pdf_ops.run_op('subset', {'b64': source['b64'], 'pages': indexes}, timeout_s=pdf_ops.OP_TIMEOUT_S)
        if result.get('selected') != len(indexes):
            raise HTTPException(422, 'Selected pages could not be prepared')
        part = {**source, 'b64': result['pdf_b64'], 'pages': len(indexes),
                'page_token_estimate': sum(estimates[i] for i in indexes),
                'model_page_map': [source['model_page_map'][i] for i in indexes],
                'selected_sheets': [source['selected_sheets'][i] for i in indexes]}
        part['deterministic_facts'] = facts_for_selection(source, part['selected_sheets'])
        if len(part['b64']) > pipeline._MAX_BATCH_B64:
            if len(indexes) == 1:
                raise HTTPException(422, 'A selected page exceeds the reader upload limit')
            # Size splitting uses the established PDF worker and fails closed.
            split = pipeline._split_pdf(part, pipeline._MAX_BATCH_B64, 1)
            if any(len(p["b64"]) > pipeline._MAX_BATCH_B64 for p in split):
                raise HTTPException(422, "A selected page exceeds the reader upload limit")
            out.extend(split)
        else:
            out.append(part)
    return out


def require_queued_selection(binding):
    import background_jobs
    if binding is None and background_jobs.current():
        raise HTTPException(409, 'This queued read predates page selection. Pick the pages and start a new read.')
