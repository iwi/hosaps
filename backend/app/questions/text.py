"""Lenient matching for free-text answers: accents, case, punctuation, articles,
small typos, surname-only answers and "Last, First" order are all accepted."""

from __future__ import annotations

import re
import unicodedata

from rapidfuzz import fuzz

_ARTICLES = {"the", "a", "an", "el", "la", "los", "las", "le", "les", "il", "lo", "der", "die", "das"}
_TITLES = {"dr", "mr", "mrs", "ms", "miss", "sir", "dame", "lord", "lady", "captain", "capt", "officer",
           "detective", "det", "agent", "professor", "prof", "father", "sister", "uncle", "aunt"}
FUZZY_THRESHOLD = 88


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(text: str, drop: set[str]) -> list[str]:
    return [t for t in normalise(text).split() if t not in drop]


def name_variants(name: str) -> set[str]:
    """Acceptable spellings of a person's or character's name."""
    out = {normalise(name)}
    if "," in name:  # "Doe, John" -> "john doe"
        last, first = name.split(",", 1)
        out.add(normalise(f"{first} {last}"))
    stripped = " ".join(_tokens(name, _TITLES | _ARTICLES))
    if stripped:
        out.add(stripped)
    # Quoted nicknames: 'Harold "Hap" Arnold' -> "hap"
    for nick in re.findall(r"[\"“']([^\"”']+)[\"”']", name):
        out.add(normalise(nick))
        out.add(" ".join(_tokens(nick, _ARTICLES)))
    return {v for v in out if v}


def matches(answer: str, accepted: list[str], *, surname_ok: set[str] | None = None) -> bool:
    """True if `answer` is substantively one of `accepted`.

    `surname_ok` lists single-word answers (normalised) that identify one
    accepted name unambiguously, e.g. "kubrick".
    """
    given = normalise(answer)
    if not given:
        return False
    given_stripped = " ".join(_tokens(answer, _TITLES | _ARTICLES)) or given
    for target in accepted:
        for variant in name_variants(target):
            if given in (variant,) or given_stripped == variant:
                return True
            # Typos: compare whole strings, and word sets (order-insensitive), on longer answers only.
            if len(given) >= 4 and (fuzz.ratio(given_stripped, variant) >= FUZZY_THRESHOLD
                                    or fuzz.token_sort_ratio(given_stripped, variant) >= 92):
                return True
    if surname_ok:
        if given_stripped in surname_ok:
            return True
        if len(given_stripped) >= 5 and " " not in given_stripped:
            return any(fuzz.ratio(given_stripped, s) >= 85 for s in surname_ok)
    return False


def surname(name: str) -> str | None:
    tokens = _tokens(name, _TITLES)
    return tokens[-1] if len(tokens) >= 2 and len(tokens[-1]) >= 3 else None


def unique_surnames(names: list[str]) -> set[str]:
    """Surnames that point at exactly one of `names` (so "Coen" is not accepted when both brothers are listed)."""
    seen: dict[str, int] = {}
    for n in set(names):
        if s := surname(n):
            seen[s] = seen.get(s, 0) + 1
    return {s for s, count in seen.items() if count == 1}
