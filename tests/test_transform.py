import numpy as np
import pandas as pd
import pytest

from nba_etl.db import _python_value
from nba_etl.transform import (
    add_matchup_fields,
    build_games,
    is_home_game,
    merge_base_and_advanced,
    normalize_columns,
    parse_height,
    snake_case,
    to_int_or_none,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("FG_PCT", "fg_pct"),
        ("PTS", "pts"),
        ("WinPCT", "win_pct"),
        ("TeamID", "team_id"),
        ("strCurrentStreak", "str_current_streak"),
        ("L10", "l10"),
        ("OppPointsPG", "opp_points_pg"),
    ],
)
def test_snake_case(raw, expected):
    assert snake_case(raw) == expected


def test_normalize_columns_applies_renames_after_snake_case():
    df = pd.DataFrame(columns=["PERSON_ID", "TeamName"])
    assert list(normalize_columns(df, {"person_id": "player_id"}).columns) == ["player_id", "team_name"]


@pytest.mark.parametrize(("height", "inches"), [("6-9", 81), ("7-0", 84), ("", None), (None, None), ("6'9", None)])
def test_parse_height(height, inches):
    assert parse_height(height) == inches


def test_to_int_or_none():
    assert to_int_or_none("250") == 250
    assert to_int_or_none("") is None
    assert to_int_or_none(None) is None


def test_is_home_game():
    assert is_home_game("LAL vs. BOS")
    assert not is_home_game("LAL @ BOS")


def _team_logs():
    return pd.DataFrame(
        {
            "game_id": ["001", "001", "002", "002"],
            "team_id": [1, 2, 2, 1],
            "matchup": ["LAL vs. BOS", "BOS @ LAL", "BOS vs. LAL", "LAL @ BOS"],
            "pts": [110, 104, 99, 101],
            "season": "2024-25",
            "season_type": "Regular Season",
            "game_date": ["2024-10-22", "2024-10-22", "2024-11-01", "2024-11-01"],
        }
    )


def test_add_matchup_fields():
    out = add_matchup_fields(_team_logs(), {"LAL": 1, "BOS": 2})
    assert out["is_home"].tolist() == [True, False, True, False]
    assert out["opponent_team_id"].tolist() == [2, 1, 1, 2]


def test_add_matchup_fields_resolves_historical_abbreviations():
    # Seattle's id now belongs to OKC; 'SEA' is only known from the season's own logs.
    logs = pd.DataFrame(
        {
            "team_id": [60, 1],
            "team_abbreviation": ["SEA", "LAL"],
            "matchup": ["SEA vs. LAL", "LAL @ SEA"],
        }
    )
    out = add_matchup_fields(logs, {"OKC": 60, "LAL": 1})
    assert out["opponent_team_id"].tolist() == [1, 60]
    assert out["opponent_abbreviation"].tolist() == ["LAL", "SEA"]


def test_build_games_pairs_home_and_away():
    games = build_games(add_matchup_fields(_team_logs(), {"LAL": 1, "BOS": 2})).set_index("game_id")
    assert games.loc["001", ["home_team_id", "away_team_id", "winner_team_id"]].tolist() == [1, 2, 1]
    assert games.loc["002", ["home_team_id", "away_team_id", "winner_team_id"]].tolist() == [2, 1, 1]


def test_build_games_keeps_neutral_site_games():
    # International / NBA Cup games list both teams as away.
    logs = pd.DataFrame(
        {
            "game_id": ["003", "003"],
            "team_id": [7, 3],
            "matchup": ["WAS @ MIA", "MIA @ WAS"],
            "pts": [98, 118],
            "season": "2024-25",
            "season_type": "Regular Season",
            "game_date": "2024-11-02",
        }
    )
    games = build_games(add_matchup_fields(logs, {"WAS": 7, "MIA": 3}))
    assert len(games) == 1
    row = games.iloc[0]
    assert bool(row["neutral_site"])
    assert (row["home_team_id"], row["away_team_id"], row["winner_team_id"]) == (3, 7, 3)


def test_build_games_regular_games_are_not_neutral():
    games = build_games(add_matchup_fields(_team_logs(), {"LAL": 1, "BOS": 2}))
    assert not games["neutral_site"].any()


def test_merge_base_and_advanced_prefers_base_columns():
    base = pd.DataFrame({"player_id": [1], "gp": [82], "fg_pct": [0.5]})
    adv = pd.DataFrame({"player_id": [1], "gp": [99], "ts_pct": [0.6]})
    merged = merge_base_and_advanced(base, adv, ["player_id"])
    assert merged.to_dict("records") == [{"player_id": 1, "gp": 82, "fg_pct": 0.5, "ts_pct": 0.6}]


@pytest.mark.parametrize(
    ("value", "expected"),
    [(np.int64(5), 5), (np.float64(12.0), 12), (1.5, 1.5), (float("nan"), None), (None, None), ("x", "x")],
)
def test_python_value(value, expected):
    result = _python_value(value)
    assert result == expected and type(result) is type(expected)
