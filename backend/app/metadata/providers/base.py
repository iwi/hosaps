"""Interfaces that metadata providers implement, so sources stay swappable."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

MediaKind = Literal["movie", "tv"]


class ProviderError(RuntimeError):
    """A provider request failed (network, rate limit, bad credentials…)."""


@dataclass
class FilmCandidate:
    """A possible canonical match for a title, as returned by a search provider."""

    source: str  # 'tmdb' (films) or 'tmdb_tv' (TV series: TMDB numbers them separately)
    external_id: str
    title: str
    original_title: str | None
    year: int | None
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    original_language: str | None = None
    popularity: float = 0.0
    vote_count: int = 0
    extra: dict = field(default_factory=dict)


class FilmSearchProvider(Protocol):
    source: str

    def search(self, title: str, year: int | None, kind: MediaKind = "movie") -> list[FilmCandidate]:
        """Candidates for a title. `year` narrows the search when given.

        `kind="tv"` searches TV series instead: Letterboxd lists some
        miniseries (e.g. *Dekalog*) as films, and TMDB holds them as TV.
        """
        ...

    def get(self, external_id: str, kind: MediaKind = "movie") -> FilmCandidate | None:
        """Fetch one record by the provider's own id."""
        ...
