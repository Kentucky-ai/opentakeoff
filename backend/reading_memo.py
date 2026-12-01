"""Per-page title-block citations, computed once per indexed page object.

reading.tools.project_context rebuilt every page's title-block citation on every read tool call: 0.3-0.6 s a call
(benchmark 2026-10-26: read_sheet_text and query_table ~0.9 s each, most of it here). reading/ is part of the plan index's
version key (plan_index._reading_suffix), so a change there re-indexes every project; the memo wraps its two functions
from here instead. Pages come from plan_index's in-memory pages cache, shared and never mutated; a result is reused only
for the very same page object (held with it), so a re-index, which loads new page objects, is computed afresh."""
import reading.tools as _tools

_MAX = 20000
_memo: dict = {}


def _wrap(fn):
    def cached(page, *args):
        # the page's own word and line counts with it: a page edited in place (a test appending a duplicate title) is
        # computed afresh; indexed pages are never edited
        key = (fn.__name__, id(page), len(page.get("items") or ()), len(page.get("lines") or ()), args)
        hit = _memo.get(key)
        if hit is not None and hit[0] is page:
            return hit[1]
        value = fn(page, *args)
        if len(_memo) > _MAX:
            _memo.clear()
        _memo[key] = (page, value)
        return value
    cached.__wrapped__ = fn
    return cached


def install() -> None:
    if not hasattr(_tools.cited_title_block, "__wrapped__"):
        _tools.cited_title_block = _wrap(_tools.cited_title_block)
