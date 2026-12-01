"""frontend/src/lib/tradeWords.js is the trade catalog's labels for the screen: every catalog trade (its id and its
package trade) prints there as the catalog labels it (doors trade check 2026-11-21: "doors_windows" read as code)."""
import json
import re
from pathlib import Path

import trade_catalog


def test_the_screen_words_are_the_catalog_labels():
    src = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "tradeWords.js").read_text()
    body = src[src.index("TRADE_WORDS = Object.freeze({") + len("TRADE_WORDS = Object.freeze("):src.index("});") + 1]
    words = json.loads(re.sub(r",\s*}$", "}", body.strip()))
    for t in (trade_catalog.GENERAL, *trade_catalog.TRADES):
        assert words[t.id] == t.label and words[t.trade] == t.label
    assert words["doors_windows"] == "Doors & windows"
