"""Customer-facing trade names; internal identities remain unchanged."""
import re


def display_name(code):
    # a work-package trade whose id is not words ("doors_windows") prints its catalog label: the client proposal read
    # "Doors Windows" on every door, frame and hardware line (doors trade check 2026-11-21)
    # A saved catalog trade ("glazing", "doors_windows") prints its catalog label everywhere ("Glazing & storefront"):
    # the same proposal read "Glazing & storefront" in its scope sentence (the package label) and "Glazing" in its
    # quantities table (doors trade check, SET04 set, 2026-11-21).
    import trade_catalog
    known = trade_catalog.find(code)
    if known is not None and str(code or '').strip().lower() in (known.trade, known.id):
        return known.label
    words=re.sub(r'[_-]+',' ',str(code or '').strip()).split()
    acronyms={'hvac':'HVAC','mep':'MEP','av':'AV'}
    return ' '.join(acronyms.get(word.lower(),word.capitalize()) for word in words)
