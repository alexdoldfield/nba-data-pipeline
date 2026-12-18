"""Pure DataFrame transformations. No network or database access, so it's easy to test."""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def snake_case(name: str) -> str:
    """'FG_PCT' -> 'fg_pct', 'WinPCT' -> 'win_pct', 'TeamID' -> 'team_id'."""
    if name.isupper() or "_" in name:
        return name.lower()
    return _CAMEL_RE.sub("_", name).lower()


def normalize_columns(df: pd.DataFrame, rename: dict[str, str] | None = None) -> pd.DataFrame:
    """snake_case every column, then apply explicit renames (keys are snake_case)."""
    out = df.rename(columns=snake_case)
    if rename:
        out = out.rename(columns=rename)
    return out


def parse_height(height: object) -> int | None:
    """'6-9' -> 81 inches. Returns None for blanks or unexpected formats."""
    if not isinstance(height, str):
        return None
    match = re.fullmatch(r"\s*(\d+)-(\d+)\s*", height)
    if not match:
        return None
    return int(match.group(1)) * 12 + int(match.group(2))


def to_int_or_none(value: object) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def is_home_game(matchup: str) -> bool:
    """'LAL vs. BOS' is a home game for LAL; 'LAL @ BOS' is an away game."""
    return " vs. " in matchup


def add_matchup_fields(team_logs: pd.DataFrame, abbr_to_id: dict[str, int]) -> pd.DataFrame:
    """Add is_home and opponent_team_id to normalized team or player game logs."""
    out = team_logs.copy()
    out["is_home"] = out["matchup"].map(is_home_game)
    opponent_abbr = out["matchup"].str.split().str[-1]
    out["opponent_team_id"] = opponent_abbr.map(abbr_to_id)
    return out


def build_games(team_logs: pd.DataFrame) -> pd.DataFrame:
    """Collapse the two team rows of each game into one games row.

    Expects normalized team logs that already have is_home (see add_matchup_fields).

    Neutral-site games (international games, NBA Cup knockout rounds in Las Vegas)
    list *both* teams as away ('@'). They are kept with neutral_site = True, and the
    lower team_id is labelled "home" so the assignment is stable across reloads.
    Games missing a side (shouldn't happen, but the API isn't perfect) are dropped.
    """
    logs = team_logs.copy()
    home_rows = logs.groupby("game_id")["is_home"].transform("sum")
    logs["neutral_site"] = home_rows != 1
    # For neutral games, treat the lower team_id as the nominal home side.
    lowest_id = logs.groupby("game_id")["team_id"].transform("min")
    logs["side_home"] = np.where(logs["neutral_site"], logs["team_id"] == lowest_id, logs["is_home"])

    cols = ["game_id", "team_id", "pts"]
    home = logs.loc[logs["side_home"], cols + ["season", "season_type", "game_date", "neutral_site"]]
    away = logs.loc[~logs["side_home"], cols]
    games = home.merge(away, on="game_id", suffixes=("_home", "_away"))
    games = games.rename(
        columns={
            "team_id_home": "home_team_id",
            "team_id_away": "away_team_id",
            "pts_home": "home_pts",
            "pts_away": "away_pts",
        }
    )
    games["winner_team_id"] = np.where(
        games["home_pts"] > games["away_pts"], games["home_team_id"], games["away_team_id"]
    )
    # A game scheduled but not yet final has no points; leave the winner empty.
    games.loc[games["home_pts"].isna() | games["away_pts"].isna(), "winner_team_id"] = None
    return games[
        ["game_id", "season", "season_type", "game_date", "home_team_id",
         "away_team_id", "home_pts", "away_pts", "winner_team_id", "neutral_site"]
    ]


def merge_base_and_advanced(base: pd.DataFrame, advanced: pd.DataFrame, key: list[str]) -> pd.DataFrame:
    """Join base and advanced season stats, keeping the base value for shared columns."""
    extra = [c for c in advanced.columns if c not in base.columns or c in key]
    return base.merge(advanced[extra], on=key, how="left")
