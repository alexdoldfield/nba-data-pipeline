-- Example analysis queries against the NBA warehouse.

-- 1. Scoring leaders per season (minimum 58 games played)
SELECT DISTINCT ON (season)
       season, player_name, team, gp, ppg
FROM player_season_averages
WHERE season_type = 'Regular Season' AND gp >= 58
ORDER BY season, ppg DESC;

-- 2. How the league's three-point volume has grown
SELECT season,
       ROUND(AVG(fg3a), 1)                                  AS fg3a_per_team_game,
       ROUND(SUM(fg3m)::numeric / NULLIF(SUM(fg3a), 0), 3)  AS fg3_pct
FROM team_game_logs
WHERE season_type = 'Regular Season'
GROUP BY season
ORDER BY season;

-- 3. Home-court advantage by season
SELECT season,
       ROUND(AVG((winner_team_id = home_team_id)::int), 3) AS home_win_pct
FROM games
WHERE season_type = 'Regular Season' AND winner_team_id IS NOT NULL
GROUP BY season
ORDER BY season;

-- 4. Best single-game scoring performances in the data set
SELECT game_date, player_name, team, opponent, pts, reb, ast
FROM player_games
ORDER BY pts DESC
LIMIT 10;

-- 5. Triple-doubles by player
SELECT player_name, COUNT(*) AS triple_doubles
FROM player_game_logs
WHERE td3 = 1
GROUP BY player_name
ORDER BY triple_doubles DESC
LIMIT 10;

-- 6. Rolling 10-game scoring average for one player (window functions)
SELECT game_date, pts,
       ROUND(AVG(pts) OVER (ORDER BY game_date ROWS BETWEEN 9 PRECEDING AND CURRENT ROW), 1) AS pts_last_10
FROM player_games
WHERE player_name = 'Victor Wembanyama' AND season_type = 'Regular Season'
ORDER BY game_date;

-- 7. Where do current rotation players come from? (joins bios to draft history)
SELECT COALESCE(d.organization_type, 'Undrafted') AS pathway, COUNT(*) AS players
FROM player_info i
LEFT JOIN draft_history d ON d.player_id = i.player_id
WHERE i.to_year >= 2026
GROUP BY 1
ORDER BY players DESC;

-- 8. Teams that outperformed their point differential (luck) by season
SELECT s.season, t.abbreviation, s.wins, s.losses, s.diff_points_pg,
       -- Pythagorean expectation with the NBA's usual exponent of 14
       ROUND((s.wins + s.losses) * POWER(s.points_pg, 14) / (POWER(s.points_pg, 14) + POWER(s.opp_points_pg, 14))) AS expected_wins
FROM standings s
JOIN teams t USING (team_id)
ORDER BY s.wins - (s.wins + s.losses) * POWER(s.points_pg, 14) / (POWER(s.points_pg, 14) + POWER(s.opp_points_pg, 14)) DESC
LIMIT 10;
