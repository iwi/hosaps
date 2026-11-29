import asyncio
import json

import pytest

from app.games import service as games
from app.questions.engine import generate
from app.rooms import service as rooms
from app.rooms.engine import RoomHub
from tests.quiz_fixtures import build
from tests.test_games import right_answer, wrong_answer

SCALE = 0.02  # a 30-second question lasts 0.6s, the 8-second reveal 0.16s


def second_player(db, ids: dict[str, int], name: str = "Ben", skip: tuple[str, ...] = ()) -> int:
    uid = db.cursor().execute("INSERT INTO users (display_name) VALUES (?) RETURNING id", [name]).fetchone()[0]
    for title, fid in ids.items():
        if title not in skip:
            db.cursor().execute("INSERT INTO watched_films (user_id, film_id) VALUES (?, ?)", [uid, fid])
    return uid


@pytest.fixture
def two(db, user_id):
    ids = build(db, user_id)
    generate(db)
    ben = second_player(db, ids, skip=("Ran", "Chinatown"))
    return ids, user_id, ben


class Socket:
    def __init__(self):
        self.messages: list[dict] = []

    async def __call__(self, msg):
        self.messages.append(json.loads(json.dumps(msg, default=str)))

    @property
    def state(self) -> dict:
        return next(m["state"] for m in reversed(self.messages) if m["type"] == "state")

    @property
    def errors(self) -> list[str]:
        return [m["message"] for m in self.messages if m["type"] == "error"]


async def until(live, phase: str, timeout: float = 5.0):
    for _ in range(int(timeout / 0.005)):
        if live.phase == phase:
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"room stuck in {live.phase}, wanted {phase}")


async def open_room(db, host: int, guests: list[int], mode: str = "competitive", **config):
    room, _ = rooms.create(db, host, mode)
    for g in guests:
        rooms.join(db, room["code"], g)
    hub = RoomHub(db, time_scale=SCALE)
    live = await hub.get(room["code"])
    sockets = {}
    for uid in [host, *guests]:
        sockets[uid] = Socket()
        await live.connect(uid, sockets[uid])
    if config or mode != "competitive":
        await live.handle(host, {"type": "configure", "config": config})
    for g in guests:
        await live.handle(g, {"type": "ready"})
    return live, sockets


def answer_for(db, live, correct: bool) -> dict:
    qid = live.questions[live.position]["id"]
    if correct:
        return right_answer(db, qid)
    r = right_answer(db, qid)
    if "value" in r:
        return {"value": r["value"] + 10_000}
    if "pairs" in r:
        keys, vals = list(r["pairs"]), list(r["pairs"].values())
        return {"pairs": dict(zip(keys, vals[1:] + vals[:1]))}
    return wrong_answer(db, qid)


def test_shared_films_and_universe(db, two):
    ids, ana, ben = two
    shared = rooms.shared_films(db, [ana, ben])
    assert shared == set(ids.values()) - {ids["Ran"], ids["Chinatown"]}
    db.cursor().execute("INSERT INTO film_ratings (user_id, film_id, rating) VALUES (?, ?, 5), (?, ?, 1)",
                        [ana, ids["Stalker"], ben, ids["Stalker"]])
    u = rooms.universe(db, [ana, ben])
    assert u["shared_films"] == len(shared) and u["enough"] and u["available_questions"] > 20
    assert u["decades"] and u["top_rated"][0]["title"] == "Stalker"
    assert any("split over Stalker" in c for c in u["connections"])
    # Questions only ever use films everyone has seen.
    cands = rooms.candidates(db, [ana, ben], None, shared)
    assert cands and all(set(c.films) <= shared for c in cands)
    assert all(c.level == c.base for c in cands)


def test_join_rules_and_tokens(db, two):
    ids, ana, ben = two
    cara = second_player(db, ids, "Cara")
    room, host_token = rooms.create(db, ana, "head_to_head")
    _, ben_token = rooms.join(db, room["code"], ben)
    with pytest.raises(rooms.RoomError, match="full"):
        rooms.join(db, room["code"].lower(), cara)
    assert rooms.authenticate(db, room["code"], ben_token)[1] == ben
    _, fresh = rooms.join(db, room["code"], ben)  # rejoining replaces the token
    with pytest.raises(rooms.BadToken):
        rooms.authenticate(db, room["code"], ben_token)
    assert rooms.authenticate(db, room["code"], fresh)[1] == ben
    with pytest.raises(rooms.BadToken):
        rooms.authenticate(db, room["code"], None)
    with pytest.raises(rooms.RoomNotFound):
        rooms.room(db, "NOPE1")
    with pytest.raises(rooms.RoomError):
        rooms.validate_config("competitive", {"count": 500})
    assert rooms.validate_config("cooperative", {"steal": True})["steal"] is False
    assert rooms.stage_levels(8) == ["easy", "easy", "medium", "medium", "hard", "hard", "expert", "expert"]


def test_competitive_game(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], count=3)
        await live.handle(ben, {"type": "start"})
        assert s[ben].errors[-1] == "Only the host can do that"
        await live.handle(ana, {"type": "start", "seed": 1})
        assert live.phase == "countdown" and len(live.questions) == 3
        shared = rooms.shared_films(db, [ana, ben])
        assert all(set(questions_films(db, q["id"])) <= shared for q in live.questions)
        await until(live, "question")
        assert "answer" not in json.dumps(s[ana].state["question"]).lower().replace("answered", "")
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        assert live.phase == "question" and s[ben].state["players"][0]["answered"]
        # Ana's points stay hidden until the answer is shown, or Ben would know she was right.
        assert s[ben].state["players"][0]["score"] == 0 and live.players[ana].score > 0
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        assert s[ana].errors[-1] == "You've already answered"
        await live.handle(ben, {"type": "answer", "position": 0, "response": answer_for(db, live, False)})
        assert live.phase == "reveal"  # everyone answered: no waiting for the timer
        reveal = s[ben].state["reveal"]
        assert [r["correct"] for r in reveal["results"]] == [True, False] and reveal["explanation"]
        assert "speed" in reveal["results"][0]["breakdown"]  # timed by the server
        await live.handle(ana, {"type": "next"})  # the host skips ahead
        assert live.phase == "question" and live.position == 1
        # Nobody answers question 2: the timer closes it and the game moves on by itself.
        await until(live, "reveal")
        assert s[ana].state["reveal"]["missed"] == ["Ana", "Ben"]
        await until(live, "question")
        await live.handle(ben, {"type": "answer", "position": 2, "response": answer_for(db, live, True)})
        await live.handle(ana, {"type": "answer", "position": 2, "response": answer_for(db, live, False)})
        await until(live, "finished")
        return live, s

    live, s = asyncio.run(play())
    fin = s[ana].state["finished"]
    assert fin["reason"] == "completed" and len(fin["standings"]) == 2
    scores = {r["user_id"]: r["score"] for r in fin["standings"]}
    for r in fin["standings"]:
        summary = games.summary(db, r["game_id"])
        assert summary["game"]["status"] == "finished" and summary["game"]["score"] == r["score"]
        assert summary["game"]["mode"] == "competitive"
    assert fin["standings"][0]["score"] >= fin["standings"][1]["score"] and fin["standings"][0]["rank"] == 1
    assert rooms.room(db, live.code)["status"] == "finished"
    events = db.cursor().execute("SELECT user_id, sum(points) FROM scoring_events GROUP BY 1").fetchall()
    assert dict(events) == scores
    assert games.active(db, ana) is None  # room games never show up as a solo game to resume


def questions_films(db, qid):
    return [r[0] for r in db.cursor().execute("SELECT film_id FROM question_films WHERE question_id = ?", [qid]).fetchall()]


def test_steal_and_sudden_death(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], count=5, steal=True, sudden_death=True)
        await live.handle(ana, {"type": "start", "seed": 2})
        await until(live, "question")
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        await live.handle(ben, {"type": "answer", "position": 0, "response": answer_for(db, live, False)})
        return live, s

    live, s = asyncio.run(play())
    reveal = live.reveal
    # Ben had no points to steal yet, and his miss knocked him out, leaving Ana the winner.
    assert reveal["eliminated"] == [ben] and reveal["steals"] == []
    assert live._end_reason() == "last_player_standing"


def test_steal_takes_points(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], count=4, steal=True)
        await live.handle(ana, {"type": "start", "seed": 3})
        await until(live, "question")
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        await live.handle(ben, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        await live.handle(ana, {"type": "next"})
        before = live.players[ben].score
        await live.handle(ben, {"type": "answer", "position": 1, "response": answer_for(db, live, False)})
        await live.handle(ana, {"type": "answer", "position": 1, "response": answer_for(db, live, True)})
        return live, before

    live, before = asyncio.run(play())
    steal = live.reveal["steals"][0]
    assert steal["from"] == ben and steal["to"] == ana and steal["points"] > 0
    assert live.players[ben].score == before - steal["points"]
    kinds = dict(db.cursor().execute(
        "SELECT kind, sum(points) FROM scoring_events WHERE kind IN ('steal', 'stolen') GROUP BY 1").fetchall())
    assert kinds == {"steal": steal["points"], "stolen": -steal["points"]}


def test_cooperative_lives(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], mode="cooperative", count=6, lives=1)
        await live.handle(ana, {"type": "start", "seed": 4})
        levels = [q["difficulty"] for q in live.questions]
        await until(live, "question")
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        await live.handle(ben, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        team_after_one = dict(s[ana].state["team"])
        await live.handle(ana, {"type": "next"})
        await live.handle(ana, {"type": "answer", "position": 1, "response": answer_for(db, live, False)})
        await live.handle(ben, {"type": "answer", "position": 1, "response": answer_for(db, live, False)})
        assert live.reveal["team_correct"] is False
        await until(live, "finished")
        return live, s, levels, team_after_one

    live, s, levels, team = asyncio.run(play())
    order = ["easy", "medium", "hard", "expert"]
    assert [order.index(lv) for lv in levels] == sorted(order.index(lv) for lv in levels)  # difficulty climbs
    assert team["score"] > 0 and team["lives"] == 1 and team["streak"] == 1
    fin = s[ben].state["finished"]
    assert fin["reason"] == "out_of_lives" and fin["team_score"] == team["score"] and fin["lives_left"] == 0


def test_head_to_head_first_correct_wins(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], mode="head_to_head", count=3)
        await live.handle(ana, {"type": "start", "seed": 5})
        await until(live, "question")
        await live.handle(ben, {"type": "answer", "position": 0, "response": answer_for(db, live, False)})
        assert live.phase == "question" and s[ben].state["my_answer"]["correct"] is False  # locked out
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        first = dict(live.reveal)
        await live.handle(ana, {"type": "next"})
        await live.handle(ben, {"type": "answer", "position": 1, "response": answer_for(db, live, True)})
        second = dict(live.reveal)  # Ben was first: the question closed before Ana answered
        return first, second

    first, second = asyncio.run(play())
    assert first["first_correct"] == ana and first["results"][0]["points"] == 0
    assert first["results"][1]["points"] > 0
    assert second["first_correct"] == ben and second["missed"] == ["Ana"]


def test_disconnections(db, two):
    ids, ana, ben = two

    async def play():
        live, s = await open_room(db, ana, [ben], count=4)
        await live.handle(ana, {"type": "start", "seed": 6})
        await until(live, "question")
        # Ben drops out: the question closes as soon as Ana (the only one connected) answers.
        await live.disconnect(ben, s[ben])
        await live.handle(ana, {"type": "answer", "position": 0, "response": answer_for(db, live, True)})
        assert live.phase == "reveal"
        # The host drops too: nobody is left, so the room pauses instead of racing through questions.
        await live.disconnect(ana, s[ana])
        assert live.host == ana  # nobody to hand over to
        await asyncio.sleep(0.3)
        assert live.phase == "reveal" and live.paused and live.position == 0
        # Ben comes back (as after a page reload): the game carries on, and he's host now.
        back = Socket()
        await live.connect(ben, back)
        assert live.phase == "question" and live.position == 1 and not live.paused
        assert back.state["players"][1]["connected"] and back.state["position"] == 1
        await live.handle(ben, {"type": "leave"})
        return live, back

    live, back = asyncio.run(play())
    # Ben left a two-player game: it ends rather than waiting for him.
    assert live.phase == "finished" and live.end_reason == "others_left"


def test_lobby(db, two):
    ids, ana, ben = two
    cara = second_player(db, ids, "Cara", skip=("Vertigo",))

    async def play():
        live, s = await open_room(db, ana, [ben, cara])
        st = s[ana].state
        assert st["phase"] == "lobby" and st["available_questions"] > 0 and st["shared_films"] == len(
            rooms.shared_films(db, [ana, ben, cara]))
        await live.handle(ana, {"type": "configure", "mode": "head_to_head"})
        assert "two players" in s[ana].errors[-1]
        await live.handle(ana, {"type": "configure", "config": {"count": 5, "categories": ["cast_crew"]}})
        assert not live.players[ben].ready  # settings changed: confirm again
        await live.handle(ana, {"type": "start"})
        assert s[ana].errors[-1].startswith("Waiting for Ben, Cara")
        await live.handle(ana, {"type": "kick", "user_id": cara})
        assert s[cara].messages[-1]["type"] == "removed" and cara not in live.players
        await live.handle(ben, {"type": "configure", "config": {"count": 4}})
        assert s[ben].errors[-1] == "Only the host can do that"
        # The host leaves the lobby: Ben takes over.
        await live.handle(ana, {"type": "leave"})
        return live

    live = asyncio.run(play())
    assert live.host == ben and list(live.players) == [ben]
    assert rooms.room(db, live.code)["host_user_id"] == ben


def test_room_api_and_socket(client):
    from app.rooms import service as room_service
    ana = client.post("/api/users", json={"display_name": "Ana"}).json()["id"]
    ben = client.post("/api/users", json={"display_name": "Ben"}).json()["id"]
    made = client.post("/api/rooms", json={"user_id": ana, "mode": "competitive"})
    assert made.status_code == 201
    code, token = made.json()["code"], made.json()["token"]
    assert client.get(f"/api/rooms/{code}").json()["joinable"]
    joined = client.post(f"/api/rooms/{code.lower()}/join", json={"user_id": ben}).json()
    assert client.get(f"/api/rooms/{code}/universe").status_code == 403
    u = client.get(f"/api/rooms/{code}/universe", headers={"X-Room-Token": token}).json()
    assert u["shared_films"] == 0 and not u["enough"]
    assert client.get("/api/rooms/ZZZZZ").status_code == 404
    assert [r["code"] for r in client.get(f"/api/users/{ben}/rooms").json()] == [code]

    with client.websocket_connect(f"/api/rooms/{code}/ws") as ws:
        ws.send_json({"type": "auth", "token": "wrong"})
        assert ws.receive_json()["fatal"]
    with client.websocket_connect(f"/api/rooms/{code}/ws") as a, client.websocket_connect(f"/api/rooms/{code}/ws") as b:
        a.send_json({"type": "auth", "token": token})
        assert a.receive_json()["state"]["phase"] == "lobby"
        b.send_json({"type": "auth", "token": joined["token"]})
        b.receive_json()
        b.send_json({"type": "ready"})
        a.send_json({"type": "start"})
        # No films in common, so the game can't start and says why.
        for _ in range(5):
            m = a.receive_json()
            if m["type"] == "error":
                break
        assert "films you've all seen" in m["message"]
    assert room_service.room(client.app.state.hosaps.db, code)["status"] == "lobby"
