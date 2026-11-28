"""Generate, verify and store questions.

Generation is deterministic: the same metadata always yields the same questions,
and a question already in the bank is never generated twice (its `dedupe_key`).

Verification checks every piece of a question's evidence against the current
database: facts it relies on must exist, and facts it relies on being absent
(a wrong option, an award not won) must still be absent. It runs on new drafts
before they are stored, and again over the whole bank whenever metadata changes.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field

from app.db import Database
from app.questions.context import GenerationContext
from app.questions.models import PLAYABLE_CONFIDENCE, QuestionDraft
from app.questions.templates.collection import collection_drafts
from app.questions.templates.film import film_drafts
from app.questions.templates.story import overview_hash
from app.questions.text import normalise

log = logging.getLogger(__name__)


@dataclass
class EvidenceIndex:
    """Sets of what the database currently knows, for fast evidence checks."""

    credits: set[tuple[int, int, str]] = field(default_factory=set)        # (film, person, job|'cast')
    characters: set[tuple[int, int, str]] = field(default_factory=set)     # (film, person, character)
    facts: set[tuple[int, str, str]] = field(default_factory=set)          # (film, type, normalised value)
    years: dict[int, int | None] = field(default_factory=dict)
    overviews: dict[int, str] = field(default_factory=dict)                # film -> synopsis hash
    film_characters: set[tuple[int, str]] = field(default_factory=set)     # (film, normalised character)
    images: set[tuple[int, str]] = field(default_factory=set)
    texts: set[tuple[int, str]] = field(default_factory=set)               # (film, source text hash)
    profiles: set[str] = field(default_factory=set)
    matched: set[int] = field(default_factory=set)

    @classmethod
    def load(cls, db: Database) -> EvidenceIndex:
        idx = cls()
        cur = db.cursor()
        for fid, pid, kind, job, character in cur.execute(
            "SELECT film_id, person_id, credit_type, job, character FROM film_credits").fetchall():
            idx.credits.add((fid, pid, "cast" if kind == "cast" else job))
            if character:
                idx.characters.add((fid, pid, character))
                for part in character.split("/"):
                    if part.strip():
                        idx.film_characters.add((fid, normalise(part)))
        for fid, ftype, value in cur.execute("SELECT film_id, fact_type, value_text FROM film_metadata").fetchall():
            idx.facts.add((fid, ftype, normalise(value or "")))
        for fid, year, status, overview in cur.execute("SELECT id, year, match_status, overview FROM films").fetchall():
            idx.years[fid] = year
            idx.overviews[fid] = overview_hash(overview)
            if status in ("matched", "manual"):
                idx.matched.add(fid)
        idx.images = set(cur.execute("SELECT film_id, file_path FROM film_images").fetchall())
        idx.texts = set(cur.execute("SELECT film_id, text_hash FROM film_texts WHERE text_hash <> ''").fetchall())
        idx.profiles = {r[0] for r in cur.execute("SELECT profile_path FROM people WHERE profile_path IS NOT NULL").fetchall()}
        return idx

    def holds(self, ev: dict) -> bool:
        fid = ev["film_id"]
        if fid not in self.matched:
            return False
        kind = ev["kind"]
        if kind == "credit":
            present = (fid, ev["person_id"], ev["job"]) in self.credits
            if present and ev.get("character"):
                present = (fid, ev["person_id"], ev["character"]) in self.characters
        elif kind == "fact":
            present = (fid, ev["fact_type"], normalise(ev["value"])) in self.facts
        elif kind == "film" and ev.get("field") == "year":
            present = str(self.years.get(fid)) == ev["value"]
        elif kind == "film" and ev.get("field") == "overview":
            present = self.overviews.get(fid) == ev["value"]
        elif kind == "text":
            present = (fid, ev["value"]) in self.texts
        elif kind == "character":
            present = (fid, normalise(ev["value"])) in self.film_characters
        elif kind == "film" and ev.get("field") == "image":
            present = (fid, ev["value"]) in self.images or ev["value"] in self.profiles
        else:
            return False
        return present != bool(ev.get("absent"))

    def check(self, evidence: list[dict]) -> str | None:
        """None if all evidence holds, else a short reason."""
        for ev in evidence:
            if not self.holds(ev):
                what = ev.get("fact_type") or ev.get("job") or ev.get("field")
                return f"{'Unexpected' if ev.get('absent') else 'Missing'} {ev['kind']} ({what}) for film {ev['film_id']}"
        return None


def _status(d: QuestionDraft) -> str:
    return "verified" if d.confidence >= PLAYABLE_CONFIDENCE else "needs_review"


def _insert(db: Database, drafts: list[QuestionDraft]) -> int:
    if not drafts:
        return 0
    with db.transaction() as tx:
        ids = [r[0] for r in tx.execute("SELECT nextval('questions_id_seq') FROM range(?)", [len(drafts)]).fetchall()]
        q_rows, f_rows, a_rows, s_rows = [], [], [], []
        for qid, d in zip(ids, drafts):
            status = _status(d)
            q_rows.append([qid, d.dedupe_key, d.template, d.category, d.question_type, d.difficulty, d.prompt,
                           json.dumps(d.payload), json.dumps(d.answer), d.explanation, d.extra_info,
                           json.dumps(d.hints), json.dumps([e.as_dict() for e in d.evidence]),
                           round(d.confidence, 4), status,
                           None if status == "verified" else f"Confidence {d.confidence:.2f} is below {PLAYABLE_CONFIDENCE}"])
            f_rows += [[qid, f] for f in sorted(set(d.film_ids))]
            a_rows.append([qid, "correct", d.correct_text, 0])
            a_rows += [[qid, "accepted", t, i] for i, t in enumerate(d.accepted)]
            a_rows += [[qid, "distractor", t, i] for i, t in enumerate(d.distractors)]
            s_rows += [[qid, s.source, s.url, s.description] for s in d.sources]
        _bulk(tx, "questions", ["id", "dedupe_key", "template", "category", "question_type", "difficulty", "prompt",
                                "payload", "answer", "explanation", "extra_info", "hints", "evidence", "confidence",
                                "verification_status", "verification_note"], q_rows)
        _bulk(tx, "question_films", ["question_id", "film_id"], f_rows)
        _bulk(tx, "question_answers", ["question_id", "kind", "answer_text", "position"], a_rows)
        _bulk(tx, "question_sources", ["question_id", "source", "url", "description"], s_rows)
    return len(drafts)


def _bulk(tx, table: str, columns: list[str], rows: list[list]) -> None:
    marks = "(" + ", ".join("?" * len(columns)) + ")"
    for i in range(0, len(rows), 400):
        chunk = rows[i:i + 400]
        tx.execute(f"INSERT INTO {table} ({', '.join(columns)}) VALUES {', '.join([marks] * len(chunk))}",
                   [v for r in chunk for v in r])


@dataclass
class GenerationReport:
    films: int = 0
    drafts: int = 0
    created: int = 0
    already_known: int = 0
    rejected: int = 0
    retired: int = 0
    by_category: dict[str, int] = field(default_factory=dict)


def verify_bank(db: Database, index: EvidenceIndex | None = None) -> int:
    """Re-check every live question's evidence; retire those that no longer hold. Returns how many were retired."""
    index = index or EvidenceIndex.load(db)
    rows = db.cursor().execute(
        "SELECT id, evidence FROM questions WHERE verification_status <> 'retired'").fetchall()
    failed = [(qid, reason) for qid, ev in rows if (reason := index.check(json.loads(ev)))]
    with db.transaction() as tx:
        tx.execute("UPDATE questions SET last_verified_at = now() WHERE verification_status <> 'retired'")
        for i in range(0, len(failed), 400):
            chunk = failed[i:i + 400]
            tx.execute(
                f"""UPDATE questions SET verification_status = 'retired', verification_note = v.note
                    FROM (VALUES {', '.join(['(?, ?)'] * len(chunk))}) AS v(id, note) WHERE questions.id = v.id""",
                [x for pair in chunk for x in pair],
            )
    return len(failed)


def generate(db: Database, film_ids: list[int] | None = None) -> GenerationReport:
    """Generate questions for matched films with metadata, plus collection questions for every player."""
    report = GenerationReport()
    index = EvidenceIndex.load(db)
    report.retired = verify_bank(db, index)
    ctx = GenerationContext.load(db)
    report.films = len(ctx.films)
    drafts: list[QuestionDraft] = []
    for fid in (film_ids if film_ids is not None else ctx.films):
        if fid in ctx.films:
            drafts += film_drafts(ctx, fid)
    for (user_id,) in db.cursor().execute("SELECT id FROM users ORDER BY id").fetchall():
        films = {r[0] for r in db.cursor().execute(
            "SELECT film_id FROM watched_films WHERE user_id = ?", [user_id]).fetchall()}
        drafts += collection_drafts(ctx, films, user_id)
    report.drafts = len(drafts)

    existing = dict(db.cursor().execute("SELECT dedupe_key, verification_status FROM questions").fetchall())
    fresh: list[QuestionDraft] = []
    seen: set[str] = set()
    for d in drafts:
        if d.dedupe_key in seen:
            continue
        seen.add(d.dedupe_key)
        key = d.dedupe_key
        # A retired question can be replaced by a corrected one under a versioned key.
        version = 1
        while existing.get(key) == "retired":
            version += 1
            key = f"{d.dedupe_key}#v{version}"
        if key in existing:
            report.already_known += 1
            continue
        if index.check([e.as_dict() for e in d.evidence]) is not None or not _well_formed(d):
            report.rejected += 1
            continue
        d.dedupe_key = key
        fresh.append(d)
        report.by_category[d.category] = report.by_category.get(d.category, 0) + 1
    report.created = _insert(db, fresh)
    return report


def _well_formed(d: QuestionDraft) -> bool:
    """Structural checks: options are distinct and the answer is among them."""
    opts = d.payload.get("options")
    if opts is not None:
        texts = [normalise(o["text"]) for o in opts]
        if len(set(texts)) != len(texts) or d.answer.get("option") not in {o["id"] for o in opts}:
            return False
        if d.question_type not in ("true_false",) and len(opts) < 3:
            return False
    if d.question_type == "ordering" and len(d.answer.get("order", [])) < 3:
        return False
    return bool(d.prompt and d.explanation and d.film_ids)


class QuestionRunner:
    """Regenerates and re-verifies the question bank in a background thread."""

    def __init__(self, db: Database):
        self._db = db
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.last_report: GenerationReport | None = None
        self.last_error: str | None = None
        self._stopping = False

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        with self._lock:
            if self.running or self._stopping:
                return False
            self._thread = threading.Thread(target=self.run, name="questions", daemon=True)
            self._thread.start()
            return True

    def stop(self, timeout: float = 30.0) -> None:
        self._stopping = True
        if self._thread is not None:
            self._thread.join(timeout)

    def run(self) -> None:
        self.last_error = None
        try:
            self.last_report = generate(self._db)
            log.info("Question generation: %s", self.last_report)
        except Exception as exc:  # report, don't crash the server
            log.exception("Question generation failed")
            self.last_error = str(exc)


