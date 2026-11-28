"""Film metadata, people and enrichment endpoints."""

from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import AppState, get_state, require_user
from app.db import row_as_dict, rows_as_dicts
from app.metadata.providers.tmdb import KIND_FOR_SOURCE
from app.metadata.service import reset_enrichment

router = APIRouter(tags=["metadata"])

# Crew jobs worth showing up front, in display order.
KEY_JOBS = [
    "Director", "Creator", "Screenplay", "Writer", "Story", "Novel", "Author",
    "Director of Photography", "Original Music Composer", "Music", "Editor",
    "Producer", "Production Design", "Costume Design", "Casting",
]

ROLES = {
    "director": "c.job = 'Director'",
    "writer": "c.department = 'Writing'",
    "cinematographer": "c.job = 'Director of Photography'",
    "composer": "c.job IN ('Original Music Composer', 'Music')",
    "editor": "c.job = 'Editor'",
    # Leading roles only, so a cameo doesn't count as much as a lead.
    "cast": "c.credit_type = 'cast' AND c.billing_order < 15",
}


def _require_film(state: AppState, film_id: int) -> dict:
    film = row_as_dict(state.db.cursor().execute(
        "SELECT id, title, year, match_status FROM films WHERE id = ?", [film_id]))
    if film is None:
        raise HTTPException(404, "Film not found")
    return film


@router.get("/api/films/{film_id}/metadata")
def film_metadata(film_id: int, state: AppState = Depends(get_state)) -> dict:
    """Cast, crew, facts (each with source and confidence) and images for one film."""
    _require_film(state, film_id)
    cur = state.db.cursor()
    kind = cur.execute(
        "SELECT source FROM film_external_ids WHERE film_id = ? AND source IN ('tmdb', 'tmdb_tv') LIMIT 1",
        [film_id],
    ).fetchone()
    credits = rows_as_dicts(cur.execute(
        """SELECT c.credit_type, c.department, c.job, c.character, c.billing_order, c.episode_count,
                  p.id AS person_id, p.name, p.profile_path
           FROM film_credits c JOIN people p ON p.id = c.person_id
           WHERE c.film_id = ?
           ORDER BY c.credit_type, c.billing_order NULLS LAST, c.episode_count DESC NULLS LAST, p.name""",
        [film_id],
    ))
    cast = [c for c in credits if c["credit_type"] == "cast"]
    crew = [c for c in credits if c["credit_type"] == "crew"]
    key_crew = []
    for job in KEY_JOBS:
        people = [{"person_id": c["person_id"], "name": c["name"], "profile_path": c["profile_path"]}
                  for c in crew if c["job"] == job]
        if people:
            key_crew.append({"job": job, "people": people})
    facts: dict[str, list[dict]] = {}
    for f in rows_as_dicts(cur.execute(
        """SELECT fact_type, value_text, value_num, value_date, entity_id, qualifiers, source, source_url,
                  confidence, retrieved_at
           FROM film_metadata WHERE film_id = ?
           ORDER BY fact_type, try_cast(json_extract(qualifiers, '$.year') AS INTEGER) NULLS LAST,
                    confidence DESC, id""",
        [film_id],
    )):
        f["qualifiers"] = json.loads(f["qualifiers"]) if f["qualifiers"] else {}
        facts.setdefault(f.pop("fact_type"), []).append(f)
    images = rows_as_dicts(cur.execute(
        "SELECT kind, file_path, width, height, language FROM film_images WHERE film_id = ? ORDER BY id",
        [film_id],
    ))
    return {
        "film_id": film_id,
        "media_type": KIND_FOR_SOURCE[kind[0]] if kind else None,
        "enrichment": rows_as_dicts(cur.execute(
            "SELECT source, status, error, fetched_at FROM film_enrichment WHERE film_id = ? ORDER BY source",
            [film_id],
        )),
        "key_crew": key_crew,
        "cast": cast,
        "crew": crew,
        "facts": facts,
        "images": {
            "posters": [i for i in images if i["kind"] == "poster"],
            "stills": [i for i in images if i["kind"] == "backdrop"],
        },
        "coverage": row_as_dict(cur.execute(
            "SELECT * EXCLUDE (film_id) FROM film_metadata_coverage WHERE film_id = ?", [film_id])),
    }


@router.post("/api/films/{film_id}/metadata/refresh", status_code=202)
def refresh_film_metadata(film_id: int, state: AppState = Depends(get_state)) -> dict:
    film = _require_film(state, film_id)
    if film["match_status"] not in ("matched", "manual"):
        raise HTTPException(409, "Only matched films have metadata to fetch")
    if not state.settings.tmdb_configured:
        raise HTTPException(503, "TMDB is not configured")
    reset_enrichment(state.db, film_id)
    return {"started": state.start_enrichment(automatic=False)}


@router.get("/api/people/{person_id}")
def get_person(person_id: int, user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    """A person and every credit they have on films in the Hosaps database."""
    cur = state.db.cursor()
    person = row_as_dict(cur.execute("SELECT * FROM people WHERE id = ?", [person_id]))
    if person is None:
        raise HTTPException(404, "Person not found")
    tmdb = cur.execute(
        "SELECT external_id FROM person_external_ids WHERE person_id = ? AND source = 'tmdb'", [person_id]
    ).fetchone()
    person["tmdb_url"] = f"https://www.themoviedb.org/person/{tmdb[0]}" if tmdb else None
    person["credits"] = rows_as_dicts(cur.execute(
        """SELECT f.id AS film_id, f.title, f.year, f.poster_path, c.credit_type, c.department, c.job,
                  c.character, c.billing_order,
                  EXISTS (SELECT 1 FROM watched_films w WHERE w.film_id = f.id AND w.user_id = ?) AS watched
           FROM film_credits c JOIN films f ON f.id = c.film_id
           WHERE c.person_id = ?
           ORDER BY f.year NULLS LAST, f.title, c.credit_type, c.job""",
        [user_id, person_id],
    ))
    return person


@router.get("/api/users/{user_id}/people")
def top_people(
    user_id: int,
    role: Literal[tuple(ROLES)] = "director",  # type: ignore[valid-type]
    limit: int = Query(12, ge=1, le=100),
    state: AppState = Depends(get_state),
) -> list[dict]:
    """The people behind most of a player's films, with the player's average rating for them."""
    require_user(state, user_id)
    return rows_as_dicts(state.db.cursor().execute(
        f"""WITH credited AS (
                SELECT DISTINCT c.person_id, w.film_id
                FROM watched_films w JOIN film_credits c ON c.film_id = w.film_id
                WHERE w.user_id = ? AND {ROLES[role]}
            )
            SELECT p.id, p.name, p.profile_path, count(*) AS films,
                   round(avg(r.rating), 2) AS avg_rating, count(r.rating) AS rated
            FROM credited x JOIN people p ON p.id = x.person_id
            LEFT JOIN film_ratings r ON r.user_id = ? AND r.film_id = x.film_id
            GROUP BY p.id, p.name, p.profile_path
            ORDER BY films DESC, avg_rating DESC NULLS LAST, p.name
            LIMIT ?""",
        [user_id, user_id, limit],
    ))


@router.get("/api/enrichment/status")
def enrichment_status(user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    """Progress of metadata fetching: per-source status counts over matched films."""
    cur = state.db.cursor()
    scope = "WHERE f.match_status IN ('matched', 'manual')"
    params: list = []
    if user_id is not None:
        require_user(state, user_id)
        scope += " AND f.id IN (SELECT film_id FROM watched_films WHERE user_id = ?)"
        params.append(user_id)
    matched = cur.execute(f"SELECT count(*) FROM films f {scope}", params).fetchone()[0]
    counts: dict[str, dict[str, int]] = {}
    for source, status, n in cur.execute(
        f"""SELECT e.source, e.status, count(*) FROM film_enrichment e JOIN films f ON f.id = e.film_id
            {scope} GROUP BY 1, 2""",
        params,
    ).fetchall():
        counts.setdefault(source, {})[status] = n
    enricher = state.enricher
    return {
        "running": bool(enricher and enricher.running),
        "stage": enricher.stage if enricher else None,
        "processed": enricher.processed if enricher else 0,
        "last_error": enricher.last_error if enricher else None,
        "matched_films": matched,
        "tmdb_pending": matched - sum(counts.get("tmdb", {}).values()),
        "counts": counts,
        "wikidata_enabled": state.settings.wikidata_enabled,
    }


@router.post("/api/enrichment/run", status_code=202)
def run_enrichment(state: AppState = Depends(get_state)) -> dict:
    if not state.settings.tmdb_configured:
        raise HTTPException(503, "TMDB is not configured; set TMDB_API_TOKEN in .env")
    return {"started": state.start_enrichment(automatic=False)}
