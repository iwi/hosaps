"""Solo games, personal statistics and question history."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import AppState, get_state, require_user
from app.games import service as games
from app.questions.answers import BadResponse
from app.questions.models import CATEGORIES
from app.stats import service as stats

router = APIRouter(tags=["games"])

Difficulty = Literal["easy", "medium", "hard", "expert"]


class FilmFilterBody(BaseModel):
    year_from: int | None = Field(None, ge=1870, le=2100)
    year_to: int | None = Field(None, ge=1870, le=2100)
    genres: list[str] = []
    rating_min: float | None = Field(None, ge=0.5, le=5)
    rating_max: float | None = Field(None, ge=0.5, le=5)
    liked_only: bool = False
    film_ids: list[int] = Field([], max_length=500)


class SetupBody(BaseModel):
    categories: list[str] | None = None
    difficulty: Difficulty | None = None
    category_difficulty: dict[str, Difficulty] | None = None
    films: FilmFilterBody = FilmFilterBody()

    def check(self) -> None:
        unknown = set(self.categories or []) - set(CATEGORIES)
        if unknown:
            raise HTTPException(422, f"Unknown categories: {', '.join(sorted(unknown))}")


class StartBody(SetupBody):
    count: int = Field(10, ge=1, le=50)
    types: list[str] | None = None
    bonuses: bool = True
    seed: int | None = None


class AnswerBody(BaseModel):
    user_id: int
    position: int = Field(ge=0)
    response: dict
    hints_used: int = Field(0, ge=0, le=10)
    response_ms: int | None = Field(None, ge=0, le=3_600_000)


class PlayerBody(BaseModel):
    user_id: int


def _g(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except games.GameNotFound:
        raise HTTPException(404, "Game not found") from None
    except games.GameError as exc:
        raise HTTPException(409, str(exc)) from None
    except BadResponse as exc:
        raise HTTPException(422, str(exc)) from None


@router.get("/api/users/{user_id}/games/options")
def options(user_id: int, state: AppState = Depends(get_state)) -> dict:
    """Genres, years and ratings the player's films cover, for the setup screen's film filters."""
    require_user(state, user_id)
    return games.filter_options(state.db, user_id)


@router.post("/api/users/{user_id}/games/preview")
def preview(user_id: int, body: SetupBody, state: AppState = Depends(get_state)) -> dict:
    """How many questions and films a setup would draw from."""
    require_user(state, user_id)
    body.check()
    return games.preview(state.db, user_id, categories=body.categories, difficulty=body.difficulty,
                         category_difficulty=body.category_difficulty,
                         film_filter=games.FilmFilter(**body.films.model_dump()))


@router.post("/api/users/{user_id}/games", status_code=201)
def start(user_id: int, body: StartBody, state: AppState = Depends(get_state)) -> dict:
    """Start a solo game (abandoning any game still in progress). Answers are never included."""
    require_user(state, user_id)
    body.check()
    return _g(games.start, state.db, user_id, count=body.count, categories=body.categories,
              difficulty=body.difficulty, category_difficulty=body.category_difficulty, types=body.types,
              film_filter=games.FilmFilter(**body.films.model_dump()), bonuses=body.bonuses, seed=body.seed)


@router.get("/api/users/{user_id}/games")
def list_games(user_id: int, limit: int = Query(50, ge=1, le=500), state: AppState = Depends(get_state)) -> list[dict]:
    require_user(state, user_id)
    return games.history(state.db, user_id, limit)


@router.get("/api/users/{user_id}/games/active")
def active_game(user_id: int, state: AppState = Depends(get_state)) -> dict | None:
    require_user(state, user_id)
    return games.active(state.db, user_id)


@router.get("/api/games/{game_id}")
def get_game(game_id: int, state: AppState = Depends(get_state)) -> dict:
    return _g(games.view, state.db, game_id)


@router.post("/api/games/{game_id}/answer")
def answer(game_id: int, body: AnswerBody, state: AppState = Depends(get_state)) -> dict:
    """Answer the game's next question: the reveal, plus the score with each bonus."""
    require_user(state, body.user_id)
    return _g(games.answer, state.db, game_id, body.user_id, body.position, body.response, body.hints_used,
              body.response_ms)


@router.post("/api/games/{game_id}/abandon")
def abandon(game_id: int, body: PlayerBody, state: AppState = Depends(get_state)) -> dict:
    _g(games.abandon, state.db, game_id, body.user_id)
    return {"abandoned": True}


@router.get("/api/games/{game_id}/summary")
def summary(game_id: int, state: AppState = Depends(get_state)) -> dict:
    """Results: each question with its answer and score, the score's components, and a comparison
    with the player's other games."""
    return _g(games.summary, state.db, game_id)


@router.get("/api/users/{user_id}/stats")
def player_stats(user_id: int, state: AppState = Depends(get_state)) -> dict:
    require_user(state, user_id)
    return stats.overview(state.db, user_id)


@router.get("/api/users/{user_id}/history")
def question_history(user_id: int, result: Literal["correct", "wrong"] | None = None, category: str | None = None,
                     limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                     state: AppState = Depends(get_state)) -> dict:
    require_user(state, user_id)
    return stats.history(state.db, user_id, result=result, category=category, limit=limit, offset=offset)


@router.get("/api/users/{user_id}/history/{attempt_id}")
def history_item(user_id: int, attempt_id: int, state: AppState = Depends(get_state)) -> dict:
    require_user(state, user_id)
    item = stats.attempt(state.db, user_id, attempt_id)
    if item is None:
        raise HTTPException(404, "Answer not found")
    return item
