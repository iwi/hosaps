"""Fetch a film's plot summary from English Wikipedia, via its Wikidata item.

Only the "Plot" (or equivalent) section is kept. Text is CC BY-SA 4.0; every
question made from it links back to the article.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass

import httpx

from app.metadata.providers.base import ProviderError
from app.metadata.providers.wikidata import USER_AGENT

PLOT_HEADINGS = ("plot", "plot summary", "synopsis", "summary", "story", "premise", "storyline", "narrative")
MIN_WORDS = 120


@dataclass
class PlotText:
    title: str
    url: str
    revision_id: int | None
    text: str

    @property
    def text_hash(self) -> str:
        return text_hash(self.text)


def text_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def extract_plot(plaintext: str) -> str | None:
    """The body of the first plot-like level-2 section of an `explaintext` extract."""
    parts = re.split(r"^==\s*([^=].*?)\s*==\s*$", plaintext, flags=re.M)
    # parts: [lead, heading1, body1, heading2, body2, ...]
    for heading, body in zip(parts[1::2], parts[2::2]):
        if heading.strip().casefold() in PLOT_HEADINGS:
            body = re.sub(r"^===.*?===\s*$", "", body, flags=re.M)  # drop subsection titles, keep their text
            body = re.sub(r"\n{3,}", "\n\n", body).strip()
            return body if len(body.split()) >= MIN_WORDS else None
    return None


class WikipediaClient:
    def __init__(self, *, transport: httpx.BaseTransport | None = None, min_interval: float = 0.2):
        self._client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30.0, transport=transport)
        self._min_interval = min_interval
        self._last = 0.0

    def close(self) -> None:
        self._client.close()

    def _get(self, url: str, params: dict) -> dict:
        for attempt in range(4):
            wait = self._min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                resp = self._client.get(url, params={**params, "format": "json", "formatversion": 2, "maxlag": 5})
            except httpx.HTTPError as exc:
                if attempt == 3:
                    raise ProviderError(f"Wikipedia request failed: {exc}") from exc
                time.sleep(2 ** attempt)
                continue
            if resp.status_code == 429 or resp.status_code >= 500:
                time.sleep(min(float(resp.headers.get("Retry-After", 2 ** attempt)), 30))
                continue
            if resp.status_code >= 400:
                raise ProviderError(f"Wikipedia returned {resp.status_code}")
            data = resp.json()
            if data.get("error", {}).get("code") == "maxlag":
                time.sleep(5)
                continue
            return data
        raise ProviderError("Wikipedia is busy; try again later")

    def enwiki_title(self, qid: str) -> str | None:
        data = self._get("https://www.wikidata.org/w/api.php",
                         {"action": "wbgetentities", "ids": qid, "props": "sitelinks", "sitefilter": "enwiki"})
        entity = data.get("entities", {}).get(qid, {})
        link = entity.get("sitelinks", {}).get("enwiki")
        return link.get("title") if link else None

    def plot(self, qid: str) -> PlotText | None:
        title = self.enwiki_title(qid)
        if not title:
            return None
        data = self._get("https://en.wikipedia.org/w/api.php", {
            "action": "query", "prop": "extracts|revisions|info", "explaintext": 1, "exsectionformat": "wiki",
            "rvprop": "ids", "inprop": "url", "titles": title, "redirects": 1,
        })
        pages = data.get("query", {}).get("pages", [])
        if not pages or pages[0].get("missing"):
            return None
        page = pages[0]
        text = extract_plot(page.get("extract") or "")
        if not text:
            return None
        rev = (page.get("revisions") or [{}])[0].get("revid")
        url = page.get("fullurl") or f"https://en.wikipedia.org/wiki/{page['title'].replace(' ', '_')}"
        return PlotText(page["title"], url, rev, text)
