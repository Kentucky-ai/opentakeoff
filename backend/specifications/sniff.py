"""Is a PDF a specification book? For files nobody classified by hand (mail the Inbox brought in): the same CSI marks
the spec reader builds sections from (structure.py: SECTION 09 65 13, END OF SECTION, PART 1 - GENERAL, the page
footer), the marks one spec page carries (``_marks``). Sorting a file's pages into drawings and a spec book is the Plan Indexer's
(its result's documents[]); the app does not read pages to sort them. A drawing sheet prints a section number now and then ("SEE SECTION 09 30 00"); a spec page is built
around them."""
from __future__ import annotations

from .structure import END_MARK, FOOTER, PART, SECTION


def _marks(text: str) -> bool:
    lines = text.splitlines()
    if FOOTER.search(text):
        return True
    heads = sum(1 for ln in lines if SECTION.match(ln) or END_MARK.match(ln))
    parts = sum(1 for ln in lines if PART.match(ln))
    return heads >= 1 and (parts >= 1 or len(lines) >= 25) or parts >= 2
