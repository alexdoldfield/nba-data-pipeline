"""PostgreSQL access: schema setup, bulk upserts and run bookkeeping."""

from __future__ import annotations

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg
from psycopg import sql

log = logging.getLogger(__name__)


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url, autocommit=True)


def apply_sql_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8"))
    log.info("Applied %s", path.name)


_columns_cache: dict[str, list[str]] = {}


def table_columns(conn: psycopg.Connection, table: str) -> list[str]:
    if table not in _columns_cache:
        rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s ORDER BY ordinal_position",
            (table,),
        ).fetchall()
        if not rows:
            raise LookupError(f"Table {table!r} does not exist; run `python -m nba_etl init-db`")
        _columns_cache[table] = [r[0] for r in rows]
    return _columns_cache[table]


def _python_value(value: object) -> object:
    """Convert numpy/pandas scalars into plain Python values psycopg can adapt."""
    if value is None or value is pd.NaT:
        return None
    if isinstance(value, float) and np.isnan(value):
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        if np.isnan(value):
            return None
        # pandas turns int columns with gaps into floats; 12.0 must load into INT columns.
        if value.is_integer():
            return int(value)
    return value


def upsert(
    conn: psycopg.Connection,
    table: str,
    df: pd.DataFrame,
    key: Sequence[str],
    *,
    update: bool = True,
) -> int:
    """Insert rows, updating (or, with update=False, skipping) rows whose key exists.

    Only DataFrame columns that also exist in the table are written, so extra API
    fields are ignored and new API fields never break the load. Rows are staged
    with COPY for speed, then merged in a single INSERT ... ON CONFLICT.
    """
    if df.empty:
        return 0
    table_cols = table_columns(conn, table)
    cols = [c for c in df.columns if c in table_cols and c != "loaded_at"]
    missing_keys = set(key) - set(cols)
    if missing_keys:
        raise ValueError(f"{table}: DataFrame is missing key columns {sorted(missing_keys)}")

    data = df[cols].drop_duplicates(subset=list(key), keep="last")
    col_ids = sql.SQL(", ").join(map(sql.Identifier, cols))

    if update:
        assignments = [
            sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c))
            for c in cols if c not in key
        ]
        if "loaded_at" in table_cols:
            assignments.append(sql.SQL("loaded_at = now()"))
        conflict = sql.SQL("DO UPDATE SET {}").format(sql.SQL(", ").join(assignments))
    else:
        conflict = sql.SQL("DO NOTHING")

    with conn.transaction():
        conn.execute(
            sql.SQL("CREATE TEMP TABLE _stage (LIKE {} INCLUDING DEFAULTS) ON COMMIT DROP").format(
                sql.Identifier(table)
            )
        )
        with conn.cursor().copy(
            sql.SQL("COPY _stage ({}) FROM STDIN").format(col_ids)
        ) as copy:
            for row in data.itertuples(index=False, name=None):
                copy.write_row([_python_value(v) for v in row])
        result = conn.execute(
            sql.SQL("INSERT INTO {t} ({c}) SELECT {c} FROM _stage ON CONFLICT ({k}) {conflict}").format(
                t=sql.Identifier(table),
                c=col_ids,
                k=sql.SQL(", ").join(map(sql.Identifier, key)),
                conflict=conflict,
            )
        )
    return result.rowcount


@contextmanager
def tracked_run(
    conn: psycopg.Connection, dataset: str, season: str | None = None, season_type: str | None = None
) -> Iterator[dict]:
    """Record a dataset load in etl_runs. The body sets info['rows'] when it finishes."""
    run_id = conn.execute(
        "INSERT INTO etl_runs (dataset, season, season_type, status) "
        "VALUES (%s, %s, %s, 'running') RETURNING run_id",
        (dataset, season, season_type),
    ).fetchone()[0]
    info: dict = {"rows": 0}
    try:
        yield info
    except Exception as exc:
        conn.execute(
            "UPDATE etl_runs SET status = 'failed', error = %s, finished_at = now() WHERE run_id = %s",
            (str(exc)[:2000], run_id),
        )
        raise
    conn.execute(
        "UPDATE etl_runs SET status = 'success', rows_loaded = %s, finished_at = now() WHERE run_id = %s",
        (info["rows"], run_id),
    )


def table_counts(conn: psycopg.Connection, tables: Sequence[str]) -> dict[str, int]:
    return {
        t: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(t))).fetchone()[0]
        for t in tables
    }
