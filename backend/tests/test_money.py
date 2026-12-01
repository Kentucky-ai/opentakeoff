import pytest

from money import decimal, extension, money, text


def test_decimal_not_binary_and_half_up():
    assert text(decimal("0.1") + decimal("0.2")) == "0.30"
    assert text("1.005") == "1.01" and text("-1.005") == "-1.01"
    assert extension("0.3", "0.1") == money("0.03")
    assert text(extension(-2, 5)) == "-10.00"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e13", True, None, "oops"])
def test_invalid_values(value):
    with pytest.raises(ValueError):
        decimal(value)


def test_negative_unit_cost_refused():
    with pytest.raises(ValueError):
        extension(1, -1)
