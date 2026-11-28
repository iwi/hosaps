"""Persist a parsed Letterboxd export for a player.

Re-importing is idempotent:
  * films resolve by Letterboxd film URI, then by (title, year) → no duplicate films;
  * watched/ratings upsert on (user, film); diary/reviews upsert on their entry URI;
  * nothing the player imported before is deleted — films missing from a newer
    export are kept (their `last_seen_import_id` stays older).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

import duckdb

from app.db import Database
from app.importers.letterboxd import FilmKey, Issue, ParsedExport, fmt_key


@dataclass
class ImportSummary:
    files: list[str]
    letterboxd_username: str | None
    films_in_export: int = 0
    new_films: int = 0  # canonical films created by this import
    existing_films: int = 0  # already in the shared film database
    added_to_collection: int = 0
    already_in_collection: int = 0
    ratings: int = 0
    diary_entries_new: int = 0
    diary_entries_updated: int = 0
    reviews_new: int = 0
    reviews_updated: int = 0
    liked: int = 0
    errors: int = 0
    warnings: int = 0
    film_ids: list[int] = field(default_factory=list)

    def to_json(self) -> dict:
        data = asdict(self)
        data.pop("film_ids")
        return data


def start_import(db: Database, user_id: int, filenames: list[str]) -> int:
    with db.transaction() as tx:
        return tx.execute(
            "INSERT INTO imports (user_id, filenames) VALUES (?, ?) RETURNING id",
            [user_id, filenames],
        ).fetchone()[0]


def fail_import(db: Database, import_id: int, message: str) -> None:
    with db.transaction() as tx:
        tx.execute(
            "UPDATE imports SET status = 'failed', error = ?, finished_at = now() WHERE id = ?",
            [message, import_id],
        )


def persist_export(db: Database, user_id: int, import_id: int, parsed: ParsedExport) -> ImportSummary:
    summary = ImportSummary(files=parsed.files, letterboxd_username=parsed.username)
    with db.transaction() as tx:
        _upsert_account(tx, user_id, import_id, parsed)

        film_uris = parsed.film_uris()
        film_ids: dict[FilmKey, int] = {}
        for key in parsed.all_film_keys():
            film_id, created = _resolve_film(tx, key, film_uris.get(key))
            film_ids[key] = film_id
            summary.new_films += created
            summary.existing_films += not created
        summary.films_in_export = len(film_ids)
        summary.film_ids = list(film_ids.values())

        logged_on = {row.key: row.logged_on for row in parsed.watched}
        for key, film_id in film_ids.items():
            added = _upsert_watched(tx, user_id, film_id, import_id, logged_on.get(key), key in parsed.liked)
            summary.added_to_collection += added
            summary.already_in_collection += not added
        summary.liked = sum(1 for key in parsed.liked if key in film_ids)
        for key in parsed.liked - film_ids.keys():
            parsed.issues.append(Issue("info", f"Liked but not in watched history: {fmt_key(key)}", "likes/films.csv"))

        for r in parsed.ratings:
            tx.execute(
                """INSERT INTO film_ratings (user_id, film_id, rating, rated_on, import_id)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, film_id) DO UPDATE SET
                     rating = excluded.rating, rated_on = excluded.rated_on,
                     import_id = excluded.import_id, updated_at = now()""",
                [user_id, film_ids[r.key], r.rating, r.rated_on, import_id],
            )
        summary.ratings = len(parsed.ratings)

        for d in parsed.diary:
            new = _is_new(tx, "diary_entries", user_id, d.entry_key)
            tx.execute(
                """INSERT INTO diary_entries
                     (user_id, film_id, entry_key, watched_on, logged_on, rating, rewatch, tags, import_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, entry_key) DO UPDATE SET
                     watched_on = excluded.watched_on, logged_on = excluded.logged_on,
                     rating = excluded.rating, rewatch = excluded.rewatch,
                     tags = excluded.tags, import_id = excluded.import_id""",
                [user_id, film_ids[d.key], d.entry_key, d.watched_on, d.logged_on, d.rating, d.rewatch, d.tags, import_id],
            )
            summary.diary_entries_new += new
            summary.diary_entries_updated += not new

        for rv in parsed.reviews:
            new = _is_new(tx, "film_reviews", user_id, rv.entry_key)
            tx.execute(
                """INSERT INTO film_reviews
                     (user_id, film_id, entry_key, review_text, rating, watched_on, published_on, import_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (user_id, entry_key) DO UPDATE SET
                     review_text = excluded.review_text, rating = excluded.rating,
                     watched_on = excluded.watched_on, published_on = excluded.published_on,
                     import_id = excluded.import_id""",
                [user_id, film_ids[rv.key], rv.entry_key, rv.text, rv.rating, rv.watched_on, rv.published_on, import_id],
            )
            summary.reviews_new += new
            summary.reviews_updated += not new

        _record_issues(tx, import_id, parsed.issues)
        summary.errors = sum(1 for i in parsed.issues if i.severity == "error")
        summary.warnings = sum(1 for i in parsed.issues if i.severity == "warning")
        tx.execute(
            """UPDATE imports SET status = 'completed', summary = ?, finished_at = now()
               WHERE id = ?""",
            [json.dumps(summary.to_json()), import_id],
        )
    return summary


# --- helpers --------------------------------------------------------------------


def _record_issues(tx: duckdb.DuckDBPyConnection, import_id: int, issues: list[Issue]) -> None:
    if not issues:
        return
    tx.executemany(
        "INSERT INTO import_issues (import_id, file, row_number, severity, message, raw) VALUES (?, ?, ?, ?, ?, ?)",
        [
            [import_id, i.file, i.row_number, i.severity, i.message, json.dumps(i.raw) if i.raw else None]
            for i in issues
        ],
    )


def _upsert_account(tx: duckdb.DuckDBPyConnection, user_id: int, import_id: int, parsed: ParsedExport) -> None:
    tx.execute(
        """INSERT INTO letterboxd_accounts (user_id, username, joined_on, last_import_id)
           VALUES (?, ?, ?, ?)
           ON CONFLICT (user_id) DO UPDATE SET
             username = COALESCE(excluded.username, letterboxd_accounts.username),
             joined_on = COALESCE(excluded.joined_on, letterboxd_accounts.joined_on),
             last_import_id = excluded.last_import_id,
             updated_at = now()""",
        [user_id, parsed.username, parsed.joined_on, import_id],
    )


def _resolve_film(tx: duckdb.DuckDBPyConnection, key: FilmKey, film_uri: str | None) -> tuple[int, bool]:
    """Find the canonical film for an export row, creating it if needed."""
    title, year = key
    if film_uri:
        row = tx.execute(
            "SELECT film_id FROM film_external_ids WHERE source = 'letterboxd' AND external_id = ?",
            [film_uri],
        ).fetchone()
        if row:
            return row[0], False
    # Same title and year as an existing Letterboxd film (e.g. a diary-only row,
    # or another player's import that lacked URIs).
    row = tx.execute(
        """SELECT id FROM films
           WHERE letterboxd_title = ? AND letterboxd_year IS NOT DISTINCT FROM ?
             AND match_status <> 'merged'
           ORDER BY id LIMIT 1""",
        [title, year],
    ).fetchone()
    if row:
        film_id, created = row[0], False
    else:
        film_id = tx.execute(
            """INSERT INTO films (title, year, letterboxd_title, letterboxd_year)
               VALUES (?, ?, ?, ?) RETURNING id""",
            [title, year, title, year],
        ).fetchone()[0]
        created = True
    if film_uri:
        tx.execute(
            """INSERT INTO film_external_ids (source, external_id, film_id, url)
               VALUES ('letterboxd', ?, ?, ?) ON CONFLICT DO NOTHING""",
            [film_uri, film_id, film_uri],
        )
    return film_id, created


def _upsert_watched(tx, user_id: int, film_id: int, import_id: int, logged_on, liked: bool) -> bool:
    exists = tx.execute(
        "SELECT 1 FROM watched_films WHERE user_id = ? AND film_id = ?", [user_id, film_id]
    ).fetchone()
    if exists:
        tx.execute(
            """UPDATE watched_films SET
                 logged_on = COALESCE(?, logged_on), liked = ? OR liked,
                 last_seen_import_id = ?, updated_at = now()
               WHERE user_id = ? AND film_id = ?""",
            [logged_on, liked, import_id, user_id, film_id],
        )
        return False
    tx.execute(
        """INSERT INTO watched_films (user_id, film_id, logged_on, liked, first_import_id, last_seen_import_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [user_id, film_id, logged_on, liked, import_id, import_id],
    )
    return True


def _is_new(tx, table: str, user_id: int, entry_key: str) -> bool:
    return tx.execute(
        f"SELECT 1 FROM {table} WHERE user_id = ? AND entry_key = ?", [user_id, entry_key]
    ).fetchone() is None
