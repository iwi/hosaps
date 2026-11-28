from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException, Request

from app.config import Settings
from app.db import Database
from app.matching.service import MatchingRunner
from app.metadata.providers.base import FilmSearchProvider
from app.metadata.providers.tmdb import TmdbClient


def close_provider(provider: object) -> None:
    close = getattr(provider, "close", None)
    if close:
        close()


@dataclass
class AppState:
    settings: Settings
    db: Database
    matcher: MatchingRunner
    provider_factory: Callable[[], FilmSearchProvider] | None = None

    def provider(self) -> FilmSearchProvider:
        """The film search provider (TMDB in production, a fake in tests)."""
        return self.provider_factory() if self.provider_factory else self.tmdb()

    def tmdb(self) -> TmdbClient:
        s = self.settings
        return TmdbClient(
            api_token=s.tmdb_api_token,
            api_key=s.tmdb_api_key,
            base_url=s.tmdb_base_url,
            language=s.tmdb_language,
            min_interval=s.tmdb_min_interval,
        )


def get_state(request: Request) -> AppState:
    return request.app.state.hosaps


def require_user(state: AppState, user_id: int) -> dict:
    row = state.db.cursor().execute(
        "SELECT id, display_name, created_at FROM users WHERE id = ?", [user_id]
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Player not found")
    return {"id": row[0], "display_name": row[1], "created_at": row[2]}
