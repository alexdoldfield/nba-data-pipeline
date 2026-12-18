# NBA Data Pipeline

![tests](https://github.com/alexdoldfield/nba-data-pipeline/actions/workflows/tests.yml/badge.svg)

An ETL pipeline that pulls 30 seasons of NBA statistics (1997-98 through today) from [stats.nba.com](https://www.nba.com/stats) (through the [`nba_api`](https://github.com/swar/nba_api) package) and loads them into a normalized PostgreSQL warehouse that's ready for SQL analysis.

## What's in the database

30 seasons, 1997-98 through 2026-27. The default load (last 10 seasons) takes about 25 minutes. The 20-season backfill takes about 25 more.

| Table | Rows |
|---|---:|
| `player_game_logs` | 771,142 |
| `team_game_logs` | 74,320 |
| `games` | 37,160 |
| `player_season_stats` | 21,064 |
| `draft_history` | 8,434 |
| `players` | 5,202 |
| `player_info` | 2,885 |
| `team_season_stats` | 1,405 |
| `standings` | 893 |
| `teams` | 30 |

Row counts are as of December 2026, with the 2026-27 season in progress. The lockout seasons (1998-99, 2011-12) and the COVID seasons (2019-20, 2020-21) have fewer games.

## Features

- **Idempotent loads.** Every table is upserted on its natural key, so re-running a load refreshes data instead of duplicating it.
- **Resumable.** Each dataset/season load is logged in `etl_runs`. Completed past seasons are skipped automatically, and the current season is always refreshed to pick up new games.
- **Polite to the API.** Requests are throttled and retried with exponential backoff and jitter, because stats.nba.com rate-limits aggressive clients.
- **Fast bulk writes.** Rows are staged with PostgreSQL `COPY`, then merged with a single `INSERT ... ON CONFLICT`.
- **Robust to API changes.** Only columns that exist in the target table are written, so new or renamed API fields never break a load.
- **Referential integrity.** Foreign keys link game logs to `games`, `players` and `teams`.
- **Tested.** Pure transformation logic is unit-tested with pytest, and GitHub Actions runs the tests on every push.

## Data model

```mermaid
erDiagram
    teams ||--o{ games : "home / away"
    teams ||--o{ team_game_logs : plays
    teams ||--o{ standings : ranks
    teams ||--o{ team_season_stats : has
    players ||--o| player_info : "bio"
    players ||--o{ player_game_logs : plays
    players ||--o{ player_season_stats : has
    players ||--o{ draft_history : drafted
    games ||--|{ team_game_logs : "2 per game"
    games ||--o{ player_game_logs : contains
```

| Table | Grain | Source endpoint |
|---|---|---|
| `teams` | team | static team list |
| `players` | player (all of league history) | `CommonAllPlayers` |
| `player_info` | player: height, weight, birthdate, school, draft, position | `CommonPlayerInfo` |
| `draft_history` | player × draft year (1947 onward) | `DraftHistory` |
| `games` | game: home/away, score, winner | derived from `LeagueGameLog` |
| `team_game_logs` | team × game box score | `LeagueGameLog` |
| `player_game_logs` | player × game box score | `PlayerGameLogs` |
| `player_season_stats` | player × season × season type; totals plus advanced metrics (TS%, USG%, ratings, PIE) | `LeagueDashPlayerStats` |
| `team_season_stats` | team × season × season type; totals plus advanced metrics | `LeagueDashTeamStats` |
| `standings` | team × season | `LeagueStandingsV3` |
| `etl_runs` | one row per load step | pipeline bookkeeping |

The season types are `Regular Season`, `Playoffs` and `PlayIn` (2020-21 onward).

Three convenience views are also created: `player_season_averages` (per-game averages), `player_games` (game logs with team and opponent names) and `game_results`.

## Quick start

Requirements: Python 3.11+ and PostgreSQL 14+.

```bash
git clone https://github.com/alexdoldfield/nba-data-pipeline.git
cd nba-data-pipeline

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then set DATABASE_URL
createdb nba                       # or create it in pgAdmin

python -m nba_etl init-db          # create tables, indexes, views
python -m nba_etl load             # last 10 seasons, all datasets (~30 min)
python -m nba_etl load --seasons 1997-98:2016-17   # optional backfill (~25 min)
python -m nba_etl status           # row counts and any failures
```

### CLI options

```bash
# Specific seasons (ranges and lists both work)
python -m nba_etl load --seasons 2023-24
python -m nba_etl load --seasons 2015-16:2016-17,2020-21

# A subset of datasets
python -m nba_etl load --datasets team_game_logs,player_game_logs

# Regular season only
python -m nba_etl load --season-types "Regular Season"

# Nightly refresh of the current season (past seasons are skipped)
python -m nba_etl load --datasets team_game_logs,player_game_logs,player_season_stats,team_season_stats,standings

# Re-load seasons that already succeeded / re-fetch every player bio
python -m nba_etl load --force --refresh-player-info
```

## Example queries

More are in [`sql/example_queries.sql`](sql/example_queries.sql).

```sql
-- Home-court advantage by season
SELECT season, ROUND(AVG((winner_team_id = home_team_id)::int), 3) AS home_win_pct
FROM games
WHERE season_type = 'Regular Season' AND winner_team_id IS NOT NULL
GROUP BY season ORDER BY season;

-- Rolling 10-game scoring average (window function)
SELECT game_date, pts,
       ROUND(AVG(pts) OVER (ORDER BY game_date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW), 1) AS pts_last_10
FROM player_games
WHERE player_name = 'Victor Wembanyama' AND season_type = 'Regular Season'
ORDER BY game_date;
```

## Project structure

```
nba_etl/
  api.py        throttled, retrying client around nba_api
  loaders.py    one function per dataset: fetch -> transform -> upsert
  transform.py  pure pandas transformations (unit-tested)
  db.py         COPY-based upserts, schema setup, run tracking
  seasons.py    season string parsing ('2017-18:2026-27')
  cli.py        argparse CLI (init-db / load / status)
sql/
  schema.sql            tables, keys, indexes
  views.sql             analysis views
  example_queries.sql
tests/                  pytest suite
```

## Design notes

- **Season-wide endpoints over per-game endpoints.** `PlayerGameLogs` and `LeagueGameLog` return a whole season in one call, so 30 seasons of box scores and season stats take about 600 requests instead of about 25,000. Only `player_info` needs one call per player, and it skips players it has already fetched.
- **`games` is derived, not fetched.** Each game appears twice in the team game log (once per team). The pipeline pairs the rows using the `vs.` / `@` matchup notation to get home team, away team and winner. Neutral-site games (international games, NBA Cup knockout rounds in Las Vegas) list both teams as `@`. They're kept with `neutral_site = true` rather than dropped.
- **Team names as they were at the time.** Franchise IDs never change, but abbreviations do (SEA → OKC, NJN → BKN, NOH → NOP). Game logs and season stats store the abbreviation used that season, so a 2007 Sonics game reads `SEA`. The `teams` table holds the current identity.
- **Base and advanced stats are merged** into one row per player-season, so queries don't need a self-join.
- **Placeholder players.** If a game log references a player missing from `players`, a placeholder row is inserted first so foreign keys never fail a load.

## Roadmap

- Per-game advanced and hustle box scores
- Play-by-play and shot chart data
- Scheduled nightly refresh
- A dbt layer for derived metrics

## Data source and license

The data comes from stats.nba.com through the community-maintained `nba_api` package. It isn't affiliated with or endorsed by the NBA. Use it for personal and educational purposes, and follow NBA.com's terms of use.

The code is released under the [MIT License](LICENSE).
