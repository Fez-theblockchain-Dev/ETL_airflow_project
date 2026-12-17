"""Thin database helpers around psycopg 3."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import psycopg

from crypto_etl import config


@contextmanager
def connect(dsn: str) -> Iterator[psycopg.Connection]:
    """Open a connection that commits on success and rolls back on error."""
    with psycopg.connect(dsn) as conn:
        yield conn


def read_sql(relative_path: str) -> str:
    return (Path(config.SQL_DIR) / relative_path).read_text()


def run_sql_file(conn: psycopg.Connection, relative_path: str) -> None:
    """Execute a SQL file. Files may hold several statements (no bind parameters)."""
    conn.execute(read_sql(relative_path))
