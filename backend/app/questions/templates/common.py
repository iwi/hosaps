"""Building blocks shared by question templates."""

from __future__ import annotations

import random
import zlib

from app.questions.models import QuestionDraft

LETTERS = "abcdefgh"


def rng_for(key: str) -> random.Random:
    """A random generator seeded by the question's identity, so generation is reproducible."""
    return random.Random(zlib.crc32(key.encode()))


def choice_options(rng: random.Random, correct: str, distractors: list[str],
                   images: dict[str, str | None] | None = None) -> tuple[list[dict], str]:
    """Shuffle the correct answer in with the distractors. Returns (options, correct option id)."""
    texts = [correct, *distractors]
    rng.shuffle(texts)
    options = []
    for i, text in enumerate(texts):
        opt = {"id": LETTERS[i], "text": text}
        if images and images.get(text):
            opt["image"] = images[text]
        options.append(opt)
    return options, LETTERS[texts.index(correct)]


def eliminate_hint(rng: random.Random, options: list[dict], correct_id: str) -> dict:
    wrong = [o["id"] for o in options if o["id"] != correct_id]
    rng.shuffle(wrong)
    keep = max(1, len(options) // 2) - 1  # leave the answer plus about half the options
    return {"text": "Two wrong answers removed.", "eliminate": sorted(wrong[keep:])}


def initials(name: str) -> str:
    """'Andrei Tarkovsky' -> 'A. T' (callers add the final full stop)."""
    return ". ".join(p[0] for p in name.split() if p[:1].isalpha())


def letters_hint(name: str) -> str:
    words = name.split()
    shape = " ".join("_" * len(w) for w in words)
    return f"{len(words)} word{'s' if len(words) > 1 else ''}: {shape} (starts with {name[0]})"


def text_hints(hints: list[str | dict | None]) -> list[dict]:
    return [h if isinstance(h, dict) else {"text": h} for h in hints if h]


def finish(d: QuestionDraft) -> QuestionDraft:
    """Normalise a draft: distinct distractors that never equal the answer."""
    seen = {d.correct_text.casefold()}
    clean = []
    for x in d.distractors:
        if x.casefold() not in seen:
            seen.add(x.casefold())
            clean.append(x)
    d.distractors = clean
    return d


def alike_note(ctx, fid: int, distractors: list[int], alike: bool) -> str:
    """For look-alike questions, say what the options had in common."""
    if not alike:
        return ""
    shared = ctx.shared_traits([fid, *distractors])
    return f" The options were chosen to look alike{': all ' + shared if shared else ''}."
