"""Quiz building, answering, hints, flags and manual review."""

from __future__ import annotations

import json
import random

from app.db import Database, row_as_dict, rows_as_dicts
from app.questions import answers, selection
from app.questions.models import CATEGORIES, DIFFICULTIES
from app.questions.scoring import DEFAULT_SCORING, points


class NotFound(LookupError):
    pass


def _load(db: Database, question_id: int) -> dict:
    q = row_as_dict(db.cursor().execute("SELECT * FROM questions WHERE id = ?", [question_id]))
    if q is None:
        raise NotFound(question_id)
    for k in ("payload", "answer", "hints", "evidence"):
        q[k] = json.loads(q[k])
    q["film_ids"] = [r[0] for r in db.cursor().execute(
        "SELECT film_id FROM question_films WHERE question_id = ? ORDER BY film_id", [question_id]).fetchall()]
    return q


def _level_for(db: Database, user_id: int, q: dict) -> str:
    rel = selection.relationships(db, user_id)
    skill = selection.category_skill(db, user_id).get(q["category"])
    return selection.personal_difficulty(q["difficulty"], q["film_ids"], rel, skill)


def public_view(q: dict, level: str) -> dict:
    """What a player sees before answering: never the answer, evidence or film ids."""
    return {
        "id": q["id"],
        "category": q["category"],
        "category_label": CATEGORIES.get(q["category"], q["category"]),
        "question_type": q["question_type"],
        "prompt": q["prompt"],
        "payload": q["payload"],
        "difficulty": level,
        "points": DEFAULT_SCORING.base_points[level],
        "hint_count": len(q["hints"]),
    }


def build_quiz(db: Database, user_id: int, *, count: int = 10, categories: list[str] | None = None,
               difficulty: str | None = None, category_difficulty: dict[str, str] | None = None,
               types: list[str] | None = None, seed: int | None = None, films: set[int] | None = None) -> dict:
    """Pick questions for a player. `films` limits them to questions about those films only."""
    rel = selection.relationships(db, user_id)
    skill = selection.category_skill(db, user_id)
    cands = selection.candidates(db, user_id, categories, types)
    if films is not None:
        cands = [c for c in cands if set(c.films) <= films]
    for c in cands:
        c.level = selection.personal_difficulty(c.base, c.films, rel, skill.get(c.category))
    cats = categories or sorted({c.category for c in cands})
    wanted = {cat: (category_difficulty or {}).get(cat, difficulty) for cat in cats}
    chosen = selection.pick(cands, count, wanted, random.Random(seed))
    questions = [public_view(_load(db, c.id), c.level) for c in chosen]
    # How many questions missed the requested level (the picker fills with the nearest levels).
    off_level = sum(1 for c in chosen if wanted.get(c.category) not in (None, c.level))
    return {"questions": questions, "available": len(cands), "requested": count, "off_level": off_level,
            "max_points": sum(q["points"] for q in questions)}


def hints(db: Database, question_id: int, upto: int) -> list[dict]:
    q = _load(db, question_id)
    return q["hints"][:max(0, upto)]


def answer(db: Database, question_id: int, user_id: int, response: dict, hints_used: int = 0,
           level: str | None = None) -> dict:
    """Check, score and record an answer, then reveal the answer with its explanation and sources.

    `level` is the difficulty the player saw (a game fixes it when it starts); otherwise it's worked out now."""
    q = _load(db, question_id)
    checked = answers.check(q["question_type"], q["answer"], response)
    level = level or _level_for(db, user_id, q)
    hints_used = max(0, min(hints_used, len(q["hints"])))
    score = points(level, checked.credit, hints_used)
    with db.transaction() as tx:
        attempt_id = tx.execute(
            """INSERT INTO question_attempts (question_id, user_id, response, is_correct, credit, difficulty, hints_used, points)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            [question_id, user_id, json.dumps(response), checked.correct, checked.credit, level, hints_used, score],
        ).fetchone()[0]
        tx.execute(
            "UPDATE questions SET times_used = times_used + 1, times_correct = times_correct + ? WHERE id = ?",
            [1 if checked.correct else 0, question_id],
        )
    return {**reveal(db, q), "attempt_id": attempt_id, "correct": checked.correct, "credit": checked.credit, "points": score,
            "difficulty": level, "hints_used": hints_used, "detail": checked.detail,
            "times_used": q["times_used"] + 1, "times_correct": q["times_correct"] + (1 if checked.correct else 0)}


def reveal(db: Database, q: dict) -> dict:
    cur = db.cursor()
    return {
        "question_id": q["id"],
        "correct_answer": q["answer"],
        "correct_text": cur.execute(
            "SELECT answer_text FROM question_answers WHERE question_id = ? AND kind = 'correct'", [q["id"]]).fetchone()[0],
        "explanation": q["explanation"],
        "extra_info": q["extra_info"],
        "sources": rows_as_dicts(cur.execute(
            "SELECT source, url, description FROM question_sources WHERE question_id = ?", [q["id"]])),
        "films": rows_as_dicts(cur.execute(
            """SELECT f.id, f.title, f.year, f.poster_path FROM question_films qf JOIN films f ON f.id = qf.film_id
               WHERE qf.question_id = ? ORDER BY f.year""", [q["id"]])),
        "confidence": q["confidence"],
    }


def flag(db: Database, question_id: int, user_id: int | None, reason: str, note: str | None) -> None:
    _load(db, question_id)
    with db.transaction() as tx:
        tx.execute("INSERT INTO question_flags (question_id, user_id, reason, note) VALUES (?, ?, ?, ?)",
                   [question_id, user_id, reason, (note or "")[:500] or None])
        # Personal-use default: one report takes the question out of play until reviewed.
        tx.execute("""UPDATE questions SET verification_status = 'flagged', verification_note = ?
                      WHERE id = ? AND verification_status <> 'retired'""",
                   [f"Flagged by a player: {reason}", question_id])


def review(db: Database, question_id: int, action: str, note: str | None = None) -> dict:
    """Manual review: approve (playable regardless of confidence) or retire."""
    _load(db, question_id)
    status = "approved" if action == "approve" else "retired"
    with db.transaction() as tx:
        tx.execute("""UPDATE questions SET verification_status = ?, verification_note = ?, last_verified_at = now()
                      WHERE id = ?""", [status, note or f"{status.capitalize()} by a reviewer", question_id])
        tx.execute("UPDATE question_flags SET resolved_at = now(), resolution = ? WHERE question_id = ? AND resolved_at IS NULL",
                   [status, question_id])
    return detail(db, question_id)


def detail(db: Database, question_id: int) -> dict:
    """Full record for the question bank: everything, answer included."""
    q = _load(db, question_id)
    q.update(reveal(db, q))
    q["answers"] = rows_as_dicts(db.cursor().execute(
        "SELECT kind, answer_text FROM question_answers WHERE question_id = ? ORDER BY kind, position", [question_id]))
    q["flags"] = rows_as_dicts(db.cursor().execute(
        "SELECT reason, note, created_at, resolved_at, resolution FROM question_flags WHERE question_id = ? ORDER BY id",
        [question_id]))
    return q


def bank(db: Database, *, status: str | None = None, category: str | None = None, template: str | None = None,
         film_id: int | None = None, q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    where, params = ["TRUE"], []
    if status:
        where.append("q.verification_status = ?")
        params.append(status)
    if category:
        where.append("q.category = ?")
        params.append(category)
    if template:
        where.append("q.template = ?")
        params.append(template)
    if film_id:
        where.append("q.id IN (SELECT question_id FROM question_films WHERE film_id = ?)")
        params.append(film_id)
    if q:
        where.append("q.prompt ILIKE ?")
        params.append(f"%{q}%")
    base = f"FROM questions q WHERE {' AND '.join(where)}"
    cur = db.cursor()
    total = cur.execute(f"SELECT count(*) {base}", params).fetchone()[0]
    items = rows_as_dicts(cur.execute(
        f"""SELECT q.id, q.template, q.category, q.question_type, q.difficulty, q.prompt, q.confidence,
                   q.verification_status, q.verification_note, q.times_used, q.times_correct,
                   (SELECT answer_text FROM question_answers a WHERE a.question_id = q.id AND a.kind = 'correct') AS correct_text,
                   (SELECT count(*) FROM question_flags fl WHERE fl.question_id = q.id AND fl.resolved_at IS NULL) AS open_flags
            {base}
            ORDER BY (q.verification_status = 'flagged') DESC, (q.verification_status = 'needs_review') DESC, q.id
            LIMIT ? OFFSET ?""", [*params, limit, offset]))
    return {"total": total, "items": items}


def stats(db: Database, user_id: int | None = None) -> dict:
    cur = db.cursor()
    def grouped(col: str) -> dict:
        return dict(cur.execute(f"SELECT {col}, count(*) FROM questions GROUP BY 1").fetchall())
    out = {
        "total": cur.execute("SELECT count(*) FROM questions").fetchone()[0],
        "by_status": grouped("verification_status"),
        "by_category": grouped("category"),
        "by_type": grouped("question_type"),
        "by_difficulty": grouped("difficulty"),
        "by_template": grouped("template"),
        "open_flags": cur.execute("SELECT count(*) FROM question_flags WHERE resolved_at IS NULL").fetchone()[0],
    }
    if user_id is not None:
        playable = selection.candidates(db, user_id, None, None)
        per: dict[str, dict[str, int]] = {}
        for c in playable:
            per.setdefault(c.category, {d: 0 for d in DIFFICULTIES})[c.base] += 1
        out["playable_for_user"] = {"total": len(playable), "by_category": per}
    return out
