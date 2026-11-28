"""Wikidata client: structured facts TMDB doesn't have (aspect ratio, colour,
film format, awards, filming locations, box office, adaptations, sequels).

Wikidata is CC0. We use the MediaWiki API (`wbgetentities`) rather than the
SPARQL endpoint: it's batchable (50 items per call) and far less rate-limited.
Requests carry a descriptive User-Agent, as Wikimedia's policy asks.
"""

from __future__ import annotations

import threading
import time

import httpx

from app.metadata.models import Fact
from app.metadata.providers.base import ProviderError

USER_AGENT = "Hosaps/0.1 (film quiz; https://github.com/iwi/hosaps)"
BATCH = 50

# Wikidata property -> our fact_type. Ids verified against wikidata.org.
PROPERTIES = {
    "P2061": "aspect_ratio",
    "P462": "color",
    "P3803": "film_format",
    "P915": "filming_location",
    "P840": "narrative_location",
    "P166": "award",
    "P1411": "nomination",
    "P2142": "box_office",
    "P2130": "budget",
    "P144": "based_on",
    "P179": "series",
    "P155": "follows",
    "P156": "followed_by",
}
# Properties where Wikidata may hold several competing figures; keep the preferred one(s).
PREFER_RANKED = {"P2142", "P2130"}
# Qualifiers worth keeping, and the key they're stored under.
QUALIFIERS = {"P585": "year", "P3005": "place", "P1686": "for_work"}
# "imported from Wikimedia project": an automated copy, not a real reference.
WEAK_REFERENCE_PROPS = {"P143", "P4656", "P813"}


class WikidataClient:
    source = "wikidata"

    def __init__(
        self,
        *,
        api_url: str = "https://www.wikidata.org/w/api.php",
        language: str = "en",
        min_interval: float = 0.2,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
    ):
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=30.0,
            transport=transport,
        )
        self._api_url = api_url
        self._language = language
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._lock = threading.Lock()
        self._last_request = 0.0
        # Labels repeat a lot across films (awards, places, "color"); cache them per client.
        self._label_cache: dict[str, str | None] = {}

    def close(self) -> None:
        self._client.close()

    # --- public API -----------------------------------------------------------

    def find_by_imdb(self, imdb_id: str) -> str | None:
        """The Wikidata item whose IMDb ID (P345) is `imdb_id`, if exactly one exists."""
        data = self._get({"action": "query", "list": "search", "srsearch": f"haswbstatement:P345={imdb_id}",
                          "srlimit": 2})
        hits = data.get("query", {}).get("search", [])
        return hits[0]["title"] if len(hits) == 1 else None

    def facts(self, ids: list[str]) -> dict[str, list[Fact]]:
        """Facts for each item id. Items that don't exist map to an empty list."""
        entities: dict[str, dict] = {}
        for chunk in _chunks(ids, BATCH):
            data = self._get({"action": "wbgetentities", "ids": "|".join(chunk), "props": "claims"})
            entities.update(data.get("entities", {}))
        labels = self._labels({ref for e in entities.values() for ref in _referenced_items(e)})
        return {qid: parse_entity(qid, entities.get(qid, {}), labels) for qid in ids}

    # --- internals ------------------------------------------------------------

    def _labels(self, ids: set[str]) -> dict[str, str]:
        missing = sorted(i for i in ids if i not in self._label_cache)
        self._label_cache.update(self._fetch_labels(missing))
        for i in missing:
            self._label_cache.setdefault(i, None)
        return {i: label for i in ids if (label := self._label_cache.get(i))}

    def _fetch_labels(self, ids: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        langs = f"{self._language}|mul"
        for chunk in _chunks(ids, BATCH):
            data = self._get({"action": "wbgetentities", "ids": "|".join(chunk), "props": "labels",
                              "languages": langs})
            for qid, e in data.get("entities", {}).items():
                labels = e.get("labels", {})
                label = labels.get(self._language) or labels.get("mul")
                if label:
                    out[qid] = label["value"]
        return out

    def _get(self, params: dict) -> dict:
        params = {**params, "format": "json", "formatversion": 1, "maxlag": 5}
        for attempt in range(self._max_retries + 1):
            self._throttle()
            try:
                resp = self._client.get(self._api_url, params=params)
            except httpx.HTTPError as exc:
                if attempt == self._max_retries:
                    raise ProviderError(f"Wikidata request failed: {exc}") from exc
                time.sleep(1.0 * 2**attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == self._max_retries:
                    raise ProviderError(f"Wikidata returned {resp.status_code}")
                time.sleep(min(float(resp.headers.get("Retry-After", 2 * 2**attempt)), 30))
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"Wikidata returned {resp.status_code}")
            data = resp.json()
            if data.get("error", {}).get("code") == "maxlag":
                # Wikidata's servers are busy: back off as their etiquette asks.
                time.sleep(min(float(resp.headers.get("Retry-After", 5)), 30))
                continue
            if "error" in data:
                raise ProviderError(f"Wikidata error: {data['error'].get('info', data['error'])}")
            return data
        raise ProviderError("Wikidata is busy (maxlag); try again later")

    def _throttle(self) -> None:
        with self._lock:
            wait = self._min_interval - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()


# --- parsing (pure) -----------------------------------------------------------

def _chunks(items: list[str], size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _statements(entity: dict, prop: str) -> list[dict]:
    claims = [c for c in entity.get("claims", {}).get(prop, []) if c.get("rank") != "deprecated"]
    if prop in PREFER_RANKED and any(c.get("rank") == "preferred" for c in claims):
        claims = [c for c in claims if c.get("rank") == "preferred"]
    return [c for c in claims if c.get("mainsnak", {}).get("snaktype") == "value"]


def _item_id(snak: dict) -> str | None:
    value = snak.get("datavalue", {}).get("value")
    return value.get("id") if isinstance(value, dict) else None


def _unit_id(snak: dict) -> str | None:
    unit = snak.get("datavalue", {}).get("value", {}).get("unit", "")
    return unit.rsplit("/", 1)[-1] if unit.startswith("http") else None


def _referenced_items(entity: dict) -> set[str]:
    refs: set[str] = set()
    for prop in PROPERTIES:
        for c in _statements(entity, prop):
            snak = c["mainsnak"]
            if qid := _item_id(snak) or _unit_id(snak):
                refs.add(qid)
            for q in QUALIFIERS:
                for qs in c.get("qualifiers", {}).get(q, []):
                    if qid := _item_id(qs):
                        refs.add(qid)
    return refs


def _confidence(claim: dict) -> float:
    referenced = any(set(r.get("snaks", {})) - WEAK_REFERENCE_PROPS for r in claim.get("references", []))
    base = 0.85 if referenced else 0.7
    return min(base + (0.05 if claim.get("rank") == "preferred" else 0.0), 0.95)


def _qualifiers(claim: dict, labels: dict[str, str]) -> dict:
    out: dict = {}
    for prop, key in QUALIFIERS.items():
        for qs in claim.get("qualifiers", {}).get(prop, []):
            value = qs.get("datavalue", {}).get("value")
            if prop == "P585" and isinstance(value, dict) and value.get("time", "")[1:5].isdigit():
                out[key] = int(value["time"][1:5])
            elif (qid := _item_id(qs)) and qid in labels:
                out[key] = labels[qid]
    return out


def _money(amount: float, currency: str | None) -> str:
    if currency == "United States dollar":
        return f"${amount:,.0f}"
    return f"{amount:,.0f} {currency}" if currency else f"{amount:,.0f}"


def parse_entity(qid: str, entity: dict, labels: dict[str, str]) -> list[Fact]:
    facts: list[Fact] = []
    for prop, fact_type in PROPERTIES.items():
        for claim in _statements(entity, prop):
            snak = claim["mainsnak"]
            quals = _qualifiers(claim, labels)
            common = dict(qualifiers=quals, source_url=f"https://www.wikidata.org/wiki/{qid}#{prop}",
                          confidence=_confidence(claim))
            if snak.get("datatype") == "quantity":
                raw = snak["datavalue"]["value"].get("amount")
                try:
                    amount = float(raw)
                except (TypeError, ValueError):
                    continue
                currency = labels.get(_unit_id(snak) or "")
                if currency:
                    quals["currency"] = currency
                facts.append(Fact(fact_type, value_text=_money(amount, currency), value_num=amount, **common))
            elif (item := _item_id(snak)) and item in labels:
                facts.append(Fact(fact_type, value_text=labels[item], entity_id=item, **common))
    return facts
