"""One function per dataset: fetch from the API, reshape, upsert into Postgres."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd
import psycopg
from nba_api.stats.endpoints import (
    commonallplayers,
    commonplayerinfo,
    drafthistory,
    leaguedashplayerstats,
    leaguedashteamstats,
    leaguegamelog,
    leaguestandingsv3,
    playergamelogs,
)
from nba_api.stats.static import teams as static_teams

from . import db
from .api import NbaApiError, NbaClient
from .transform import (
    add_matchup_fields,
    build_games,
    merge_base_and_advanced,
    normalize_columns,
    parse_height,
    to_int_or_none,
)

log = logging.getLogger(__name__)


@dataclass
class Context:
    conn: psycopg.Connection
    client: NbaClient
    abbr_to_id: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.abbr_to_id:
            self.abbr_to_id = {t["abbreviation"]: t["id"] for t in static_teams.get_teams()}


def _ensure_players(ctx: Context, df: pd.DataFrame) -> None:
    """Add placeholder rows for any player ids not yet in `players` (keeps FKs valid)."""
    stubs = df[["player_id", "player_name"]].rename(columns={"player_name": "display_name"})
    db.upsert(ctx.conn, "players", stubs, ["player_id"], update=False)


# ---------------------------------------------------------------------------
# Global datasets (not tied to a season)
# ---------------------------------------------------------------------------

def load_teams(ctx: Context) -> int:
    df = pd.DataFrame(static_teams.get_teams()).rename(columns={"id": "team_id"})
    return db.upsert(ctx.conn, "teams", df, ["team_id"])


def load_players(ctx: Context) -> int:
    (raw, *_) = ctx.client.fetch(commonallplayers.CommonAllPlayers, is_only_current_season=0)
    df = normalize_columns(raw, {
        "person_id": "player_id",
        "display_first_last": "display_name",
        "display_last_comma_first": "last_comma_first",
        "rosterstatus": "roster_status",
    })
    df["from_year"] = df["from_year"].map(to_int_or_none)
    df["to_year"] = df["to_year"].map(to_int_or_none)
    return db.upsert(ctx.conn, "players", df, ["player_id"])


def load_draft_history(ctx: Context) -> int:
    (raw, *_) = ctx.client.fetch(drafthistory.DraftHistory)
    df = normalize_columns(raw, {"person_id": "player_id"})
    df["season"] = df["season"].map(to_int_or_none)
    return db.upsert(ctx.conn, "draft_history", df, ["player_id", "season"])


def load_player_info(ctx: Context, since_year: int, refresh: bool = False, batch_size: int = 50) -> int:
    """Fetch bio details for every player active in or after `since_year`.

    This is one API call per player, so by default players that already have a
    row are skipped; pass refresh=True to re-fetch everyone.
    """
    query = "SELECT p.player_id FROM players p WHERE p.to_year >= %s"
    if not refresh:
        query += " AND NOT EXISTS (SELECT 1 FROM player_info i WHERE i.player_id = p.player_id)"
    ids = [r[0] for r in ctx.conn.execute(query + " ORDER BY p.player_id", (since_year,))]
    log.info("player_info: %d players to fetch", len(ids))

    loaded, failed, batch = 0, [], []
    for n, player_id in enumerate(ids, start=1):
        try:
            (raw, *_) = ctx.client.fetch(commonplayerinfo.CommonPlayerInfo, player_id=player_id)
            batch.append(raw)
        except NbaApiError as exc:
            log.warning("player_info: skipping %s (%s)", player_id, exc)
            failed.append(player_id)
        if batch and (len(batch) >= batch_size or n == len(ids)):
            loaded += _upsert_player_info(ctx, pd.concat(batch, ignore_index=True))
            batch = []
            log.info("player_info: %d/%d done", n, len(ids))
    if failed:
        log.warning("player_info: %d players failed: %s", len(failed), failed[:20])
    return loaded


def _upsert_player_info(ctx: Context, raw: pd.DataFrame) -> int:
    df = normalize_columns(raw, {"person_id": "player_id"})
    df["birthdate"] = df["birthdate"].str[:10].replace("", None)
    df["height_inches"] = df["height"].map(parse_height)
    df["weight_lbs"] = df["weight"].map(to_int_or_none)
    df["greatest_75"] = df["greatest_75_flag"].eq("Y")
    return db.upsert(ctx.conn, "player_info", df, ["player_id"])


# ---------------------------------------------------------------------------
# Per-season datasets
# ---------------------------------------------------------------------------

def load_team_game_logs(ctx: Context, season: str, season_type: str) -> int:
    """Team box score per game. Also populates the `games` table."""
    (raw, *_) = ctx.client.fetch(
        leaguegamelog.LeagueGameLog,
        season=season,
        season_type_all_star=season_type,
        player_or_team_abbreviation="T",
    )
    if raw.empty:
        return 0
    df = normalize_columns(raw).assign(season=season, season_type=season_type)
    df = add_matchup_fields(df, ctx.abbr_to_id)
    db.upsert(ctx.conn, "games", build_games(df), ["game_id"])
    return db.upsert(ctx.conn, "team_game_logs", df, ["game_id", "team_id"])


def load_player_game_logs(ctx: Context, season: str, season_type: str) -> int:
    (raw, *_) = ctx.client.fetch(
        playergamelogs.PlayerGameLogs, season_nullable=season, season_type_nullable=season_type
    )
    if raw.empty:
        return 0
    df = normalize_columns(raw).assign(season=season, season_type=season_type)
    df = add_matchup_fields(df, ctx.abbr_to_id)

    # Only keep rows whose game made it into `games` (an in-progress season can
    # change between the team-log and player-log calls).
    known = {r[0] for r in ctx.conn.execute(
        "SELECT game_id FROM games WHERE season = %s AND season_type = %s", (season, season_type)
    )}
    unknown = ~df["game_id"].isin(known)
    if unknown.any():
        log.warning("player_game_logs: dropping %d rows for games not in `games`", unknown.sum())
        df = df[~unknown]

    _ensure_players(ctx, df)
    return db.upsert(ctx.conn, "player_game_logs", df, ["game_id", "player_id"])


def load_player_season_stats(ctx: Context, season: str, season_type: str) -> int:
    common = {"season": season, "season_type_all_star": season_type}
    (base, *_) = ctx.client.fetch(leaguedashplayerstats.LeagueDashPlayerStats, **common)
    if base.empty:
        return 0
    (adv, *_) = ctx.client.fetch(
        leaguedashplayerstats.LeagueDashPlayerStats,
        measure_type_detailed_defense="Advanced",
        **common,
    )
    df = merge_base_and_advanced(normalize_columns(base), normalize_columns(adv), ["player_id"])
    df = df.assign(season=season, season_type=season_type)
    _ensure_players(ctx, df)
    return db.upsert(ctx.conn, "player_season_stats", df, ["season", "season_type", "player_id"])


def load_team_season_stats(ctx: Context, season: str, season_type: str) -> int:
    common = {"season": season, "season_type_all_star": season_type}
    (base, *_) = ctx.client.fetch(leaguedashteamstats.LeagueDashTeamStats, **common)
    if base.empty:
        return 0
    (adv, *_) = ctx.client.fetch(
        leaguedashteamstats.LeagueDashTeamStats,
        measure_type_detailed_defense="Advanced",
        **common,
    )
    df = merge_base_and_advanced(normalize_columns(base), normalize_columns(adv), ["team_id"])
    df = df.assign(season=season, season_type=season_type)
    return db.upsert(ctx.conn, "team_season_stats", df, ["season", "season_type", "team_id"])


def load_standings(ctx: Context, season: str) -> int:
    (raw, *_) = ctx.client.fetch(leaguestandingsv3.LeagueStandingsV3, season=season)
    if raw.empty:
        return 0
    df = normalize_columns(raw).drop(columns=["current_streak"])
    df = df.rename(columns={"l10": "last_10", "str_current_streak": "current_streak"})
    df["season"] = season
    return db.upsert(ctx.conn, "standings", df, ["season", "team_id"])


# Datasets in the order they must load (later ones reference earlier ones).
GLOBAL_DATASETS = ["teams", "players", "draft_history"]
SEASON_DATASETS = ["team_game_logs", "player_game_logs", "player_season_stats", "team_season_stats"]
STANDINGS = "standings"
PLAYER_INFO = "player_info"  # runs last: it uses the players found in the loaded seasons
ALL_DATASETS = GLOBAL_DATASETS + SEASON_DATASETS + [STANDINGS, PLAYER_INFO]

SEASON_LOADERS = {
    "team_game_logs": load_team_game_logs,
    "player_game_logs": load_player_game_logs,
    "player_season_stats": load_player_season_stats,
    "team_season_stats": load_team_season_stats,
}
GLOBAL_LOADERS = {
    "teams": load_teams,
    "players": load_players,
    "draft_history": load_draft_history,
}
