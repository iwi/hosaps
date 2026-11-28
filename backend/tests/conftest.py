from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.metadata.providers.base import FilmCandidate

SAMPLE_DIR = Path(__file__).resolve().parents[2] / "sample_data" / "letterboxd-sample"


def sample_files() -> dict[str, bytes]:
    return {str(p.relative_to(SAMPLE_DIR)): p.read_bytes() for p in SAMPLE_DIR.rglob("*.csv")}


def sample_zip(prefix: str = "letterboxd-hosaps_sample-2026-11-28/") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path, data in sample_files().items():
            zf.writestr(prefix + path, data)
    return buf.getvalue()


SOURCES = {"movie": "tmdb", "tv": "tmdb_tv"}


class FakeProvider:
    """In-memory stand-in for TMDB."""

    source = "tmdb"

    def __init__(self, films: list[FilmCandidate] | None = None):
        self.films = films or []
        self.searches: list[tuple[str, int | None]] = []

    def search(self, title, year, kind="movie"):
        self.searches.append((title, year) if kind == "movie" else (title, year, kind))
        from app.matching.matcher import title_similarity
        return [c for c in self.films if c.source == SOURCES[kind]
                and max(title_similarity(title, c.title), title_similarity(title, c.original_title)) > 0.5]

    def get(self, external_id, kind="movie"):
        return next((c for c in self.films if c.external_id == external_id and c.source == SOURCES[kind]), None)


def cand(tmdb_id: int, title: str, year: int | None, original: str | None = None, popularity: float = 10.0, **kw) -> FilmCandidate:
    return FilmCandidate("tmdb", str(tmdb_id), title, original or title, year, popularity=popularity, **kw)


def tv(tmdb_id: int, title: str, year: int | None, original: str | None = None, popularity: float = 10.0, **kw) -> FilmCandidate:
    return FilmCandidate("tmdb_tv", str(tmdb_id), title, original or title, year, popularity=popularity, **kw)


@pytest.fixture
def db() -> Database:
    database = Database(":memory:")
    database.migrate()
    yield database
    database.close()


@pytest.fixture
def user_id(db) -> int:
    return db.cursor().execute("INSERT INTO users (display_name) VALUES ('Ana') RETURNING id").fetchone()[0]


@pytest.fixture
def fake_provider() -> FakeProvider:
    return FakeProvider([
        cand(1398, "Stalker", 1979, "Сталкер"),
        cand(593, "Solaris", 1972, "Солярис", popularity=20),
        cand(2103, "Solaris", 2002, popularity=15),
        cand(194, "Amélie", 2001, "Le Fabuleux Destin d'Amélie Poulain"),
        cand(1018, "Mulholland Drive", 2001),
    ])


@pytest.fixture
def client(fake_provider) -> TestClient:
    settings = Settings(database_path=":memory:", tmdb_api_token="test", auto_match=False, _env_file=None)
    app = create_app(settings, provider_factory=lambda: fake_provider)
    with TestClient(app) as c:
        yield c
