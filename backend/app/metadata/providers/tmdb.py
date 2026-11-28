"""TMDB (The Movie Database) client.

Letterboxd's own catalogue is built on TMDB, so TMDB search gives the most
reliable matches for Letterboxd titles. Credentials stay on the server.
Attribution required by TMDB terms is shown in the UI footer.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass

import httpx

from app.metadata.providers.base import FilmCandidate, MediaKind, ProviderError


_URL_RE = re.compile(r"themoviedb\.org/(?:[a-z]{2}(?:-[A-Z]{2})?/)?(movie|tv|person|collection)/(\d+)", re.I)
_PREFIX_RE = re.compile(r"^\s*(tmdb|tv|tmdb[\s_-]?tv)\s*[:#]?\s*(\d+)\s*$", re.I)
_DIGITS_RE = re.compile(r"^\s*(\d{1,9})\s*$")

SOURCE_FOR_KIND: dict[str, str] = {"movie": "tmdb", "tv": "tmdb_tv"}
KIND_FOR_SOURCE: dict[str, MediaKind] = {"tmdb": "movie", "tmdb_tv": "tv"}


def tmdb_url(source: str, external_id: str) -> str:
    return f"https://www.themoviedb.org/{KIND_FOR_SOURCE[source]}/{external_id}"


@dataclass(frozen=True)
class TmdbRef:
    """A TMDB id recognised in free text.

    `explicit` is False for a bare number, which could also be a title
    ("1917", "2046"), so callers should run a title search as well.
    """

    tmdb_id: int
    explicit: bool
    kind: MediaKind = "movie"


class NotAFilmLink(ValueError):
    pass


def parse_tmdb_ref(text: str) -> TmdbRef | None:
    """Recognise a TMDB film or TV link, `tmdb:123`, `tv:123`, or a bare film id."""
    if m := _URL_RE.search(text):
        kind = m.group(1).lower()
        if kind not in ("movie", "tv"):
            raise NotAFilmLink(f"That is a TMDB {kind} link; paste a film (/movie/) or TV (/tv/) link")
        return TmdbRef(int(m.group(2)), explicit=True, kind=kind)  # type: ignore[arg-type]
    if m := _PREFIX_RE.match(text):
        kind = "movie" if m.group(1).lower() == "tmdb" else "tv"
        return TmdbRef(int(m.group(2)), explicit=True, kind=kind)
    if m := _DIGITS_RE.match(text):
        return TmdbRef(int(m.group(1)), explicit=False)
    return None


class TmdbClient:
    source = "tmdb"

    def __init__(
        self,
        *,
        api_token: str | None = None,
        api_key: str | None = None,
        base_url: str = "https://api.themoviedb.org/3",
        language: str = "en-US",
        min_interval: float = 0.05,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
    ):
        if not (api_token or api_key):
            raise ProviderError("TMDB credentials are not configured")
        headers = {"Accept": "application/json"}
        params: dict[str, str] = {"language": language}
        if api_token:
            headers["Authorization"] = f"Bearer {api_token}"
        else:
            params["api_key"] = api_key  # type: ignore[assignment]
        self._client = httpx.Client(
            base_url=base_url, headers=headers, params=params, timeout=15.0, transport=transport
        )
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._lock = threading.Lock()
        self._last_request = 0.0

    def close(self) -> None:
        self._client.close()

    # --- public API -----------------------------------------------------------

    def search(self, title: str, year: int | None, kind: MediaKind = "movie") -> list[FilmCandidate]:
        year_param = "primary_release_year" if kind == "movie" else "first_air_date_year"
        path = f"/search/{kind}"
        params: dict[str, str | int] = {"query": title, "include_adult": "false"}
        if year:
            params[year_param] = year
        results = self._get(path, params).get("results", [])
        if not results and year and kind == "movie":
            # Festival premieres often differ from the primary release year.
            params.pop(year_param)
            params["year"] = year
            results = self._get(path, params).get("results", [])
        if not results and year:
            params.pop(year_param, None)
            params.pop("year", None)
            results = self._get(path, params).get("results", [])
        return [self._candidate(r, kind) for r in results[:10]]

    def get(self, external_id: str, kind: MediaKind = "movie") -> FilmCandidate | None:
        params = {"append_to_response": "external_ids"} if kind == "tv" else {}
        try:
            data = self._get(f"/{kind}/{int(external_id)}", params)
        except ProviderError as exc:
            if "404" in str(exc):
                return None
            raise
        return self._candidate(data, kind)

    # --- internals ------------------------------------------------------------

    def _get(self, path: str, params: dict) -> dict:
        for attempt in range(self._max_retries + 1):
            self._throttle()
            try:
                resp = self._client.get(path, params=params)
            except httpx.HTTPError as exc:
                if attempt == self._max_retries:
                    raise ProviderError(f"TMDB request failed: {exc}") from exc
                time.sleep(0.5 * 2**attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == self._max_retries:
                    raise ProviderError(f"TMDB returned {resp.status_code}")
                retry_after = float(resp.headers.get("Retry-After", 0.5 * 2**attempt))
                time.sleep(min(retry_after, 10))
                continue
            if resp.status_code == 401:
                raise ProviderError("TMDB rejected the credentials (401)")
            if resp.status_code >= 400:
                raise ProviderError(f"TMDB returned {resp.status_code} for {path}")
            return resp.json()
        raise ProviderError("TMDB request failed")  # pragma: no cover

    def _throttle(self) -> None:
        with self._lock:
            wait = self._min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()

    @staticmethod
    def _candidate(r: dict, kind: MediaKind = "movie") -> FilmCandidate:
        if kind == "tv":
            title, original, date = r.get("name"), r.get("original_name"), r.get("first_air_date")
            imdb_id = (r.get("external_ids") or {}).get("imdb_id")
            extra = {k: r[k] for k in ("type", "number_of_seasons", "number_of_episodes") if r.get(k) is not None}
        else:
            title, original, date = r.get("title"), r.get("original_title"), r.get("release_date")
            imdb_id = r.get("imdb_id")
            extra = {}
        if imdb_id:
            extra["imdb_id"] = imdb_id
        date = date or ""
        return FilmCandidate(
            source=SOURCE_FOR_KIND[kind],
            external_id=str(r["id"]),
            title=title or original or "",
            original_title=original,
            year=int(date[:4]) if date[:4].isdigit() else None,
            overview=r.get("overview") or None,
            poster_path=r.get("poster_path"),
            backdrop_path=r.get("backdrop_path"),
            original_language=r.get("original_language"),
            popularity=float(r.get("popularity") or 0),
            vote_count=int(r.get("vote_count") or 0),
            extra=extra,
        )
