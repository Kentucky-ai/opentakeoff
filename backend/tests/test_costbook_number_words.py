"""A Library number the server refuses says why in the person's words (live test 81: a huge Library price showed the raw
"unit_cost must be a finite non-negative number")."""
import pytest

import company_library as lib
import costbook


@pytest.mark.parametrize("raw,words", [
    ("99999999999999", "Unit cost is too large (got 99999999999999): the most it can be is 1,000,000,000,000"),
    ("99,999,999,999,999", "Unit cost is too large"),
    ("1e400", "Unit cost is too large"),
    ("-2", "Unit cost must be 0 or more (got -2)"),
    ("abc", "Unit cost must use a decimal point"),
])
def test_unit_cost_refusals_read_plainly(raw, words):
    with pytest.raises(lib.LibraryError) as err:
        costbook._number(raw, "unit_cost")
    assert err.value.message.startswith(words), err.value.message
    assert "unit_cost" not in err.value.message and "finite" not in err.value.message


def test_a_positive_field_says_more_than_zero():
    with pytest.raises(lib.LibraryError) as err:
        costbook._number("0", "units_per_hour", positive=True)
    assert err.value.message == "Units per hour must be more than 0 (got 0)"


def test_the_largest_number_still_saves():
    assert costbook._number("1,000,000,000,000", "unit_cost") == 1e12
    assert costbook._number("4.25", "unit_cost") == 4.25
