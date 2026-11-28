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

from app.metadata.models import Credit, Fact, FilmDetails, Image, PersonRef
from app.metadata.providers.base import FilmCandidate, MediaKind, ProviderError

GENDERS = {1: "female", 2: "male", 3: "non-binary"}
MAX_CAST = 50
MAX_POSTERS = 10
MAX_BACKDROPS = 20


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

    def details(self, external_id: str, kind: MediaKind = "movie") -> FilmDetails | None:
        """Credits, facts, images and cross-ids for one film or TV series (one request)."""
        credits = "credits" if kind == "movie" else "aggregate_credits"
        params = {
            "append_to_response": f"{credits},images,external_ids,keywords",
            "include_image_language": "en,null",
        }
        try:
            data = self._get(f"/{kind}/{int(external_id)}", params)
        except ProviderError as exc:
            if "404" in str(exc):
                return None
            raise
        return parse_details(data, kind)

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


# --- details parsing (pure; tested with recorded-shape payloads) ----------------

def _person(p: dict) -> PersonRef:
    return PersonRef(
        source="tmdb",
        external_id=str(p["id"]),
        name=p.get("name") or "",
        profile_path=p.get("profile_path"),
        known_for_department=p.get("known_for_department"),
        gender=GENDERS.get(p.get("gender") or 0),
    )


def _credits(data: dict, kind: MediaKind) -> list[Credit]:
    out: list[Credit] = []
    seen: set[tuple] = set()

    def add(c: Credit) -> None:
        key = (c.person.external_id, c.credit_type, c.job, c.character)
        if c.person.name and key not in seen:
            seen.add(key)
            out.append(c)

    if kind == "movie":
        block = data.get("credits") or {}
        for p in sorted(block.get("cast", []), key=lambda p: p.get("order", 999))[:MAX_CAST]:
            add(Credit(_person(p), "cast", character=p.get("character") or None, billing_order=p.get("order")))
        for p in block.get("crew", []):
            add(Credit(_person(p), "crew", department=p.get("department"), job=p.get("job")))
    else:
        block = data.get("aggregate_credits") or {}
        for p in sorted(block.get("cast", []), key=lambda p: p.get("order", 999))[:MAX_CAST]:
            roles = [r for r in p.get("roles", []) if r.get("character")]
            add(Credit(_person(p), "cast", character=" / ".join(r["character"] for r in roles) or None,
                       billing_order=p.get("order"), episode_count=p.get("total_episode_count")))
        for p in data.get("created_by", []):
            add(Credit(_person(p), "crew", department="Writing", job="Creator"))
        for p in block.get("crew", []):
            for j in p.get("jobs", []):
                add(Credit(_person(p), "crew", department=p.get("department"), job=j.get("job"),
                           episode_count=j.get("episode_count")))
    return out


def _facts(data: dict, kind: MediaKind, url: str) -> list[Fact]:
    facts: list[Fact] = []

    def add(fact_type: str, **kw) -> None:
        facts.append(Fact(fact_type, source_url=url, **kw))

    date = data.get("release_date") if kind == "movie" else data.get("first_air_date")
    if date:
        add("release_date", value_text=date, value_date=date)
    if kind == "movie":
        if data.get("runtime"):
            add("runtime", value_text=f"{data['runtime']} min", value_num=data["runtime"])
        # TMDB reports budget and revenue in US dollars; 0 means unknown.
        if data.get("budget"):
            add("budget", value_text=f"${data['budget']:,}", value_num=data["budget"], qualifiers={"currency": "USD"})
        if data.get("revenue"):
            # Crowd-sourced and often incomplete, so trusted less than other fields.
            add("box_office", value_text=f"${data['revenue']:,}", value_num=data["revenue"],
                qualifiers={"currency": "USD", "place": "worldwide"}, confidence=0.6)
        if coll := data.get("belongs_to_collection"):
            add("series", value_text=coll.get("name"), entity_id=f"collection/{coll['id']}")
    else:
        if data.get("last_air_date"):
            add("last_air_date", value_text=data["last_air_date"], value_date=data["last_air_date"])
        if runtimes := [r for r in data.get("episode_run_time") or [] if r]:
            add("episode_runtime", value_text=f"{runtimes[0]} min", value_num=runtimes[0])
        for field_name in ("number_of_episodes", "number_of_seasons"):
            if data.get(field_name):
                add(field_name, value_text=str(data[field_name]), value_num=data[field_name])
        if data.get("type"):
            add("tv_type", value_text=data["type"])
        for n in data.get("networks", []):
            add("network", value_text=n.get("name"), entity_id=f"network/{n['id']}")
    if data.get("tagline"):
        add("tagline", value_text=data["tagline"])
    for g in data.get("genres", []):
        add("genre", value_text=g.get("name"), entity_id=f"genre/{g['id']}")
    for c in data.get("production_companies", []):
        add("production_company", value_text=c.get("name"), entity_id=f"company/{c['id']}",
            qualifiers={"country": c["origin_country"]} if c.get("origin_country") else {})
    for c in data.get("production_countries", []):
        add("country", value_text=c.get("name"), entity_id=c.get("iso_3166_1"))
    for lang in data.get("spoken_languages", []):
        add("language", value_text=lang.get("english_name") or lang.get("name"), entity_id=lang.get("iso_639_1"))
    kw = data.get("keywords") or {}
    for k in kw.get("keywords", kw.get("results", [])):
        add("keyword", value_text=k.get("name"), entity_id=f"keyword/{k['id']}")
    return [f for f in facts if f.value_text]


def _images(data: dict) -> list[Image]:
    block = data.get("images") or {}
    out: list[Image] = []
    for kind, key, limit in (("poster", "posters", MAX_POSTERS), ("backdrop", "backdrops", MAX_BACKDROPS)):
        for i in block.get(key, [])[:limit]:
            if i.get("file_path"):
                out.append(Image(kind, i["file_path"], i.get("width"), i.get("height"),
                                 i.get("iso_639_1"), i.get("vote_average")))
    return out


def parse_details(data: dict, kind: MediaKind) -> FilmDetails:
    source = SOURCE_FOR_KIND[kind]
    url = tmdb_url(source, str(data["id"]))
    ext = data.get("external_ids") or {}
    imdb = ext.get("imdb_id") or data.get("imdb_id")
    return FilmDetails(
        source=source,
        external_id=str(data["id"]),
        credits=_credits(data, kind),
        facts=_facts(data, kind, url),
        images=_images(data),
        external_ids={k: v for k, v in (("imdb", imdb), ("wikidata", ext.get("wikidata_id"))) if v},
    )
