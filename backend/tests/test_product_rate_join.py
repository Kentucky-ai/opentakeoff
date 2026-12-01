"""A SPEC'd row prices off its PRODUCT, not off its label.

`product_key` is the exact identity of what gets ordered — the estimator picked it
from the Sourcebook. The rate card is keyed by the label the company's own sheet uses,
and the two spell the same product differently: a spec'd row reads "Acme Thinset (50 lb
bag)" while the card carries "acme standard thinset 50#". A label join misses a rate
that is sitting right there, and a bid's mortar and grout price at nothing.

`rate_card_key` on the Sourcebook product is the bridge — identity, never a dollar.
Nothing is fuzzy-matched: a prefix whose carded matches DISAGREE on price refuses,
because choosing among them would be the guess this exists to avoid.

All rates here are FICTITIOUS placeholders.
"""
import pytest

import pricing as pricing_mod
from modules.estimator_guide.model import EstimateLine
from test_sourcebook import install_sourcebook

# the real reader, kept before the autouse fixture stubs it
_READ_RATE_CARD_KEYS = pricing_mod._rate_card_keys_by_product.__wrapped__


@pytest.fixture(autouse=True)
def _fake_sourcebook(monkeypatch):
    monkeypatch.setattr(pricing_mod, "_rate_card_keys_by_product", lambda: {
        "vendor/mortar": "vendor mortar 44# gray",      # one exact card row
        "vendor/grout": "vendor grout",                 # carded once per colour
        "vendor/split": "vendor split",                 # carded at two different prices
        "vendor/absent": "vendor nothing like this",    # on no card row at all
    })


_CARD = {"source": "test", "stub": False, "flat": None, "by_role": {"sundry": 1.0}, "items": {
    "vendor mortar 44# gray": 7.0,
    "vendor grout 100 white": 9.0, "vendor grout 200 slate": 9.0, "vendor grout 300 iron": 9.0,
    "vendor split small": 3.0, "vendor split large": 11.0,
    "some other label": 5.0,
}}


def _line(product_key="", item="Spec'd row (some package)", role="sundry"):
    return EstimateLine(id="EL-1", item=item, role=role, unit="bag", qty=10.0,
                        product_key=product_key)


def test_an_exact_card_row_prices_the_specd_product():
    """The row's own label matches nothing on the card — the product does."""
    assert pricing_mod.unit_price_for(_line("vendor/mortar"), _CARD) == (7.0, "product:vendor/mortar")


def test_a_product_carded_once_per_colour_prices_when_they_all_agree():
    """Colour is what gets ORDERED, not what sets the price. One number, so the
    prefix resolves it without anyone choosing a colour."""
    assert pricing_mod.unit_price_for(_line("vendor/grout"), _CARD) == (9.0, "product:vendor/grout")


def test_carded_prices_that_disagree_refuse_rather_than_pick_one():
    """The whole point. Two card rows under one prefix at different prices is a
    question, and answering it by picking one is a silently wrong bid."""
    price, how = pricing_mod.unit_price_for(_line("vendor/split"), _CARD)
    assert (price, how) == (None, "unmatched"), (price, how)   # falls through — and stays UNPRICED (no role guess)


def test_a_product_on_no_card_row_falls_through_untouched():
    assert pricing_mod.unit_price_for(_line("vendor/absent"), _CARD) == (None, "unmatched")


def test_the_label_still_wins_for_a_row_with_no_product():
    """Nothing about the un-spec'd path moves — the product join only adds a
    stronger key when one exists."""
    assert pricing_mod.unit_price_for(_line(item="Some other label"), _CARD) == (5.0, "item")


def test_the_stub_is_still_the_stub():
    stub = {**_CARD, "flat": 1.0}
    assert pricing_mod.unit_price_for(_line("vendor/mortar"), stub) == (1.0, "stub")


def test_the_workspace_sourcebook_rate_card_keys_are_read_normalized(tmp_path, monkeypatch):
    """The bridge is read off the company's own Sourcebook: only products that state a
    rate_card_key join, and the key is normalized the way card labels are."""
    install_sourcebook(tmp_path, monkeypatch)
    keys = _READ_RATE_CARD_KEYS()
    assert keys == {"acme/thinset": "acme standard thinset 50#"}
    card = {**_CARD, "items": {"acme standard thinset 50#": 7.0}}
    monkeypatch.setattr(pricing_mod, "_rate_card_keys_by_product", lambda: keys)
    assert pricing_mod.unit_price_for(_line("acme/thinset"), card) == (7.0, "product:acme/thinset")


def test_a_blank_tenant_has_no_bridge_and_nothing_breaks(tmp_path, monkeypatch):
    from test_sourcebook import empty_sourcebook
    empty_sourcebook(tmp_path, monkeypatch)
    assert _READ_RATE_CARD_KEYS() == {}
