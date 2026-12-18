"""Command-line interface: `python -m nba_etl <command>`."""

from __future__ import annotations

import argparse
import logging
import sys
import time

import psycopg

from . import db, loaders
from .api import NbaClient
from .config import SQL_DIR, get_settings
from .seasons import SEASON_TYPES, current_season_start, last_n_seasons, parse_seasons, season_start_year

log = logging.getLogger("nba_etl")

TABLES = [
    "teams", "players", "player_info", "draft_history", "games", "team_game_logs",
    "player_game_logs", "player_season_stats", "team_season_stats", "standings",
]

FIRST_PLAYIN_SEASON = 2020  # the Play-In tournament started in 2020-21


def _already_loaded(conn: psycopg.Connection, dataset: str, season: str, season_type: str | None) -> bool:
    row = conn.execute(
        "SELECT 1 FROM etl_runs WHERE dataset = %s AND season = %s "
        "AND season_type IS NOT DISTINCT FROM %s AND status = 'success' LIMIT 1",
        (dataset, season, season_type),
    ).fetchone()
    return row is not None


def _run(conn, name: str, fn, season: str | None = None, season_type: str | None = None) -> None:
    label = " ".join(x for x in (name, season, season_type) if x)
    start = time.monotonic()
    with db.tracked_run(conn, name, season, season_type) as info:
        info["rows"] = fn()
    log.info("%-45s %7d rows  %5.1fs", label, info["rows"], time.monotonic() - start)


def cmd_init_db(args: argparse.Namespace) -> None:
    with db.connect(get_settings().database_url) as conn:
        db.apply_sql_file(conn, SQL_DIR / "schema.sql")
        db.apply_sql_file(conn, SQL_DIR / "views.sql")
    log.info("Database schema is ready")


def cmd_load(args: argparse.Namespace) -> None:
    settings = get_settings()
    seasons = parse_seasons(args.seasons) if args.seasons else last_n_seasons(10)
    datasets = loaders.ALL_DATASETS if args.datasets == "all" else args.datasets.split(",")
    unknown = set(datasets) - set(loaders.ALL_DATASETS)
    if unknown:
        sys.exit(f"Unknown dataset(s): {', '.join(sorted(unknown))}. Choose from: {', '.join(loaders.ALL_DATASETS)}")
    season_types = args.season_types.split(",")
    current = current_season_start()

    client = NbaClient(settings.request_delay, settings.request_timeout, settings.max_retries)
    log.info("Loading %s for seasons %s to %s", ", ".join(datasets), seasons[0], seasons[-1])
    started = time.monotonic()

    with db.connect(settings.database_url) as conn:
        ctx = loaders.Context(conn, client)

        for name in loaders.GLOBAL_DATASETS:
            if name in datasets:
                _run(conn, name, lambda: loaders.GLOBAL_LOADERS[name](ctx))

        for season in seasons:
            # Finished seasons never change, so skip work that already succeeded.
            # The current season is always re-loaded to pick up new games.
            skip_done = not args.force and season_start_year(season) < current
            for season_type in season_types:
                if season_type == "PlayIn" and season_start_year(season) < FIRST_PLAYIN_SEASON:
                    continue
                for name in loaders.SEASON_DATASETS:
                    if name not in datasets:
                        continue
                    if skip_done and _already_loaded(conn, name, season, season_type):
                        log.info("%-45s already loaded, skipping", f"{name} {season} {season_type}")
                        continue
                    fn = loaders.SEASON_LOADERS[name]
                    _run(conn, name, lambda: fn(ctx, season, season_type), season, season_type)

            if loaders.STANDINGS in datasets:
                if skip_done and _already_loaded(conn, loaders.STANDINGS, season, None):
                    log.info("%-45s already loaded, skipping", f"standings {season}")
                else:
                    _run(conn, loaders.STANDINGS, lambda: loaders.load_standings(ctx, season), season)

        if loaders.PLAYER_INFO in datasets:
            since = season_start_year(seasons[0])
            _run(conn, loaders.PLAYER_INFO,
                 lambda: loaders.load_player_info(ctx, since, refresh=args.refresh_player_info))

    log.info("Finished: %d API calls in %.1f minutes", client.calls, (time.monotonic() - started) / 60)


def cmd_status(args: argparse.Namespace) -> None:
    with db.connect(get_settings().database_url) as conn:
        print(f"{'table':<22}{'rows':>12}")
        for table, count in db.table_counts(conn, TABLES).items():
            print(f"{table:<22}{count:>12,}")
        failed = conn.execute(
            "SELECT dataset, season, season_type, error FROM etl_runs r WHERE status = 'failed' "
            "AND NOT EXISTS (SELECT 1 FROM etl_runs s WHERE s.status = 'success' AND s.dataset = r.dataset "
            "AND s.season IS NOT DISTINCT FROM r.season AND s.season_type IS NOT DISTINCT FROM r.season_type "
            "AND s.started_at > r.started_at) ORDER BY started_at"
        ).fetchall()
        if failed:
            print("\nUnresolved failures:")
            for dataset, season, season_type, error in failed:
                print(f"  {dataset} {season or ''} {season_type or ''}: {error[:150]}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nba_etl", description="Load NBA stats into PostgreSQL.")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="create tables, indexes and views").set_defaults(func=cmd_init_db)

    load = sub.add_parser("load", help="fetch data from stats.nba.com and upsert it")
    load.add_argument("--seasons", help="e.g. 2024-25, or 2017-18:2026-27 (default: last 10 seasons)")
    load.add_argument("--datasets", default="all",
                      help=f"comma-separated subset of: {', '.join(loaders.ALL_DATASETS)} (default: all)")
    load.add_argument("--season-types", default=",".join(SEASON_TYPES),
                      help="comma-separated (default: Regular Season,Playoffs,PlayIn)")
    load.add_argument("--force", action="store_true", help="re-load seasons that already loaded successfully")
    load.add_argument("--refresh-player-info", action="store_true",
                      help="re-fetch bios for players that already have one")
    load.set_defaults(func=cmd_load)

    sub.add_parser("status", help="show row counts and unresolved failures").set_defaults(func=cmd_status)
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("urllib3").setLevel(logging.WARNING)
    args.func(args)
