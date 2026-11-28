from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.api.deps import AppState, close_provider, get_state, require_user
from app.db import row_as_dict, rows_as_dicts
from app.matching.matcher import score
from app.matching.service import apply_match, set_status, unlink
from app.metadata.providers.base import FilmCandidate, ProviderError
from app.metadata.providers.tmdb import KIND_FOR_SOURCE, NotAFilmLink, parse_tmdb_ref

router = APIRouter(tags=["films"])

SORTS = {
    "recent": "c.last_activity_on DESC NULLS LAST, f.title",
    "title": "f.title",
    "year": "f.year DESC NULLS LAST, f.title",
    "year_asc": "f.year ASC NULLS LAST, f.title",
    "rating": "c.rating DESC NULLS LAST, f.title",
    "watches": "c.diary_count DESC, f.title",
}
FILTERS = {
    "rated": "c.is_rated",
    "unrated": "NOT c.is_rated",
    "reviewed": "c.is_reviewed",
    "liked": "c.liked",
    "rewatched": "c.is_rewatched",
    "shared": "c.shared_with_count > 0",
    "matched": "c.is_matched",
    "needs_review": "f.match_status IN ('ambiguous', 'unmatched', 'pending')",
}


@router.get("/api/users/{user_id}/films")
def list_collection(
    user_id: int,
    q: str | None = Query(None, max_length=200),
    filter: Literal[tuple(FILTERS)] | None = None,  # type: ignore[valid-type]
    sort: Literal[tuple(SORTS)] = "recent",  # type: ignore[valid-type]
    decade: int | None = None,
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
    state: AppState = Depends(get_state),
) -> dict:
    require_user(state, user_id)
    where = ["c.user_id = ?"]
    params: list = [user_id]
    if q:
        where.append("(f.title ILIKE ? OR f.original_title ILIKE ? OR f.letterboxd_title ILIKE ?)")
        params += [f"%{q}%"] * 3
    if filter:
        where.append(FILTERS[filter])
    if decade is not None:
        where.append("f.year BETWEEN ? AND ?")
        params += [decade, decade + 9]
    base = f"FROM user_film_collection c JOIN films f ON f.id = c.film_id WHERE {' AND '.join(where)}"
    cur = state.db.cursor()
    total = cur.execute(f"SELECT count(*) {base}", params).fetchone()[0]
    items = rows_as_dicts(cur.execute(
        f"""SELECT f.id, f.title, f.original_title, f.year, f.poster_path, f.match_status,
                   c.rating, c.liked, c.is_reviewed, c.diary_count, c.is_rewatched,
                   c.last_watched_on, c.logged_on, c.shared_with_count
            {base} ORDER BY {SORTS[sort]} LIMIT ? OFFSET ?""",
        [*params, limit, offset],
    ))
    return {"total": total, "items": items, "limit": limit, "offset": offset}


@router.get("/api/films/{film_id}")
def get_film(film_id: int, user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    cur = state.db.cursor()
    film = row_as_dict(cur.execute("SELECT * FROM films WHERE id = ?", [film_id]))
    if film is None:
        raise HTTPException(404, "Film not found")
    film["match_candidates"] = json.loads(film["match_candidates"]) if film["match_candidates"] else []
    film["external_ids"] = rows_as_dicts(cur.execute(
        "SELECT source, external_id, url, retrieved_at FROM film_external_ids WHERE film_id = ? ORDER BY source",
        [film_id],
    ))
    sources = {e["source"] for e in film["external_ids"]}
    film["media_type"] = next((KIND_FOR_SOURCE[s] for s in ("tmdb_tv", "tmdb") if s in sources), None)
    film["watched_by"] = rows_as_dicts(cur.execute(
        """SELECT u.id, u.display_name FROM watched_films w JOIN users u ON u.id = w.user_id
           WHERE w.film_id = ? ORDER BY u.display_name""",
        [film_id],
    ))
    if user_id is not None:
        film["mine"] = {
            "collection": row_as_dict(cur.execute(
                "SELECT * FROM user_film_collection WHERE user_id = ? AND film_id = ?", [user_id, film_id]
            )),
            "diary": rows_as_dicts(cur.execute(
                """SELECT watched_on, logged_on, rating, rewatch, tags FROM diary_entries
                   WHERE user_id = ? AND film_id = ? ORDER BY watched_on DESC NULLS LAST""",
                [user_id, film_id],
            )),
            "reviews": rows_as_dicts(cur.execute(
                """SELECT review_text, rating, watched_on, published_on FROM film_reviews
                   WHERE user_id = ? AND film_id = ? ORDER BY published_on DESC NULLS LAST""",
                [user_id, film_id],
            )),
        }
    return film


@router.get("/api/films/{film_id}/search")
def search_candidates(
    film_id: int,
    q: str = Query(..., min_length=1, max_length=300),
    year: int | None = None,
    state: AppState = Depends(get_state),
) -> list[dict]:
    """Live TMDB lookup for the manual-match screen.

    `q` may be a title, a TMDB film or TV link, `tmdb:<id>`, `tv:<id>`, or a
    bare film id. A bare number is looked up as an id *and* searched as a
    title, since films like "1917" or "2046" have numeric titles. Title
    searches cover films and TV series (some miniseries are films on
    Letterboxd). An id hit, if any, comes first.
    """
    if not state.settings.tmdb_configured:
        raise HTTPException(503, "TMDB is not configured")
    try:
        ref = parse_tmdb_ref(q)
    except NotAFilmLink as exc:
        raise HTTPException(422, str(exc)) from None
    by_id: list[FilmCandidate] = []
    by_title: list[FilmCandidate] = []
    client = state.provider()
    try:
        if ref is not None:
            if (hit := client.get(str(ref.tmdb_id), ref.kind)) is not None:
                by_id.append(hit)
            elif ref.explicit:
                what = "TV series" if ref.kind == "tv" else "film"
                raise HTTPException(404, f"No TMDB {what} with id {ref.tmdb_id}")
        if ref is None or not ref.explicit:
            text = q.strip()
            by_title = client.search(text, year) + client.search(text, year, kind="tv")
            # Rank films and series together by how well they fit the query.
            by_title.sort(key=lambda c: (-round(score(text, year, c) * 20), -c.popularity))
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from None
    finally:
        close_provider(client)
    seen = {(c.source, c.external_id) for c in by_id}
    found = [(c, "tmdb_id") for c in by_id] + [
        (c, "search") for c in by_title if (c.source, c.external_id) not in seen
    ]
    return [
        {"source": c.source, "external_id": c.external_id, "title": c.title,
         "original_title": c.original_title, "year": c.year, "poster_path": c.poster_path,
         "overview": c.overview, "popularity": c.popularity, "matched_by": how,
         "media_type": KIND_FOR_SOURCE[c.source]}
        for c, how in found
    ]


class MatchRequest(BaseModel):
    action: Literal["match", "ignore", "unmatch", "retry"]
    tmdb_id: int | None = None
    media_type: Literal["movie", "tv"] = "movie"


@router.post("/api/films/{film_id}/match")
def set_match(film_id: int, body: MatchRequest, state: AppState = Depends(get_state)) -> dict:
    if state.db.cursor().execute("SELECT 1 FROM films WHERE id = ?", [film_id]).fetchone() is None:
        raise HTTPException(404, "Film not found")
    if body.action == "ignore":
        set_status(state.db, film_id, "ignored", "Skipped by a player (not on TMDB or not a film)")
    elif body.action == "unmatch":
        unlink(state.db, film_id)
    elif body.action == "retry":
        set_status(state.db, film_id, "pending")
        state.matcher.start()
    else:
        if body.tmdb_id is None:
            raise HTTPException(422, "tmdb_id is required to match")
        client = state.provider()
        try:
            candidate = client.get(str(body.tmdb_id), body.media_type)
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from None
        finally:
            close_provider(client)
        if candidate is None:
            raise HTTPException(404, f"No TMDB {'TV series' if body.media_type == 'tv' else 'film'} with that id")
        note = "Matched manually to a TMDB TV series" if body.media_type == "tv" else "Matched manually"
        film_id = apply_match(state.db, film_id, candidate, status="manual", confidence=1.0, note=note)
        state.start_enrichment()
    return get_film(film_id, state=state)


@router.get("/api/matching/status")
def matching_status(user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    cur = state.db.cursor()
    if user_id is not None:
        require_user(state, user_id)
        counts = dict(cur.execute(
            """SELECT f.match_status, count(*) FROM watched_films w JOIN films f ON f.id = w.film_id
               WHERE w.user_id = ? GROUP BY 1""",
            [user_id],
        ).fetchall())
    else:
        counts = dict(cur.execute("SELECT match_status, count(*) FROM films GROUP BY 1").fetchall())
    return {
        "running": state.matcher.running,
        "processed": state.matcher.processed,
        "last_error": state.matcher.last_error,
        "provider_configured": state.settings.tmdb_configured,
        "counts": counts,
    }


@router.post("/api/matching/run", status_code=202)
def run_matching(state: AppState = Depends(get_state)) -> dict:
    if not state.settings.tmdb_configured:
        raise HTTPException(503, "TMDB is not configured; set TMDB_API_TOKEN in .env")
    return {"started": state.matcher.start()}
