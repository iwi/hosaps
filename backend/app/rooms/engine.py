"""The live side of multiplayer: one `LiveRoom` per room being played, held centrally by the
backend, with players connected over WebSockets.

The server owns everything that matters: which question is up, the clock (response times are
measured here, not in the browser), checking answers and scoring them. After every change each
connected player is sent a full snapshot of the room as they may see it, so a browser that
reloads or reconnects simply picks up the next snapshot.

Nothing waits on a player who has gone quiet: a question closes when every connected player
still in the game has answered or when its timer runs out, and the answer is shown for a few
seconds before the next question starts on its own. If everyone disconnects mid-game the room
pauses before the next question and resumes when someone comes back; after a while with nobody
connected it is closed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from app.db import Database
from app.questions import service as questions
from app.questions.answers import BadResponse
from app.questions.scoring import DEFAULT_SCORING, breakdown
from app.rooms import service as rooms

log = logging.getLogger(__name__)

Send = Callable[[dict], Awaitable[None]]

COUNTDOWN_SECONDS = 3
STEAL_SHARE = 0.25            # share of a question's points the fastest right answer takes from each wrong one
IDLE_SECONDS = 600            # a room with nobody connected is closed after this long
MIN_QUESTIONS = 3


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class Player:
    user_id: int
    name: str
    sockets: list[Send] = field(default_factory=list)
    ready: bool = False
    left: bool = False
    game_id: int | None = None
    score: int = 0
    correct: int = 0
    streak: int = 0
    eliminated_at: int | None = None
    final_rank: int | None = None

    @property
    def connected(self) -> bool:
        return bool(self.sockets)

    @property
    def in_game(self) -> bool:
        return self.game_id is not None and not self.left and self.eliminated_at is None


@dataclass
class Answer:
    response: dict
    hints_used: int
    response_ms: int
    correct: bool
    credit: float
    parts: dict[str, int]
    order: int


class LiveRoom:
    def __init__(self, db: Database, room: dict, players: list[dict], *, time_scale: float = 1.0,
                 on_empty: Callable[[LiveRoom], None] | None = None):
        self.db = db
        self.id: int = room["id"]
        self.code: str = room["code"]
        self.mode: str = room["mode"]
        self.config: dict = room["config"]
        self.host: int = room["host_user_id"]
        self.time_scale = time_scale
        self.on_empty = on_empty
        self.lock = asyncio.Lock()
        self.players: dict[int, Player] = {}
        for p in players:
            if p["left_at"] is None or room["status"] != "lobby":
                self.players[p["user_id"]] = Player(p["user_id"], p["display_name"], left=p["left_at"] is not None,
                                                    game_id=p["game_id"], score=p["final_score"] or 0,
                                                    eliminated_at=p["eliminated_at"], final_rank=p["final_rank"])
        self.phase = {"lobby": "lobby", "finished": "finished", "abandoned": "finished"}.get(room["status"], "finished")
        self.end_reason: str | None = room.get("end_reason")
        self.questions: list[dict] = []
        self.position = -1
        self.started_ms = 0
        self.deadline_ms = 0
        self.countdown_ms = 0
        self.answers: dict[int, Answer] = {}
        self._streak_before: dict[int, int] = {}
        self.hints: dict[int, list[dict]] = {}
        self.first_correct: int | None = None
        self.reveal: dict | None = None
        self.shared_films: int | None = room.get("shared_films")
        self.available: int | None = None
        self.lives: int | None = room.get("lives_left")
        self.team_score: int = room.get("team_score") or 0
        self.team_streak = 0
        self.paused = False
        self.step = 0                      # bumped on every phase change, so stale timers do nothing
        self._timer: asyncio.Task | None = None
        self._idle: asyncio.Task | None = None

    # --- helpers ----------------------------------------------------------------------

    async def db_call(self, fn, *args, **kwargs):
        return await asyncio.to_thread(fn, *args, **kwargs)

    def active(self) -> list[Player]:
        """Players in the room (lobby) or in the game (playing), excluding those who left."""
        return [p for p in self.players.values() if not p.left]

    def eligible(self) -> list[Player]:
        """Who can still answer the current question."""
        return [p for p in self.players.values() if p.in_game]

    def _after(self, seconds: float, action: Callable[[], Awaitable[None]]) -> None:
        if self._timer:
            self._timer.cancel()
        step = self.step

        async def run():
            await asyncio.sleep(max(0.0, seconds * self.time_scale))
            async with self.lock:
                if self.step == step:
                    await action()
                    await self.broadcast()
        self._timer = asyncio.create_task(run())

    def _set_phase(self, phase: str) -> None:
        self.phase = phase
        self.step += 1

    async def refresh_available(self) -> None:
        ids = [p.user_id for p in self.active()]
        def count():
            films = rooms.shared_films(self.db, ids)
            return len(films), len(rooms.candidates(self.db, ids, self.config.get("categories"), films))
        self.shared_films, self.available = await self.db_call(count)

    # --- connections ---------------------------------------------------------------------

    async def connect(self, user_id: int, send: Send) -> None:
        async with self.lock:
            p = self.players.get(user_id)
            if p is None:  # joined over REST after this room was loaded
                row = next(r for r in await self.db_call(rooms.players, self.db, self.id) if r["user_id"] == user_id)
                p = self.players[user_id] = Player(user_id, row["display_name"])
                if self.phase == "lobby":
                    await self.refresh_available()
            p.left = False if self.phase == "lobby" else p.left
            was_connected = p.connected
            p.sockets.append(send)
            if self._idle:
                self._idle.cancel()
                self._idle = None
            if not was_connected:
                await self.db_call(rooms.log, self.db, self.id, "connected", user_id)
            if self.available is None and self.phase == "lobby":
                await self.refresh_available()
            if self.paused and self.phase == "reveal":
                self.paused = False
                await self._next_question()
            await self.broadcast()

    async def disconnect(self, user_id: int, send: Send) -> None:
        async with self.lock:
            p = self.players.get(user_id)
            if p is None:
                return
            if send in p.sockets:
                p.sockets.remove(send)
            if p.connected:
                return
            await self.db_call(rooms.log, self.db, self.id, "disconnected", user_id)
            self._pass_host_if_needed()
            if self.phase == "question":
                await self._maybe_close()
            if not any(q.connected for q in self.players.values()):
                self._idle = asyncio.create_task(self._close_when_idle())
            await self.broadcast()

    def _pass_host_if_needed(self) -> None:
        host = self.players.get(self.host)
        if host and host.connected and not host.left:
            return
        nxt = next((p for p in self.active() if p.connected), None)
        if nxt:
            self.host = nxt.user_id
            rooms.set_host(self.db, self.id, nxt.user_id)

    async def _close_when_idle(self) -> None:
        await asyncio.sleep(IDLE_SECONDS * self.time_scale)
        async with self.lock:
            if any(p.connected for p in self.players.values()):
                return
            if self.phase in ("countdown", "question", "reveal"):
                await self._finish("everyone_left", status="abandoned")
        if self.on_empty:
            self.on_empty(self)

    # --- messages from players --------------------------------------------------------------

    async def handle(self, user_id: int, msg: dict) -> None:
        kind = msg.get("type")
        async with self.lock:
            p = self.players.get(user_id)
            if p is None:
                return
            try:
                if kind == "ping":
                    await self._send(p, {"type": "pong"})
                    return
                handler = {
                    "ready": self._ready, "configure": self._configure, "start": self._start, "answer": self._answer,
                    "hint": self._hint, "next": self._skip, "kick": self._kick, "leave": self._leave,
                }.get(kind)
                if handler is None:
                    raise rooms.RoomError(f"Unknown message: {kind}")
                await handler(p, msg)
            except (rooms.RoomError, BadResponse) as exc:
                await self._send(p, {"type": "error", "message": str(exc)})
                return
            await self.broadcast()

    def _require_host(self, p: Player) -> None:
        if p.user_id != self.host:
            raise rooms.RoomError("Only the host can do that")

    def _require_phase(self, *phases: str) -> None:
        if self.phase not in phases:
            raise rooms.RoomError("That can't be done right now")

    async def _ready(self, p: Player, msg: dict) -> None:
        self._require_phase("lobby")
        p.ready = bool(msg.get("ready", True))

    async def _configure(self, p: Player, msg: dict) -> None:
        self._require_phase("lobby")
        self._require_host(p)
        mode = msg.get("mode", self.mode)
        if mode not in rooms.MODES:
            raise rooms.RoomError("Unknown mode")
        if mode == "head_to_head" and len(self.active()) > 2:
            raise rooms.RoomError("Head-to-head is for two players")
        changes = msg.get("config") or {}
        if mode != self.mode and "time_limit" not in changes:
            changes["time_limit"] = rooms.default_config(mode)["time_limit"]
        config = rooms.validate_config(mode, {**self.config, **changes})
        categories_changed = config.get("categories") != self.config.get("categories")
        self.mode, self.config = mode, config
        for q in self.active():
            q.ready = False  # the game changed: everyone confirms again
        await self.db_call(rooms.save_config, self.db, self.id, mode, config)
        if categories_changed:
            await self.refresh_available()

    async def _kick(self, p: Player, msg: dict) -> None:
        self._require_phase("lobby")
        self._require_host(p)
        target = self.players.get(int(msg.get("user_id", 0)))
        if target is None or target.user_id == p.user_id:
            raise rooms.RoomError("Choose another player")
        await self._remove(target, "removed")
        await self._send(target, {"type": "removed", "message": "The host removed you from this room."})
        target.sockets.clear()

    async def _leave(self, p: Player, msg: dict) -> None:
        await self._remove(p, "left")

    async def _remove(self, p: Player, event: str) -> None:
        await self.db_call(rooms.remove_player, self.db, self.id, p.user_id)
        await self.db_call(rooms.log, self.db, self.id, event, p.user_id)
        if self.phase == "lobby":
            del self.players[p.user_id]
            self._pass_host_if_needed()
            await self.refresh_available()
            return
        p.left = True
        self._pass_host_if_needed()
        if self.phase in ("countdown", "question", "reveal"):
            others = [q for q in self.players.values() if q.game_id is not None and not q.left]
            if self.mode != "cooperative" and len(others) < 2:
                await self._finish("opponent_left" if self.mode == "head_to_head" else "others_left")
            elif not others:
                await self._finish("everyone_left", status="abandoned")
            elif self.phase == "question":
                await self._maybe_close()

    # --- starting ----------------------------------------------------------------------------

    async def _start(self, p: Player, msg: dict) -> None:
        self._require_phase("lobby")
        self._require_host(p)
        players = self.active()
        if len(players) < 2:
            raise rooms.RoomError("Wait for at least one more player to join")
        if self.mode == "head_to_head" and len(players) != 2:
            raise rooms.RoomError("Head-to-head needs exactly two players")
        waiting = [q.name for q in players if q.user_id != self.host and not (q.ready and q.connected)]
        if waiting:
            raise rooms.RoomError(f"Waiting for {', '.join(waiting)} to be ready")
        ids = [q.user_id for q in players]
        quiz = await self.db_call(rooms.build_quiz, self.db, ids, self.mode, self.config, msg.get("seed"))
        if len(quiz["questions"]) < MIN_QUESTIONS:
            raise rooms.RoomError(
                f"Only {len(quiz['questions'])} questions are about films you've all seen with these settings. "
                "Try more categories or another difficulty.")
        games = await self.db_call(rooms.start_games, self.db, self.id, self.mode, self.config, ids, quiz,
                                   quiz["shared_films"])
        await self.db_call(rooms.log, self.db, self.id, "started", p.user_id,
                           {"players": ids, "questions": len(quiz["questions"]), "mode": self.mode})
        self.questions = quiz["questions"]
        self.shared_films = quiz["shared_films"]
        for q in players:
            q.game_id, q.score, q.correct, q.streak, q.eliminated_at = games[q.user_id], 0, 0, 0, None
        self.lives = self.config["lives"] if self.mode == "cooperative" else None
        self.team_score, self.team_streak = 0, 0
        self._set_phase("countdown")
        self.countdown_ms = now_ms() + int(COUNTDOWN_SECONDS * 1000 * self.time_scale)
        self._after(COUNTDOWN_SECONDS, self._next_question)

    # --- questions -----------------------------------------------------------------------------

    async def _next_question(self) -> None:
        if not any(p.connected for p in self.eligible()):
            self.paused = True  # nobody here to play: wait for someone to come back
            return
        self.position += 1
        self.answers, self.hints, self.first_correct, self.reveal = {}, {}, None, None
        self._streak_before = {p.user_id: p.streak for p in self.players.values()}
        self._set_phase("question")
        self.started_ms = now_ms()
        self.deadline_ms = self.started_ms + int(self.config["time_limit"] * 1000 * self.time_scale)
        self._after(self.config["time_limit"], self._close)

    async def _hint(self, p: Player, msg: dict) -> None:
        self._require_phase("question")
        if not p.in_game or p.user_id in self.answers:
            raise rooms.RoomError("No hints now")
        q = self.questions[self.position]
        have = self.hints.get(p.user_id, [])
        if len(have) >= q["hint_count"]:
            raise rooms.RoomError("No more hints for this question")
        self.hints[p.user_id] = await self.db_call(questions.hints, self.db, q["id"], len(have) + 1)

    async def _answer(self, p: Player, msg: dict) -> None:
        self._require_phase("question")
        if msg.get("position") != self.position:
            raise rooms.RoomError("That question has closed")
        if not p.in_game:
            raise rooms.RoomError("You're out of this game" if p.eliminated_at is not None else "You're not playing")
        if p.user_id in self.answers:
            raise rooms.RoomError("You've already answered")
        response = msg.get("response")
        if not isinstance(response, dict):
            raise rooms.RoomError("Missing answer")
        ms = min(int((now_ms() - self.started_ms) / self.time_scale), self.config["time_limit"] * 1000)
        q = self.questions[self.position]
        hints_used = len(self.hints.get(p.user_id, []))
        result = await self.db_call(questions.answer, self.db, q["id"], p.user_id, response, hints_used,
                                    level=q["difficulty"])
        bonuses = self.config["bonuses"]
        if self.mode == "head_to_head":
            wins = result["correct"] and self.first_correct is None
            parts = (breakdown(q["difficulty"], result["credit"], True, hints_used, response_ms=ms, streak=p.streak,
                               bonuses=bonuses) if wins else {"base": 0})
            if wins:
                self.first_correct = p.user_id
        elif self.mode == "cooperative":
            parts = breakdown(q["difficulty"], result["credit"], result["correct"], hints_used, response_ms=ms,
                              streak=self.team_streak, bonuses=bonuses)
        else:
            parts = breakdown(q["difficulty"], result["credit"], result["correct"], hints_used, response_ms=ms,
                              streak=p.streak, bonuses=bonuses)
        streak_before = self.team_streak if self.mode == "cooperative" else p.streak
        await self.db_call(rooms.record_answer, self.db, p.game_id, p.user_id, self.position, result["attempt_id"],
                           ms, streak_before, parts)
        self.answers[p.user_id] = Answer(response, hints_used, ms, result["correct"], result["credit"], parts,
                                         len(self.answers))
        total = sum(parts.values())
        p.score += total
        self.team_score += total
        if result["correct"]:
            p.correct += 1
        p.streak = p.streak + 1 if result["correct"] else 0
        await self._maybe_close()

    async def _maybe_close(self) -> None:
        if self.mode == "head_to_head" and self.first_correct is not None:
            await self._close()
            return
        here = [p for p in self.eligible() if p.connected]
        if here and all(p.user_id in self.answers for p in here):
            await self._close()

    async def _close(self) -> None:
        """Time's up or everyone has answered: settle the question and show the answer."""
        pos = self.position
        q = self.questions[pos]
        players = self.eligible()
        for p in players:
            if p.user_id not in self.answers:
                p.streak = 0
        steals: list[dict] = []
        if self.mode == "competitive" and self.config["steal"]:
            right = sorted((uid for uid, a in self.answers.items() if a.correct), key=lambda u: self.answers[u].response_ms)
            if right:
                thief = self.players[right[0]]
                for uid, a in self.answers.items():
                    victim = self.players[uid]
                    take = min(round(q["points"] * STEAL_SHARE), max(victim.score, 0))
                    if a.correct or take <= 0:
                        continue
                    await self.db_call(rooms.add_points, self.db, victim.game_id, uid, pos, "stolen", -take)
                    await self.db_call(rooms.add_points, self.db, thief.game_id, thief.user_id, pos, "steal", take)
                    victim.score -= take
                    thief.score += take
                    a.parts["stolen"] = -take
                    self.answers[thief.user_id].parts["steal"] = self.answers[thief.user_id].parts.get("steal", 0) + take
                    steals.append({"from": uid, "to": thief.user_id, "points": take})
        if self.mode == "competitive" and self.config["sudden_death"]:
            for p in players:
                if not (p.user_id in self.answers and self.answers[p.user_id].correct):
                    p.eliminated_at = pos
        team_correct = None
        if self.mode == "cooperative":
            answered = list(self.answers.values())
            team_correct = bool(answered) and 2 * sum(a.correct for a in answered) >= len(answered)
            self.team_streak = self.team_streak + 1 if team_correct else 0
            if not team_correct:
                self.lives = (self.lives or 0) - 1
        full = await self.db_call(questions._load, self.db, q["id"])
        shown = await self.db_call(questions.reveal, self.db, full)
        self.reveal = {
            **{k: shown[k] for k in ("correct_answer", "correct_text", "explanation", "extra_info", "sources", "films")},
            "results": [
                {"user_id": uid, "name": self.players[uid].name, "response": a.response, "correct": a.correct,
                 "credit": a.credit, "points": sum(a.parts.values()), "breakdown": a.parts,
                 "response_ms": a.response_ms, "hints_used": a.hints_used}
                for uid, a in sorted(self.answers.items(), key=lambda kv: kv[1].order)
            ],
            "missed": [p.name for p in players if p.user_id not in self.answers],
            "first_correct": self.first_correct,
            "steals": steals,
            "team_correct": team_correct,
            "eliminated": [p.user_id for p in players if p.eliminated_at == pos],
        }
        await self.db_call(rooms.log, self.db, self.id, "question_closed", None,
                           {"position": pos, "question_id": q["id"], "answers": len(self.answers), "steals": steals})
        self._set_phase("reveal")
        self.deadline_ms = now_ms() + int(self.config["reveal_seconds"] * 1000 * self.time_scale)
        self._after(self.config["reveal_seconds"], self._advance)

    def _end_reason(self) -> str | None:
        if self.mode == "cooperative" and (self.lives or 0) <= 0:
            return "out_of_lives"
        if self.mode == "competitive" and self.config["sudden_death"]:
            started = [p for p in self.players.values() if p.game_id is not None and not p.left]
            if len(started) >= 2 and len([p for p in started if p.eliminated_at is None]) <= 1:
                return "last_player_standing"
        if self.position >= len(self.questions) - 1:
            return "completed"
        return None

    async def _advance(self) -> None:
        reason = self._end_reason()
        if reason:
            await self._finish(reason)
        else:
            await self._next_question()

    async def _skip(self, p: Player, msg: dict) -> None:
        """The host moves on from the answer without waiting for the timer."""
        self._require_phase("reveal")
        self._require_host(p)
        await self._advance()

    # --- the end ------------------------------------------------------------------------------

    def standings(self) -> list[dict]:
        ps = [p for p in self.players.values() if p.game_id is not None]
        # Survivors rank above those knocked out; then by score.
        ps.sort(key=lambda p: (p.eliminated_at is not None, -(p.eliminated_at or 0), -p.score, p.name))
        out, rank, prev = [], 0, None
        for i, p in enumerate(ps):
            key = (p.eliminated_at is not None, p.eliminated_at, p.score)
            if key != prev:
                rank, prev = i + 1, key
            out.append({"user_id": p.user_id, "name": p.name, "score": p.score, "correct": p.correct,
                        "rank": p.final_rank or rank, "game_id": p.game_id, "eliminated_at": p.eliminated_at,
                        "left": p.left})
        return out

    async def _finish(self, reason: str, status: str = "finished") -> None:
        if self._timer and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self.end_reason = reason
        results = self.standings()
        team = self.team_score if self.mode == "cooperative" else None
        await self.db_call(rooms.finish, self.db, self.id, status, reason, results, team, self.lives)
        await self.db_call(rooms.log, self.db, self.id, "finished", None, {"reason": reason})
        for r in results:
            self.players[r["user_id"]].final_rank = r["rank"]
        self._set_phase("finished")

    # --- what each player sees -------------------------------------------------------------------

    def _shown_score(self, p: Player) -> int:
        a = self.answers.get(p.user_id)
        return p.score - sum(a.parts.values()) if a and self.phase == "question" else p.score

    def _shown_correct(self, p: Player) -> int:
        a = self.answers.get(p.user_id)
        return p.correct - 1 if a and a.correct and self.phase == "question" else p.correct

    def snapshot(self, user_id: int) -> dict:
        me = self.players.get(user_id)
        q = self.questions[self.position] if self.phase in ("question", "reveal") and self.questions else None
        mine = self.answers.get(user_id)
        state: dict = {
            "code": self.code, "mode": self.mode, "config": self.config, "phase": self.phase,
            "host_user_id": self.host, "you": user_id, "server_now": now_ms(), "paused": self.paused,
            "scoring": {"base_points": DEFAULT_SCORING.base_points, "steal_share": STEAL_SHARE},
            "players": [
                {"user_id": p.user_id, "name": p.name, "connected": p.connected, "ready": p.ready, "left": p.left,
                 # While a question is open, scores stay as they were before it, or they'd give away who was right.
                 "score": self._shown_score(p), "correct": self._shown_correct(p),
                 "streak": p.streak if self.phase != "question" else self._streak_before.get(p.user_id, p.streak),
                 "eliminated_at": p.eliminated_at,
                 "answered": p.user_id in self.answers, "is_host": p.user_id == self.host,
                 "in_game": p.game_id is not None}
                for p in self.players.values()
            ],
            "shared_films": self.shared_films, "available_questions": self.available,
            "position": self.position, "total": len(self.questions),
            "game_id": me.game_id if me else None,
        }
        if self.phase == "countdown":
            state["deadline"] = self.countdown_ms
        if q:
            state["question"] = q
            state["deadline"] = self.deadline_ms
            state["hints"] = self.hints.get(user_id, [])
            if mine:
                state["my_answer"] = {"response": mine.response, "hints_used": mine.hints_used,
                                      "response_ms": mine.response_ms}
                if self.mode == "head_to_head":
                    state["my_answer"]["correct"] = mine.correct  # you're locked out after a wrong answer
        if self.phase == "reveal":
            state["reveal"] = self.reveal
        if self.mode == "cooperative":
            state["team"] = {"score": self.team_score, "lives": self.lives, "lives_max": self.config["lives"],
                             "streak": self.team_streak}
        if self.phase == "finished":
            state["finished"] = {"reason": self.end_reason, "standings": self.standings(),
                                 "team_score": self.team_score if self.mode == "cooperative" else None,
                                 "lives_left": self.lives}
        return state

    async def _send(self, p: Player, msg: dict) -> None:
        for send in list(p.sockets):
            try:
                await send(msg)
            except Exception:  # a dead socket; its receive loop will clean up
                pass

    async def broadcast(self) -> None:
        for p in list(self.players.values()):
            if p.sockets:
                await self._send(p, {"type": "state", "state": self.snapshot(p.user_id)})


class RoomHub:
    """All live rooms. A room is loaded from the database the first time someone connects."""

    def __init__(self, db: Database, time_scale: float = 1.0):
        self.db = db
        self.time_scale = time_scale
        self.rooms: dict[str, LiveRoom] = {}
        self._lock = asyncio.Lock()

    async def get(self, code: str) -> LiveRoom:
        code = rooms.normalise_code(code)
        async with self._lock:
            live = self.rooms.get(code)
            if live is None:
                room = await asyncio.to_thread(rooms.room, self.db, code)
                players = await asyncio.to_thread(rooms.players, self.db, room["id"])
                live = LiveRoom(self.db, room, players, time_scale=self.time_scale, on_empty=self._drop)
                self.rooms[code] = live
            return live

    def peek(self, code: str) -> LiveRoom | None:
        return self.rooms.get(rooms.normalise_code(code))

    def _drop(self, live: LiveRoom) -> None:
        if self.rooms.get(live.code) is live and not any(p.connected for p in live.players.values()):
            del self.rooms[live.code]

    def stop(self) -> None:
        for live in self.rooms.values():
            if live._timer:
                live._timer.cancel()
            if live._idle:
                live._idle.cancel()


def encode(msg: dict) -> str:
    return json.dumps(msg, default=str)
