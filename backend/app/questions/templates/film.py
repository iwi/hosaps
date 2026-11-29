"""Templates about a single film. Each returns zero or more drafts; a template that
lacks the data it needs (or can't make the question unambiguous) returns nothing."""

from __future__ import annotations

from app.questions.context import FactRow, GenerationContext, clean_character
from app.questions.models import Evidence, QuestionDraft, SourceRef, harder
from app.questions.templates.common import (
    alike_note, choice_options, eliminate_hint, finish, initials, letters_hint, rng_for, text_hints,
)
from app.questions.text import normalise, surname, unique_surnames

# Crew questions: job -> (template, category, difficulty, prompt, explanation verb)
CREW = {
    "Director": ("director", "cast_crew", "easy", "Who directed {film}?", "directed"),
    "Screenplay": ("screenwriter", "cast_crew", "medium", "Who wrote the screenplay for {film}?", "wrote the screenplay for"),
    "Original Music Composer": ("composer", "music", "medium", "Who composed the original score for {film}?", "composed the score for"),
    "Director of Photography": ("cinematographer", "cinematography", "hard", "Who was the cinematographer on {film}?", "shot"),
    "Editor": ("editor", "cast_crew", "expert", "Who edited {film}?", "edited"),
}


def crew_questions(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    for job, (template, category, level, prompt, verb) in CREW.items():
        people = ctx.crew[fid].get(job, [])
        if not people or len(people) > 2:  # many-handed credits make poor questions
            continue
        key = f"{template}:{fid}"
        rng = rng_for(key)
        pid, name = people[0]
        truth = {p for p, _ in people}
        distractors = ctx.distractor_people(rng, job, truth, film.year)
        if len(distractors) < 3:
            continue
        names = [ctx.people[p][0] for p in distractors]
        options, correct = choice_options(rng, name, names)
        other = ctx.other_film_by(pid, job, fid)
        co = f" with {people[1][1]}" if len(people) > 1 else ""
        explanation = f"{name} {verb} {film.label}{co}."
        if job == "Director" and len(people) > 1:
            explanation = f"{name} and {people[1][1]} co-directed {film.label}."
        out.append(finish(QuestionDraft(
            dedupe_key=key, template=template, category=category, question_type="multiple_choice",
            difficulty=level, prompt=prompt.format(film=film.label),
            payload={"options": options}, answer={"option": correct},
            explanation=explanation,
            extra_info=f"{name} also {verb} {other.label}." if other else None,
            film_ids=[fid],
            evidence=[Evidence("credit", fid, person_id=p, job=job) for p in truth]
            + [Evidence("credit", fid, person_id=p, job=job, absent=True) for p in distractors],
            sources=[ctx.credits_source(fid)],
            confidence=ctx.tmdb_reliability,
            correct_text=name, accepted=[n for _, n in people[1:]], distractors=names,
            hints=text_hints([f"Their initials are {initials(name)}.",
                              f"They also worked on {other.label}." if other else None,
                              eliminate_hint(rng, options, correct)]),
        )))
    return out


def _usable_cast(ctx: GenerationContext, fid: int, max_order: int) -> list:
    """Billed actors with a specific, unambiguous character name."""
    rows = [c for c in ctx.cast[fid] if c.order < max_order]
    chars: dict[str, int] = {}
    for c in rows:
        if (name := clean_character(c.character)):
            chars[normalise(name)] = chars.get(normalise(name), 0) + 1
    people_roles: dict[int, int] = {}
    for c in ctx.cast[fid]:
        people_roles[c.person_id] = people_roles.get(c.person_id, 0) + 1
    out = []
    for c in rows:
        name = clean_character(c.character)
        if name and chars[normalise(name)] == 1 and people_roles[c.person_id] == 1:
            out.append((c, name))
    return out


def actor_for_character(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    cast_rows = _usable_cast(ctx, fid, 10)
    cast_names = [c.name for c in ctx.cast[fid]]
    for c, character in cast_rows:
        level = "easy" if c.order <= 1 else "medium" if c.order <= 4 else "hard"
        # Wrong options: other actors from this film, which is plausible and certainly wrong.
        others = [o for o in ctx.cast[fid] if o.person_id != c.person_id and o.name != c.name]
        rng = rng_for(f"actor_for_character:{fid}:{c.person_id}")
        rng.shuffle(others)
        others.sort(key=lambda o: o.gender != c.gender)  # same gender first
        distractors = [o.name for o in others[:3]]
        evidence = [Evidence("credit", fid, person_id=c.person_id, job="cast", character=c.character)]
        other_film = ctx.other_film_by(c.person_id, "cast", fid)
        extra = f"{c.name} also appears in {other_film.label}." if other_film else None
        common = dict(category="cast_crew", film_ids=[fid], sources=[ctx.credits_source(fid)],
                      confidence=ctx.tmdb_reliability, correct_text=c.name, extra_info=extra,
                      explanation=f"{c.name} played {character} in {film.label}.")
        if len(distractors) == 3:
            key = f"actor_for_character:{fid}:{c.person_id}"
            options, correct = choice_options(rng, c.name, distractors)
            out.append(finish(QuestionDraft(
                dedupe_key=key, template="actor_for_character", question_type="multiple_choice",
                difficulty=level, prompt=f"Who played {character} in {film.label}?",
                payload={"options": options}, answer={"option": correct},
                evidence=evidence, distractors=distractors,
                hints=text_hints([f"Their initials are {initials(c.name)}.",
                                  f"They also appear in {other_film.label}." if other_film else None,
                                  eliminate_hint(rng, options, correct)]),
                **common)))
        if c.order <= 4:
            key = f"actor_for_character_text:{fid}:{c.person_id}"
            out.append(QuestionDraft(
                dedupe_key=key, template="actor_for_character_text", question_type="free_text",
                difficulty=harder(level), prompt=f"Name the actor who played {character} in {film.label}.",
                payload={"input": "person"},
                answer={"accepted": [c.name], "surnames": sorted(unique_surnames(cast_names) & {surname(c.name)})},
                evidence=evidence,
                hints=text_hints([f"Their initials are {initials(c.name)}.",
                                  f"They also appear in {other_film.label}." if other_film else None,
                                  letters_hint(c.name)]),
                **common))
    return out


def character_for_actor(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    usable = _usable_cast(ctx, fid, 5)
    all_chars = [name for _, name in usable]
    # A character's first or last name alone is fine when no other character shares it.
    token_counts: dict[str, int] = {}
    for name in all_chars:
        for t in set(normalise(name).split()):
            token_counts[t] = token_counts.get(t, 0) + 1
    for c, character in usable:
        tokens = normalise(character).split()
        alone = sorted({t for t in (tokens[0], tokens[-1]) if len(t) >= 3 and token_counts.get(t) == 1}) if len(tokens) > 1 else []
        level = "medium" if c.order <= 1 else "hard"
        out.append(QuestionDraft(
            dedupe_key=f"character_for_actor:{fid}:{c.person_id}", template="character_for_actor",
            category="cast_crew", question_type="free_text", difficulty=level,
            prompt=f"Which character did {c.name} play in {film.label}?",
            payload={"input": "character"},
            answer={"accepted": [part.strip() for part in character.split("/")], "surnames": alone},
            explanation=f"{c.name} played {character} in {film.label}.",
            film_ids=[fid],
            evidence=[Evidence("credit", fid, person_id=c.person_id, job="cast", character=c.character)],
            sources=[ctx.credits_source(fid)], confidence=ctx.tmdb_reliability,
            correct_text=character, accepted=[p.strip() for p in character.split("/")][1:],
            hints=text_hints([f"The name starts with {character[0]}.", letters_hint(character)]),
        ))
    return out


def release_year(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    if not film.year:
        return []
    decade = film.year // 10 * 10
    return [QuestionDraft(
        dedupe_key=f"release_year:{fid}", template="release_year", category="production",
        question_type="closest", difficulty="medium",
        prompt=f"In which year was {film.title} released?",
        payload={"unit": "year", "min": 1890, "max": 2030, "step": 1},
        answer={"value": film.year, "tolerance": 0, "scale": 10},
        explanation=f"{film.title} was released in {film.year}.",
        film_ids=[fid], evidence=[Evidence("film", fid, field="year", value=str(film.year))],
        sources=[ctx.film_source(fid)], confidence=ctx.tmdb_reliability, correct_text=str(film.year),
        hints=text_hints([f"It came out in the {decade}s.",
                          f"Between {film.year - 2} and {film.year + 2}."]),
    )]


def runtime(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    facts = [f for f in ctx.fact_values(fid, "runtime") if f.value_num and f.value_num >= 40]
    if not facts:
        return []
    f = facts[0]
    minutes = int(f.value_num)
    low = minutes // 15 * 15
    return [QuestionDraft(
        dedupe_key=f"runtime:{fid}", template="runtime", category="technical", question_type="closest",
        difficulty="hard", prompt=f"How many minutes long is {film.label}?",
        payload={"unit": "minutes", "min": 1, "max": 600, "step": 1},
        answer={"value": minutes, "tolerance": 3, "scale": 30},
        explanation=f"{film.label} runs {minutes} minutes ({minutes // 60} h {minutes % 60:02d} min).",
        film_ids=[fid], evidence=[Evidence("fact", fid, fact_type="runtime", value=f.value_text)],
        sources=[ctx.fact_source(fid, f, "Runtime")], confidence=f.confidence, correct_text=str(minutes),
        hints=text_hints([f"{'Over' if minutes >= 120 else 'Under'} two hours.",
                          f"Between {low} and {low + 15} minutes."]),
    )]


def _single(ctx: GenerationContext, fid: int, fact_type: str) -> FactRow | None:
    values = {f.value_text for f in ctx.fact_values(fid, fact_type)}
    return ctx.fact_values(fid, fact_type)[0] if len(values) == 1 else None


def colour(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    facts = ctx.fact_values(fid, "color")
    values = {f.value_text for f in facts}
    if not values or not values <= {"color", "black-and-white"}:
        return []
    rng = rng_for(f"colour:{fid}")
    if values == {"color", "black-and-white"}:
        statement, truth = f"{film.label} mixes colour and black-and-white footage.", True
        explanation = f"{film.label} has both colour and black-and-white sequences."
    else:
        bw = values == {"black-and-white"}
        claim_bw = rng.random() < 0.5
        statement = f"{film.label} was shot in black and white." if claim_bw else f"{film.label} was shot in colour."
        truth = claim_bw == bw
        explanation = f"{film.label} is a {'black-and-white' if bw else 'colour'} film."
    level = "easy" if (film.year or 2000) < 1940 or (film.year or 0) > 1975 and values == {"color"} else "medium"
    return [QuestionDraft(
        dedupe_key=f"colour:{fid}", template="colour", category="technical", question_type="true_false",
        difficulty=level, prompt=statement, payload={"options": [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]},
        answer={"option": "true" if truth else "false"}, explanation=explanation, film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type="color", value=v) for v in sorted(values)]
        + ([Evidence("fact", fid, fact_type="color", value="black-and-white" if values == {"color"} else "color", absent=True)]
           if len(values) == 1 else []),
        sources=[ctx.fact_source(fid, facts[0], "Colour")], confidence=min(f.confidence for f in facts),
        correct_text="True" if truth else "False",
        hints=text_hints([f"It was released in {film.year}." if film.year else None]),
    )]


def fact_choice(ctx: GenerationContext, fid: int, fact_type: str, template: str, category: str, level: str,
                prompt: str, explain: str, what: str) -> list[QuestionDraft]:
    """"Which of these is the film's X?" for single-valued facts (aspect ratio, film format…)."""
    f = _single(ctx, fid, fact_type)
    if f is None:
        return []
    film = ctx.films[fid]
    key = f"{template}:{fid}"
    rng = rng_for(key)
    pool = [v for v in ctx.global_values(fact_type) if v != f.value_text]
    if len(pool) < 3:
        return []
    distractors = rng.sample(pool, 3)
    options, correct = choice_options(rng, f.value_text, distractors)
    return [finish(QuestionDraft(
        dedupe_key=key, template=template, category=category, question_type="multiple_choice", difficulty=level,
        prompt=prompt.format(film=film.label), payload={"options": options}, answer={"option": correct},
        explanation=explain.format(film=film.label, value=f.value_text), film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type=fact_type, value=f.value_text)]
        + [Evidence("fact", fid, fact_type=fact_type, value=d, absent=True) for d in distractors],
        sources=[ctx.fact_source(fid, f, what)], confidence=f.confidence, correct_text=f.value_text,
        distractors=distractors, hints=text_hints([eliminate_hint(rng, options, correct)]),
    ))]


def location(ctx: GenerationContext, fid: int, fact_type: str) -> list[QuestionDraft]:
    facts = ctx.fact_values(fid, fact_type)
    if not facts:
        return []
    film = ctx.films[fid]
    template = "filming_location" if fact_type == "filming_location" else "story_location"
    key = f"{template}:{fid}"
    rng = rng_for(key)
    truth = {f.value_text for f in facts}
    pool = [v for v in ctx.global_values(fact_type) if v not in truth]
    if len(pool) < 3:
        return []
    f = facts[0]
    distractors = rng.sample(pool, 3)
    options, correct = choice_options(rng, f.value_text, distractors)
    filmed = fact_type == "filming_location"
    others = sorted(truth - {f.value_text})
    return [finish(QuestionDraft(
        dedupe_key=key, template=template, category="production", question_type="multiple_choice",
        difficulty="hard" if filmed else "medium",
        prompt=(f"Where was {film.label} filmed?" if filmed else f"Where is {film.label} set?"),
        payload={"options": options}, answer={"option": correct},
        explanation=f"{film.label} was {'filmed in' if filmed else 'set in'} {f.value_text}"
                    + (f", as well as {', '.join(others[:3])}." if others else "."),
        film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type=fact_type, value=f.value_text)]
        + [Evidence("fact", fid, fact_type=fact_type, value=d, absent=True) for d in distractors],
        sources=[ctx.fact_source(fid, f, "Filming locations" if filmed else "Setting")],
        confidence=f.confidence,
        correct_text=f.value_text, distractors=distractors,
        hints=text_hints([eliminate_hint(rng, options, correct)]),
    ))]


def based_on(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    f = _single(ctx, fid, "based_on")
    if f is None:
        return []
    film = ctx.films[fid]
    if normalise(f.value_text) in normalise(film.title) or normalise(film.title) in normalise(f.value_text):
        return []  # "Dune is based on Dune" gives itself away
    key = f"based_on:{fid}"
    rng = rng_for(key)
    titles = {normalise(x.title) for x in ctx.films.values()}
    pool = [v for v in ctx.global_values("based_on") if v != f.value_text and normalise(v) not in titles]
    if len(pool) < 3:
        return []
    distractors = rng.sample(pool, 3)
    options, correct = choice_options(rng, f.value_text, distractors)
    return [finish(QuestionDraft(
        dedupe_key=key, template="based_on", category="production", question_type="multiple_choice",
        difficulty="medium", prompt=f"{film.label} is based on which work?", payload={"options": options},
        answer={"option": correct}, explanation=f"{film.label} is based on {f.value_text}.", film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type="based_on", value=f.value_text)],
        sources=[ctx.fact_source(fid, f, "Source work")], confidence=f.confidence, correct_text=f.value_text,
        distractors=distractors, hints=text_hints([eliminate_hint(rng, options, correct)]),
    ))]


def awards_true_false(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    wins = {f.entity_id or f.value_text: f for f in ctx.fact_values(fid, "award")}
    noms = {f.entity_id or f.value_text: f for f in ctx.fact_values(fid, "nomination")}
    out = []
    tf = {"options": [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]}
    rng = rng_for(f"award_tf:{fid}")
    win_keys = sorted(k for k, f in wins.items() if f.qualifiers.get("year"))
    if win_keys:
        f = wins[rng.choice(win_keys)]
        out.append(QuestionDraft(
            dedupe_key=f"award_won:{fid}:{f.entity_id or f.value_text}", template="award_won",
            category="awards", question_type="true_false", difficulty="medium",
            prompt=f"{film.label} won the {f.value_text}.", payload=tf, answer={"option": "true"},
            explanation=f"True: {film.label} won the {f.value_text} in {f.qualifiers['year']}.", film_ids=[fid],
            evidence=[Evidence("fact", fid, fact_type="award", value=f.value_text)],
            sources=[ctx.fact_source(fid, f, "Awards")], confidence=f.confidence, correct_text="True",
            extra_info=f"It has {len(wins)} recorded award{'s' if len(wins) != 1 else ''} and {len(noms)} nomination{'s' if len(noms) != 1 else ''}.",
            hints=text_hints([f"The ceremony was in {f.qualifiers['year']}."]),
        ))
    # A nomination that didn't win: a true "False". It relies on the win being absent, so trust it less.
    lost = sorted(k for k in noms if k not in wins and noms[k].qualifiers.get("year"))
    if lost:
        f = noms[rng.choice(lost)]
        out.append(QuestionDraft(
            dedupe_key=f"award_lost:{fid}:{f.entity_id or f.value_text}", template="award_lost",
            category="awards", question_type="true_false", difficulty="hard",
            prompt=f"{film.label} won the {f.value_text}.", payload=tf, answer={"option": "false"},
            explanation=f"False: {film.label} was nominated for the {f.value_text} ({f.qualifiers['year']}) but didn't win.",
            film_ids=[fid],
            evidence=[Evidence("fact", fid, fact_type="nomination", value=f.value_text),
                      Evidence("fact", fid, fact_type="award", value=f.value_text, absent=True)],
            sources=[ctx.fact_source(fid, f, "Awards")], confidence=round(f.confidence * 0.85, 4),
            correct_text="False", hints=text_hints([f"It was nominated in {f.qualifiers['year']}."]),
        ))
    return out


def award_which_film(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    winners_by_award: dict[str, set[int]] = {}
    for other, by_type in ctx.facts.items():
        for f in by_type.get("award", []):
            winners_by_award.setdefault(f.entity_id or f.value_text, set()).add(other)
    for f in ctx.fact_values(fid, "award")[:2]:
        year = f.qualifiers.get("year")
        award_key = f.entity_id or f.value_text
        if not year or len(winners_by_award[award_key]) < 2:
            continue  # obscure awards nobody else in the database won make guessable questions
        key = f"award_which_film:{fid}:{award_key}"
        rng = rng_for(key)
        # Films far from that year, which never won this award: certainly not the answer.
        distractors = ctx.distractor_films(rng, fid, exclude=winners_by_award[award_key], min_gap=4, max_gap=None)
        if len(distractors) < 3:
            continue
        labels = [ctx.films[d].label for d in distractors]
        options, correct = choice_options(rng, film.label, labels)
        out.append(finish(QuestionDraft(
            dedupe_key=key, template="award_which_film", category="awards", question_type="multiple_choice",
            difficulty="hard", prompt=f"Which of these films won the {f.value_text} ({year})?",
            payload={"options": options}, answer={"option": correct},
            explanation=f"{film.label} won the {f.value_text} in {year}.", film_ids=[fid],
            evidence=[Evidence("fact", fid, fact_type="award", value=f.value_text)]
            + [Evidence("film", d, field="year", value=str(ctx.films[d].year)) for d in distractors],
            sources=[ctx.fact_source(fid, f, "Awards")], confidence=f.confidence, correct_text=film.label,
            distractors=labels, hints=text_hints([f"It was released around {year - 1}.", eliminate_hint(rng, options, correct)]),
        )))
    return out


def country_true_false(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    facts = ctx.fact_values(fid, "country")
    if not facts:
        return []
    film = ctx.films[fid]
    rng = rng_for(f"country:{fid}")
    truth = {f.value_text for f in facts}
    pool = [c for c in ctx.global_values("country") if c not in truth]
    tf = {"options": [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]}
    names = ", ".join(sorted(truth))
    if rng.random() < 0.5 or not pool:
        f = rng.choice(facts)
        claim, ok, ev = f.value_text, True, [Evidence("fact", fid, fact_type="country", value=f.value_text)]
    else:
        claim, ok = rng.choice(pool), False
        f = facts[0]
        ev = [Evidence("fact", fid, fact_type="country", value=claim, absent=True)]
    return [QuestionDraft(
        dedupe_key=f"country:{fid}", template="country", category="production", question_type="true_false",
        difficulty="medium", prompt=f"{film.label} was produced in {claim}.", payload=tf,
        answer={"option": "true" if ok else "false"},
        explanation=f"{film.label} was produced in {names}.", film_ids=[fid], evidence=ev,
        sources=[ctx.fact_source(fid, f, "Production countries")],
        confidence=f.confidence if ok else round(f.confidence * 0.9, 4), correct_text="True" if ok else "False",
        hints=text_hints([f"{len(truth)} production countr{'y' if len(truth) == 1 else 'ies'} recorded."]),
    )]


def tagline(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    f = _single(ctx, fid, "tagline")
    film = ctx.films[fid]
    if f is None or len(f.value_text) > 140:
        return []
    title_words = {w for w in normalise(film.title).split() if len(w) > 3}
    if title_words & set(normalise(f.value_text).split()):
        return []  # the tagline names the film
    out = []
    for alike in (False, True):
        key = f"tagline{'_alike' if alike else ''}:{fid}"
        rng = rng_for(key)
        distractors = ctx.lookalike_films(rng, fid) if alike else ctx.distractor_films(rng, fid)
        if len(distractors) < 3:
            continue
        out.append(_tagline_draft(ctx, fid, f, key, rng, distractors, alike))
    return out


def _tagline_draft(ctx, fid, f, key, rng, distractors, alike) -> QuestionDraft:
    film = ctx.films[fid]
    labels = [ctx.films[d].label for d in distractors]
    options, correct = choice_options(rng, film.label, labels)
    return finish(QuestionDraft(
        dedupe_key=key, template="tagline_alike" if alike else "tagline", category="production",
        question_type="multiple_choice", difficulty="expert" if alike else "hard",
        prompt=f"Which film was promoted with the tagline “{f.value_text}”?",
        payload={"options": options}, answer={"option": correct},
        explanation=f"“{f.value_text}” is the tagline of {film.label}." + alike_note(ctx, fid, distractors, alike),
        film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type="tagline", value=f.value_text)],
        sources=[ctx.fact_source(fid, f, "Tagline")], confidence=f.confidence, correct_text=film.label,
        distractors=labels, hints=text_hints([eliminate_hint(rng, options, correct)]),
    ))


def image_questions(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    stills, posters = ctx.stills.get(fid, []), ctx.textless_posters.get(fid, [])
    # (template, image, level, prompt, zoom, look-alike options): harder variants show a close-up of a
    # different image, or offer wrong films that look like the right one (same era, country, colour…).
    variants = [
        ("still", stills[:1], "medium", "Which film is this still from?", None, False),
        ("still_alike", stills[:1], "hard", "Which film is this still from?", None, True),
        ("poster", posters[:1], "easy", "Which film is this poster for?", None, False),
        ("poster_alike", posters[:1], "medium", "Which film is this poster for?", None, True),
        ("still_detail", stills[1:2], "hard", "Which film is this close-up from?", 2.2, False),
        ("still_close", stills[2:3], "expert", "Which film is this close-up from?", 3.0, True),
        ("poster_detail", posters[1:2] or posters[:1], "hard", "Which film's poster is this detail from?", 2.5, False),
    ]
    for kind, paths, level, prompt, zoom, alike in variants:
        if not paths:
            continue
        key = f"{kind}:{fid}"
        rng = rng_for(key)
        is_still = kind.startswith("still")
        image = {"path": paths[0], "kind": "backdrop" if is_still else "poster"}
        if zoom:
            # Stay near the middle, where the subject usually is, so the close-up stays answerable.
            image["crop"] = {"x": round(rng.uniform(0.3, 0.7), 2), "y": round(rng.uniform(0.3, 0.7), 2), "zoom": zoom}
        distractors = ctx.lookalike_films(rng, fid) if alike else []
        if zoom and not distractors:
            alike = False  # a close-up is hard enough with ordinary options
        if not alike:
            distractors = ctx.distractor_films(rng, fid)
        elif not distractors:
            continue
        if len(distractors) < 3:
            continue
        labels = [ctx.films[d].label for d in distractors]
        options, correct = choice_options(rng, film.label, labels)
        director = ctx.crew[fid].get("Director", [])
        out.append(finish(QuestionDraft(
            dedupe_key=key, template=kind, category="images", question_type="image", difficulty=level,
            prompt=prompt, payload={"image": image, "options": options},
            answer={"option": correct},
            explanation=f"This {'still' if is_still else 'poster'}{' detail' if zoom else ''} is from {film.label}."
            + alike_note(ctx, fid, distractors, alike),
            film_ids=[fid],
            evidence=[Evidence("film", fid, field="image", value=paths[0])],
            sources=[SourceRef("tmdb", f"Images of {film.label} on TMDB", f"{film.tmdb_url}/images/{'backdrops' if is_still else 'posters'}" if film.tmdb_url else None)],
            confidence=ctx.tmdb_reliability * (0.95 if is_still else 1.0), correct_text=film.label,
            distractors=labels,
            hints=text_hints([f"Directed by {director[0][1]}." if director else None,
                              eliminate_hint(rng, options, correct)]),
        )))
    return out


def who_is_this(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    # Leads are medium; supporting actors (billed 3rd to 8th, at most two per film) are hard.
    supporting = [(c, ch) for c, ch in _usable_cast(ctx, fid, 8) if c.order >= 2 and c.profile_path][:2]
    leads = [(c, ch) for c, ch in _usable_cast(ctx, fid, 2) if c.profile_path]
    for c, character in leads + supporting:
        level = "medium" if c.order < 2 else "hard"
        key = f"who_is_this:{c.person_id}"  # one per person, wherever they appear
        rng = rng_for(key)
        distractors = ctx.distractor_people(rng, "cast", {c.person_id}, film.year, gender=c.gender)
        if len(distractors) < 3:
            continue
        names = [ctx.people[p][0] for p in distractors]
        options, correct = choice_options(rng, c.name, names)
        out.append(finish(QuestionDraft(
            dedupe_key=key, template="who_is_this", category="images", question_type="image", difficulty=level,
            prompt="Who is this actor?", payload={"image": {"path": c.profile_path, "kind": "profile"}, "options": options},
            answer={"option": correct}, explanation=f"This is {c.name}, who played {character} in {film.label}.",
            film_ids=[fid], evidence=[Evidence("credit", fid, person_id=c.person_id, job="cast", character=c.character)],
            sources=[ctx.credits_source(fid)], confidence=ctx.tmdb_reliability * 0.95, correct_text=c.name,
            distractors=names,
            hints=text_hints([f"They played {character} in {film.label}.", eliminate_hint(rng, options, correct)]),
        )))
    return out


def film_drafts(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    drafts: list[QuestionDraft] = []
    drafts += crew_questions(ctx, fid)
    drafts += actor_for_character(ctx, fid)
    drafts += character_for_actor(ctx, fid)
    drafts += release_year(ctx, fid)
    drafts += runtime(ctx, fid)
    drafts += colour(ctx, fid)
    drafts += fact_choice(ctx, fid, "aspect_ratio", "aspect_ratio", "technical", "expert",
                          "What is the aspect ratio of {film}?", "{film} was shot in {value}.", "Aspect ratio")
    drafts += fact_choice(ctx, fid, "film_format", "film_format", "technical", "expert",
                          "On which film format was {film} shot?", "{film} was shot on {value}.", "Film format")
    drafts += location(ctx, fid, "filming_location")
    drafts += location(ctx, fid, "narrative_location")
    drafts += based_on(ctx, fid)
    drafts += awards_true_false(ctx, fid)
    drafts += award_which_film(ctx, fid)
    drafts += country_true_false(ctx, fid)
    drafts += tagline(ctx, fid)
    drafts += image_questions(ctx, fid)
    drafts += who_is_this(ctx, fid)
    from app.questions.templates.story import story_drafts  # imported here: story builds on helpers above
    drafts += story_drafts(ctx, fid)
    return drafts
