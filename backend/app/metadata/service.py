"""Store film metadata with provenance, and enrich matched films in the background.

Flow for each matched film:
1. TMDB details: credits, facts, images, plus the film's IMDb and Wikidata ids.
2. Wikidata facts, in batches of 50 items. A film whose TMDB record has no
   Wikidata id is looked up by its IMDb id instead.

Each source's rows for a film are replaced as a unit, so a refresh never leaves
a mix of old and new data. `film_enrichment` records what has been fetched.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable

from app.db import Database
from app.metadata.models import FactsProvider, FilmDetails, FilmDetailsProvider, Fact
from app.metadata.providers.base import ProviderError
from app.metadata.providers.tmdb import KIND_FOR_SOURCE

log = logging.getLogger(__name__)

BATCH = 50
METADATA_TABLES = ("film_credits", "film_metadata", "film_images", "film_enrichment")


def _bulk_insert(tx, table: str, columns: list[str], rows: list[list]) -> None:
    """Multi-row INSERT: far faster than executemany in DuckDB (one statement, not one per row)."""
    marks = "(" + ", ".join("?" * len(columns)) + ")"
    for i in range(0, len(rows), 500):
        chunk = rows[i:i + 500]
        tx.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES {', '.join([marks] * len(chunk))}",
                   [v for row in chunk for v in row])


def _reliability(tx, source: str) -> float:
    return tx.execute("SELECT reliability FROM metadata_sources WHERE id = ?", [source]).fetchone()[0]


def _person_ids(tx, details: FilmDetails) -> dict[str, int]:
    """Map each credited TMDB person id to a `people.id`, creating or refreshing people in bulk."""
    people = {c.person.external_id: c.person for c in details.credits}
    if not people:
        return {}
    ids = list(people)
    existing = dict(tx.execute(
        f"SELECT external_id, person_id FROM person_external_ids WHERE source = 'tmdb' AND external_id IN ({', '.join('?' * len(ids))})",
        ids,
    ).fetchall())
    if existing:
        values = ", ".join(["(?, ?, ?, ?, ?)"] * len(existing))
        params = [v for ext, pid in existing.items()
                  for v in (pid, people[ext].name, people[ext].profile_path,
                            people[ext].known_for_department, people[ext].gender)]
        tx.execute(
            f"""UPDATE people SET name = v.name, profile_path = COALESCE(v.profile_path, people.profile_path),
                  known_for_department = COALESCE(v.dept, people.known_for_department),
                  gender = COALESCE(v.gender, people.gender), updated_at = now()
                FROM (VALUES {values}) AS v(id, name, profile_path, dept, gender)
                WHERE people.id = v.id
                  AND (people.name IS DISTINCT FROM v.name OR people.profile_path IS DISTINCT FROM COALESCE(v.profile_path, people.profile_path))""",
            params,
        )
    new = [ext for ext in ids if ext not in existing]
    if new:
        new_ids = [r[0] for r in tx.execute(
            "SELECT nextval('people_id_seq') FROM range(?)", [len(new)]).fetchall()]
        _bulk_insert(tx, "people", ["id", "name", "profile_path", "known_for_department", "gender"], [
            [pid, people[ext].name, people[ext].profile_path, people[ext].known_for_department, people[ext].gender]
            for ext, pid in zip(new, new_ids)
        ])
        _bulk_insert(tx, "person_external_ids", ["source", "external_id", "person_id"],
                     [["tmdb", ext, pid] for ext, pid in zip(new, new_ids)])
        existing.update(zip(new, new_ids))
    return existing


def _insert_facts(tx, film_id: int, source: str, facts: list[Fact]) -> None:
    default = _reliability(tx, source)
    rows = [
        [film_id, f.fact_type, f.value_text, f.value_num, f.value_date, f.entity_id,
         json.dumps(f.qualifiers) if f.qualifiers else None, source, f.source_url,
         f.confidence if f.confidence is not None else default]
        for f in facts
    ]
    if rows:
        _bulk_insert(tx, "film_metadata", ["film_id", "fact_type", "value_text", "value_num", "value_date",
                                           "entity_id", "qualifiers", "source", "source_url", "confidence"], rows)


def _mark(tx, film_id: int, source: str, status: str, error: str | None = None) -> None:
    tx.execute(
        """INSERT INTO film_enrichment (film_id, source, status, error) VALUES (?, ?, ?, ?)
           ON CONFLICT (film_id, source) DO UPDATE SET status = excluded.status, error = excluded.error,
             fetched_at = now()""",
        [film_id, source, status, error],
    )


def persist_tmdb_details(db: Database, film_id: int, details: FilmDetails) -> bool:
    """Replace a film's TMDB credits, facts and images. TV series are stored under source 'tmdb' too:
    the person ids and fields are the same; `film_external_ids` says film vs series."""
    with db.transaction() as tx:
        still_linked = tx.execute(
            "SELECT 1 FROM film_external_ids WHERE film_id = ? AND source = ? AND external_id = ?",
            [film_id, details.source, details.external_id],
        ).fetchone()
        if not still_linked:
            return False  # re-matched while we were fetching; the new match is fetched separately
        person_ids = _person_ids(tx, details)
        for table in ("film_credits", "film_metadata", "film_images"):
            tx.execute(f"DELETE FROM {table} WHERE film_id = ? AND source = 'tmdb'", [film_id])
        credit_rows = [
            [film_id, person_ids[c.person.external_id], c.credit_type, c.department, c.job, c.character,
             c.billing_order, c.episode_count, "tmdb"]
            for c in details.credits
        ]
        if credit_rows:
            _bulk_insert(tx, "film_credits", ["film_id", "person_id", "credit_type", "department", "job",
                                              "character", "billing_order", "episode_count", "source"], credit_rows)
        _insert_facts(tx, film_id, "tmdb", details.facts)
        image_rows = [[film_id, i.kind, i.file_path, i.width, i.height, i.language, i.vote_average, "tmdb"]
                      for i in details.images]
        if image_rows:
            _bulk_insert(tx, "film_images", ["film_id", "kind", "file_path", "width", "height", "language",
                                             "vote_average", "source"], image_rows)
        for source, ext in details.external_ids.items():
            url = (f"https://www.imdb.com/title/{ext}/" if source == "imdb"
                   else f"https://www.wikidata.org/wiki/{ext}")
            # If another film already claims this id, leave it: duplicates are resolved by matching.
            tx.execute(
                """INSERT INTO film_external_ids (source, external_id, film_id, url) VALUES (?, ?, ?, ?)
                   ON CONFLICT DO NOTHING""",
                [source, ext, film_id, url],
            )
        _mark(tx, film_id, "tmdb", "done")
    return True


def persist_wikidata_facts(db: Database, film_id: int, facts: list[Fact]) -> None:
    with db.transaction() as tx:
        tx.execute("DELETE FROM film_metadata WHERE film_id = ? AND source = 'wikidata'", [film_id])
        _insert_facts(tx, film_id, "wikidata", facts)
        _mark(tx, film_id, "wikidata", "done")


def mark(db: Database, film_id: int, source: str, status: str, error: str | None = None) -> None:
    with db.transaction() as tx:
        _mark(tx, film_id, source, status, error)


def clear_film_metadata(tx, film_id: int) -> None:
    """Drop everything fetched for a film (used when its match changes). Call inside a transaction."""
    for table in METADATA_TABLES:
        tx.execute(f"DELETE FROM {table} WHERE film_id = ?", [film_id])
    tx.execute("DELETE FROM film_external_ids WHERE film_id = ? AND source = 'wikidata'", [film_id])


def reset_enrichment(db: Database, film_id: int) -> None:
    """Fetch this film's metadata again on the next run (existing rows stay until replaced)."""
    with db.transaction() as tx:
        tx.execute("DELETE FROM film_enrichment WHERE film_id = ?", [film_id])


# --- background runner ----------------------------------------------------------

PENDING_TMDB = """
    SELECT f.id, e.source, e.external_id FROM films f
    JOIN film_external_ids e ON e.film_id = f.id AND e.source IN ('tmdb', 'tmdb_tv')
    WHERE f.match_status IN ('matched', 'manual')
      AND NOT EXISTS (SELECT 1 FROM film_enrichment x WHERE x.film_id = f.id AND x.source = 'tmdb')
    ORDER BY f.id LIMIT ?
"""
PENDING_WIKIDATA = """
    SELECT f.id, w.external_id AS qid, i.external_id AS imdb FROM films f
    JOIN film_enrichment t ON t.film_id = f.id AND t.source = 'tmdb'
    LEFT JOIN film_external_ids w ON w.film_id = f.id AND w.source = 'wikidata'
    LEFT JOIN film_external_ids i ON i.film_id = f.id AND i.source = 'imdb'
    WHERE f.match_status IN ('matched', 'manual')
      AND NOT EXISTS (SELECT 1 FROM film_enrichment x WHERE x.film_id = f.id AND x.source = 'wikidata')
      AND (w.external_id IS NOT NULL OR i.external_id IS NOT NULL)
    ORDER BY f.id LIMIT ?
"""


class EnrichmentRunner:
    """Fetches metadata for matched films in a background thread, one run at a time."""

    def __init__(
        self,
        db: Database,
        details_factory: Callable[[], FilmDetailsProvider],
        facts_factory: Callable[[], FactsProvider] | None,
        on_finish: Callable[[], object] | None = None,
    ):
        self._db = db
        # Called after each run that wasn't stopped, e.g. to regenerate questions.
        self.on_finish = on_finish
        self._details_factory = details_factory
        self._facts_factory = facts_factory
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.last_error: str | None = None
        self.processed = 0
        self.stage: str | None = None
        self._stop = threading.Event()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def stop(self, timeout: float = 10.0) -> None:
        """Ask a running fetch to finish its current film and stop (used at shutdown)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def start(self) -> bool:
        with self._lock:
            if self.running or self._stop.is_set():
                return False
            self._thread = threading.Thread(target=self.run, name="enrichment", daemon=True)
            self._thread.start()
            return True

    def run(self) -> None:
        """Alternate a TMDB batch and a Wikidata batch, so facts appear while the run goes on."""
        self.last_error = None
        self.processed = 0
        details = self._details_factory()
        facts = self._facts_factory() if self._facts_factory is not None else None
        try:
            while not self._stop.is_set():
                self.stage = "tmdb"
                did_tmdb = self._tmdb_batch(details)
                did_wikidata = False
                if facts is not None and not self._stop.is_set():
                    self.stage = "wikidata"
                    did_wikidata = self._wikidata_batch(facts)
                if not did_tmdb and not did_wikidata:
                    break
        except ProviderError as exc:
            self.last_error = str(exc)
            log.warning("Enrichment stopped: %s", exc)
        finally:
            self.stage = None
            _close(details)
            if facts is not None:
                _close(facts)
        if self.on_finish is not None and not self._stop.is_set():
            self.on_finish()

    def _tmdb_batch(self, provider: FilmDetailsProvider) -> bool:
        rows = self._db.cursor().execute(PENDING_TMDB, [BATCH]).fetchall()
        for film_id, source, ext in rows:
            if self._stop.is_set():
                break
            try:
                details = provider.details(ext, KIND_FOR_SOURCE[source])
                if details is None:
                    mark(self._db, film_id, "tmdb", "not_found", f"TMDB has no {source} {ext}")
                else:
                    persist_tmdb_details(self._db, film_id, details)
            except ProviderError:
                raise
            except Exception as exc:  # keep going; flag this film
                log.exception("Enriching film %s from TMDB failed", film_id)
                mark(self._db, film_id, "tmdb", "failed", str(exc)[:500])
            self.processed += 1
        return bool(rows)

    def _wikidata_batch(self, provider: FactsProvider) -> bool:
        rows = self._db.cursor().execute(PENDING_WIKIDATA, [BATCH]).fetchall()
        by_qid: dict[str, list[int]] = {}
        seen: set[int] = set()
        for film_id, qid, imdb in rows:
            if film_id in seen:  # a film can carry more than one cross-id
                continue
            seen.add(film_id)
            if qid is None:
                qid = provider.find_by_imdb(imdb)
                if qid is None:
                    mark(self._db, film_id, "wikidata", "not_found", f"No Wikidata item with IMDb ID {imdb}")
                    self.processed += 1
                    continue
                with self._db.transaction() as tx:
                    tx.execute(
                        """INSERT INTO film_external_ids (source, external_id, film_id, url)
                           VALUES ('wikidata', ?, ?, ?) ON CONFLICT DO NOTHING""",
                        [qid, film_id, f"https://www.wikidata.org/wiki/{qid}"],
                    )
            by_qid.setdefault(qid, []).append(film_id)
        if by_qid:
            facts = provider.facts(list(by_qid))
            for qid, film_ids in by_qid.items():
                for film_id in film_ids:
                    try:
                        persist_wikidata_facts(self._db, film_id, facts.get(qid, []))
                    except Exception as exc:
                        log.exception("Storing Wikidata facts for film %s failed", film_id)
                        mark(self._db, film_id, "wikidata", "failed", str(exc)[:500])
                    self.processed += 1
        return bool(rows)


def _close(provider: object) -> None:
    close = getattr(provider, "close", None)
    if close:
        close()
