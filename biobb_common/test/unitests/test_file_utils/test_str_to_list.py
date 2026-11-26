"""file_utils.str_to_list: list properties given as a list, a string or None."""
import pytest

from biobb_common.tools import file_utils as fu


@pytest.mark.parametrize("value, expected", [
    (None, []),
    ([], []),
    (["A", "B"], ["A", "B"]),
    (("A", "B"), ["A", "B"]),
    ([{"name": "HIS"}, 61], [{"name": "HIS"}, 61]),
    ("", []),
    ("A", ["A"]),
    ("A B  C", ["A", "B", "C"]),
    ("A, B,,C ", ["A", "B", "C"]),
    # With commas, the spaces are part of the items (ie: paths)
    ("my dir/leaprc.ff14SB, gaff", ["my dir/leaprc.ff14SB", "gaff"]),
])
def test_str_to_list(value, expected):
    assert fu.str_to_list(value) == expected


@pytest.mark.parametrize("value, item_type, expected", [
    (None, int, []),
    ("1 2 3", int, [1, 2, 3]),
    ([4, "5"], int, [4, 5]),
    ("0.2, 1", float, [0.2, 1.0]),
    ([100, 600], float, [100.0, 600.0]),
])
def test_str_to_list_item_type(value, item_type, expected):
    result = fu.str_to_list(value, item_type)
    assert result == expected
    assert all(type(item) is item_type for item in result)


def test_str_to_list_bad_item():
    with pytest.raises(ValueError):
        fu.str_to_list("1 A", int)
