"""Pure scoring logic for matching an imported (title, year) to provider candidates."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.metadata.providers.base import FilmCandidate

ACCEPT_SCORE = 0.90  # minimum score to auto-accept
MIN_MARGIN = 0.05  # top candidate must beat the runner-up by this much…
POPULARITY_TIEBREAK = 3.0  # …or be this many times more popular when scores tie
_ARTICLES = re.compile(r"^(the|a|an|le|la|les|l|el|los|las|il|lo|gli|der|die|das|o|os|as)\s+")


def normalise_title(title: str) -> str:
    text = unicodedata.normalize("NFKD", title)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = text.replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_similarity(a: str, b: str | None) -> float:
    if not b:
        return 0.0
    na, nb = normalise_title(a), normalise_title(b)
    if na == nb:
        return 1.0
    stripped = _ARTICLES.sub("", na) == _ARTICLES.sub("", nb)
    return 0.98 if stripped else fuzz.ratio(na, nb) / 100


def year_score(wanted: int | None, found: int | None) -> float:
    if wanted is None or found is None:
        return 0.7
    return {0: 1.0, 1: 0.85, 2: 0.6}.get(abs(wanted - found), 0.1)


def score(title: str, year: int | None, c: FilmCandidate) -> float:
    t = max(title_similarity(title, c.title), title_similarity(title, c.original_title))
    return round(0.7 * t + 0.3 * year_score(year, c.year), 4)


@dataclass
class MatchDecision:
    status: str  # 'matched' | 'ambiguous' | 'unmatched'
    candidate: FilmCandidate | None
    confidence: float
    ranked: list[tuple[FilmCandidate, float]]
    note: str | None = None


def decide(title: str, year: int | None, candidates: list[FilmCandidate]) -> MatchDecision:
    ranked = sorted(((c, score(title, year, c)) for c in candidates), key=lambda cs: (-cs[1], -cs[0].popularity))
    if not ranked:
        return MatchDecision("unmatched", None, 0.0, [], "No candidates found")
    top, top_score = ranked[0]
    if top_score < ACCEPT_SCORE:
        return MatchDecision("unmatched" if top_score < 0.6 else "ambiguous", None, top_score, ranked,
                             f"Best candidate scored {top_score:.2f}")
    if len(ranked) > 1:
        runner, runner_score = ranked[1]
        if top_score - runner_score < MIN_MARGIN:
            if top.popularity >= POPULARITY_TIEBREAK * max(runner.popularity, 0.1):
                return MatchDecision("matched", top, round(top_score * 0.95, 4), ranked,
                                     "Tie broken by popularity")
            return MatchDecision("ambiguous", None, top_score, ranked,
                                 f"{len([1 for _, s in ranked if top_score - s < MIN_MARGIN])} similar candidates")
    return MatchDecision("matched", top, top_score, ranked)
