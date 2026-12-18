from datetime import date

import pytest

from nba_etl.seasons import (
    current_season_start,
    last_n_seasons,
    parse_seasons,
    season_start_year,
    season_string,
)


def test_season_string_handles_century_rollover():
    assert season_string(2024) == "2024-25"
    assert season_string(1999) == "1999-00"


def test_season_start_year_validates_format():
    assert season_start_year("2024-25") == 2024
    with pytest.raises(ValueError):
        season_start_year("2024")
    with pytest.raises(ValueError):
        season_start_year("2024-26")


@pytest.mark.parametrize(
    ("today", "expected"),
    [(date(2026, 12, 18), 2026), (date(2027, 4, 1), 2026), (date(2026, 9, 30), 2025)],
)
def test_current_season_start(today, expected):
    assert current_season_start(today) == expected


def test_last_n_seasons():
    assert last_n_seasons(3, date(2026, 12, 18)) == ["2024-25", "2025-26", "2026-27"]


def test_parse_seasons_ranges_and_lists():
    assert parse_seasons("2017-18:2019-20") == ["2017-18", "2018-19", "2019-20"]
    assert parse_seasons("2019-20, 2017-18:2018-19, 2019-20") == ["2019-20", "2017-18", "2018-19"]


def test_parse_seasons_rejects_backwards_range():
    with pytest.raises(ValueError):
        parse_seasons("2020-21:2019-20")
