"""DuckDB access.

The backend process owns a single DuckDB connection. Each request / worker thread
gets its own cursor (`Database.cursor()`), which is DuckDB's supported way of
sharing one database between threads. DuckDB allows a single writing process,
so the API must run as one process (uvicorn without `--workers`).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = duckdb.connect(path)
        self._write_lock = threading.RLock()

    def close(self) -> None:
        # A worker thread may still be finishing a write (a room's last event at shutdown):
        # give it a moment rather than failing.
        for _ in range(40):
            try:
                self._conn.close()
                return
            except duckdb.Error as exc:
                if "busy" not in str(exc):
                    raise
                time.sleep(0.05)
        self._conn.close()

    def cursor(self) -> duckdb.DuckDBPyConnection:
        return self._conn.cursor()

    @contextmanager
    def transaction(self) -> Iterator[duckdb.DuckDBPyConnection]:
        """A cursor inside BEGIN/COMMIT. Writers are serialised to avoid
        DuckDB optimistic-concurrency conflicts between threads."""
        with self._write_lock:
            cur = self.cursor()
            cur.begin()
            try:
                yield cur
                cur.commit()
            except BaseException:
                cur.rollback()
                raise
            finally:
                cur.close()

    # --- migrations -----------------------------------------------------

    def migrate(self) -> list[str]:
        """Apply pending `migrations/NNNN_name.sql` files in order. Returns applied names."""
        cur = self.cursor()
        cur.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                   version INTEGER PRIMARY KEY,
                   name VARCHAR NOT NULL,
                   applied_at TIMESTAMP NOT NULL DEFAULT current_timestamp)"""
        )
        applied = {row[0] for row in cur.execute("SELECT version FROM schema_migrations").fetchall()}
        done: list[str] = []
        for file in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            version = int(file.name[:4])
            if version in applied:
                continue
            with self.transaction() as tx:
                tx.execute(file.read_text())
                tx.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                    [version, file.stem],
                )
            done.append(file.stem)
        return done

    def backup(self, backup_dir: str) -> Path:
        """Export the whole database (schema + Parquet data) to a timestamped folder."""
        target = Path(backup_dir) / datetime.now().strftime("%Y%m%d-%H%M%S")
        target.parent.mkdir(parents=True, exist_ok=True)
        self.cursor().execute(f"EXPORT DATABASE '{target}' (FORMAT PARQUET)")
        return target


def rows_as_dicts(cur: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    cols = [d[0] for d in cur.description or []]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def row_as_dict(cur: duckdb.DuckDBPyConnection) -> dict[str, Any] | None:
    rows = rows_as_dicts(cur)
    return rows[0] if rows else None
