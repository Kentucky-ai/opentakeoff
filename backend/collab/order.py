"""Dense ASCII order keys; a whole-document adapter can rebalance legacy keys."""
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def between(left: str | None, right: str | None) -> str:
    if left is not None and right is not None and left >= right:
        raise ValueError("order bounds must increase")
    if any(key is not None and any(char not in ALPHABET for char in key) for key in (left, right)):
        raise ValueError("legacy order key needs rebalancing")
    prefix, offset = "", 0
    while len(prefix) < 250:
        lower = ALPHABET.index(left[offset]) if left and offset < len(left) else 0
        if right is not None and offset >= len(right):
            raise ValueError("order interval needs rebalancing")
        upper = ALPHABET.index(right[offset]) if right is not None else len(ALPHABET) - 1
        if upper - lower > 1:
            return prefix + ALPHABET[(lower + upper) // 2]
        prefix += ALPHABET[lower]
        if upper > lower:
            right = None
        offset += 1
    raise ValueError("order key needs rebalancing")
