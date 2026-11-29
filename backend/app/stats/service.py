"""A player's statistics and question history.

Everything is computed from individual answers (question_attempts) and game records, so new
statistics need no new bookkeeping. Accuracy is the average credit, so partly right ordering or
matching answers count partly.
"""

from __future__ import annotations

import json

from app.db import Database, row_as_dict, rows_as_dicts
from app.questions.models import CATEGORIES, DIFFICULTIES
from app.questions.service import public_view, reveal, _load

MIN_ATTEMPTS = 5  # before a category can be called best or weakest


def overview(db: Database, user_id: int) -> dict:
    cur = db.cursor()
    totals = row_as_dict(cur.execute(
        """SELECT count(*) AS answered, COALESCE(sum(CASE WHEN is_correct THEN 1 ELSE 0 END), 0) AS correct,
                  avg(credit) AS accuracy, count(DISTINCT question_id) AS distinct_questions,
                  min(answered_at) AS first_answer, max(answered_at) AS last_answer
           FROM question_attempts WHERE user_id = ?""", [user_id]))
    games = row_as_dict(cur.execute(
        """WITH per_game AS (
               SELECT g.id, g.question_count, sum(ga.total_points) AS score
               FROM games g JOIN game_answers ga ON ga.game_id = g.id
               WHERE g.user_id = ? AND g.status = 'finished' GROUP BY ALL)
           SELECT count(*) AS played, COALESCE(sum(score), 0) AS total_points, max(score) AS best_score,
                  avg(score) AS average_score FROM per_game""", [user_id]))
    speed = cur.execute(
        """SELECT avg(ga.response_ms), median(ga.response_ms) FROM game_answers ga JOIN games g ON g.id = ga.game_id
           WHERE g.user_id = ? AND ga.response_ms IS NOT NULL""", [user_id]).fetchone()
    films = cur.execute(
        """SELECT count(DISTINCT qf.film_id) FROM question_attempts a JOIN question_films qf ON qf.question_id = a.question_id
           WHERE a.user_id = ?""", [user_id]).fetchone()[0]

    by_category = rows_as_dicts(cur.execute(
        """SELECT q.category, count(*) AS answered, avg(a.credit) AS accuracy,
                  sum(CASE WHEN a.is_correct THEN 1 ELSE 0 END) AS correct
           FROM question_attempts a JOIN questions q ON q.id = a.question_id
           WHERE a.user_id = ? GROUP BY 1 ORDER BY 2 DESC""", [user_id]))
    for c in by_category:
        c["label"] = CATEGORIES.get(c["category"], c["category"])
    judged = [c for c in by_category if c["answered"] >= MIN_ATTEMPTS]
    best = max(judged, key=lambda c: c["accuracy"], default=None)
    weakest = min(judged, key=lambda c: c["accuracy"], default=None)

    by_difficulty = {r["difficulty"]: r for r in rows_as_dicts(cur.execute(
        """SELECT difficulty, count(*) AS answered, avg(credit) AS accuracy
           FROM question_attempts WHERE user_id = ? GROUP BY 1""", [user_id]))}

    # Single-film questions only, so each answer belongs to one decade.
    by_decade = rows_as_dicts(cur.execute(
        """WITH single AS (SELECT question_id, min(film_id) AS film_id FROM question_films GROUP BY 1 HAVING count(*) = 1)
           SELECT (f.year // 10) * 10 AS decade, count(*) AS answered, avg(a.credit) AS accuracy
           FROM question_attempts a JOIN single s ON s.question_id = a.question_id JOIN films f ON f.id = s.film_id
           WHERE a.user_id = ? AND f.year IS NOT NULL GROUP BY 1 ORDER BY 1""", [user_id]))

    over_time = rows_as_dicts(cur.execute(
        """SELECT g.id, g.mode, g.finished_at, g.question_count, g.max_points, sum(ga.total_points) AS score,
                  sum(a.points) AS answer_points, avg(a.credit) AS accuracy
           FROM games g JOIN game_answers ga ON ga.game_id = g.id JOIN question_attempts a ON a.id = ga.attempt_id
           WHERE g.user_id = ? AND g.status = 'finished' GROUP BY ALL ORDER BY g.finished_at""", [user_id]))

    return {
        "answered": totals["answered"], "correct": totals["correct"], "accuracy": totals["accuracy"],
        "distinct_questions": totals["distinct_questions"], "films_asked_about": films,
        "first_answer": totals["first_answer"], "last_answer": totals["last_answer"],
        "games": games, "avg_response_ms": speed[0], "median_response_ms": speed[1],
        "by_category": by_category, "best_category": best, "weakest_category": weakest,
        "by_difficulty": [by_difficulty[d] for d in DIFFICULTIES if d in by_difficulty],
        "by_decade": by_decade, "over_time": over_time,
        "people": people(db, user_id), "missed_films": missed_films(db, user_id),
    }


def people(db: Database, user_id: int, limit: int = 8) -> dict:
    """Actors the player recognises most and directors whose films they know best.

    Actors: correct answers to questions that rest on that actor's credit (who played, who is this…).
    Directors: answers to any question about a film they directed."""
    cur = db.cursor()
    actors = rows_as_dicts(cur.execute(
        """WITH credit AS (
               SELECT q.id AS question_id, CAST(e.value ->> 'person_id' AS INTEGER) AS person_id
               FROM questions q, json_each(q.evidence) e
               WHERE e.value ->> 'kind' = 'credit' AND e.value ->> 'job' = 'cast'
                 AND COALESCE(CAST(e.value ->> 'absent' AS BOOLEAN), false) = false)
           SELECT p.id, p.name, p.profile_path, count(*) AS answered,
                  sum(CASE WHEN a.is_correct THEN 1 ELSE 0 END) AS correct
           FROM question_attempts a JOIN credit c ON c.question_id = a.question_id JOIN people p ON p.id = c.person_id
           WHERE a.user_id = ? GROUP BY ALL HAVING sum(CASE WHEN a.is_correct THEN 1 ELSE 0 END) > 0
           ORDER BY correct DESC, answered, p.name LIMIT ?""", [user_id, limit]))
    directors = rows_as_dicts(cur.execute(
        """SELECT p.id, p.name, p.profile_path, count(*) AS answered, avg(a.credit) AS accuracy,
                  sum(CASE WHEN a.is_correct THEN 1 ELSE 0 END) AS correct
           FROM question_attempts a JOIN question_films qf ON qf.question_id = a.question_id
           JOIN film_credits fc ON fc.film_id = qf.film_id AND fc.job = 'Director'
           JOIN people p ON p.id = fc.person_id
           WHERE a.user_id = ? GROUP BY ALL HAVING count(*) >= 3
           ORDER BY correct DESC, accuracy DESC, p.name LIMIT ?""", [user_id, limit]))
    return {"actors": actors, "directors": directors}


def missed_films(db: Database, user_id: int, limit: int = 8) -> list[dict]:
    """Films whose questions the player gets wrong most."""
    return rows_as_dicts(db.cursor().execute(
        """SELECT f.id, f.title, f.year, f.poster_path, count(*) AS answered,
                  sum(CASE WHEN a.is_correct THEN 0 ELSE 1 END) AS wrong
           FROM question_attempts a JOIN question_films qf ON qf.question_id = a.question_id JOIN films f ON f.id = qf.film_id
           WHERE a.user_id = ? GROUP BY ALL HAVING sum(CASE WHEN a.is_correct THEN 0 ELSE 1 END) > 0
           ORDER BY wrong DESC, answered DESC, f.title LIMIT ?""", [user_id, limit]))


def history(db: Database, user_id: int, *, result: str | None = None, category: str | None = None,
            limit: int = 50, offset: int = 0) -> dict:
    """Every question the player has answered, newest first."""
    where, params = ["a.user_id = ?"], [user_id]
    if result == "correct":
        where.append("a.is_correct")
    elif result == "wrong":
        where.append("NOT a.is_correct")
    if category:
        where.append("q.category = ?")
        params.append(category)
    sql_where = " AND ".join(where)
    cur = db.cursor()
    total = cur.execute(
        f"SELECT count(*) FROM question_attempts a JOIN questions q ON q.id = a.question_id WHERE {sql_where}",
        params).fetchone()[0]
    items = rows_as_dicts(cur.execute(
        f"""SELECT a.id AS attempt_id, a.question_id, a.answered_at, a.is_correct, a.credit, a.difficulty,
                   a.hints_used, COALESCE(ga.total_points, a.points) AS points, ga.game_id, ga.response_ms,
                   q.prompt, q.category, q.question_type,
                   (SELECT answer_text FROM question_answers x WHERE x.question_id = q.id AND x.kind = 'correct') AS correct_text
            FROM question_attempts a JOIN questions q ON q.id = a.question_id
            LEFT JOIN game_answers ga ON ga.attempt_id = a.id
            WHERE {sql_where} ORDER BY a.answered_at DESC, a.id DESC LIMIT ? OFFSET ?""",
        [*params, limit, offset]))
    for it in items:
        it["category_label"] = CATEGORIES.get(it["category"], it["category"])
    return {"total": total, "items": items}


def attempt(db: Database, user_id: int, attempt_id: int) -> dict | None:
    """One past answer, with the question as it was shown and the full reveal."""
    a = row_as_dict(db.cursor().execute(
        """SELECT a.*, ga.game_id, ga.response_ms, ga.total_points FROM question_attempts a
           LEFT JOIN game_answers ga ON ga.attempt_id = a.id WHERE a.id = ? AND a.user_id = ?""",
        [attempt_id, user_id]))
    if a is None:
        return None
    q = _load(db, a["question_id"])
    return {**public_view(q, a["difficulty"]), **reveal(db, q), "attempt_id": a["id"], "answered_at": a["answered_at"],
            "response": json.loads(a["response"]), "correct": a["is_correct"], "credit": a["credit"],
            "hints_used": a["hints_used"], "points": a["total_points"] if a["total_points"] is not None else a["points"],
            "game_id": a["game_id"], "response_ms": a["response_ms"]}
