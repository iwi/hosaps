import json

import pytest

from app.games import service as games
from app.metadata.models import Fact
from app.metadata.service import persist_wikidata_facts
from app.questions.engine import generate
from app.questions.scoring import breakdown, speed_share
from app.stats import service as stats
from tests.quiz_fixtures import build


def right_answer(db, question_id):
    """A correct response for any question type, read from the stored answer."""
    qtype, answer = db.cursor().execute("SELECT question_type, answer FROM questions WHERE id = ?", [question_id]).fetchone()
    a = json.loads(answer)
    if qtype in ("multiple_choice", "image", "true_false", "odd_one_out"):
        return {"option": a["option"]}
    if qtype == "free_text":
        return {"text": a["accepted"][0]}
    if qtype == "ordering":
        return {"order": a["order"]}
    if qtype == "matching":
        return {"pairs": a["pairs"]}
    if qtype == "closest":
        return {"value": a["value"]}
    raise AssertionError(qtype)


def wrong_answer(db, question_id):
    qtype, payload, answer = db.cursor().execute(
        "SELECT question_type, payload, answer FROM questions WHERE id = ?", [question_id]).fetchone()
    p, a = json.loads(payload), json.loads(answer)
    if "option" in a:
        return {"option": next(o["id"] for o in p["options"] if o["id"] != a["option"])}
    if qtype == "free_text":
        return {"text": "definitely not this"}
    return right_answer(db, question_id) | ({"order": list(reversed(a["order"]))} if qtype == "ordering" else {})


def test_scoring_breakdown():
    assert speed_share(2_000) == 0.25 and speed_share(30_000) == 0 and 0 < speed_share(17_500) < 0.25
    parts = breakdown("hard", 1.0, True, 0, response_ms=3_000, streak=2)
    assert parts == {"base": 300, "speed": 75, "streak": 60, "no_hint": 30}
    parts = breakdown("hard", 1.0, True, 1, response_ms=60_000, streak=9)
    assert parts == {"base": 300, "hint_penalty": -75, "streak": 150}  # streak bonus is capped at 50%
    assert breakdown("hard", 0.0, False, 0, response_ms=1_000, streak=3) == {"base": 0}  # wrong: no bonuses
    assert breakdown("easy", 1.0, True, 0, response_ms=1_000, bonuses=False) == {"base": 100}


def test_solo_game_flow(db, user_id):
    build(db, user_id)
    generate(db)
    game = games.start(db, user_id, count=4, categories=["cast_crew"], seed=1)
    assert game["status"] == "active" and len(game["questions"]) == 4 and game["position"] == 0
    assert all("answer" not in q for q in game["questions"])
    assert games.active(db, user_id)["id"] == game["id"]

    qids = [r[0] for r in db.cursor().execute(
        "SELECT question_id FROM game_questions WHERE game_id = ? ORDER BY position", [game["id"]]).fetchall()]
    with pytest.raises(games.GameError):
        games.answer(db, game["id"], user_id, 1, right_answer(db, qids[1]))  # out of order

    first = games.answer(db, game["id"], user_id, 0, right_answer(db, qids[0]), response_ms=2_000)
    assert first["correct"] and first["streak"] == 1 and "speed" in first["breakdown"] and "streak" not in first["breakdown"]
    second = games.answer(db, game["id"], user_id, 1, right_answer(db, qids[1]), response_ms=2_000)
    assert second["breakdown"]["streak"] > 0  # one correct answer before it
    third = games.answer(db, game["id"], user_id, 2, wrong_answer(db, qids[2]))
    assert not third["correct"] and third["streak"] == 0 and third["total_points"] == 0
    last = games.answer(db, game["id"], user_id, 3, right_answer(db, qids[3]), hints_used=1, response_ms=40_000)
    assert last["finished"] and last["breakdown"]["hint_penalty"] < 0 and "no_hint" not in last["breakdown"]
    with pytest.raises(games.GameError):
        games.answer(db, game["id"], user_id, 3, right_answer(db, qids[3]))  # game over

    # Every component is stored, and they add up to the game's score.
    events = db.cursor().execute("SELECT sum(points) FROM scoring_events WHERE game_id = ?", [game["id"]]).fetchone()[0]
    s = games.summary(db, game["id"])
    assert s["game"]["status"] == "finished" and s["game"]["correct"] == 3 and s["game"]["score"] == events
    assert sum(s["by_kind"].values()) == events and s["comparison"] is None
    assert s["questions"][2]["correct"] is False and s["questions"][2]["explanation"] and s["questions"][0]["sources"]

    # A second game is compared with the first.
    g2 = games.start(db, user_id, count=2, categories=["cast_crew"], seed=2)
    for pos in range(2):
        qid = db.cursor().execute("SELECT question_id FROM game_questions WHERE game_id = ? AND position = ?",
                                  [g2["id"], pos]).fetchone()[0]
        games.answer(db, g2["id"], user_id, pos, wrong_answer(db, qid))
    cmp = games.summary(db, g2["id"])["comparison"]
    assert cmp["games"] == 1 and cmp["rank"] == 2 and not cmp["personal_best"] and cmp["previous"]["id"] == game["id"]
    assert [g["id"] for g in games.history(db, user_id)] == [g2["id"], game["id"]]


def test_starting_a_game_abandons_the_unfinished_one(db, user_id):
    build(db, user_id)
    generate(db)
    first = games.start(db, user_id, count=3, seed=1)
    second = games.start(db, user_id, count=3, seed=2)
    status = dict(db.cursor().execute("SELECT id, status FROM games").fetchall())
    assert status == {first["id"]: "abandoned", second["id"]: "active"}
    games.abandon(db, second["id"], user_id)
    assert games.active(db, user_id) is None


def test_film_filters(db, user_id):
    ids = build(db, user_id)
    persist_wikidata_facts(db, ids["Persona"], [Fact("genre", value_text="Drama")])
    generate(db)
    db.cursor().execute("INSERT INTO film_ratings (user_id, film_id, rating) VALUES (?, ?, 5), (?, ?, 2)",
                        [user_id, ids["Stalker"], user_id, ids["Ran"]])

    def films_in(game):
        return {r[0] for r in db.cursor().execute(
            """SELECT qf.film_id FROM game_questions gq JOIN question_films qf ON qf.question_id = gq.question_id
               WHERE gq.game_id = ?""", [game["id"]]).fetchall()}

    seventies = games.start(db, user_id, count=10, film_filter=games.FilmFilter(year_from=1970, year_to=1979))
    assert films_in(seventies) <= {ids["Stalker"], ids["Solaris"], ids["Mirror"], ids["Chinatown"]}
    rated = games.allowed_films(db, user_id, games.FilmFilter(rating_min=4))
    assert rated == {ids["Stalker"]}
    assert games.allowed_films(db, user_id, games.FilmFilter(genres=["Drama"])) == {ids["Persona"]}
    picked = games.start(db, user_id, count=5, film_filter=games.FilmFilter(film_ids=[ids["Vertigo"]]))
    assert films_in(picked) == {ids["Vertigo"]}
    assert games.preview(db, user_id, categories=None, difficulty=None, category_difficulty=None,
                         film_filter=games.FilmFilter(film_ids=[ids["Vertigo"]]))["films"] == 1
    with pytest.raises(games.GameError):
        games.start(db, user_id, count=5, film_filter=games.FilmFilter(year_from=2090))
    opts = games.filter_options(db, user_id)
    assert opts["year_min"] == 1958 and opts["year_max"] == 1985 and opts["genres"][0]["name"] == "Drama"


def test_stats_and_history(db, user_id):
    build(db, user_id)
    generate(db)
    game = games.start(db, user_id, count=6, seed=3)
    for pos in range(6):
        qid = db.cursor().execute("SELECT question_id FROM game_questions WHERE game_id = ? AND position = ?",
                                  [game["id"], pos]).fetchone()[0]
        response = right_answer(db, qid) if pos % 3 else wrong_answer(db, qid)
        games.answer(db, game["id"], user_id, pos, response, response_ms=4_000 + pos * 1000)

    s = stats.overview(db, user_id)
    assert s["answered"] == 6 and s["games"]["played"] == 1 and s["avg_response_ms"] == 6_500
    assert sum(c["answered"] for c in s["by_category"]) == 6 and s["over_time"][0]["id"] == game["id"]
    assert s["films_asked_about"] >= 1 and s["by_decade"]

    h = stats.history(db, user_id)
    assert h["total"] == 6 and h["items"][0]["game_id"] == game["id"] and h["items"][0]["correct_text"]
    wrong = stats.history(db, user_id, result="wrong")
    assert wrong["total"] == sum(1 for i in h["items"] if not i["is_correct"])
    detail = stats.attempt(db, user_id, h["items"][0]["attempt_id"])
    assert detail["explanation"] and detail["response"] and detail["prompt"]
    assert stats.attempt(db, user_id + 999, h["items"][0]["attempt_id"]) is None


def test_game_api(client):
    user = client.post("/api/users", json={"display_name": "Ana"}).json()
    assert client.post(f"/api/users/{user['id']}/games", json={"count": 5}).status_code == 409  # no questions yet
    assert client.get(f"/api/users/{user['id']}/games/active").json() is None
    assert client.get(f"/api/users/{user['id']}/stats").json()["answered"] == 0
    assert client.get(f"/api/users/{user['id']}/history").json() == {"total": 0, "items": []}
    assert client.post(f"/api/users/{user['id']}/games", json={"categories": ["nope"]}).status_code == 422
