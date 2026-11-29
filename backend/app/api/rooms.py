"""Multiplayer rooms: create and join over HTTP, then play over a WebSocket.

A player's room token (returned when they create or join) proves they're in the room. The
browser sends it in the `X-Room-Token` header for HTTP calls, and as the first message on the
WebSocket, so it never appears in a URL.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.api.deps import AppState, get_state, require_user
from app.rooms import service as rooms
from app.rooms.engine import encode

router = APIRouter(tags=["rooms"])
log = logging.getLogger(__name__)


class CreateBody(BaseModel):
    user_id: int
    mode: Literal["competitive", "cooperative", "head_to_head"] = "competitive"


class JoinBody(BaseModel):
    user_id: int


def _room_or_404(state: AppState, code: str) -> dict:
    try:
        return rooms.room(state.db, code)
    except rooms.RoomNotFound:
        raise HTTPException(404, "No room with that code") from None


def _auth(state: AppState, code: str, token: str | None) -> tuple[dict, int]:
    _room_or_404(state, code)
    try:
        return rooms.authenticate(state.db, code, token)
    except rooms.BadToken as exc:
        raise HTTPException(403, str(exc)) from None


@router.post("/api/rooms", status_code=201)
def create_room(body: CreateBody, state: AppState = Depends(get_state)) -> dict:
    """Open a room with you as host. Keep the returned token: it's how this browser rejoins."""
    require_user(state, body.user_id)
    room, token = rooms.create(state.db, body.user_id, body.mode)
    return {"code": room["code"], "token": token, "user_id": body.user_id}


@router.post("/api/rooms/{code}/join")
def join_room(code: str, body: JoinBody, state: AppState = Depends(get_state)) -> dict:
    require_user(state, body.user_id)
    _room_or_404(state, code)
    try:
        room, token = rooms.join(state.db, code, body.user_id)
    except rooms.RoomError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"code": room["code"], "token": token, "user_id": body.user_id}


@router.get("/api/rooms/{code}")
def room_info(code: str, state: AppState = Depends(get_state)) -> dict:
    """What anyone with the code may see before joining: the mode, who's in and whether it's open."""
    room = _room_or_404(state, code)
    players = [p for p in rooms.players(state.db, room["id"]) if p["left_at"] is None]
    limit = 2 if room["mode"] == "head_to_head" else rooms.MAX_PLAYERS
    return {"code": room["code"], "mode": room["mode"], "status": room["status"],
            "players": [{"user_id": p["user_id"], "display_name": p["display_name"]} for p in players],
            "joinable": room["status"] == "lobby" and len(players) < limit}


@router.get("/api/rooms/{code}/universe")
def shared_universe(code: str, x_room_token: str | None = Header(None), state: AppState = Depends(get_state)) -> dict:
    """The pre-game overview of the films everyone in the room has watched."""
    room, _ = _auth(state, code, x_room_token)
    ids = [p["user_id"] for p in rooms.players(state.db, room["id"]) if p["left_at"] is None]
    return rooms.universe(state.db, ids)


@router.get("/api/users/{user_id}/rooms")
def my_rooms(user_id: int, limit: int = Query(10, ge=1, le=50), state: AppState = Depends(get_state)) -> list[dict]:
    require_user(state, user_id)
    return rooms.recent(state.db, user_id, limit)


@router.websocket("/api/rooms/{code}/ws")
async def room_socket(websocket: WebSocket, code: str):
    """Send `{"type": "auth", "token": …}` first. The server then sends `{"type": "state", …}` after
    every change; send `ready`, `configure`, `start`, `answer`, `hint`, `next`, `kick` or `leave`."""
    state: AppState = websocket.app.state.hosaps
    await websocket.accept()
    try:
        first = json.loads(await asyncio.wait_for(websocket.receive_text(), timeout=10))
        _, user_id = await asyncio.to_thread(rooms.authenticate, state.db, code, first.get("token"))
        live = await state.rooms.get(code)
    except (rooms.BadToken, rooms.RoomNotFound) as exc:
        await websocket.send_text(encode({"type": "error", "fatal": True,
                                          "message": "No room with that code" if isinstance(exc, rooms.RoomNotFound)
                                          else str(exc)}))
        await websocket.close(code=4403)
        return
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, AttributeError):
        await websocket.close(code=4400)
        return

    async def send(msg: dict) -> None:
        await websocket.send_text(encode(msg))

    await live.connect(user_id, send)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if isinstance(msg, dict):
                await live.handle(user_id, msg)
    except WebSocketDisconnect:
        pass
    except Exception:  # never let one socket take the room down
        log.exception("Room %s socket failed", code)
    finally:
        await live.disconnect(user_id, send)
