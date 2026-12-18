"""Helpers for NBA season strings such as '2024-25'."""

from __future__ import annotations

import re
from datetime import date

SEASON_TYPES = ("Regular Season", "Playoffs", "PlayIn")

_SEASON_RE = re.compile(r"^(\d{4})-(\d{2})$")


def season_string(start_year: int) -> str:
    """2024 -> '2024-25'."""
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def season_start_year(season: str) -> int:
    """'2024-25' -> 2024. Raises ValueError for malformed seasons."""
    match = _SEASON_RE.match(season.strip())
    if not match:
        raise ValueError(f"Invalid season {season!r}; expected format like '2024-25'")
    start = int(match.group(1))
    if (start + 1) % 100 != int(match.group(2)):
        raise ValueError(f"Invalid season {season!r}; years are not consecutive")
    return start


def current_season_start(today: date | None = None) -> int:
    """NBA seasons tip off in October, so Jan-Sep belong to the prior season."""
    today = today or date.today()
    return today.year if today.month >= 10 else today.year - 1


def last_n_seasons(n: int, today: date | None = None) -> list[str]:
    end = current_season_start(today)
    return [season_string(y) for y in range(end - n + 1, end + 1)]


def parse_seasons(spec: str) -> list[str]:
    """Parse '2019-20', '2017-18:2020-21' or a comma-separated mix of both."""
    seasons: list[str] = []
    for part in (p.strip() for p in spec.split(",") if p.strip()):
        if ":" in part:
            first, last = (season_start_year(s) for s in part.split(":", 1))
            if first > last:
                raise ValueError(f"Season range {part!r} runs backwards")
            seasons.extend(season_string(y) for y in range(first, last + 1))
        else:
            season_start_year(part)  # validate
            seasons.append(part)
    return list(dict.fromkeys(seasons))  # de-duplicate, keep order
