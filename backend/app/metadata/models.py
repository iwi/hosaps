"""Source-neutral metadata records that providers return and the service stores."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class PersonRef:
    source: str  # 'tmdb'
    external_id: str
    name: str
    profile_path: str | None = None
    known_for_department: str | None = None
    gender: str | None = None


@dataclass
class Credit:
    person: PersonRef
    credit_type: str  # 'cast' | 'crew'
    department: str | None = None
    job: str | None = None
    character: str | None = None
    billing_order: int | None = None
    episode_count: int | None = None


@dataclass
class Fact:
    fact_type: str
    value_text: str | None = None
    value_num: float | None = None
    value_date: str | None = None  # ISO date
    entity_id: str | None = None
    qualifiers: dict = field(default_factory=dict)
    source_url: str | None = None
    confidence: float | None = None  # None = the source's default reliability


@dataclass
class Image:
    kind: str  # 'poster' | 'backdrop'
    file_path: str
    width: int | None = None
    height: int | None = None
    language: str | None = None
    vote_average: float | None = None


@dataclass
class FilmDetails:
    """Everything one provider knows about one film."""

    source: str
    external_id: str
    credits: list[Credit] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    images: list[Image] = field(default_factory=list)
    # Ids in other systems, e.g. {"imdb": "tt0079944", "wikidata": "Q200437"}.
    external_ids: dict[str, str] = field(default_factory=dict)


class FilmDetailsProvider(Protocol):
    def details(self, external_id: str, kind: str = "movie") -> FilmDetails | None:
        """Full metadata for one record, or None if the provider doesn't have it."""
        ...


class FactsProvider(Protocol):
    """A structured-facts source keyed by its own ids (Wikidata QIDs)."""

    def facts(self, ids: list[str]) -> dict[str, list[Fact]]:
        ...

    def find_by_imdb(self, imdb_id: str) -> str | None:
        ...
