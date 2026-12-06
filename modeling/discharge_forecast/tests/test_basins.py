import pytest

from clp_q.basins import assert_no_excluded, load_excluded


def test_nested_poudre_basins_are_excluded():
    ex = load_excluded()
    assert {"camels_06746095", "hysets_06748600", "hysets_06614800"} <= ex


def test_basin_list_with_poudre_tributary_rejected():
    with pytest.raises(ValueError, match="L15"):
        assert_no_excluded(["camels_01013500", "hysets_06748600"])
