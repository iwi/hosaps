"""Interfaces that metadata providers implement, so sources stay swappable."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(RuntimeError):
    """A provider request failed (network, rate limit, bad credentials…)."""


@dataclass
class FilmCandidate:
    """A possible canonical match for a title, as returned by a search provider."""

    source: str  # 'tmdb'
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

    def search(self, title: str, year: int | None) -> list[FilmCandidate]:
        """Candidates for a title. `year` narrows the search when given."""
        ...

    def get(self, external_id: str) -> FilmCandidate | None:
        """Fetch one film by the provider's own id."""
        ...
