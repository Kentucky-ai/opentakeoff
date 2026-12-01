"""Attach cited row context to literal code searches without losing text hits."""
import json
import re

_CODE = re.compile(r'^(?:[A-Za-z]{1,12}[ ._-]*\d[A-Za-z0-9._-]{0,20}|\d{1,5}|\d{1,2}-[A-Za-z]{1,8}-?\d[A-Za-z0-9-]{0,12})$')


def is_code_query(query):
    return isinstance(query, str) and bool(_CODE.fullmatch(query.strip()))


def attach_rows(result, query, lookup, *, sheet_id='', budget=6000):
    """Whole rows only; a shortened page exposes the correct next row offset.

    Original text results remain intact. Lookup errors never become invented
    source matches or absence claims. The caller enforces source freshness.
    """
    if not isinstance(result, dict) or not is_code_query(query):
        return result
    indexed = lookup({'row_key': query.strip(), 'sheet_id': sheet_id, 'limit': 5, 'offset': 0, 'include_cells': True})
    if not isinstance(indexed, dict) or not indexed.get('matches'):
        return result
    rows = []
    for match in indexed['matches']:
        row = match.get('row', {})
        cells = row.get('all_cells', row.get('cells', {}))
        candidate = {**match, 'row': {key: value for key, value in row.items() if key != 'all_cells'}}
        candidate['row']['cells'] = cells
        if len(json.dumps([*rows, candidate], ensure_ascii=False).encode()) > budget:
            break
        rows.append(candidate)
    total = indexed.get('count', len(indexed['matches']))
    more = bool(indexed.get('has_more') or len(rows) < len(indexed['matches']))
    context = {'indexed_rows': rows, 'indexed_rows_total': total,
            'indexed_rows_has_more': more, 'indexed_rows_next_offset': len(rows) if more else None,
            'indexed_rows_coverage': indexed.get('coverage', {}),
            'indexed_rows_notice': 'Exact code rows are original source cells, including blanks and separate categories. '
                'Use the assignment column to select the applicable category; repeated codes in different categories are distinct entries, not by themselves a conflict. '
                'Use these definitions before interpreting text occurrences. For remaining rows use query_table '
                'with this row_key and indexed_rows_next_offset. Positive rows do not establish source absence or scope completeness.',
            }
    return {**context, **{key:value for key,value in result.items() if key not in context}}
