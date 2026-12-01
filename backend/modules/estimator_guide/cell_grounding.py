"""Conservative field validation against original native table rows.

Matching text elsewhere on a drawing is not evidence for a schedule field.
Conflicting duplicate tags are held, including conflicts between blank/nonblank.
"""
import re


def _key(value):
    return re.sub(r'[^A-Z0-9]', '', str(value or '').upper())


_HEADERS = {
    'tag': {'TAG', 'KEY', 'KEYNAME', 'MARK', 'FINISH'},
    'description': {'TYPE', 'DESCRIPTION', 'MATERIALTYPE'},
    'manufacturer': {'MANUFACTURER', 'MFR', 'MANUF'},
    'product': {'SERIES', 'PRODUCT', 'MODEL', 'STYLENAME'},
    'color': {'COLOR', 'COLOUR', 'COLORFINISH', 'COLORPATTERN'},
    'size': {'SIZE', 'DIMENSIONS'},
    'remarks': {'REMARKS', 'COMMENTS'},
}


def ground_schedule(rows, facts):
    """Correct only unique native cells, and expose every change for review.

    Other readers retain their native row/cell data without a finish-schema mapping.
    Never infer a value from another row, an OCR table, or an unmatched source file.
    """
    indexed = {}
    for fact in facts:
        if fact.get('type') != 'table' or fact.get('source') != 'native_vectorgrid':
            continue
        cells = fact.get('raw_cells', [])
        grid = {}
        for cell in cells:
            if cell.get('row') is not None and cell.get('column') is not None:
                grid.setdefault(cell['row'], {})[cell['column']] = cell
        headers = {}
        for row_number in sorted(grid):
            row = grid[row_number]
            detected = {field: column for column, cell in row.items()
                        for field, aliases in _HEADERS.items() if _key(cell.get('text')) in aliases}
            if 'tag' in detected and len(detected) >= 3:
                headers = detected
                continue
            if not headers:
                continue
            tag = _key(row.get(headers['tag'], {}).get('text'))
            if not tag or not re.search(r'\d', tag):
                continue
            indexed.setdefault(tag, []).append((fact, row_number, row, headers.copy()))
    corrections = []
    for row in rows:
        candidates = indexed.get(_key(row.get('tag')), [])
        source_file = row.get('source_file')
        if source_file:
            candidates = [c for c in candidates if c[0]['sheet'].split('#')[0] == source_file]
        if not candidates:
            continue
        reasons = list(row.get('review_reasons') or [])
        for field in ('description', 'manufacturer', 'product', 'color', 'size', 'remarks'):
            supplied = [(fact, number, cells.get(headers[field], {}))
                        for fact, number, cells, headers in candidates if field in headers]
            if not supplied:
                continue
            values = {str(cell.get('text') or '').strip() for _, _, cell in supplied}
            # Blank is authoritative: it is not permission to copy a neighboring cell.
            ambiguous = len(values) != 1
            expected = '' if ambiguous else next(iter(values))
            actual = str(row.get(field) or '').strip()
            if not ambiguous and actual == expected:
                continue
            row[field] = expected
            reason = f'unverified:{field}' if ambiguous else f'native_cell_corrected:{field}'
            if reason not in reasons:
                reasons.append(reason)
            corrections.append({'tag': row.get('tag'), 'field': field, 'previous': actual,
                                'value': expected, 'ambiguous': ambiguous,
                                'cells': [{'sheet': fact['sheet'], 'row': number,
                                           'column': cell.get('column'), 'bbox': cell.get('bbox')}
                                          for fact, number, cell in supplied]})
        if reasons:
            row.update(needs_review=True, confidence='review', review_reasons=reasons)
    return corrections


def sync_derived_products(raw, corrections):
    """Do not let a stale derived product override a corrected/held schedule cell."""
    changed = {(_key(item['tag']), item['field']): item for item in corrections
               if item['field'] in ('product', 'manufacturer')}
    for product in raw.get('products') or []:
        tag = _key(product.get('tag'))
        for field, target in (('product', 'name'), ('manufacturer', 'manufacturer')):
            correction = changed.get((tag, field))
            if correction is not None:
                product[target] = correction['value']
