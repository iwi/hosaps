"""Write plot questions from a source text, then check them twice.

1. Claude writes questions, each with a verbatim quote of the passage that answers it.
2. Code checks the quote really is in the source, and that the question is well formed.
3. A second, blind call answers each question from the passage alone (it isn't told the
   answer) and says whether the passage settles it. A question is kept only if that blind
   answer matches and is certain.
Nothing outside the source text is allowed in: the model is told so, and the quote check
and blind check catch it when it happens anyway.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app.ai.llm import LLM, Usage
from app.questions.text import matches, normalise

GENERATE_SYSTEM = """You write quiz questions about films for Hosaps, a quiz for people who have watched the films.

You are given a film's plot summary. Write questions using ONLY facts stated in that summary - never your own knowledge of the film, which may differ from the summary.

Good questions test memory of watching the film: concrete events, what a character does or wants, relationships between characters, places, objects, how the story begins and ends. Spoilers are fine; every player has seen the film.

For every question:
- evidence_quote: copy, character for character, the sentence or short passage from the summary that proves the answer (at most about 40 words). Do not paraphrase it.
- The question must not contain or give away its answer, and must have exactly one right answer according to the summary.
- multiple_choice: exactly 3 wrong_options, plausible for this film, each clearly wrong according to the summary. Keep options short and similar in length and style.
- true_false: correct_answer is "True" or "False". For a false statement, change one detail so the summary clearly contradicts it.
- free_text: the answer is a short name or phrase (a character, place or object). List common alternative wordings in accepted_answers; wrong_options stays empty.
- Avoid questions anyone could answer from the film's premise or title alone, and avoid dates or numbers unless they matter to the story.
- Use character names as the summary spells them.
- difficulty: "easy" for the central plot, "medium" for notable events and relationships, "hard" for specific details."""

GENERATE_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": ["multiple_choice", "true_false", "free_text"]},
                    "question": {"type": "string"},
                    "correct_answer": {"type": "string"},
                    "accepted_answers": {"type": "array", "items": {"type": "string"}},
                    "wrong_options": {"type": "array", "items": {"type": "string"}},
                    "evidence_quote": {"type": "string"},
                    "explanation": {"type": "string"},
                    "difficulty": {"type": "string", "enum": ["easy", "medium", "hard"]},
                },
                "required": ["type", "question", "correct_answer", "accepted_answers", "wrong_options",
                             "evidence_quote", "explanation", "difficulty"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}

CHECK_SYSTEM = """You check quiz questions against a source passage. Answer each question using ONLY the passage - not your own knowledge of the film.

For each question give your answer (for options, copy the option text exactly) and set certain to true only if the passage clearly settles it and exactly one option (or one answer) fits. If the passage doesn't say, more than one option fits, or the question is confusing, set certain to false and explain in issue."""

CHECK_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "answer": {"type": "string"},
                    "certain": {"type": "boolean"},
                    "issue": {"type": "string"},
                },
                "required": ["index", "answer", "certain", "issue"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


@dataclass
class PlotQuestion:
    type: str
    question: str
    correct_answer: str
    accepted_answers: list[str]
    wrong_options: list[str]
    evidence_quote: str
    explanation: str
    difficulty: str


@dataclass
class Outcome:
    kept: list[PlotQuestion] = field(default_factory=list)
    rejected: dict[str, int] = field(default_factory=dict)
    proposed: int = 0
    usage: Usage = field(default_factory=Usage)

    def reject(self, reason: str) -> None:
        self.rejected[reason] = self.rejected.get(reason, 0) + 1


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("“", '"').replace("”", '"').replace("’", "'")).strip().casefold()


def quote_in_source(quote: str, source: str) -> bool:
    q, s = _squash(quote), _squash(source)
    if len(q) < 15:
        return False
    return q in s or fuzz.partial_ratio(q, s) >= 96


def structural_problem(q: PlotQuestion) -> str | None:
    if q.type == "multiple_choice":
        opts = [q.correct_answer, *q.wrong_options]
        if len(q.wrong_options) != 3 or len({normalise(o) for o in opts}) != 4 or not all(o.strip() for o in opts):
            return "bad_options"
    elif q.type == "true_false":
        if q.correct_answer not in ("True", "False"):
            return "bad_options"
    elif q.type == "free_text":
        if not q.correct_answer.strip() or len(q.correct_answer.split()) > 6:
            return "bad_answer"
    if normalise(q.correct_answer) in normalise(q.question) and q.type != "true_false":
        return "answer_in_question"
    return None


def screen(raw_questions: list[dict], source: str, out: Outcome) -> list[tuple[PlotQuestion | None, str | None]]:
    """Code checks for proposed questions: the quote must be in the source and the question well formed.

    Returns (question, None) for each that passes and (None, reason) for each rejected, in order."""
    results: list[tuple[PlotQuestion | None, str | None]] = []
    for raw in raw_questions:
        out.proposed += 1
        q = PlotQuestion(**{k: raw[k] for k in PlotQuestion.__dataclass_fields__})
        reason = "quote_not_in_source" if not quote_in_source(q.evidence_quote, source) else structural_problem(q)
        if reason:
            out.reject(reason)
            results.append((None, reason))
        else:
            results.append((q, None))
    return results


def _options(q: PlotQuestion, rng: random.Random) -> list[str]:
    if q.type == "true_false":
        return ["True", "False"]
    opts = [q.correct_answer, *q.wrong_options]
    rng.shuffle(opts)
    return opts


def generate(llm: LLM, film_label: str, source: str, count: int = 5) -> Outcome:
    out = Outcome()
    user = (f"Film: {film_label}\n\nPlot summary:\n<summary>\n{source}\n</summary>\n\n"
            f"Write {count} questions: {max(1, count - 2)} multiple_choice, 1 true_false and 1 free_text, "
            "spread across the whole story (beginning, middle and end).")
    data, usage = llm.json(GENERATE_SYSTEM, user, GENERATE_SCHEMA, effort="medium")
    out.usage.add(usage)
    candidates = [q for q, _ in screen(data.get("questions", []), source, out) if q]
    if not candidates:
        return out

    # Blind check: the checker sees the passage and the questions, never the answers.
    rng = random.Random(len(source))
    shown = []
    for i, q in enumerate(candidates):
        opts = _options(q, rng) if q.type != "free_text" else []
        shown.append(f"{i}. [{q.type}] {q.question}" + (f"\n   Options: {' | '.join(opts)}" if opts else ""))
    check_user = (f"Passage (plot of {film_label}):\n<passage>\n{source}\n</passage>\n\nQuestions:\n" + "\n".join(shown))
    verdicts, usage = llm.json(CHECK_SYSTEM, check_user, CHECK_SCHEMA, effort="medium")
    out.usage.add(usage)
    by_index = {v["index"]: v for v in verdicts.get("answers", [])}
    for i, q in enumerate(candidates):
        v = by_index.get(i)
        if v is None:
            out.reject("not_checked")
        elif not v["certain"]:
            out.reject("checker_unsure")
        elif q.type == "free_text":
            if matches(v["answer"], [q.correct_answer, *q.accepted_answers]):
                out.kept.append(q)
            else:
                out.reject("checker_disagrees")
        elif normalise(v["answer"]) == normalise(q.correct_answer):
            out.kept.append(q)
        else:
            out.reject("checker_disagrees")
    return out
