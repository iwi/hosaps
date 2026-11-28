import httpx
import pytest

from app.metadata.providers.base import ProviderError
from app.metadata.providers.tmdb import TmdbClient


def make(handler, **kw):
    return TmdbClient(api_token="t", transport=httpx.MockTransport(handler), min_interval=0, **kw)


def test_search_parses_results_and_sends_bearer():
    def handler(req: httpx.Request):
        assert req.headers["Authorization"] == "Bearer t"
        assert req.url.params["primary_release_year"] == "1979"
        return httpx.Response(200, json={"results": [
            {"id": 1398, "title": "Stalker", "original_title": "Сталкер", "release_date": "1979-05-25", "popularity": 12.5},
        ]})
    [c] = make(handler).search("Stalker", 1979)
    assert (c.external_id, c.year, c.original_title) == ("1398", 1979, "Сталкер")


def test_search_falls_back_without_year():
    calls = []
    def handler(req):
        calls.append(dict(req.url.params))
        if "year" in req.url.params or "primary_release_year" in req.url.params:
            return httpx.Response(200, json={"results": []})
        return httpx.Response(200, json={"results": [{"id": 1, "title": "X", "release_date": ""}]})
    [c] = make(handler).search("X", 1990)
    assert len(calls) == 3 and c.year is None


def test_retries_on_rate_limit():
    attempts = {"n": 0}
    def handler(req):
        attempts["n"] += 1
        if attempts["n"] < 2:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"results": []})
    make(handler).search("X", None)
    assert attempts["n"] == 2


def test_bad_credentials_raise():
    with pytest.raises(ProviderError, match="401"):
        make(lambda req: httpx.Response(401)).search("X", None)


def test_get_missing_returns_none():
    assert make(lambda req: httpx.Response(404)).get("123") is None


def test_requires_credentials():
    with pytest.raises(ProviderError):
        TmdbClient()
