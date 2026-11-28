"""Match imported films to canonical TMDB records and persist the outcome."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict

from app.db import Database
from app.matching.matcher import decide
from app.metadata.providers.base import FilmCandidate, FilmSearchProvider, ProviderError
from app.metadata.providers.tmdb import tmdb_url
from app.metadata.service import clear_film_metadata

# Sources whose ids come from a provider match (and are dropped on re-match or unlink).
MATCHED_SOURCES = ("tmdb", "tmdb_tv", "imdb")

log = logging.getLogger(__name__)


def match_film(db: Database, provider: FilmSearchProvider, film_id: int) -> str:
    """Search the provider for one film and store the decision. Returns the new status."""
    row = db.cursor().execute(
        "SELECT letterboxd_title, letterboxd_year FROM films WHERE id = ?", [film_id]
    ).fetchone()
    if row is None:
        raise KeyError(film_id)
    title, year = row
    candidates = provider.search(title, year)
    decision = decide(title, year, candidates)
    if decision.status != "matched":
        # Letterboxd lists some miniseries as films; TMDB holds them as TV.
        candidates += provider.search(title, year, kind="tv")
        decision = decide(title, year, candidates)
        if decision.status == "matched" and decision.candidate and decision.candidate.source == "tmdb_tv":
            decision.note = "Matched to a TMDB TV series"
    candidates_json = json.dumps([
        {**_candidate_json(c), "score": s} for c, s in decision.ranked[:5]
    ])
    if decision.status == "matched" and decision.candidate:
        apply_match(db, film_id, decision.candidate, status="matched",
                    confidence=decision.confidence, note=decision.note, candidates_json=candidates_json)
    else:
        with db.transaction() as tx:
            tx.execute(
                """UPDATE films SET match_status = ?, match_confidence = ?, match_candidates = ?,
                     match_note = ?, updated_at = now() WHERE id = ?""",
                [decision.status, decision.confidence, candidates_json, decision.note, film_id],
            )
    return decision.status


def apply_match(
    db: Database,
    film_id: int,
    c: FilmCandidate,
    *,
    status: str,
    confidence: float,
    note: str | None = None,
    candidates_json: str | None = None,
) -> int:
    """Link a film to a provider record. If another film already owns that record,
    the two are duplicates: merge this film into it. Returns the surviving film id."""
    with db.transaction() as tx:
        owner = tx.execute(
            "SELECT film_id FROM film_external_ids WHERE source = ? AND external_id = ?",
            [c.source, c.external_id],
        ).fetchone()
        if owner and owner[0] != film_id:
            _merge_into(tx, source_id=film_id, target_id=owner[0])
            return owner[0]
        # A new match means different metadata; it is fetched again by the enrichment runner.
        clear_film_metadata(tx, film_id)
        tx.execute(
            """UPDATE films SET title = ?, original_title = ?, year = ?, overview = ?,
                 poster_path = ?, backdrop_path = ?, original_language = ?,
                 match_status = ?, match_confidence = ?, match_note = ?,
                 match_candidates = COALESCE(?, match_candidates),
                 matched_at = now(), updated_at = now()
               WHERE id = ?""",
            [c.title, c.original_title, c.year, c.overview, c.poster_path, c.backdrop_path,
             c.original_language, status, confidence, note, candidates_json, film_id],
        )
        # Replace any previous match (e.g. a manual re-match, possibly film -> TV).
        tx.execute(
            f"DELETE FROM film_external_ids WHERE film_id = ? AND source IN ({', '.join('?' * len(MATCHED_SOURCES))})",
            [film_id, *MATCHED_SOURCES],
        )
        tx.execute(
            """INSERT INTO film_external_ids (source, external_id, film_id, url)
               VALUES (?, ?, ?, ?)""",
            [c.source, c.external_id, film_id, tmdb_url(c.source, c.external_id)],
        )
        if c.extra.get("imdb_id"):
            tx.execute(
                """INSERT INTO film_external_ids (source, external_id, film_id, url)
                   VALUES ('imdb', ?, ?, ?) ON CONFLICT DO NOTHING""",
                [c.extra["imdb_id"], film_id, f"https://www.imdb.com/title/{c.extra['imdb_id']}/"],
            )
    return film_id


def set_status(db: Database, film_id: int, status: str, note: str | None = None) -> None:
    with db.transaction() as tx:
        tx.execute(
            "UPDATE films SET match_status = ?, match_note = ?, updated_at = now() WHERE id = ?",
            [status, note, film_id],
        )


def unlink(db: Database, film_id: int) -> None:
    """Undo a wrong match: drop provider ids and provider-sourced display data."""
    with db.transaction() as tx:
        clear_film_metadata(tx, film_id)
        tx.execute("DELETE FROM film_external_ids WHERE film_id = ? AND source <> 'letterboxd'", [film_id])
        tx.execute(
            """UPDATE films SET title = letterboxd_title, year = letterboxd_year, original_title = NULL,
                 overview = NULL, poster_path = NULL, backdrop_path = NULL, original_language = NULL,
                 match_status = 'unmatched', match_confidence = NULL, matched_at = NULL,
                 match_note = 'Match removed by a player', updated_at = now()
               WHERE id = ?""",
            [film_id],
        )


def _merge_into(tx, *, source_id: int, target_id: int) -> None:
    """Move every player relationship from a duplicate film onto the canonical one."""
    tx.execute(
        """INSERT INTO watched_films (user_id, film_id, logged_on, liked, first_import_id, last_seen_import_id, created_at)
           SELECT user_id, ?, logged_on, liked, first_import_id, last_seen_import_id, created_at
           FROM watched_films WHERE film_id = ?
           ON CONFLICT DO NOTHING""",
        [target_id, source_id],
    )
    tx.execute(
        """INSERT INTO film_ratings (user_id, film_id, rating, rated_on, import_id)
           SELECT user_id, ?, rating, rated_on, import_id FROM film_ratings WHERE film_id = ?
           ON CONFLICT DO NOTHING""",
        [target_id, source_id],
    )
    for table in ("diary_entries", "film_reviews"):
        tx.execute(f"UPDATE {table} SET film_id = ? WHERE film_id = ?", [target_id, source_id])
    tx.execute("UPDATE film_external_ids SET film_id = ? WHERE film_id = ? AND source = 'letterboxd'",
               [target_id, source_id])
    clear_film_metadata(tx, source_id)
    tx.execute("DELETE FROM film_external_ids WHERE film_id = ?", [source_id])
    tx.execute("DELETE FROM watched_films WHERE film_id = ?", [source_id])
    tx.execute("DELETE FROM film_ratings WHERE film_id = ?", [source_id])
    # DuckDB can't delete the parent in the same transaction; keep it as a tombstone.
    tx.execute(
        """UPDATE films SET match_status = 'merged', merged_into = ?, match_note = ?,
             updated_at = now() WHERE id = ?""",
        [target_id, f"Duplicate of film {target_id}", source_id],
    )


def _candidate_json(c: FilmCandidate) -> dict:
    data = asdict(c)
    data.pop("extra")
    return data


class MatchingRunner:
    """Matches pending films in a background thread, one run at a time."""

    def __init__(self, db: Database, provider_factory, on_finish=None):
        self._db = db
        self._provider_factory = provider_factory
        # Called after each run that ended normally, e.g. to start fetching metadata.
        self._on_finish = on_finish
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.last_error: str | None = None
        self.processed = 0
        self._stop = threading.Event()

    def stop(self, timeout: float = 10.0) -> None:
        """Ask a running match to finish its current film and stop (used at shutdown)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        with self._lock:
            if self.running or self._stop.is_set():
                return False
            self._thread = threading.Thread(target=self.run, name="matching", daemon=True)
            self._thread.start()
            return True

    def run(self) -> None:
        self.last_error = None
        self.processed = 0
        try:
            provider = self._provider_factory()
        except ProviderError as exc:
            self.last_error = str(exc)
            return
        try:
            while True:
                ids = [r[0] for r in self._db.cursor().execute(
                    "SELECT id FROM films WHERE match_status = 'pending' ORDER BY id LIMIT 50"
                ).fetchall()]
                if not ids:
                    break
                for film_id in ids:
                    if self._stop.is_set():
                        return
                    try:
                        match_film(self._db, provider, film_id)
                    except ProviderError as exc:
                        self.last_error = str(exc)
                        log.warning("Matching stopped: %s", exc)
                        return
                    except Exception as exc:  # keep going; flag this film
                        log.exception("Matching film %s failed", film_id)
                        set_status(self._db, film_id, "unmatched", f"Matching error: {exc}")
                    self.processed += 1
        finally:
            close = getattr(provider, "close", None)
            if close:
                close()
        if self._on_finish is not None:
            self._on_finish()
