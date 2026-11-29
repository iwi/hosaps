"""Pick questions for a player and personalise their difficulty.

A question's stored difficulty reflects how obscure the information is. For a
given player it moves one level easier or harder depending on their
relationship with the film (loved, rewatched or reviewed it → easier; last seen
many years ago → harder) and their record in that category.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date

from app.db import Database
from app.questions.models import DIFFICULTIES, PLAYABLE_CONFIDENCE, PLAYABLE_STATUSES, harder

LONG_AGO_YEARS = 8
MIN_ATTEMPTS_FOR_SKILL = 10


@dataclass
class Relationship:
    rating: float | None
    liked: bool
    rewatched: bool
    reviewed: bool
    last_seen: date | None


def relationships(db: Database, user_id: int) -> dict[int, Relationship]:
    rows = db.cursor().execute(
        """SELECT film_id, rating, liked, is_rewatched OR diary_count >= 2, is_reviewed,
                  COALESCE(last_watched_on, logged_on)
           FROM user_film_collection WHERE user_id = ?""", [user_id]).fetchall()
    return {r[0]: Relationship(float(r[1]) if r[1] is not None else None, bool(r[2]), bool(r[3]), bool(r[4]), r[5])
            for r in rows}


def category_skill(db: Database, user_id: int) -> dict[str, float]:
    """Share of correct answers per category, once a player has enough attempts to judge."""
    rows = db.cursor().execute(
        """SELECT q.category, avg(a.credit), count(*) FROM question_attempts a JOIN questions q ON q.id = a.question_id
           WHERE a.user_id = ? GROUP BY 1""", [user_id]).fetchall()
    return {cat: acc for cat, acc, n in rows if n >= MIN_ATTEMPTS_FOR_SKILL}


def personal_difficulty(base: str, films: list[int], rel: dict[int, Relationship], skill: float | None,
                        today: date | None = None) -> str:
    today = today or date.today()
    known = [rel[f] for f in films if f in rel]
    shift = 0
    if any((r.rating or 0) >= 4.5 or r.liked or r.rewatched or r.reviewed for r in known):
        shift -= 1
    elif known and all(r.last_seen and (today - r.last_seen).days > LONG_AGO_YEARS * 365 for r in known):
        shift += 1
    if skill is not None:
        shift += -1 if skill >= 0.8 else 1 if skill <= 0.35 else 0
    return harder(base, max(-1, min(1, shift)))


@dataclass
class Candidate:
    id: int
    template: str
    category: str
    question_type: str
    base: str
    films: list[int]
    seen: int
    level: str = ""


def candidates(db: Database, user_id: int, categories: list[str] | None, types: list[str] | None) -> list[Candidate]:
    where = [f"q.verification_status IN ({', '.join('?' * len(PLAYABLE_STATUSES))})", "q.confidence >= ?"]
    params: list = [*PLAYABLE_STATUSES, PLAYABLE_CONFIDENCE]
    if categories:
        where.append(f"q.category IN ({', '.join('?' * len(categories))})")
        params += categories
    if types:
        where.append(f"q.question_type IN ({', '.join('?' * len(types))})")
        params += types
    rows = db.cursor().execute(
        f"""WITH mine AS (SELECT film_id FROM watched_films WHERE user_id = ?),
                 seen AS (SELECT question_id, count(*) AS n FROM question_attempts WHERE user_id = ? GROUP BY 1)
            SELECT q.id, q.template, q.category, q.question_type, q.difficulty, list(qf.film_id), COALESCE(any_value(s.n), 0)
            FROM questions q JOIN question_films qf ON qf.question_id = q.id
            LEFT JOIN seen s ON s.question_id = q.id
            WHERE {' AND '.join(where)}
            GROUP BY q.id, q.template, q.category, q.question_type, q.difficulty
            HAVING bool_and(qf.film_id IN (SELECT film_id FROM mine))""",
        [user_id, user_id, *params]).fetchall()
    return [Candidate(*r) for r in rows]


def pick(cands: list[Candidate], count: int, wanted: dict[str, str | None], rng: random.Random) -> list[Candidate]:
    """Choose `count` questions: the requested difficulty first, unseen before seen, no film twice,
    and a spread of categories and templates.

    Matching the requested level wins over variety: the nearest level is used up (relaxing the
    template and film limits if needed) before moving one level further away."""
    def distance(c: Candidate) -> int:
        target = wanted.get(c.category)
        return 0 if target is None else abs(DIFFICULTIES.index(c.level) - DIFFICULTIES.index(target))

    rng.shuffle(cands)
    cands.sort(key=lambda c: (distance(c), min(c.seen, 3)))
    per_template = max(1, math.ceil(count / 4))
    by_category: dict[str, list[Candidate]] = defaultdict(list)
    for c in cands:
        by_category[c.category].append(c)
    chosen: list[Candidate] = []
    used_films: set[int] = set()
    used_templates: dict[str, int] = defaultdict(int)
    order = list(by_category)
    rng.shuffle(order)
    for tier in sorted({distance(c) for c in cands}):
        # 0: spread films and templates; 1: allow repeated templates; 2: allow repeated films too.
        for relax in (0, 1, 2):
            progress = True
            while len(chosen) < count and progress:
                progress = False
                for cat in order:
                    queue = by_category[cat]
                    for i, c in enumerate(queue):
                        if distance(c) > tier:
                            break  # the queue is sorted by distance
                        if relax < 2 and used_films & set(c.films):
                            continue
                        if relax < 1 and used_templates[c.template] >= per_template:
                            continue
                        chosen.append(queue.pop(i))
                        used_films |= set(c.films)
                        used_templates[c.template] += 1
                        progress = True
                        break
                    if len(chosen) == count:
                        break
    return chosen
