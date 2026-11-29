"""In-memory view of the metadata that question templates read.

Loading everything once (a few bulk queries) keeps generation fast and lets
templates pick plausible wrong answers from the whole database.
"""

from __future__ import annotations

import json
import random
import re
from collections import defaultdict
from dataclasses import dataclass, field

from app.db import Database
from app.questions.models import SourceRef

KEY_JOBS = ("Director", "Screenplay", "Writer", "Director of Photography", "Original Music Composer", "Editor")
MAX_CAST_ORDER = 15

_GENERIC_CHARACTERS = {
    "himself", "herself", "themselves", "self", "narrator", "voice", "additional voices", "uncredited",
    "cameo", "man", "woman", "boy", "girl", "waiter", "waitress", "nurse", "doctor", "policeman", "police officer",
    "guard", "soldier", "reporter", "bartender", "driver", "secretary", "receptionist", "customer", "passenger",
    "mother", "father", "son", "daughter", "wife", "husband", "priest", "old man", "old woman", "young man",
    "young woman", "child", "kid", "baby", "dancer", "singer", "student", "teacher", "cop", "taxi driver",
}


def clean_character(character: str | None) -> str | None:
    """A character name fit for a question, or None for generic/uncredited roles."""
    if not character:
        return None
    c = re.sub(r"\((?:voice|uncredited|archive footage|as [^)]*)\)", "", character, flags=re.I).strip(" -/")
    if not c or re.search(r"\d|#", c):
        return None
    if c.casefold() in _GENERIC_CHARACTERS or c.casefold().startswith(("himself", "herself", "self ")):
        return None
    return c


def _with_article(country: str) -> str:
    """'the United States', 'the Netherlands'; 'France' stays as it is."""
    plural_or_union = ("United ", "Republic", "Kingdom", "Union", "Netherlands", "Philippines", "Islands")
    return f"the {country}" if any(w in country for w in plural_or_union) else country


@dataclass
class Film:
    id: int
    title: str
    year: int | None
    poster_path: str | None
    tmdb_url: str | None = None
    wikidata_url: str | None = None
    overview: str | None = None

    @property
    def label(self) -> str:
        return f"{self.title} ({self.year})" if self.year else self.title


@dataclass
class CastRow:
    person_id: int
    name: str
    character: str | None
    order: int
    profile_path: str | None
    gender: str | None


@dataclass
class FactRow:
    fact_type: str
    value_text: str
    value_num: float | None
    entity_id: str | None
    qualifiers: dict
    source: str
    source_url: str | None
    confidence: float


@dataclass
class GenerationContext:
    films: dict[int, Film] = field(default_factory=dict)
    crew: dict[int, dict[str, list[tuple[int, str]]]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(list)))
    cast: dict[int, list[CastRow]] = field(default_factory=lambda: defaultdict(list))
    facts: dict[int, dict[str, list[FactRow]]] = field(default_factory=lambda: defaultdict(lambda: defaultdict(list)))
    stills: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    textless_posters: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    keywords: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    people: dict[int, tuple[str, str | None, str | None]] = field(default_factory=dict)  # id -> (name, profile, gender)
    films_by_person: dict[tuple[int, str], set[int]] = field(default_factory=lambda: defaultdict(set))
    tmdb_reliability: float = 0.85
    _cache: dict = field(default_factory=dict)

    # --- loading -------------------------------------------------------------

    @classmethod
    def load(cls, db: Database, film_ids: list[int] | None = None) -> GenerationContext:
        """Load matched films that have TMDB metadata (optionally only `film_ids`)."""
        ctx = cls()
        cur = db.cursor()
        scope = """f.match_status IN ('matched', 'manual')
                   AND EXISTS (SELECT 1 FROM film_enrichment e WHERE e.film_id = f.id AND e.source = 'tmdb' AND e.status = 'done')"""
        params: list = []
        if film_ids is not None:
            scope += f" AND f.id IN (SELECT unnest(?::INTEGER[]))"
            params.append(film_ids)
        for fid, title, year, poster, overview, tmdb, wd in cur.execute(
            f"""SELECT f.id, f.title, f.year, f.poster_path, f.overview,
                       (SELECT url FROM film_external_ids x WHERE x.film_id = f.id AND x.source IN ('tmdb', 'tmdb_tv') LIMIT 1),
                       (SELECT url FROM film_external_ids x WHERE x.film_id = f.id AND x.source = 'wikidata' LIMIT 1)
                FROM films f WHERE {scope}""",
            params,
        ).fetchall():
            ctx.films[fid] = Film(fid, title, year, poster, tmdb, wd, overview)
        if not ctx.films:
            return ctx
        ids = list(ctx.films)
        ctx.tmdb_reliability = cur.execute("SELECT reliability FROM metadata_sources WHERE id = 'tmdb'").fetchone()[0]
        for fid, pid, kind, job, character, order, name, profile, gender in cur.execute(
            f"""SELECT c.film_id, c.person_id, c.credit_type, c.job, c.character, c.billing_order,
                       p.name, p.profile_path, p.gender
                FROM film_credits c JOIN people p ON p.id = c.person_id
                WHERE c.film_id IN (SELECT unnest(?::INTEGER[]))
                  AND ((c.credit_type = 'crew' AND c.job IN ({', '.join('?' * len(KEY_JOBS))}))
                       OR (c.credit_type = 'cast' AND c.billing_order < ?))
                ORDER BY c.film_id, c.billing_order NULLS LAST, c.id""",
            [ids, *KEY_JOBS, MAX_CAST_ORDER],
        ).fetchall():
            ctx.people[pid] = (name, profile, gender)
            if kind == "cast":
                ctx.cast[fid].append(CastRow(pid, name, character, order, profile, gender))
                ctx.films_by_person[(pid, "cast")].add(fid)
            elif (pid, name) not in ctx.crew[fid][job]:
                ctx.crew[fid][job].append((pid, name))
                ctx.films_by_person[(pid, job)].add(fid)
        for fid, ftype, text, num, entity, quals, source, url, conf in cur.execute(
            """SELECT film_id, fact_type, value_text, value_num, entity_id, qualifiers, source, source_url, confidence
               FROM film_metadata WHERE film_id IN (SELECT unnest(?::INTEGER[]))
               ORDER BY film_id, id""",
            [ids],
        ).fetchall():
            if ftype == "keyword":
                ctx.keywords[fid].append(text)
                continue
            ctx.facts[fid][ftype].append(
                FactRow(ftype, text, num, entity, json.loads(quals) if quals else {}, source, url, conf))
        for fid, kind, path, lang in cur.execute(
            """SELECT film_id, kind, file_path, language FROM film_images
               WHERE film_id IN (SELECT unnest(?::INTEGER[])) ORDER BY film_id, id""",
            [ids],
        ).fetchall():
            if kind == "backdrop" and lang is None:  # no text overlaid: a real still
                ctx.stills[fid].append(path)
            elif kind == "poster" and lang is None:
                ctx.textless_posters[fid].append(path)
        return ctx

    # --- helpers for templates -----------------------------------------------

    def credits_source(self, film_id: int) -> SourceRef:
        f = self.films[film_id]
        return SourceRef("tmdb", f"Cast and crew of {f.label} on TMDB", f"{f.tmdb_url}/cast" if f.tmdb_url else None)

    def film_source(self, film_id: int) -> SourceRef:
        f = self.films[film_id]
        return SourceRef("tmdb", f"{f.label} on TMDB", f.tmdb_url)

    def fact_source(self, film_id: int, fact: FactRow, what: str) -> SourceRef:
        name = {"tmdb": "TMDB", "wikidata": "Wikidata"}.get(fact.source, fact.source)
        return SourceRef(fact.source, f"{what} of {self.films[film_id].label} on {name}", fact.source_url)

    def people_with_job(self, job: str) -> list[int]:
        key = ("job", job)
        if key not in self._cache:
            self._cache[key] = sorted({pid for (pid, j) in self.films_by_person if j == job})
        return self._cache[key]

    def _years(self, pid: int, job: str) -> list[int]:
        key = ("years", pid, job)
        if key not in self._cache:
            self._cache[key] = [self.films[f].year for f in self.films_by_person[(pid, job)] if self.films[f].year]
        return self._cache[key]

    def distractor_people(self, rng: random.Random, job: str, exclude: set[int], near_year: int | None,
                          k: int = 3, gender: str | None = None) -> list[int]:
        """People credited with `job` on other films, preferring films from a similar era.

        Draws a random sample rather than scanning everyone: the cast pool has tens of thousands of people.
        """
        pool = self.people_with_job(job)
        sample = rng.sample(pool, min(len(pool), 300))
        names: set[str] = {self.people[p][0].casefold() for p in exclude if p in self.people}
        close, far = [], []
        for pid in sample:
            if pid in exclude:
                continue
            if gender and self.people[pid][2] and self.people[pid][2] != gender:
                continue
            years = self._years(pid, job)
            (close if near_year is None or any(abs(y - near_year) <= 15 for y in years) else far).append(pid)
        out = []
        for pid in close + far:
            name = self.people[pid][0].casefold()
            if name not in names:
                names.add(name)
                out.append(pid)
            if len(out) == k:
                break
        return out

    def distractor_films(self, rng: random.Random, film_id: int, k: int = 3, *, exclude: set[int] = frozenset(),
                         min_gap: int = 0, max_gap: int | None = 12) -> list[int]:
        """Other films, from a similar era unless `min_gap` asks for distance."""
        year = self.films[film_id].year
        titles = {self.films[film_id].title.casefold()}
        ids = self._cache.setdefault(("film_ids",), sorted(self.films))
        close, far = [], []
        for fid in rng.sample(ids, min(len(ids), 400)):
            f = self.films[fid]
            if fid == film_id or fid in exclude:
                continue
            gap = abs(f.year - year) if year and f.year else None
            if min_gap and (gap is None or gap < min_gap):
                continue
            (close if gap is not None and (max_gap is None or gap <= max_gap) else far).append(fid)
        out = []
        for fid in close + far:
            if self.films[fid].title.casefold() not in titles:
                titles.add(self.films[fid].title.casefold())
                out.append(fid)
            if len(out) == k:
                break
        return out

    # --- look-alike options ----------------------------------------------------

    def traits(self, film_id: int) -> dict:
        """What makes films look alike in a list of options: era, animation, colour, country, language, genre."""
        key = ("traits", film_id)
        if key not in self._cache:
            genres = {f.value_text for f in self.fact_values(film_id, "genre")}
            colours = {f.value_text for f in self.fact_values(film_id, "color")}
            self._cache[key] = {
                "year": self.films[film_id].year,
                "animated": "Animation" in genres,
                "bw": True if colours == {"black-and-white"} else False if colours == {"color"} else None,
                "countries": {f.value_text for f in self.fact_values(film_id, "country")},
                "languages": {f.value_text for f in self.fact_values(film_id, "language")},
                "genres": genres - {"Animation"},
            }
        return self._cache[key]

    def similarity(self, a: int, b: int) -> float | None:
        """How alike two films look as quiz options; None if one alone gives itself away
        (animated vs live action, black-and-white vs colour)."""
        ta, tb = self.traits(a), self.traits(b)
        if ta["animated"] != tb["animated"]:
            return None
        if ta["bw"] is not None and tb["bw"] is not None and ta["bw"] != tb["bw"]:
            return None
        score = 0.0
        if ta["year"] and tb["year"]:
            gap = abs(ta["year"] - tb["year"])
            score += 3 if gap <= 2 else 2 if gap <= 5 else 1 if gap <= 10 else -2 if gap > 25 else 0
        if ta["bw"] and tb["bw"]:
            score += 2  # rarer, so a stronger match than both being in colour
        if ta["countries"] & tb["countries"]:
            score += 2
        if ta["languages"] & tb["languages"]:
            score += 1
        score += min(2, len(ta["genres"] & tb["genres"]))
        return score

    def lookalike_films(self, rng: random.Random, film_id: int, k: int = 3, *, avoid=lambda other: False,
                        min_score: float = 5) -> list[int]:
        """Up to `k` other films that look as much like this one as possible, or [] if too few look alike."""
        titles = {self.films[film_id].title.casefold()}
        ids = self._cache.setdefault(("film_ids",), sorted(self.films))
        scored = []
        for fid in rng.sample(ids, min(len(ids), 800)):
            if fid == film_id or avoid(fid):
                continue
            sim = self.similarity(film_id, fid)
            if sim is not None and sim >= min_score:
                scored.append((sim, rng.random(), fid))
        out = []
        for _, _, fid in sorted(scored, reverse=True):
            if self.films[fid].title.casefold() not in titles:
                titles.add(self.films[fid].title.casefold())
                out.append(fid)
            if len(out) == k:
                return out
        return []

    def shared_traits(self, film_ids: list[int]) -> str:
        """What a set of options has in common, for the explanation: 'all black-and-white, from 1958–1962'."""
        ts = [self.traits(f) for f in film_ids]
        parts = []
        years = [t["year"] for t in ts if t["year"]]
        if len(years) == len(ts) and max(years) - min(years) <= 10:
            parts.append(f"from {min(years)}–{max(years)}" if max(years) != min(years) else f"from {years[0]}")
        if all(t["animated"] for t in ts):
            parts.append("animated")
        if all(t["bw"] for t in ts):
            parts.append("black-and-white")
        for field, label in (("countries", "from {}"), ("genres", "{}")):
            common = set.intersection(*(t[field] for t in ts))
            if common:
                parts.append(label.format(" and ".join(_with_article(c) for c in sorted(common)[:2])) if field == "countries"
                             else label.format(" ".join(sorted(common)[:2]).lower()) + " films")
        return ", ".join(parts)

    def characters_of(self, film_id: int) -> set[str]:
        """Normalised names of every billed character in a film (for checking wrong options)."""
        from app.questions.text import normalise
        key = ("chars", film_id)
        if key not in self._cache:
            names = set()
            for c in self.cast.get(film_id, []):
                for part in (c.character or "").split("/"):
                    if part.strip():
                        names.add(normalise(part))
            self._cache[key] = names
        return self._cache[key]

    def keyword_counts(self) -> dict[str, int]:
        if ("kw",) not in self._cache:
            counts: dict[str, int] = {}
            for kws in self.keywords.values():
                for k in set(kws):
                    counts[k] = counts.get(k, 0) + 1
            self._cache[("kw",)] = counts
        return self._cache[("kw",)]

    def fact_values(self, film_id: int, fact_type: str) -> list[FactRow]:
        return self.facts.get(film_id, {}).get(fact_type, [])

    def global_values(self, fact_type: str) -> list[str]:
        key = ("values", fact_type)
        if key not in self._cache:
            self._cache[key] = sorted({f.value_text for by_type in self.facts.values() for f in by_type.get(fact_type, [])})
        return self._cache[key]

    def other_film_by(self, person_id: int, job: str, not_film: int) -> Film | None:
        others = [self.films[f] for f in self.films_by_person.get((person_id, job), ()) if f != not_film]
        others.sort(key=lambda f: (f.year or 0, f.title))
        return others[-1] if others else None
