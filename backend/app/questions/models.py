"""Question drafts, categories, types and difficulty levels."""

from __future__ import annotations

from dataclasses import dataclass, field

DIFFICULTIES = ["easy", "medium", "hard", "expert"]

# Category id -> label. Modular: a template declares its category; new ones can be added freely.
CATEGORIES: dict[str, str] = {
    "cast_crew": "Cast & Crew",
    "story": "Story & Characters",
    "music": "Music & Sound",
    "production": "Production",
    "technical": "Technical",
    "cinematography": "Cinematography",
    "awards": "Awards & Reception",
    "connections": "Connections",
    "images": "Posters & Images",
    "firsts": "Firsts & Lasts",
    # Quotes and Behind the Scenes need text sources: they arrive with AI questions.
}

QUESTION_TYPES = [
    "multiple_choice", "true_false", "free_text", "image", "ordering",
    "matching", "closest", "odd_one_out", "connection",
]

# Questions below this confidence are kept for review but never served in normal play.
PLAYABLE_CONFIDENCE = 0.7
PLAYABLE_STATUSES = ("verified", "approved")


@dataclass
class Evidence:
    """One fact a question depends on. `absent=True` means the answer relies on it *not* existing."""

    kind: str  # 'credit' | 'fact' | 'film' | 'character' | 'text'
    film_id: int
    person_id: int | None = None
    job: str | None = None          # credit: crew job, or 'cast'
    character: str | None = None    # credit: cast character
    fact_type: str | None = None    # fact
    value: str | None = None        # fact value_text, or film field value
    field: str | None = None        # film: 'year'
    absent: bool = False

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, False)}


@dataclass
class SourceRef:
    source: str
    description: str
    url: str | None = None


@dataclass
class QuestionDraft:
    dedupe_key: str
    template: str
    category: str
    question_type: str
    difficulty: str
    prompt: str
    payload: dict
    answer: dict
    explanation: str
    film_ids: list[int]
    evidence: list[Evidence]
    sources: list[SourceRef]
    confidence: float
    correct_text: str
    accepted: list[str] = field(default_factory=list)
    distractors: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    extra_info: str | None = None


def harder(level: str, steps: int = 1) -> str:
    i = min(max(DIFFICULTIES.index(level) + steps, 0), len(DIFFICULTIES) - 1)
    return DIFFICULTIES[i]
