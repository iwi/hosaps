"""Multiplayer rooms: creating and joining them, the films everyone has watched, and the
database side of a room's game. The live game itself (timers, connections) is in `engine`.

Room codes are short and easy to read out; anyone who knows one can join with a profile.
Each player gets a secret token on joining, which the browser keeps and presents to
reconnect; only its hash is stored.
"""

from __future__ import annotations

import hashlib
import json
import random
import secrets
from collections import Counter

from app.db import Database, row_as_dict, rows_as_dicts
from app.questions import selection
from app.questions import service as questions
from app.questions.models import CATEGORIES, DIFFICULTIES
from app.questions.scoring import DEFAULT_SCORING

MODES = ("competitive", "cooperative", "head_to_head")
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
CODE_LENGTH = 5
MAX_PLAYERS = 8
MIN_SHARED_QUESTIONS = 5


class RoomError(ValueError):
    """A request that doesn't fit the room's state."""


class RoomNotFound(LookupError):
    pass


class BadToken(PermissionError):
    pass


def default_config(mode: str) -> dict:
    return {
        "categories": None,
        "difficulty": None,
        "count": 10,
        "time_limit": 20 if mode == "head_to_head" else 30,   # seconds per question
        "reveal_seconds": 8,                                    # how long the answer stays up
        "bonuses": True,                                        # speed, streak and no-hint bonuses
        "steal": False,                                         # competitive: take points from wrong answers
        "sudden_death": False,                                  # competitive: one miss and you're out
        "lives": 3,                                             # cooperative
    }


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _new_code(db: Database) -> str:
    cur = db.cursor()
    for _ in range(50):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if not cur.execute("SELECT 1 FROM multiplayer_rooms WHERE code = ?", [code]).fetchone():
            return code
    raise RoomError("Couldn't find a free room code")


def normalise_code(code: str) -> str:
    return "".join(code.split()).upper()


def room(db: Database, code: str) -> dict:
    r = row_as_dict(db.cursor().execute("SELECT * FROM multiplayer_rooms WHERE code = ?", [normalise_code(code)]))
    if r is None:
        raise RoomNotFound(code)
    r["config"] = json.loads(r["config"])
    return r


def players(db: Database, room_id: int) -> list[dict]:
    return rows_as_dicts(db.cursor().execute(
        """SELECT rp.user_id, u.display_name, rp.joined_at, rp.left_at, rp.game_id, rp.final_score, rp.final_rank,
                  rp.eliminated_at
           FROM room_players rp JOIN users u ON u.id = rp.user_id
           WHERE rp.room_id = ? ORDER BY rp.joined_at""", [room_id]))


def log(db: Database, room_id: int, kind: str, user_id: int | None = None, detail: dict | None = None) -> None:
    with db.transaction() as tx:
        tx.execute("INSERT INTO room_events (room_id, user_id, kind, detail) VALUES (?, ?, ?, ?)",
                   [room_id, user_id, kind, json.dumps(detail) if detail else None])


def create(db: Database, host_user_id: int, mode: str) -> tuple[dict, str]:
    """A new room in the lobby, with the host as its first player. Returns the room and the host's token."""
    if mode not in MODES:
        raise RoomError(f"Unknown mode: {mode}")
    code = _new_code(db)
    token = secrets.token_urlsafe(24)
    with db.transaction() as tx:
        room_id = tx.execute(
            "INSERT INTO multiplayer_rooms (code, host_user_id, mode, config) VALUES (?, ?, ?, ?) RETURNING id",
            [code, host_user_id, mode, json.dumps(default_config(mode))]).fetchone()[0]
        tx.execute("INSERT INTO room_players (room_id, user_id, token_hash) VALUES (?, ?, ?)",
                   [room_id, host_user_id, hash_token(token)])
    log(db, room_id, "created", host_user_id, {"mode": mode})
    return room(db, code), token


def join(db: Database, code: str, user_id: int) -> tuple[dict, str]:
    """Join a room in the lobby (or rejoin one you are in, which issues a fresh token)."""
    r = room(db, code)
    current = {p["user_id"]: p for p in players(db, r["id"])}
    me = current.get(user_id)
    rejoining = me is not None and me["left_at"] is None
    if not rejoining:
        if r["status"] != "lobby":
            raise RoomError("This game has already started" if r["status"] == "playing" else "This room is closed")
        active = [p for p in current.values() if p["left_at"] is None]
        limit = 2 if r["mode"] == "head_to_head" else MAX_PLAYERS
        if len(active) >= limit:
            raise RoomError(f"This room is full ({limit} players)")
    token = secrets.token_urlsafe(24)
    with db.transaction() as tx:
        if me is None:
            tx.execute("INSERT INTO room_players (room_id, user_id, token_hash) VALUES (?, ?, ?)",
                       [r["id"], user_id, hash_token(token)])
        else:
            tx.execute("UPDATE room_players SET token_hash = ?, left_at = NULL WHERE room_id = ? AND user_id = ?",
                       [hash_token(token), r["id"], user_id])
    if not rejoining:
        log(db, r["id"], "joined", user_id)
    return r, token


def authenticate(db: Database, code: str, token: str | None) -> tuple[dict, int]:
    """The room and the player a token belongs to."""
    r = room(db, code)
    if not token:
        raise BadToken("Join the room first")
    row = db.cursor().execute(
        "SELECT user_id FROM room_players WHERE room_id = ? AND token_hash = ? AND left_at IS NULL",
        [r["id"], hash_token(token)]).fetchone()
    if row is None:
        raise BadToken("This browser isn't in that room. Join it with the room code.")
    return r, row[0]


def set_status(db: Database, room_id: int, status: str, **fields) -> None:
    sets = ["status = ?"] + [f"{k} = ?" for k in fields]
    if status == "playing":
        sets.append("started_at = now()")
    if status in ("finished", "abandoned"):
        sets.append("finished_at = now()")
    with db.transaction() as tx:
        tx.execute(f"UPDATE multiplayer_rooms SET {', '.join(sets)} WHERE id = ?", [status, *fields.values(), room_id])


def save_config(db: Database, room_id: int, mode: str, config: dict) -> None:
    with db.transaction() as tx:
        tx.execute("UPDATE multiplayer_rooms SET mode = ?, config = ? WHERE id = ?", [mode, json.dumps(config), room_id])


def remove_player(db: Database, room_id: int, user_id: int) -> None:
    with db.transaction() as tx:
        tx.execute("UPDATE room_players SET left_at = now() WHERE room_id = ? AND user_id = ?", [room_id, user_id])


def set_host(db: Database, room_id: int, user_id: int) -> None:
    with db.transaction() as tx:
        tx.execute("UPDATE multiplayer_rooms SET host_user_id = ? WHERE id = ?", [user_id, room_id])


def abandon_unfinished(db: Database) -> int:
    """At startup: rooms that were playing when the server stopped can't be resumed (their timers
    lived in memory), so they and their games are closed. Lobbies are kept."""
    cur = db.cursor()
    ids = [r[0] for r in cur.execute("SELECT id FROM multiplayer_rooms WHERE status = 'playing'").fetchall()]
    if ids:
        with db.transaction() as tx:
            marks = ", ".join("?" * len(ids))
            tx.execute(f"""UPDATE games SET status = 'abandoned', finished_at = now()
                           WHERE status = 'active' AND id IN (SELECT game_id FROM room_players WHERE room_id IN ({marks}))""",
                       ids)
            tx.execute(f"""UPDATE multiplayer_rooms SET status = 'abandoned', finished_at = now(), end_reason = 'server_restart'
                           WHERE id IN ({marks})""", ids)
    return len(ids)


# --- the shared film universe ---------------------------------------------------------

def shared_films(db: Database, user_ids: list[int]) -> set[int]:
    """Films every one of these players has watched (and that are matched to a real film)."""
    if not user_ids:
        return set()
    rows = db.cursor().execute(
        f"""SELECT w.film_id FROM watched_films w JOIN films f ON f.id = w.film_id
            WHERE w.user_id IN ({', '.join('?' * len(user_ids))}) AND f.match_status IN ('matched', 'manual')
            GROUP BY w.film_id HAVING count(DISTINCT w.user_id) = ?""", [*user_ids, len(user_ids)]).fetchall()
    return {r[0] for r in rows}


def _film_list(films: set[int]) -> tuple[str, list[int]]:
    ids = sorted(films) or [-1]
    return ", ".join("?" * len(ids)), ids


def universe(db: Database, user_ids: list[int]) -> dict:
    """The pre-game overview: what the players have watched in common."""
    cur = db.cursor()
    films = shared_films(db, user_ids)
    marks, ids = _film_list(films)
    totals = {uid: n for uid, n in cur.execute(
        f"""SELECT w.user_id, count(*) FROM watched_films w JOIN films f ON f.id = w.film_id
            WHERE w.user_id IN ({', '.join('?' * len(user_ids))}) AND f.match_status IN ('matched', 'manual')
            GROUP BY 1""", user_ids).fetchall()}
    names = dict(cur.execute(f"SELECT id, display_name FROM users WHERE id IN ({', '.join('?' * len(user_ids))})",
                             user_ids).fetchall())
    available = len(candidates(db, user_ids, None, films)) if len(user_ids) else 0

    def people(where: str, limit: int = 6) -> list[dict]:
        return rows_as_dicts(cur.execute(
            f"""SELECT p.id, p.name, p.profile_path, count(DISTINCT fc.film_id) AS films
                FROM film_credits fc JOIN people p ON p.id = fc.person_id
                WHERE fc.film_id IN ({marks}) AND {where}
                GROUP BY ALL HAVING count(DISTINCT fc.film_id) > 1 ORDER BY films DESC, p.name LIMIT ?""",
            [*ids, limit]))

    decades = rows_as_dicts(cur.execute(
        f"""SELECT (year // 10) * 10 AS decade, count(*) AS films FROM films
            WHERE id IN ({marks}) AND year IS NOT NULL GROUP BY 1 ORDER BY films DESC, decade LIMIT 6""", ids))
    genres = rows_as_dicts(cur.execute(
        f"""SELECT value_text AS name, count(DISTINCT film_id) AS films FROM film_metadata
            WHERE fact_type = 'genre' AND film_id IN ({marks}) GROUP BY 1 ORDER BY films DESC, name LIMIT 8""", ids))
    user_marks = ", ".join("?" * len(user_ids))
    ratings = rows_as_dicts(cur.execute(
        f"""SELECT f.id, f.title, f.year, f.poster_path, avg(r.rating) AS average, count(r.rating) AS ratings,
                   max(r.rating) - min(r.rating) AS spread
            FROM films f JOIN film_ratings r ON r.film_id = f.id AND r.user_id IN ({user_marks})
            WHERE f.id IN ({marks}) GROUP BY f.id, f.title, f.year, f.poster_path""", [*user_ids, *ids]))
    rated_by_all = [r for r in ratings if r["ratings"] == len(user_ids)]
    top = sorted(rated_by_all or ratings, key=lambda r: (-r["average"], -r["ratings"], r["title"]))[:6]
    for r in top + rated_by_all:
        r["average"] = round(float(r["average"]), 2)
        r["spread"] = float(r["spread"])

    connections: list[str] = []
    if len(user_ids) >= 2 and rated_by_all:
        split = max(rated_by_all, key=lambda r: (r["spread"], r["title"]))
        if split["spread"] >= 2:
            per = dict(cur.execute(
                f"SELECT user_id, rating FROM film_ratings WHERE film_id = ? AND user_id IN ({user_marks})",
                [split["id"], *user_ids]).fetchall())
            hi, lo = max(per, key=per.get), min(per, key=per.get)
            connections.append(f"You split over {split['title']} ({split['year']}): {names[hi]} gave it "
                               f"{float(per[hi]):g}★, {names[lo]} {float(per[lo]):g}★.")
        agreed = [r for r in rated_by_all if r["spread"] == 0 and r["average"] >= 4]
        if agreed:
            connections.append(f"Everyone gave {len(agreed)} shared film{'s' if len(agreed) > 1 else ''} the same "
                               f"high rating, such as {agreed[0]['title']} ({float(agreed[0]['average']):g}★).")
    liked = cur.execute(
        f"""SELECT f.title, f.year FROM watched_films w JOIN films f ON f.id = w.film_id
            WHERE w.film_id IN ({marks}) AND w.user_id IN ({user_marks}) AND w.liked
            GROUP BY f.id, f.title, f.year HAVING count(*) = ? ORDER BY f.year LIMIT 3""",
        [*ids, *user_ids, len(user_ids)]).fetchall()
    if len(user_ids) >= 2 and liked:
        connections.append("Films you all liked: " + ", ".join(f"{t} ({y})" for t, y in liked) + ".")
    if len(user_ids) >= 2 and films:
        least = min(totals, key=lambda u: totals[u])
        connections.append(f"The shared films are {round(100 * len(films) / max(totals[least], 1))}% of "
                           f"{names[least]}'s watched films, the smallest collection here.")
    oldest = cur.execute(f"SELECT title, year FROM films WHERE id IN ({marks}) AND year IS NOT NULL ORDER BY year LIMIT 1",
                         ids).fetchone()
    if oldest:
        connections.append(f"The oldest film you've all seen is {oldest[0]} ({oldest[1]}).")

    return {
        "players": [{"user_id": u, "display_name": names.get(u), "films": totals.get(u, 0)} for u in user_ids],
        "shared_films": len(films),
        "available_questions": available,
        "enough": available >= MIN_SHARED_QUESTIONS,
        "directors": people("fc.job = 'Director'"),
        "actors": people("fc.credit_type = 'cast' AND fc.billing_order < 8"),
        "decades": decades,
        "genres": genres,
        "top_rated": top,
        "connections": connections,
    }


# --- choosing a room's questions --------------------------------------------------------

def candidates(db: Database, user_ids: list[int], categories: list[str] | None, films: set[int]) -> list:
    """Playable questions about the shared films only. In a room everyone plays the question at its
    own difficulty (no personal adjustment), and questions any of the players has seen come last."""
    if not user_ids or not films:
        return []
    cands = [c for c in selection.candidates(db, user_ids[0], categories, None) if set(c.films) <= films]
    seen = dict(db.cursor().execute(
        f"""SELECT question_id, count(*) FROM question_attempts WHERE user_id IN ({', '.join('?' * len(user_ids))})
            GROUP BY 1""", user_ids).fetchall())
    for c in cands:
        c.level = c.base
        c.seen = seen.get(c.id, 0)
    return cands


def stage_levels(count: int) -> list[str]:
    """Cooperative progression: the difficulty of each question climbs from easy to expert."""
    return [DIFFICULTIES[min(len(DIFFICULTIES) - 1, i * len(DIFFICULTIES) // max(count, 1))] for i in range(count)]


def build_quiz(db: Database, user_ids: list[int], mode: str, config: dict, seed: int | None = None) -> dict:
    films = shared_films(db, user_ids)
    cands = candidates(db, user_ids, config.get("categories"), films)
    rng = random.Random(seed)
    count = config["count"]
    cats = config.get("categories") or sorted({c.category for c in cands})
    if mode == "cooperative" and not config.get("difficulty"):
        chosen: list = []
        levels = stage_levels(count)
        for level, n in Counter(levels).items():
            pool = [c for c in cands if c not in chosen]
            chosen += selection.pick(pool, n, {cat: level for cat in cats}, rng)
        order = {d: i for i, d in enumerate(DIFFICULTIES)}
        chosen.sort(key=lambda c: order[c.level])
    else:
        chosen = selection.pick(cands, count, {cat: config.get("difficulty") for cat in cats}, rng)
        if mode != "cooperative":
            rng.shuffle(chosen)
    qs = [questions.public_view(questions._load(db, c.id), c.level) for c in chosen]
    return {"questions": qs, "shared_films": len(films), "available": len(cands)}


def validate_config(mode: str, config: dict) -> dict:
    """Merge a host's changes into a full config, checking each value."""
    out = default_config(mode) | {k: v for k, v in config.items() if k in default_config(mode)}
    cats = out["categories"]
    if cats is not None:
        if not isinstance(cats, list) or not cats or set(cats) - set(CATEGORIES):
            raise RoomError("Choose at least one known category")
    if out["difficulty"] not in (None, *DIFFICULTIES):
        raise RoomError("Unknown difficulty")
    ranges = {"count": (3, 30), "time_limit": (10, 90), "reveal_seconds": (3, 30), "lives": (1, 9)}
    for key, (lo, hi) in ranges.items():
        if not isinstance(out[key], int) or not lo <= out[key] <= hi:
            raise RoomError(f"{key.replace('_', ' ').capitalize()} must be between {lo} and {hi}")
    for key in ("bonuses", "steal", "sudden_death"):
        out[key] = bool(out[key])
    if mode != "competitive":
        out["steal"] = out["sudden_death"] = False
    return out


# --- recording a room's game ---------------------------------------------------------------

def start_games(db: Database, room_id: int, mode: str, config: dict, user_ids: list[int], quiz: dict,
                shared: int) -> dict[int, int]:
    """One `games` row per player, all with the same questions. Returns user_id -> game_id."""
    qs = quiz["questions"]
    max_points = sum(q["points"] for q in qs)
    game_config = {**config, "room_id": room_id, "players": user_ids}
    out: dict[int, int] = {}
    with db.transaction() as tx:
        for uid in user_ids:
            game_id = tx.execute(
                """INSERT INTO games (user_id, mode, config, scoring, question_count, max_points)
                   VALUES (?, ?, ?, ?, ?, ?) RETURNING id""",
                [uid, mode, json.dumps(game_config), json.dumps(DEFAULT_SCORING.as_dict()), len(qs), max_points],
            ).fetchone()[0]
            values = [(game_id, i, q["id"], q["difficulty"], q["points"]) for i, q in enumerate(qs)]
            tx.execute("INSERT INTO game_questions VALUES " + ", ".join(["(?, ?, ?, ?, ?)"] * len(values)),
                       [v for row in values for v in row])
            tx.execute("UPDATE room_players SET game_id = ? WHERE room_id = ? AND user_id = ?", [game_id, room_id, uid])
            out[uid] = game_id
        tx.execute("""UPDATE multiplayer_rooms SET status = 'playing', started_at = now(), shared_films = ?,
                      lives_left = ? WHERE id = ?""",
                   [shared, config["lives"] if mode == "cooperative" else None, room_id])
    return out


def record_answer(db: Database, game_id: int, user_id: int, position: int, attempt_id: int, response_ms: int,
                  streak: int, parts: dict[str, int]) -> None:
    with db.transaction() as tx:
        tx.execute("INSERT INTO game_answers VALUES (?, ?, ?, ?, ?, ?)",
                   [game_id, position, attempt_id, response_ms, streak, sum(parts.values())])
        tx.execute("INSERT INTO scoring_events (game_id, position, user_id, kind, points) VALUES "
                   + ", ".join(["(?, ?, ?, ?, ?)"] * len(parts)),
                   [v for kind, pts in parts.items() for v in (game_id, position, user_id, kind, pts)])


def add_points(db: Database, game_id: int, user_id: int, position: int, kind: str, pts: int) -> None:
    """A score change decided after the answer (a steal): stored as its own event."""
    with db.transaction() as tx:
        tx.execute("INSERT INTO scoring_events (game_id, position, user_id, kind, points) VALUES (?, ?, ?, ?, ?)",
                   [game_id, position, user_id, kind, pts])
        tx.execute("UPDATE game_answers SET total_points = total_points + ? WHERE game_id = ? AND position = ?",
                   [pts, game_id, position])


def finish(db: Database, room_id: int, status: str, reason: str, results: list[dict], team_score: int | None,
           lives_left: int | None) -> None:
    with db.transaction() as tx:
        for r in results:
            tx.execute("""UPDATE room_players SET final_score = ?, final_rank = ?, eliminated_at = ?
                          WHERE room_id = ? AND user_id = ?""",
                       [r["score"], r["rank"], r.get("eliminated_at"), room_id, r["user_id"]])
            tx.execute("UPDATE games SET status = ?, finished_at = now() WHERE id = ? AND status = 'active'",
                       ["finished" if status == "finished" else "abandoned", r["game_id"]])
        tx.execute("""UPDATE multiplayer_rooms SET status = ?, end_reason = ?, team_score = ?, lives_left = ?,
                      finished_at = now() WHERE id = ?""", [status, reason, team_score, lives_left, room_id])


def recent(db: Database, user_id: int, limit: int = 10) -> list[dict]:
    """The player's rooms, newest first: lobbies to return to and finished games."""
    rows = rows_as_dicts(db.cursor().execute(
        """SELECT r.code, r.mode, r.status, r.created_at, r.finished_at, r.end_reason, r.team_score,
                  rp.final_score, rp.final_rank, rp.game_id,
                  (SELECT count(*) FROM room_players o WHERE o.room_id = r.id AND o.left_at IS NULL) AS players
           FROM multiplayer_rooms r JOIN room_players rp ON rp.room_id = r.id AND rp.user_id = ?
           WHERE rp.left_at IS NULL OR r.status <> 'lobby'
           ORDER BY r.id DESC LIMIT ?""", [user_id, limit]))
    return rows
