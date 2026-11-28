from __future__ import annotations

import duckdb
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.api.deps import AppState, get_state, require_user
from app.db import row_as_dict, rows_as_dicts

router = APIRouter(prefix="/api/users", tags=["players"])


class UserCreate(BaseModel):
    display_name: str = Field(min_length=1, max_length=40)

    @field_validator("display_name")
    @classmethod
    def strip(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Name cannot be blank")
        return v


@router.get("")
def list_users(state: AppState = Depends(get_state)) -> list[dict]:
    cur = state.db.cursor().execute(
        """SELECT u.id, u.display_name, u.created_at, la.username AS letterboxd_username,
                  (SELECT count(*) FROM watched_films w WHERE w.user_id = u.id) AS film_count
           FROM users u LEFT JOIN letterboxd_accounts la ON la.user_id = u.id
           ORDER BY u.display_name"""
    )
    return rows_as_dicts(cur)


@router.post("", status_code=201)
def create_user(body: UserCreate, state: AppState = Depends(get_state)) -> dict:
    try:
        with state.db.transaction() as tx:
            user_id = tx.execute(
                "INSERT INTO users (display_name) VALUES (?) RETURNING id", [body.display_name]
            ).fetchone()[0]
    except duckdb.ConstraintException:
        raise HTTPException(409, "A player with that name already exists") from None
    return require_user(state, user_id)


@router.get("/{user_id}")
def get_user(user_id: int, state: AppState = Depends(get_state)) -> dict:
    user = require_user(state, user_id)
    cur = state.db.cursor()
    stats = row_as_dict(cur.execute(
        """SELECT count(*) AS watched,
                  count(*) FILTER (WHERE is_rated) AS rated,
                  count(*) FILTER (WHERE is_reviewed) AS reviewed,
                  count(*) FILTER (WHERE liked) AS liked,
                  count(*) FILTER (WHERE is_rewatched) AS rewatched,
                  count(*) FILTER (WHERE is_matched) AS matched,
                  count(*) FILTER (WHERE shared_with_count > 0) AS shared,
                  round(avg(rating), 2) AS average_rating,
                  sum(diary_count) AS diary_entries
           FROM user_film_collection WHERE user_id = ?""",
        [user_id],
    ))
    account = row_as_dict(cur.execute(
        "SELECT username, joined_on, last_import_id, updated_at FROM letterboxd_accounts WHERE user_id = ?",
        [user_id],
    ))
    recent = rows_as_dicts(cur.execute(
        """SELECT d.watched_on, d.rating, d.rewatch, f.id AS film_id, f.title, f.year, f.poster_path
           FROM diary_entries d JOIN films f ON f.id = d.film_id
           WHERE d.user_id = ? AND d.watched_on IS NOT NULL
           ORDER BY d.watched_on DESC, d.id DESC LIMIT 12""",
        [user_id],
    ))
    by_decade = rows_as_dicts(cur.execute(
        """SELECT (f.year // 10) * 10 AS decade, count(*) AS films
           FROM watched_films w JOIN films f ON f.id = w.film_id
           WHERE w.user_id = ? AND f.year IS NOT NULL GROUP BY 1 ORDER BY 1""",
        [user_id],
    ))
    return {**user, "stats": stats, "letterboxd": account, "recent_diary": recent, "by_decade": by_decade}
