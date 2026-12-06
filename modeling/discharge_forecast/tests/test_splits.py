import pytest

from clp_q.splits import assert_config_avoids_test, load_splits, validate_splits


def test_project_splits_are_consistent():
    validate_splits(load_splits())


def test_config_touching_T1_is_refused():
    cfg = {"train_start_date": "01/10/2000", "train_end_date": "30/09/2023"}
    with pytest.raises(ValueError, match="locked test"):
        assert_config_avoids_test(cfg)


def test_clean_stage_b_config_passes():
    cfg = {
        "train_start_date": "01/10/2000", "train_end_date": "30/09/2016",
        "validation_start_date": "01/10/2016", "validation_end_date": "30/09/2022",
    }
    assert_config_avoids_test(cfg)
