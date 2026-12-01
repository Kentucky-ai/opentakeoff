"""Align per-path CAD layer facts with the PDF reader's content events.

The PDF boundary resolves OCG/OCMD dictionaries, nested marked content,
visibility and form resources. Innermost OC scope wins; ambiguous membership
stays unclaimed. Any parse or alignment uncertainty withholds all layer facts.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import pdfdoc

UNCLAIMED = "\x00unclaimed"


@lru_cache(maxsize=8)
def _attribution_cached(path_str, page_no, mtime_ns, engine):
    with pdfdoc.open_pdf(path_str, engine=engine) as doc:
        return tuple((event['kind'], event['layer']) for event in pdfdoc._path_events(doc[page_no], layers_only=True)
                     if event['visible'])


def drawing_layers(path: Path, page_no: int, drawings: list) -> list | None:
    """Align optional-content facts; withhold everything on any uncertainty."""
    try:
        events = _attribution_cached(str(path), page_no, path.stat().st_mtime_ns, pdfdoc.engine_name())
    except Exception:
        return None
    kinds = ['clip' if d.get('type') == 'clip' else 'paint'
             for d in drawings if d.get('type') != 'group']
    if len(kinds) != len(events) or any(k != e[0] for k, e in zip(kinds, events)):
        return None
    it = iter(events)
    return [None if d.get('type') == 'group' else next(it)[1] for d in drawings]
