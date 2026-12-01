"""Fractional order keys stay between their bounds without whole-list rewrites."""
import random

import pytest

from collab.order import between


def test_thousand_random_insertions_keep_lexical_order():
    rng = random.Random(42)
    keys = []
    for _ in range(1000):
        position = rng.randrange(len(keys) + 1)
        left = keys[position - 1] if position else None
        right = keys[position] if position < len(keys) else None
        key = between(left, right)
        assert left is None or left < key
        assert right is None or key < right
        keys.insert(position, key)
    assert sorted(keys) == keys
    assert len(set(keys)) == 1000


@pytest.mark.parametrize("left,right", [("z", "a"), ("a", "a"), (None, "0"), ("a!", None)])
def test_invalid_or_exhausted_legacy_bounds_require_rebalance(left, right):
    with pytest.raises(ValueError):
        between(left, right)
