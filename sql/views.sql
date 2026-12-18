-- Convenience views for analysis. Re-created on every `init-db`.

-- Per-game averages from season totals.
CREATE OR REPLACE VIEW player_season_averages AS
SELECT
    s.season,
    s.season_type,
    s.player_id,
    s.player_name,
    COALESCE(s.team_abbreviation, t.abbreviation) AS team,
    s.age,
    s.gp,
    ROUND(s.min / NULLIF(s.gp, 0), 1)           AS mpg,
    ROUND(s.pts::numeric / NULLIF(s.gp, 0), 1)  AS ppg,
    ROUND(s.reb::numeric / NULLIF(s.gp, 0), 1)  AS rpg,
    ROUND(s.ast::numeric / NULLIF(s.gp, 0), 1)  AS apg,
    ROUND(s.stl::numeric / NULLIF(s.gp, 0), 1)  AS spg,
    ROUND(s.blk::numeric / NULLIF(s.gp, 0), 1)  AS bpg,
    ROUND(s.tov::numeric / NULLIF(s.gp, 0), 1)  AS topg,
    s.fg_pct, s.fg3_pct, s.ft_pct, s.ts_pct, s.efg_pct, s.usg_pct,
    s.off_rating, s.def_rating, s.net_rating, s.pie
FROM player_season_stats s
LEFT JOIN teams t ON t.team_id = s.team_id;

-- Player game logs with readable team / opponent names.
CREATE OR REPLACE VIEW player_games AS
SELECT
    l.game_date,
    l.season,
    l.season_type,
    l.game_id,
    l.player_id,
    l.player_name,
    COALESCE(l.team_abbreviation, t.abbreviation)      AS team,
    COALESCE(l.opponent_abbreviation, o.abbreviation)  AS opponent,
    l.is_home,
    l.wl,
    l.min, l.pts, l.reb, l.ast, l.stl, l.blk, l.tov,
    l.fgm, l.fga, l.fg3m, l.fg3a, l.ftm, l.fta,
    l.plus_minus
FROM player_game_logs l
JOIN teams t      ON t.team_id = l.team_id
LEFT JOIN teams o ON o.team_id = l.opponent_team_id;

-- Final scores with team names.
CREATE OR REPLACE VIEW game_results AS
SELECT
    g.game_id,
    g.game_date,
    g.season,
    g.season_type,
    COALESCE(g.home_team_abbreviation, h.abbreviation)  AS home_team,
    g.home_pts,
    COALESCE(g.away_team_abbreviation, a.abbreviation)  AS away_team,
    g.away_pts,
    CASE g.winner_team_id
        WHEN g.home_team_id THEN COALESCE(g.home_team_abbreviation, h.abbreviation)
        WHEN g.away_team_id THEN COALESCE(g.away_team_abbreviation, a.abbreviation)
    END             AS winner,
    g.neutral_site
FROM games g
JOIN teams h      ON h.team_id = g.home_team_id
JOIN teams a      ON a.team_id = g.away_team_id;

