"""Application settings, read from environment variables and the repo-root `.env`."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # DuckDB file. ":memory:" is supported (used by tests).
    database_path: str = str(REPO_ROOT / "data" / "hosaps.duckdb")
    backup_dir: str = str(REPO_ROOT / "data" / "backups")

    # TMDB — either credential works; the v4 read access token is preferred.
    tmdb_api_token: str | None = None
    tmdb_api_key: str | None = None
    tmdb_base_url: str = "https://api.themoviedb.org/3"
    tmdb_image_base_url: str = "https://image.tmdb.org/t/p"
    tmdb_language: str = "en-US"
    # Minimum seconds between TMDB requests (TMDB allows ~50 req/s; stay well below).
    tmdb_min_interval: float = 0.05

    # Wikidata (CC0) supplies aspect ratio, colour, film format, awards, locations…
    wikidata_enabled: bool = True
    wikidata_api_url: str = "https://www.wikidata.org/w/api.php"
    wikidata_min_interval: float = 0.2

    # Fetch cast, crew, facts and images for matched films automatically.
    auto_enrich: bool = True

    # AI plot questions (optional). Without a key the SDK also accepts ANTHROPIC_AUTH_TOKEN
    # or an `ant auth login` profile. Generation only runs when started explicitly: it costs money.
    anthropic_api_key: str | None = None
    ai_model: str = "claude-opus-5-5"

    # Regenerate and re-verify questions automatically after metadata is fetched.
    auto_questions: bool = True

    # Upload limits for Letterboxd imports.
    max_upload_bytes: int = 25 * 1024 * 1024
    max_unzipped_bytes: int = 100 * 1024 * 1024

    # Start matching pending films automatically after an import.
    auto_match: bool = True

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Multiplayer: multiplies every room timer (question time, reveal, countdown). Tests use a
    # small value so games run in a fraction of a second; leave at 1 otherwise.
    room_time_scale: float = 1.0

    @property
    def tmdb_configured(self) -> bool:
        return bool(self.tmdb_api_token or self.tmdb_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
