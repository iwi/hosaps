"""Story & Characters templates built from data already stored: the TMDB synopsis,
character names and plot keywords. (Questions about specific plot events need
text sources; see the AI plot questions.)"""

from __future__ import annotations

import hashlib
import re

from app.questions.context import GenerationContext
from app.questions.models import Evidence, QuestionDraft, SourceRef
from app.questions.models import harder
from app.questions.templates.common import alike_note, choice_options, eliminate_hint, finish, rng_for, text_hints
from app.questions.templates.film import _usable_cast
from app.questions.text import normalise

REDACTED = "▁▁▁"
# Keywords too generic to identify a film.
GENERIC_KEYWORDS = {
    "woman director", "duringcreditsstinger", "aftercreditsstinger", "based on novel or book", "biography",
    "remake", "sequel", "prequel", "anime", "based on comic", "based on true story", "musical", "independent film",
    "black and white", "silent film", "short film", "christmas", "new york city", "london, england", "paris, france",
    "family", "friendship", "love", "murder", "revenge", "romance", "death", "dying and death", "husband wife relationship",
    "father son relationship", "mother daughter relationship", "father daughter relationship", "mother son relationship",
    "coming of age", "drama", "comedy", "satire", "dark comedy", "high school", "teenager", "lgbt", "gay theme",
}


def overview_hash(text: str | None) -> str:
    return hashlib.sha1((text or "").encode()).hexdigest()[:12]


def _story_options(ctx: GenerationContext, fid: int, key: str, *, avoid=lambda other: False, alike: bool = False):
    """Three wrong films from a similar era, preferring ones that share a genre. With `alike`, films
    that look as much like the answer as possible (era, country, colour, animation, genre)."""
    rng = rng_for(key)
    if alike:
        return rng, ctx.lookalike_films(rng, fid, avoid=avoid)
    genres = {f.value_text for f in ctx.fact_values(fid, "genre")}
    pool = [d for d in ctx.distractor_films(rng, fid, k=10) if not avoid(d)]
    pool.sort(key=lambda d: -len(genres & {f.value_text for f in ctx.fact_values(d, "genre")}))
    return rng, pool[:3]


def _names_to_hide(ctx: GenerationContext, fid: int) -> tuple[list[str], set[str]]:
    film = ctx.films[fid]
    phrases = [film.title] + ([film.title.split(":")[0]] if ":" in film.title else [])
    words: set[str] = set()
    for t in (film.title,):
        words |= {w for w in re.findall(r"[\w'’-]+", t) if len(w) > 3 and w[0].isupper()}
    for c in ctx.cast.get(fid, []):
        phrases.append(c.name)
        for part in (c.character or "").split("/"):
            part = re.sub(r"\(.*?\)", "", part).strip()
            if part:
                phrases.append(part)
                words |= {w for w in re.findall(r"[\w'’-]+", part) if len(w) >= 3 and w[0].isupper()}
    for people in ctx.crew.get(fid, {}).values():
        phrases += [name for _, name in people]
    return sorted(set(phrases), key=len, reverse=True), words


def redact(text: str, phrases: list[str], words: set[str]) -> str:
    for p in phrases:
        if len(p) >= 3:
            text = re.sub(rf"(?<!\w){re.escape(p)}(?!\w)", REDACTED, text, flags=re.I)
    for w in sorted(words, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(w)}(?:'s|’s)?(?!\w)", REDACTED, text)  # capitalised names only
    return re.sub(rf"(?:{REDACTED}[\s,]*){{2,}}", f"{REDACTED} ", text).strip()


def plot_to_film(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    text = (film.overview or "").strip()
    if not 120 <= len(text) <= 700:
        return []
    phrases, words = _names_to_hide(ctx, fid)
    hidden = redact(text, phrases, words)
    if hidden.count(REDACTED) > 6 or len(hidden.replace(REDACTED, "")) < 0.6 * len(text):
        return []  # mostly names: not much of a puzzle left
    out = []
    for alike in (False, True):
        key = f"plot_to_film{'_alike' if alike else ''}:{fid}"
        rng, distractors = _story_options(ctx, fid, key, alike=alike)
        if len(distractors) >= 3:
            out.append(_plot_draft(ctx, fid, key, rng, distractors, hidden, text, alike))
    return out


def _plot_draft(ctx, fid, key, rng, distractors, hidden, text, alike) -> QuestionDraft:
    film = ctx.films[fid]
    labels = [ctx.films[d].label for d in distractors]
    options, correct = choice_options(rng, film.label, labels)
    director = ctx.crew[fid].get("Director", [])
    return finish(QuestionDraft(
        dedupe_key=key, template="plot_to_film_alike" if alike else "plot_to_film", category="story",
        question_type="multiple_choice", difficulty="hard" if alike else "medium",
        prompt=f"Which film is this? “{hidden}”", payload={"options": options, "quote": hidden}, answer={"option": correct},
        explanation=f"That's the synopsis of {film.label}." + alike_note(ctx, fid, distractors, alike), extra_info=text,
        film_ids=[fid], evidence=[Evidence("film", fid, field="overview", value=overview_hash(film.overview))],
        sources=[SourceRef("tmdb", f"Synopsis of {film.label} on TMDB", film.tmdb_url)],
        confidence=ctx.tmdb_reliability, correct_text=film.label, distractors=labels,
        hints=text_hints([f"It came out in the {film.year // 10 * 10}s." if film.year else None,
                          f"Directed by {director[0][1]}." if director else None,
                          eliminate_hint(rng, options, correct)]),
    ))


_PARTICLES = {"de", "da", "di", "del", "della", "van", "von", "der", "du", "la", "le", "el", "y", "bin", "al"}
_DESCRIPTIVE = {"adult", "young", "younger", "old", "older", "little", "teen", "teenage", "baby", "child", "elderly",
                "mr", "mrs", "ms", "miss", "the", "a", "an"}


def _looks_like_name(character: str) -> bool:
    """'Travis Bickle', 'Sr. Domenech', 'Hari': yes. 'Adult Elise', 'Director of School Festival Operations': no."""
    words = character.replace(".", ". ").split()
    if not 1 <= len(words) <= 3 or words[0].strip(".").casefold() in _DESCRIPTIVE - {"mr", "mrs", "ms", "miss"}:
        return False
    return all(w[0].isupper() or w.casefold() in _PARTICLES for w in words)


def _distinctive(character: str, film_title: str) -> bool:
    if not _looks_like_name(character):
        return False
    tokens = normalise(character).split()
    title = set(normalise(film_title).split())
    if title & {t for t in tokens if len(t) > 3}:
        return False  # "Amélie" in Amélie gives itself away
    return len(tokens) >= 2 or (len(tokens) == 1 and len(tokens[0]) >= 5)


def character_to_film(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    out = []
    for c, character in _usable_cast(ctx, fid, 3):
        if not _distinctive(character, film.title):
            continue
        name = normalise(character)
        for alike in (False, True):
            key = f"character_to_film{'_alike' if alike else ''}:{fid}:{c.person_id}"
            rng, distractors = _story_options(ctx, fid, key, avoid=lambda d: name in ctx.characters_of(d), alike=alike)
            if len(distractors) >= 3:
                out.append(_character_draft(ctx, fid, c, character, key, rng, distractors, alike))
    return out


def _character_draft(ctx, fid, c, character, key, rng, distractors, alike) -> QuestionDraft:
    film = ctx.films[fid]
    labels = [ctx.films[d].label for d in distractors]
    options, correct = choice_options(rng, film.label, labels)
    level = "easy" if c.order == 0 else "medium"
    return finish(QuestionDraft(
        dedupe_key=key, template="character_to_film_alike" if alike else "character_to_film", category="story",
        question_type="multiple_choice", difficulty=harder(level) if alike else level,
        prompt=f"{character} is a character in which film?", payload={"options": options},
        answer={"option": correct},
        explanation=f"{character} is played by {c.name} in {film.label}." + alike_note(ctx, fid, distractors, alike),
        film_ids=[fid],
        evidence=[Evidence("credit", fid, person_id=c.person_id, job="cast", character=c.character)]
        + [Evidence("character", d, value=character, absent=True) for d in distractors],
        sources=[ctx.credits_source(fid)], confidence=ctx.tmdb_reliability, correct_text=film.label,
        distractors=labels,
        hints=text_hints([f"The character is played by {c.name}.", eliminate_hint(rng, options, correct)]),
    ))


def character_in_film(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    usable = [(c, ch) for c, ch in _usable_cast(ctx, fid, 6) if _distinctive(ch, film.title)]
    if not usable:
        return []
    key = f"character_in_film:{fid}"
    rng = rng_for(key)
    c, character = rng.choice(usable)
    mine = ctx.characters_of(fid)
    decoys: list[str] = []
    for d in ctx.distractor_films(rng, fid, k=12):
        for oc, och in _usable_cast(ctx, d, 4):
            n = normalise(och)
            if (_distinctive(och, ctx.films[d].title) and n not in mine
                    and n not in {normalise(x) for x in decoys}):
                decoys.append(och)
                break
        if len(decoys) == 3:
            break
    if len(decoys) < 3:
        return []
    options, correct = choice_options(rng, character, decoys)
    return [finish(QuestionDraft(
        dedupe_key=key, template="character_in_film", category="story", question_type="multiple_choice",
        difficulty="medium", prompt=f"Which of these characters appears in {film.label}?",
        payload={"options": options}, answer={"option": correct},
        explanation=f"{character} ({c.name}) is in {film.label}. The others are from different films.",
        film_ids=[fid],
        evidence=[Evidence("credit", fid, person_id=c.person_id, job="cast", character=c.character)]
        + [Evidence("character", fid, value=d, absent=True) for d in decoys],
        sources=[ctx.credits_source(fid)], confidence=ctx.tmdb_reliability, correct_text=character,
        distractors=decoys, hints=text_hints([eliminate_hint(rng, options, correct)]),
    ))]


def keywords_to_film(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    film = ctx.films[fid]
    counts = ctx.keyword_counts()
    phrases, words = _names_to_hide(ctx, fid)
    hidden_words = {normalise(w) for w in words} | set(normalise(film.title).split())
    usable = [k for k in dict.fromkeys(ctx.keywords.get(fid, []))
              if k not in GENERIC_KEYWORDS and counts.get(k, 99) <= 25
              and not (set(normalise(k).split()) & hidden_words)]
    if len(usable) < 4:
        return []
    chosen = sorted(usable, key=lambda k: (counts[k], k))[:4]
    out = []
    for alike in (False, True):
        key = f"keywords_to_film{'_alike' if alike else ''}:{fid}"
        rng, distractors = _story_options(ctx, fid, key, alike=alike,
                                          avoid=lambda d: bool(set(chosen) & set(ctx.keywords.get(d, []))))
        if len(distractors) >= 3:
            out.append(_keywords_draft(ctx, fid, chosen, key, rng, distractors, alike))
    return out


def _keywords_draft(ctx, fid, chosen, key, rng, distractors, alike) -> QuestionDraft:
    film = ctx.films[fid]
    labels = [ctx.films[d].label for d in distractors]
    options, correct = choice_options(rng, film.label, labels)
    shown = chosen[:]
    rng.shuffle(shown)
    return finish(QuestionDraft(
        dedupe_key=key, template="keywords_to_film_alike" if alike else "keywords_to_film", category="story",
        question_type="multiple_choice", difficulty="hard" if alike else "medium",
        prompt=f"Which film do these plot keywords describe: {', '.join(shown)}?",
        payload={"options": options, "keywords": shown}, answer={"option": correct},
        explanation=f"TMDB tags {film.label} with {', '.join(chosen)}." + alike_note(ctx, fid, distractors, alike),
        film_ids=[fid],
        evidence=[Evidence("fact", fid, fact_type="keyword", value=k) for k in chosen]
        + [Evidence("fact", d, fact_type="keyword", value=k, absent=True) for d in distractors for k in chosen],
        sources=[SourceRef("tmdb", f"Keywords of {film.label} on TMDB", film.tmdb_url)],
        confidence=ctx.tmdb_reliability * 0.95, correct_text=film.label, distractors=labels,
        hints=text_hints([f"It came out in the {film.year // 10 * 10}s." if film.year else None,
                          eliminate_hint(rng, options, correct)]),
    ))


def story_drafts(ctx: GenerationContext, fid: int) -> list[QuestionDraft]:
    return plot_to_film(ctx, fid) + character_to_film(ctx, fid) + character_in_film(ctx, fid) + keywords_to_film(ctx, fid)
