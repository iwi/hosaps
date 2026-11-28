"""Run AI plot-question generation over a player's films and store what passes."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from app.ai.llm import LLM, LLMError, Usage
from app.ai.plot_questions import Outcome, PlotQuestion, generate, screen
from app.ai.wikipedia import PlotText, WikipediaClient
from app.db import Database
from app.metadata.providers.base import ProviderError
from app.questions.engine import _insert
from app.questions.models import Evidence, QuestionDraft, SourceRef
from app.questions.templates.common import choice_options, eliminate_hint, rng_for, text_hints
from app.questions.text import normalise

log = logging.getLogger(__name__)
CONFIDENCE = 0.8  # Wikipedia's default reliability; every kept question passed the quote and blind checks
# Questions written in a Claude Code session pass the same code checks but have no separate blind check.
WRITTEN_CONFIDENCE = 0.75
WRITTEN_MODEL = "claude-code-session"


def pending_films(db: Database, user_id: int, limit: int) -> list[tuple[int, str, str]]:
    """The player's films that have a Wikidata item but no plot text yet, best-known first."""
    return db.cursor().execute(
        """SELECT f.id, f.title || COALESCE(' (' || f.year || ')', ''), x.external_id
           FROM user_film_collection c JOIN films f ON f.id = c.film_id
           JOIN film_external_ids x ON x.film_id = f.id AND x.source = 'wikidata'
           WHERE c.user_id = ? AND f.match_status IN ('matched', 'manual')
             AND NOT EXISTS (SELECT 1 FROM film_texts t WHERE t.film_id = f.id AND t.source = 'wikipedia')
           ORDER BY c.liked DESC, c.rating DESC NULLS LAST, c.diary_count DESC, f.id
           LIMIT ?""", [user_id, limit]).fetchall()


def _blank(quote: str, answer: str) -> str:
    """The evidence quote with the answer hidden, as a strong hint."""
    import re
    hidden = re.sub(re.escape(answer), "▁▁▁", quote, flags=re.I)
    return hidden if hidden != quote else ""


def to_draft(fid: int, label: str, plot: PlotText, i: int, q: PlotQuestion,
             confidence: float = CONFIDENCE) -> QuestionDraft:
    key = f"ai_plot:{fid}:{plot.text_hash}:{i}"
    rng = rng_for(key)
    source = SourceRef("wikipedia", f"Plot of {label} on Wikipedia (CC BY-SA 4.0)",
                       f"https://en.wikipedia.org/w/index.php?oldid={plot.revision_id}" if plot.revision_id else plot.url)
    common = dict(
        dedupe_key=key, template="ai_plot", category="story", difficulty=q.difficulty, prompt=q.question,
        explanation=q.explanation, extra_info=f"From the plot summary: “{q.evidence_quote}”", film_ids=[fid],
        evidence=[Evidence("text", fid, value=plot.text_hash)], sources=[source], confidence=confidence,
        correct_text=q.correct_answer,
    )
    blanked = _blank(q.evidence_quote, q.correct_answer)
    if q.type == "free_text":
        return QuestionDraft(
            question_type="free_text", payload={"input": "phrase"},
            answer={"accepted": [q.correct_answer, *q.accepted_answers], "surnames": []},
            accepted=q.accepted_answers,
            hints=text_hints([f"It starts with {q.correct_answer[0]}.", f"“{blanked}”" if blanked else None]), **common)
    if q.type == "true_false":
        tf = [{"id": "true", "text": "True"}, {"id": "false", "text": "False"}]
        return QuestionDraft(question_type="true_false", payload={"options": tf},
                             answer={"option": q.correct_answer.lower()}, hints=[], **common)
    options, correct = choice_options(rng, q.correct_answer, q.wrong_options)
    return QuestionDraft(
        question_type="multiple_choice", payload={"options": options}, answer={"option": correct},
        distractors=q.wrong_options,
        hints=text_hints([eliminate_hint(rng, options, correct), f"“{blanked}”" if blanked else None]), **common)


@dataclass
class RunReport:
    films_requested: int = 0
    films_done: int = 0
    no_plot: int = 0
    proposed: int = 0
    kept: int = 0
    rejected: dict[str, int] = field(default_factory=dict)
    usage: Usage = field(default_factory=Usage)

    def as_dict(self) -> dict:
        return {**{k: v for k, v in self.__dict__.items() if k != "usage"},
                "input_tokens": self.usage.input_tokens, "output_tokens": self.usage.output_tokens,
                "calls": self.usage.calls, "cost_usd": round(self.usage.cost_usd, 4)}


def process_film(db: Database, llm: LLM, wiki: WikipediaClient, fid: int, label: str, qid: str,
                 report: RunReport, per_film: int = 5) -> None:
    plot = wiki.plot(qid)
    if plot is None:
        report.no_plot += 1
        # Remember there's no usable plot so the film isn't fetched again on every run.
        with db.transaction() as tx:
            tx.execute("""INSERT INTO film_texts (film_id, source, section, title, url, text, text_hash)
                          VALUES (?, 'wikipedia', 'plot', '', '', '', '') ON CONFLICT DO NOTHING""", [fid])
        return
    outcome = generate(llm, label, plot.text, per_film)
    drafts = _store(db, fid, label, plot, outcome, llm.model, outcome.kept, CONFIDENCE)
    report.films_done += 1
    report.proposed += outcome.proposed
    report.kept += len(drafts)
    report.usage.add(outcome.usage)
    for k, v in outcome.rejected.items():
        report.rejected[k] = report.rejected.get(k, 0) + v


def _store(db: Database, fid: int, label: str, plot: PlotText, outcome: Outcome, model: str,
           kept: list[PlotQuestion], confidence: float) -> list[QuestionDraft]:
    """Save the plot text, the generation log row and the kept questions."""
    drafts = [to_draft(fid, label, plot, i, q, confidence) for i, q in enumerate(kept)]
    with db.transaction() as tx:
        tx.execute(
            """INSERT INTO film_texts (film_id, source, section, title, url, revision_id, text, text_hash)
               VALUES (?, 'wikipedia', 'plot', ?, ?, ?, ?, ?)
               ON CONFLICT DO UPDATE SET title = excluded.title, url = excluded.url, revision_id = excluded.revision_id,
                 text = excluded.text, text_hash = excluded.text_hash, retrieved_at = now()""",
            [fid, plot.title, plot.url, plot.revision_id, plot.text, plot.text_hash])
        tx.execute(
            """INSERT INTO ai_generation_log (film_id, model, input_tokens, output_tokens, cost_usd, proposed, kept, rejections)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            [fid, model, outcome.usage.input_tokens, outcome.usage.output_tokens, outcome.usage.cost_usd,
             outcome.proposed, len(drafts), json.dumps(outcome.rejected)])
    _insert(db, drafts)
    return drafts


def film_label(db: Database, fid: int) -> tuple[str, str] | None:
    """(label, Wikidata id) for a film, or None if it has no Wikidata item."""
    return db.cursor().execute(
        """SELECT f.title || COALESCE(' (' || f.year || ')', ''), x.external_id FROM films f
           JOIN film_external_ids x ON x.film_id = f.id AND x.source = 'wikidata' WHERE f.id = ?""", [fid]).fetchone()


def import_written(db: Database, wiki: WikipediaClient, fid: int, questions: list[dict]) -> dict:
    """Store plot questions written outside the paid pipeline (in a Claude Code session).

    The plot is fetched here, not taken from the caller, and every question goes through the same
    code checks as the API pipeline: its quote must be in this text and it must be well formed."""
    found = film_label(db, fid)
    if found is None:
        raise ValueError("This film has no Wikidata item, so its Wikipedia plot can't be found")
    label, qid = found
    plot = wiki.plot(qid)
    if plot is None:
        raise ValueError(f"No usable Wikipedia plot for {label}")
    outcome = Outcome()
    results = screen(questions, plot.text, outcome)
    kept = [q for q, _ in results if q]
    outcome.kept = kept
    drafts = _store(db, fid, label, plot, outcome, WRITTEN_MODEL, kept, WRITTEN_CONFIDENCE)
    return {"film": label, "revision_id": plot.revision_id, "proposed": outcome.proposed, "kept": len(drafts),
            "results": [{"question": raw["question"], "rejected": reason} for raw, (_, reason) in zip(questions, results)]}


class AIQuestionRunner:
    """Generates AI plot questions in a background thread. Never starts by itself: it costs money."""

    def __init__(self, db: Database, llm_factory: Callable[[], LLM], wiki_factory: Callable[[], WikipediaClient]):
        self._db = db
        self._llm_factory = llm_factory
        self._wiki_factory = wiki_factory
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.report: RunReport | None = None
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, user_id: int, limit: int) -> bool:
        with self._lock:
            if self.running or self._stop.is_set():
                return False
            self._thread = threading.Thread(target=self.run, args=(user_id, limit), name="ai-questions", daemon=True)
            self._thread.start()
            return True

    def stop(self, timeout: float = 30.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def run(self, user_id: int, limit: int) -> None:
        self.last_error = None
        self.report = RunReport()
        try:
            llm = self._llm_factory()
        except Exception as exc:  # missing SDK credentials etc.
            self.last_error = f"Can't start the model client: {exc}"
            return
        wiki = self._wiki_factory()
        try:
            films = pending_films(self._db, user_id, limit)
            self.report.films_requested = len(films)
            for fid, label, qid in films:
                if self._stop.is_set():
                    break
                try:
                    process_film(self._db, llm, wiki, fid, label, qid, self.report)
                except (LLMError, ProviderError) as exc:
                    self.last_error = str(exc)
                    log.warning("AI questions stopped: %s", exc)
                    break
                except Exception as exc:
                    log.exception("AI questions for film %s failed", fid)
                    self.last_error = f"Film {fid}: {exc}"
        finally:
            wiki.close()


def totals(db: Database) -> dict:
    row = db.cursor().execute(
        """SELECT count(*), COALESCE(sum(input_tokens), 0), COALESCE(sum(output_tokens), 0),
                  COALESCE(sum(cost_usd), 0), COALESCE(sum(proposed), 0), COALESCE(sum(kept), 0),
                  count(*) FILTER (WHERE model <> ?)
           FROM ai_generation_log""", [WRITTEN_MODEL]).fetchone()
    # The estimate only counts paid API runs; free session-written films would pull it towards zero.
    paid = row[6]
    return {"films": row[0], "input_tokens": row[1], "output_tokens": row[2], "cost_usd": round(row[3], 4),
            "proposed": row[4], "kept": row[5],
            "avg_cost_per_film": round(row[3] / paid, 4) if paid else None}
