-- NBA data warehouse schema (PostgreSQL 14+)
-- Safe to run repeatedly: every object uses IF NOT EXISTS.
-- Column names are snake_case versions of the stats.nba.com field names.

-- ---------------------------------------------------------------------------
-- Dimension tables
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS teams (
    team_id        BIGINT PRIMARY KEY,
    full_name      TEXT NOT NULL,
    abbreviation   TEXT NOT NULL,
    nickname       TEXT,
    city           TEXT,
    state          TEXT,
    year_founded   INT,
    loaded_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Every player in league history (from CommonAllPlayers).
CREATE TABLE IF NOT EXISTS players (
    player_id          BIGINT PRIMARY KEY,
    display_name       TEXT NOT NULL,
    last_comma_first   TEXT,
    player_slug        TEXT,
    roster_status      INT,          -- 1 = on a current roster
    from_year          INT,
    to_year            INT,
    team_id            BIGINT,       -- current/last team, 0 when none
    games_played_flag  TEXT,
    loaded_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Biographical detail, one row per player (from CommonPlayerInfo).
CREATE TABLE IF NOT EXISTS player_info (
    player_id         BIGINT PRIMARY KEY REFERENCES players (player_id),
    first_name        TEXT,
    last_name         TEXT,
    birthdate         DATE,
    school            TEXT,
    country           TEXT,
    last_affiliation  TEXT,
    height            TEXT,          -- as published, e.g. '6-9'
    height_inches     INT,
    weight_lbs        INT,
    season_exp        INT,
    jersey            TEXT,
    position          TEXT,
    team_id           BIGINT,
    from_year         INT,
    to_year           INT,
    draft_year        TEXT,          -- 'Undrafted' is a valid value
    draft_round       TEXT,
    draft_number      TEXT,
    greatest_75       BOOLEAN,
    loaded_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS draft_history (
    player_id          BIGINT NOT NULL,
    season             INT NOT NULL,   -- draft year
    player_name        TEXT,
    round_number       INT,
    round_pick         INT,
    overall_pick       INT,
    draft_type         TEXT,
    team_id            BIGINT,
    organization       TEXT,           -- college / club the player came from
    organization_type  TEXT,
    loaded_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (player_id, season)
);

-- ---------------------------------------------------------------------------
-- Game-level tables
-- ---------------------------------------------------------------------------

-- One row per game, derived from the two team game-log rows.
CREATE TABLE IF NOT EXISTS games (
    game_id          TEXT PRIMARY KEY,
    season           TEXT NOT NULL,      -- e.g. '2024-25'
    season_type      TEXT NOT NULL,      -- Regular Season | Playoffs | PlayIn
    game_date        DATE NOT NULL,
    home_team_id     BIGINT NOT NULL REFERENCES teams (team_id),
    away_team_id     BIGINT NOT NULL REFERENCES teams (team_id),
    home_team_abbreviation  TEXT,     -- as of that season, e.g. 'SEA'
    away_team_abbreviation  TEXT,
    home_pts         INT,
    away_pts         INT,
    winner_team_id   BIGINT REFERENCES teams (team_id),
    neutral_site     BOOLEAN NOT NULL DEFAULT false,  -- e.g. Paris / Mexico City / NBA Cup in Las Vegas
    loaded_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS team_game_logs (
    game_id            TEXT NOT NULL REFERENCES games (game_id),
    team_id            BIGINT NOT NULL REFERENCES teams (team_id),
    opponent_team_id   BIGINT REFERENCES teams (team_id),
    team_abbreviation      TEXT,      -- as of that season, e.g. 'SEA'
    opponent_abbreviation  TEXT,
    season             TEXT NOT NULL,
    season_type        TEXT NOT NULL,
    game_date          DATE NOT NULL,
    matchup            TEXT,
    is_home            BOOLEAN,
    wl                 TEXT,
    min                INT,
    fgm INT, fga INT, fg_pct NUMERIC(5,3),
    fg3m INT, fg3a INT, fg3_pct NUMERIC(5,3),
    ftm INT, fta INT, ft_pct NUMERIC(5,3),
    oreb INT, dreb INT, reb INT,
    ast INT, stl INT, blk INT, tov INT, pf INT,
    pts INT,
    plus_minus INT,
    loaded_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (game_id, team_id)
);

CREATE TABLE IF NOT EXISTS player_game_logs (
    game_id            TEXT NOT NULL REFERENCES games (game_id),
    player_id          BIGINT NOT NULL REFERENCES players (player_id),
    team_id            BIGINT NOT NULL REFERENCES teams (team_id),
    opponent_team_id   BIGINT REFERENCES teams (team_id),
    team_abbreviation      TEXT,      -- as of that season, e.g. 'SEA'
    opponent_abbreviation  TEXT,
    season             TEXT NOT NULL,
    season_type        TEXT NOT NULL,
    game_date          DATE NOT NULL,
    player_name        TEXT,
    matchup            TEXT,
    is_home            BOOLEAN,
    wl                 TEXT,
    min                NUMERIC(6,2),
    fgm INT, fga INT, fg_pct NUMERIC(5,3),
    fg3m INT, fg3a INT, fg3_pct NUMERIC(5,3),
    ftm INT, fta INT, ft_pct NUMERIC(5,3),
    oreb INT, dreb INT, reb INT,
    ast INT, tov INT, stl INT, blk INT, blka INT, pf INT, pfd INT,
    pts INT,
    plus_minus INT,
    nba_fantasy_pts NUMERIC(6,2),
    dd2 INT, td3 INT,
    loaded_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (game_id, player_id)
);

-- ---------------------------------------------------------------------------
-- Season-level tables (totals + advanced metrics in one row)
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS player_season_stats (
    season        TEXT NOT NULL,
    season_type   TEXT NOT NULL,
    player_id     BIGINT NOT NULL REFERENCES players (player_id),
    player_name   TEXT,
    team_id       BIGINT,              -- last team that season
    team_abbreviation  TEXT,         -- as of that season
    age           NUMERIC(4,1),
    gp INT, w INT, l INT, w_pct NUMERIC(5,3),
    min NUMERIC(8,2),
    fgm INT, fga INT, fg_pct NUMERIC(5,3),
    fg3m INT, fg3a INT, fg3_pct NUMERIC(5,3),
    ftm INT, fta INT, ft_pct NUMERIC(5,3),
    oreb INT, dreb INT, reb INT,
    ast INT, tov INT, stl INT, blk INT, blka INT, pf INT, pfd INT,
    pts INT, plus_minus INT,
    nba_fantasy_pts NUMERIC(8,2), dd2 INT, td3 INT,
    -- advanced
    off_rating NUMERIC(6,1), def_rating NUMERIC(6,1), net_rating NUMERIC(6,1),
    ast_pct NUMERIC(5,3), ast_to NUMERIC(6,2), ast_ratio NUMERIC(6,1),
    oreb_pct NUMERIC(5,3), dreb_pct NUMERIC(5,3), reb_pct NUMERIC(5,3),
    tm_tov_pct NUMERIC(6,3), efg_pct NUMERIC(5,3), ts_pct NUMERIC(5,3),
    usg_pct NUMERIC(5,3), pace NUMERIC(6,2), pie NUMERIC(5,3), poss INT,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (season, season_type, player_id)
);

CREATE TABLE IF NOT EXISTS team_season_stats (
    season        TEXT NOT NULL,
    season_type   TEXT NOT NULL,
    team_id       BIGINT NOT NULL REFERENCES teams (team_id),
    team_name     TEXT,
    gp INT, w INT, l INT, w_pct NUMERIC(5,3),
    min NUMERIC(8,2),
    fgm INT, fga INT, fg_pct NUMERIC(5,3),
    fg3m INT, fg3a INT, fg3_pct NUMERIC(5,3),
    ftm INT, fta INT, ft_pct NUMERIC(5,3),
    oreb INT, dreb INT, reb INT,
    ast INT, tov INT, stl INT, blk INT, blka INT, pf INT, pfd INT,
    pts INT, plus_minus INT,
    -- advanced
    off_rating NUMERIC(6,1), def_rating NUMERIC(6,1), net_rating NUMERIC(6,1),
    ast_pct NUMERIC(5,3), ast_to NUMERIC(6,2), ast_ratio NUMERIC(6,1),
    oreb_pct NUMERIC(5,3), dreb_pct NUMERIC(5,3), reb_pct NUMERIC(5,3),
    tm_tov_pct NUMERIC(6,3), efg_pct NUMERIC(5,3), ts_pct NUMERIC(5,3),
    pace NUMERIC(6,2), pie NUMERIC(5,3), poss INT,
    loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (season, season_type, team_id)
);

CREATE TABLE IF NOT EXISTS standings (
    season                 TEXT NOT NULL,
    team_id                BIGINT NOT NULL REFERENCES teams (team_id),
    conference             TEXT,
    division               TEXT,
    wins                   INT,
    losses                 INT,
    win_pct                NUMERIC(5,3),
    playoff_rank           INT,
    division_rank          INT,
    league_rank            INT,
    record                 TEXT,
    home                   TEXT,
    road                   TEXT,
    last_10                TEXT,
    current_streak         TEXT,
    conference_games_back  NUMERIC(4,1),
    division_games_back    NUMERIC(4,1),
    points_pg              NUMERIC(5,1),
    opp_points_pg          NUMERIC(5,1),
    diff_points_pg         NUMERIC(5,1),
    clinch_indicator       TEXT,
    loaded_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (season, team_id)
);

-- ---------------------------------------------------------------------------
-- Pipeline bookkeeping
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS etl_runs (
    run_id        BIGSERIAL PRIMARY KEY,
    dataset       TEXT NOT NULL,
    season        TEXT,
    season_type   TEXT,
    status        TEXT NOT NULL,         -- running | success | failed
    rows_loaded   INT,
    error         TEXT,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ
);

-- ---------------------------------------------------------------------------
-- Migrations: columns added after the first release (no-ops on new databases)
-- ---------------------------------------------------------------------------

ALTER TABLE games            ADD COLUMN IF NOT EXISTS neutral_site BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE games            ADD COLUMN IF NOT EXISTS home_team_abbreviation TEXT;
ALTER TABLE games            ADD COLUMN IF NOT EXISTS away_team_abbreviation TEXT;
ALTER TABLE team_game_logs   ADD COLUMN IF NOT EXISTS team_abbreviation TEXT;
ALTER TABLE team_game_logs   ADD COLUMN IF NOT EXISTS opponent_abbreviation TEXT;
ALTER TABLE player_game_logs ADD COLUMN IF NOT EXISTS team_abbreviation TEXT;
ALTER TABLE player_game_logs ADD COLUMN IF NOT EXISTS opponent_abbreviation TEXT;
ALTER TABLE player_season_stats ADD COLUMN IF NOT EXISTS team_abbreviation TEXT;

-- ---------------------------------------------------------------------------
-- Indexes for common query patterns
-- ---------------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS idx_games_season        ON games (season, season_type);
CREATE INDEX IF NOT EXISTS idx_games_date          ON games (game_date);
CREATE INDEX IF NOT EXISTS idx_tgl_team_season     ON team_game_logs (team_id, season);
CREATE INDEX IF NOT EXISTS idx_pgl_player_season   ON player_game_logs (player_id, season);
CREATE INDEX IF NOT EXISTS idx_pgl_team_season     ON player_game_logs (team_id, season);
CREATE INDEX IF NOT EXISTS idx_pgl_date            ON player_game_logs (game_date);
CREATE INDEX IF NOT EXISTS idx_pss_player          ON player_season_stats (player_id);
CREATE INDEX IF NOT EXISTS idx_etl_runs_dataset    ON etl_runs (dataset, season, season_type);
