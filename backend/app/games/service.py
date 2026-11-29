"""Solo games: start one, answer its questions in order, and compare the result with earlier games.

A game fixes its questions and their difficulty when it starts, so it can be resumed after a
reload and replayed in the summary exactly as the player saw it. Each answer is checked by the
question service (so it also counts as a normal attempt) and then scored with the game's bonuses;
every scoring component is stored as an event.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.db import Database, row_as_dict, rows_as_dicts
from app.questions import service as questions
from app.questions.scoring import DEFAULT_SCORING, ScoringConfig, breakdown


class GameError(ValueError):
    """A request that doesn't fit the game's state (finished, wrong player, out of order)."""


class GameNotFound(LookupError):
    pass


@dataclass
class FilmFilter:
    """Which of the player's films a game may ask about. Empty means all of them."""
    year_from: int | None = None
    year_to: int | None = None
    genres: list[str] = field(default_factory=list)      # any of these
    rating_min: float | None = None                     # unrated films are left out when set
    rating_max: float | None = None
    liked_only: bool = False
    film_ids: list[int] = field(default_factory=list)   # a hand-picked subset

    @property
    def active(self) -> bool:
        return bool(self.year_from or self.year_to or self.genres or self.rating_min is not None
                    or self.rating_max is not None or self.liked_only or self.film_ids)


def allowed_films(db: Database, user_id: int, f: FilmFilter) -> set[int] | None:
    """The player's films that pass the filter, or None when there is no filter."""
    if not f.active:
        return None
    where, params = ["c.user_id = ?"], [user_id]
    if f.year_from:
        where.append("fi.year >= ?")
        params.append(f.year_from)
    if f.year_to:
        where.append("fi.year <= ?")
        params.append(f.year_to)
    if f.rating_min is not None:
        where.append("c.rating >= ?")
        params.append(f.rating_min)
    if f.rating_max is not None:
        where.append("c.rating <= ?")
        params.append(f.rating_max)
    if f.liked_only:
        where.append("c.liked")
    if f.film_ids:
        where.append(f"c.film_id IN ({', '.join('?' * len(f.film_ids))})")
        params += f.film_ids
    if f.genres:
        where.append(f"""EXISTS (SELECT 1 FROM film_metadata m WHERE m.film_id = c.film_id AND m.fact_type = 'genre'
                                 AND m.value_text IN ({', '.join('?' * len(f.genres))}))""")
        params += f.genres
    rows = db.cursor().execute(
        f"SELECT c.film_id FROM user_film_collection c JOIN films fi ON fi.id = c.film_id WHERE {' AND '.join(where)}",
        params).fetchall()
    return {r[0] for r in rows}


def filter_options(db: Database, user_id: int) -> dict:
    """What the setup screen can offer: the player's genres and the range of years and ratings."""
    cur = db.cursor()
    years = cur.execute(
        """SELECT min(f.year), max(f.year) FROM user_film_collection c JOIN films f ON f.id = c.film_id
           WHERE c.user_id = ? AND c.is_matched""", [user_id]).fetchone()
    genres = cur.execute(
        """SELECT m.value_text, count(DISTINCT c.film_id) FROM user_film_collection c
           JOIN film_metadata m ON m.film_id = c.film_id AND m.fact_type = 'genre'
           WHERE c.user_id = ? GROUP BY 1 ORDER BY 2 DESC, 1""", [user_id]).fetchall()
    rated = cur.execute("SELECT count(*) FROM user_film_collection WHERE user_id = ? AND is_rated", [user_id]).fetchone()[0]
    return {"year_min": years[0], "year_max": years[1], "rated_films": rated,
            "genres": [{"name": g, "films": n} for g, n in genres]}


def preview(db: Database, user_id: int, *, categories: list[str] | None, difficulty: str | None,
            category_difficulty: dict[str, str] | None, film_filter: FilmFilter) -> dict:
    """How many questions and films a setup would draw from, before starting."""
    films = allowed_films(db, user_id, film_filter)
    quiz = questions.build_quiz(db, user_id, count=0, categories=categories, difficulty=difficulty,
                                category_difficulty=category_difficulty, films=films)
    return {"questions": quiz["available"], "films": None if films is None else len(films)}


def start(db: Database, user_id: int, *, count: int, categories: list[str] | None = None,
          difficulty: str | None = None, category_difficulty: dict[str, str] | None = None,
          types: list[str] | None = None, film_filter: FilmFilter | None = None, bonuses: bool = True,
          seed: int | None = None, scoring: ScoringConfig = DEFAULT_SCORING) -> dict:
    film_filter = film_filter or FilmFilter()
    films = allowed_films(db, user_id, film_filter)
    quiz = questions.build_quiz(db, user_id, count=count, categories=categories, difficulty=difficulty,
                                category_difficulty=category_difficulty, types=types, seed=seed, films=films)
    if not quiz["questions"]:
        raise GameError("No questions match those choices. Try more categories, films or another difficulty.")
    config = {"count": count, "categories": categories, "difficulty": difficulty,
              "category_difficulty": category_difficulty, "types": types, "bonuses": bonuses,
              "films": film_filter.__dict__, "off_level": quiz["off_level"]}
    with db.transaction() as tx:
        # A player has one game in progress at a time: starting another abandons the old one.
        tx.execute("""UPDATE games SET status = 'abandoned', finished_at = now()
                      WHERE user_id = ? AND status = 'active' AND mode = 'solo'""",
                   [user_id])
        game_id = tx.execute(
            """INSERT INTO games (user_id, config, scoring, question_count, max_points)
               VALUES (?, ?, ?, ?, ?) RETURNING id""",
            [user_id, json.dumps(config), json.dumps(scoring.as_dict()), len(quiz["questions"]), quiz["max_points"]],
        ).fetchone()[0]
        values = [(game_id, i, q["id"], q["difficulty"], q["points"]) for i, q in enumerate(quiz["questions"])]
        tx.execute("INSERT INTO game_questions VALUES " + ", ".join(["(?, ?, ?, ?, ?)"] * len(values)),
                   [v for row in values for v in row])
    return view(db, game_id)


def _game(db: Database, game_id: int) -> dict:
    g = row_as_dict(db.cursor().execute("SELECT * FROM games WHERE id = ?", [game_id]))
    if g is None:
        raise GameNotFound(game_id)
    g["config"], g["scoring"] = json.loads(g["config"]), json.loads(g["scoring"])
    return g


def _answers(db: Database, game_id: int) -> list[dict]:
    return rows_as_dicts(db.cursor().execute(
        """SELECT ga.position, ga.attempt_id, ga.response_ms, ga.streak, ga.total_points,
                  a.is_correct, a.credit, a.hints_used, a.points AS base_points, a.response
           FROM game_answers ga JOIN question_attempts a ON a.id = ga.attempt_id
           WHERE ga.game_id = ? ORDER BY ga.position""", [game_id]))


def _events(db: Database, game_id: int) -> dict[int, dict[str, int]]:
    out: dict[int, dict[str, int]] = {}
    for pos, kind, pts in db.cursor().execute(
            "SELECT position, kind, points FROM scoring_events WHERE game_id = ? ORDER BY id", [game_id]).fetchall():
        out.setdefault(pos, {})[kind] = pts
    return out


def view(db: Database, game_id: int) -> dict:
    """The game as the player sees it: its questions (never the answers to unanswered ones) and progress."""
    g = _game(db, game_id)
    rows = db.cursor().execute(
        "SELECT position, question_id, difficulty FROM game_questions WHERE game_id = ? ORDER BY position",
        [game_id]).fetchall()
    answered = {a["position"]: a for a in _answers(db, game_id)}
    events = _events(db, game_id)
    qs = []
    for pos, qid, level in rows:
        public = questions.public_view(questions._load(db, qid), level)
        if pos in answered:
            a = answered[pos]
            public["result"] = {"correct": a["is_correct"], "credit": a["credit"], "points": a["total_points"],
                                "breakdown": events.get(pos, {})}
        qs.append(public)
    return {
        "id": g["id"], "status": g["status"], "config": g["config"], "scoring": g["scoring"],
        "started_at": g["started_at"], "finished_at": g["finished_at"],
        "questions": qs, "position": len(answered), "max_points": g["max_points"],
        "score": sum(a["total_points"] for a in answered.values()),
        "streak": _current_streak(list(answered.values())),
    }


def _current_streak(answers: list[dict]) -> int:
    streak = 0
    for a in sorted(answers, key=lambda a: a["position"]):
        streak = streak + 1 if a["is_correct"] else 0
    return streak


def answer(db: Database, game_id: int, user_id: int, position: int, response: dict, hints_used: int = 0,
           response_ms: int | None = None) -> dict:
    """Answer the game's next question. Returns the reveal plus this answer's score breakdown."""
    g = _game(db, game_id)
    if g["user_id"] != user_id:
        raise GameError("This game belongs to another player")
    if g["status"] != "active":
        raise GameError("This game is over")
    done = _answers(db, game_id)
    if position != len(done):
        raise GameError(f"Answer question {len(done) + 1} next")
    qid, level = db.cursor().execute(
        "SELECT question_id, difficulty FROM game_questions WHERE game_id = ? AND position = ?",
        [game_id, position]).fetchone()
    result = questions.answer(db, qid, user_id, response, hints_used, level=level)
    streak = _current_streak(done)
    scoring = ScoringConfig(**g["scoring"])
    parts = breakdown(level, result["credit"], result["correct"], result["hints_used"], response_ms=response_ms,
                      streak=streak, bonuses=g["config"].get("bonuses", True), config=scoring)
    total = sum(parts.values())
    last = position == g["question_count"] - 1
    with db.transaction() as tx:
        tx.execute("INSERT INTO game_answers VALUES (?, ?, ?, ?, ?, ?)",
                   [game_id, position, result["attempt_id"], response_ms, streak, total])
        tx.execute("INSERT INTO scoring_events (game_id, position, user_id, kind, points) VALUES "
                   + ", ".join(["(?, ?, ?, ?, ?)"] * len(parts)),
                   [v for kind, pts in parts.items() for v in (game_id, position, user_id, kind, pts)])
        if last:
            tx.execute("UPDATE games SET status = 'finished', finished_at = now() WHERE id = ?", [game_id])
    return {**result, "breakdown": parts, "total_points": total, "streak": streak + 1 if result["correct"] else 0,
            "position": position, "finished": last}


def abandon(db: Database, game_id: int, user_id: int) -> None:
    g = _game(db, game_id)
    if g["user_id"] != user_id:
        raise GameError("This game belongs to another player")
    if g["status"] == "active":
        db.cursor().execute("UPDATE games SET status = 'abandoned', finished_at = now() WHERE id = ?", [game_id])


def active(db: Database, user_id: int) -> dict | None:
    row = db.cursor().execute(
        "SELECT id FROM games WHERE user_id = ? AND status = 'active' AND mode = 'solo' ORDER BY id DESC LIMIT 1", [user_id]).fetchone()
    return view(db, row[0]) if row else None


_TOTALS = """
    SELECT g.id, g.user_id, g.mode, g.status, g.question_count, g.max_points, g.started_at, g.finished_at, g.config,
           COALESCE(sum(ga.total_points), 0) AS score,
           count(ga.position) AS answered,
           COALESCE(sum(CASE WHEN a.is_correct THEN 1 ELSE 0 END), 0) AS correct,
           COALESCE(avg(a.credit), 0) AS accuracy,
           avg(ga.response_ms) AS avg_response_ms
    FROM games g LEFT JOIN game_answers ga ON ga.game_id = g.id
    LEFT JOIN question_attempts a ON a.id = ga.attempt_id
"""


def history(db: Database, user_id: int, limit: int = 50) -> list[dict]:
    """The player's finished games, newest first."""
    rows = rows_as_dicts(db.cursor().execute(
        _TOTALS + " WHERE g.user_id = ? AND g.status = 'finished' GROUP BY ALL ORDER BY g.id DESC LIMIT ?",
        [user_id, limit]))
    for r in rows:
        r["config"] = json.loads(r["config"])
    return rows


def summary(db: Database, game_id: int) -> dict:
    """The results screen: every question with its answer and score, the score's components, and how
    the game compares with the player's other finished games."""
    g = _game(db, game_id)
    totals = row_as_dict(db.cursor().execute(_TOTALS + " WHERE g.id = ? GROUP BY ALL", [game_id]))
    events = _events(db, game_id)
    by_kind: dict[str, int] = {}
    for parts in events.values():
        for k, v in parts.items():
            by_kind[k] = by_kind.get(k, 0) + v
    answers = {a["position"]: a for a in _answers(db, game_id)}
    items = []
    for pos, qid, level in db.cursor().execute(
            "SELECT position, question_id, difficulty FROM game_questions WHERE game_id = ? ORDER BY position",
            [game_id]).fetchall():
        q = questions._load(db, qid)
        item = {**questions.public_view(q, level), "position": pos}
        if pos in answers:
            a = answers[pos]
            item.update(questions.reveal(db, q))
            item.update({"answered": True, "correct": a["is_correct"], "credit": a["credit"],
                         "hints_used": a["hints_used"], "response": json.loads(a["response"]),
                         "response_ms": a["response_ms"], "points": a["total_points"], "breakdown": events.get(pos, {})})
        else:
            item["answered"] = False
        items.append(item)
    categories: dict[str, dict] = {}
    for it in items:
        if it["answered"]:
            c = categories.setdefault(it["category"], {"category": it["category"], "label": it["category_label"],
                                                       "answered": 0, "correct": 0})
            c["answered"] += 1
            c["correct"] += 1 if it["correct"] else 0

    others = rows_as_dicts(db.cursor().execute(
        _TOTALS + " WHERE g.user_id = ? AND g.status = 'finished' AND g.id <> ? AND g.mode = ? GROUP BY ALL ORDER BY g.id",
        [g["user_id"], game_id, g["mode"]]))
    comparison = None
    if others:
        scores = [o["score"] for o in others]
        accuracies = [o["accuracy"] for o in others]
        earlier = [o for o in others if o["id"] < game_id]
        comparison = {
            "games": len(others),
            "best_score": max(scores),
            "average_score": round(sum(scores) / len(scores)),
            "average_accuracy": sum(accuracies) / len(accuracies),
            "rank": 1 + sum(1 for s in scores if s > totals["score"]),
            "personal_best": totals["score"] > max(scores),
            "previous": {k: earlier[-1][k] for k in ("id", "score", "accuracy")} if earlier else None,
            # Fairer for comparing: the same number of questions.
            "same_length_best": max((o["score"] for o in others if o["question_count"] == g["question_count"]),
                                    default=None),
        }
    return {
        "game": {k: totals[k] for k in ("id", "mode", "status", "question_count", "max_points", "started_at", "finished_at",
                                        "score", "answered", "correct", "accuracy", "avg_response_ms")},
        "config": g["config"], "scoring": g["scoring"], "by_kind": by_kind,
        "categories": sorted(categories.values(), key=lambda c: -c["answered"]),
        "questions": items, "comparison": comparison,
    }
