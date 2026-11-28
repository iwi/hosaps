"""TMDB (The Movie Database) client.

Letterboxd's own catalogue is built on TMDB, so TMDB search gives the most
reliable matches for Letterboxd titles. Credentials stay on the server.
Attribution required by TMDB terms is shown in the UI footer.
"""

from __future__ import annotations

import threading
import time

import httpx

from app.metadata.providers.base import FilmCandidate, ProviderError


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

    def search(self, title: str, year: int | None) -> list[FilmCandidate]:
        params: dict[str, str | int] = {"query": title, "include_adult": "false"}
        if year:
            params["primary_release_year"] = year
        results = self._get("/search/movie", params).get("results", [])
        if not results and year:
            # Festival premieres often differ from the primary release year.
            params.pop("primary_release_year")
            params["year"] = year
            results = self._get("/search/movie", params).get("results", [])
        if not results and year:
            params.pop("year")
            results = self._get("/search/movie", params).get("results", [])
        return [self._candidate(r) for r in results[:10]]

    def get(self, external_id: str) -> FilmCandidate | None:
        try:
            data = self._get(f"/movie/{int(external_id)}", {})
        except ProviderError as exc:
            if "404" in str(exc):
                return None
            raise
        return self._candidate(data)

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
    def _candidate(r: dict) -> FilmCandidate:
        release = r.get("release_date") or ""
        return FilmCandidate(
            source="tmdb",
            external_id=str(r["id"]),
            title=r.get("title") or r.get("original_title") or "",
            original_title=r.get("original_title"),
            year=int(release[:4]) if release[:4].isdigit() else None,
            overview=r.get("overview") or None,
            poster_path=r.get("poster_path"),
            backdrop_path=r.get("backdrop_path"),
            original_language=r.get("original_language"),
            popularity=float(r.get("popularity") or 0),
            vote_count=int(r.get("vote_count") or 0),
            extra={"imdb_id": r["imdb_id"]} if r.get("imdb_id") else {},
        )
