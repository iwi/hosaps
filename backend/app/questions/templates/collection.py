"""Templates spanning several films of one player's collection: odd one out,
connections, chronological ordering, career order, and matching."""

from __future__ import annotations

import itertools

from app.questions.context import GenerationContext
from app.questions.models import Evidence, QuestionDraft
from app.questions.templates.common import LETTERS, choice_options, eliminate_hint, finish, rng_for, text_hints

MAX_PER_TEMPLATE = 15


def _sole_director(ctx: GenerationContext, fid: int) -> tuple[int, str] | None:
    d = ctx.crew[fid].get("Director", [])
    return d[0] if len(d) == 1 else None


def _ranked_people(ctx: GenerationContext, films: set[int], job: str, min_films: int, max_order: int = 99):
    counts: dict[int, set[int]] = {}
    for fid in films:
        if job == "cast":
            pids = {c.person_id for c in ctx.cast[fid] if c.order < max_order}
        else:
            pids = {p for p, _ in ctx.crew[fid].get(job, [])}
        for pid in pids:
            counts.setdefault(pid, set()).add(fid)
    ranked = [(pid, fs) for pid, fs in counts.items() if len(fs) >= min_films]
    ranked.sort(key=lambda t: (-len(t[1]), ctx.people[t[0]][0]))
    return ranked


def odd_one_out(ctx: GenerationContext, films: set[int]) -> list[QuestionDraft]:
    out = []
    for job, label, verb in (("Director", "directed by", "directed"), ("cast", "starring", "appears in")):
        ranked = _ranked_people(ctx, films, job, 3, max_order=5)
        for pid, theirs in ranked[:MAX_PER_TEMPLATE]:
            name = ctx.people[pid][0]
            key = f"odd_one_out:{job}:{pid}"
            rng = rng_for(key)
            three = rng.sample(sorted(theirs), 3)
            # The odd one: a film in this collection the person has no credit on, from a similar era.
            all_theirs = ctx.films_by_person.get((pid, job), set())
            years = [ctx.films[f].year or 0 for f in three]
            pool = [f for f in sorted(films) if f not in all_theirs and ctx.films[f].year
                    and min(years) - 5 <= ctx.films[f].year <= max(years) + 5
                    and f not in three]
            if not pool:
                continue
            odd = rng.choice(pool)
            labels = [ctx.films[f].label for f in three]
            options, correct = choice_options(rng, ctx.films[odd].label, labels)
            prompt = (f"Which of these films was not directed by {name}?" if job == "Director"
                      else f"In which of these films does {name} not appear?")
            evidence = [Evidence("credit", f, person_id=pid, job=job) for f in three]
            evidence.append(Evidence("credit", odd, person_id=pid, job=job, absent=True))
            out.append(finish(QuestionDraft(
                dedupe_key=key, template="odd_one_out", category="connections", question_type="odd_one_out",
                difficulty="medium" if job == "Director" else "hard", prompt=prompt,
                payload={"options": options}, answer={"option": correct},
                explanation=f"{name} {verb} {', '.join(labels[:-1])} and {labels[-1]}, but not {ctx.films[odd].label}.",
                film_ids=sorted({*three, odd}), evidence=evidence,
                sources=[ctx.credits_source(f) for f in (*three, odd)],
                # Cast lists stop at 50 names, so "not in it" is slightly less certain for actors.
                confidence=ctx.tmdb_reliability * (1.0 if job == "Director" else 0.95),
                correct_text=ctx.films[odd].label, distractors=labels,
                hints=text_hints([eliminate_hint(rng, options, correct)]),
            )))
    return out


def connection(ctx: GenerationContext, films: set[int]) -> list[QuestionDraft]:
    """Which actor appears in all three films? Wrong options come from those films' casts."""
    out = []
    for pid, theirs in _ranked_people(ctx, films, "cast", 3, max_order=10)[:MAX_PER_TEMPLATE]:
        name = ctx.people[pid][0]
        key = f"connection:cast:{pid}"
        rng = rng_for(key)
        three = sorted(rng.sample(sorted(theirs), 3))
        in_all = set.intersection(*({c.person_id for c in ctx.cast[f]} for f in three))
        decoys = {c.person_id: c.name for f in three for c in ctx.cast[f][:8] if c.person_id not in in_all}
        if len(decoys) < 3:
            continue
        picks = rng.sample(sorted(decoys), 3)
        names = [decoys[p] for p in picks]
        options, correct = choice_options(rng, name, names)
        labels = [ctx.films[f].label for f in three]
        evidence = [Evidence("credit", f, person_id=pid, job="cast") for f in three]
        for p in picks:  # each decoy is missing from at least one of the three films
            missing = next(f for f in three if p not in {c.person_id for c in ctx.cast[f]})
            evidence.append(Evidence("credit", missing, person_id=p, job="cast", absent=True))
        out.append(finish(QuestionDraft(
            dedupe_key=key, template="connection", category="connections", question_type="connection",
            difficulty="hard", prompt="Which actor appears in all three of these films?",
            payload={"films": [{"id": f, "label": ctx.films[f].label, "poster": ctx.films[f].poster_path} for f in three],
                     "options": options},
            answer={"option": correct}, explanation=f"{name} appears in {', '.join(labels)}.",
            film_ids=three, evidence=evidence, sources=[ctx.credits_source(f) for f in three],
            confidence=ctx.tmdb_reliability * 0.95, correct_text=name, distractors=names,
            hints=text_hints([eliminate_hint(rng, options, correct)]),
        )))
    return out


def _ordering(ctx: GenerationContext, key: str, chosen: list[int], prompt: str, category: str, level: str,
              explanation_prefix: str) -> QuestionDraft:
    rng = rng_for(key)
    ordered = sorted(chosen, key=lambda f: (ctx.films[f].year, ctx.films[f].title))
    # Ids are shuffled too, so the answer can't be read off them.
    letters = list(LETTERS[:len(ordered)])
    rng.shuffle(letters)
    ids = dict(zip(ordered, letters))
    items = [{"id": ids[f], "text": ctx.films[f].label.rsplit(" (", 1)[0], "poster": ctx.films[f].poster_path}
             for f in ordered]
    shown = items[:]
    while [s["id"] for s in shown] == [i["id"] for i in items]:
        rng.shuffle(shown)
    first = ctx.films[ordered[0]]
    return QuestionDraft(
        dedupe_key=key, template=key.split(":")[0], category=category, question_type="ordering", difficulty=level,
        prompt=prompt, payload={"items": shown, "direction": "earliest first"},
        answer={"order": [ids[f] for f in ordered]},
        explanation=explanation_prefix + ", ".join(ctx.films[f].label for f in ordered) + ".",
        film_ids=sorted(chosen), evidence=[Evidence("film", f, field="year", value=str(ctx.films[f].year)) for f in chosen],
        sources=[ctx.film_source(f) for f in ordered], confidence=ctx.tmdb_reliability,
        correct_text=" → ".join(ctx.films[f].title for f in ordered),
        hints=text_hints([f"The earliest is {first.title}.",
                          f"The latest is {ctx.films[ordered[-1]].title}."]),
    )


def chronology(ctx: GenerationContext, films: set[int], user_id: int) -> list[QuestionDraft]:
    """Put four of the player's films in release order. Distinct years only, so there is one answer."""
    rng = rng_for(f"chronology-pick:{user_id}")
    dated = sorted(f for f in films if ctx.films[f].year)
    out, used = [], set()
    attempts = 0
    while len(out) < MAX_PER_TEMPLATE and attempts < 200 and len(dated) >= 4:
        attempts += 1
        chosen = rng.sample(dated, 4)
        years = sorted(ctx.films[f].year for f in chosen)
        gaps = [b - a for a, b in itertools.pairwise(years)]
        if min(gaps) == 0 or frozenset(chosen) in used:
            continue
        used.add(frozenset(chosen))
        level = "easy" if min(gaps) >= 10 else "medium" if min(gaps) >= 4 else "hard"
        key = "chronology:" + ",".join(map(str, sorted(chosen)))
        out.append(_ordering(ctx, key, chosen, "Put these films in order of release, earliest first.",
                             "production", level, "In order: "))
    return out


def career_order(ctx: GenerationContext, films: set[int]) -> list[QuestionDraft]:
    """Order four films by one director (Firsts & Lasts)."""
    out = []
    for pid, theirs in _ranked_people(ctx, films, "Director", 4)[:MAX_PER_TEMPLATE]:
        name = ctx.people[pid][0]
        dated = sorted({f for f in theirs if ctx.films[f].year}, key=lambda f: ctx.films[f].year)
        if len({ctx.films[f].year for f in dated}) < 4:
            continue
        key = f"career_order:{pid}"
        rng = rng_for(key)
        by_year: dict[int, int] = {}
        for f in dated:
            by_year.setdefault(ctx.films[f].year, f)
        chosen = rng.sample(sorted(by_year.values()), 4)
        out.append(_ordering(ctx, key, chosen, f"Put these {name} films in the order they were made, earliest first.",
                             "firsts", "hard", f"{name}'s films in order: "))
    return out


def match_directors(ctx: GenerationContext, films: set[int], user_id: int) -> list[QuestionDraft]:
    """Match four films to their directors."""
    rng = rng_for(f"match-pick:{user_id}")
    candidates = sorted(f for f in films if _sole_director(ctx, f))
    out, used, attempts = [], set(), 0
    while len(out) < MAX_PER_TEMPLATE and attempts < 200 and len(candidates) >= 4:
        attempts += 1
        chosen = sorted(rng.sample(candidates, 4))
        directors = [_sole_director(ctx, f) for f in chosen]
        if len({d[0] for d in directors}) < 4 or frozenset(chosen) in used:
            continue
        used.add(frozenset(chosen))
        key = "match_directors:" + ",".join(map(str, chosen))
        qrng = rng_for(key)
        left = [{"id": f"f{i}", "text": ctx.films[f].label} for i, f in enumerate(chosen)]
        letters = list(LETTERS[:4])
        qrng.shuffle(letters)  # right-hand ids don't line up with left-hand ones
        right = [{"id": letters[i], "text": d[1]} for i, d in enumerate(directors)]
        shown_right = sorted(right, key=lambda r: r["id"])
        out.append(QuestionDraft(
            dedupe_key=key, template="match_directors", category="cast_crew", question_type="matching",
            difficulty="medium", prompt="Match each film to its director.",
            payload={"left": left, "right": shown_right}, answer={"pairs": {f"f{i}": letters[i] for i in range(4)}},
            explanation="; ".join(f"{ctx.films[f].label}: {d[1]}" for f, d in zip(chosen, directors)) + ".",
            film_ids=chosen, evidence=[Evidence("credit", f, person_id=d[0], job="Director") for f, d in zip(chosen, directors)],
            sources=[ctx.credits_source(f) for f in chosen], confidence=ctx.tmdb_reliability,
            correct_text="; ".join(f"{ctx.films[f].title} – {d[1]}" for f, d in zip(chosen, directors)),
            hints=text_hints([f"{directors[0][1]} directed {ctx.films[chosen[0]].title}."]),
        ))
    return out


def collection_drafts(ctx: GenerationContext, films: set[int], user_id: int) -> list[QuestionDraft]:
    films = {f for f in films if f in ctx.films}
    if len(films) < 4:
        return []
    return (odd_one_out(ctx, films) + connection(ctx, films) + chronology(ctx, films, user_id)
            + career_order(ctx, films) + match_directors(ctx, films, user_id))
