"""Question bank, quiz and answer endpoints."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import AppState, get_state, require_user
from app.questions import service
from app.questions.answers import BadResponse
from app.questions.models import CATEGORIES, DIFFICULTIES, QUESTION_TYPES
from app.questions.scoring import DEFAULT_SCORING

router = APIRouter(tags=["questions"])

Difficulty = Literal["easy", "medium", "hard", "expert"]


def _q(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.NotFound:
        raise HTTPException(404, "Question not found") from None


@router.get("/api/questions/config")
def config() -> dict:
    """Categories, types, difficulty levels and the scoring rules, for building a quiz."""
    return {
        "categories": [{"id": k, "label": v} for k, v in CATEGORIES.items()],
        "question_types": QUESTION_TYPES,
        "difficulties": DIFFICULTIES,
        "scoring": DEFAULT_SCORING.as_dict(),
    }


class QuizRequest(BaseModel):
    count: int = Field(10, ge=1, le=50)
    categories: list[str] | None = None
    difficulty: Difficulty | None = None              # global; None = mixed
    category_difficulty: dict[str, Difficulty] | None = None
    types: list[str] | None = None
    seed: int | None = None


@router.post("/api/users/{user_id}/quiz")
def new_quiz(user_id: int, body: QuizRequest, state: AppState = Depends(get_state)) -> dict:
    """A set of questions about the player's films, personalised to them. Answers are not included."""
    require_user(state, user_id)
    unknown = set(body.categories or []) - set(CATEGORIES)
    if unknown:
        raise HTTPException(422, f"Unknown categories: {', '.join(sorted(unknown))}")
    return service.build_quiz(state.db, user_id, count=body.count, categories=body.categories,
                              difficulty=body.difficulty, category_difficulty=body.category_difficulty,
                              types=body.types, seed=body.seed)


@router.get("/api/questions/{question_id}/hints")
def get_hints(question_id: int, upto: int = Query(1, ge=0, le=10), state: AppState = Depends(get_state)) -> list[dict]:
    """The first `upto` hints, weakest first. Each hint costs points when answering."""
    return _q(service.hints, state.db, question_id, upto)


class AnswerRequest(BaseModel):
    user_id: int
    response: dict
    hints_used: int = Field(0, ge=0, le=10)


@router.post("/api/questions/{question_id}/answer")
def answer(question_id: int, body: AnswerRequest, state: AppState = Depends(get_state)) -> dict:
    require_user(state, body.user_id)
    try:
        return _q(service.answer, state.db, question_id, body.user_id, body.response, body.hints_used)
    except BadResponse as exc:
        raise HTTPException(422, str(exc)) from None


class FlagRequest(BaseModel):
    user_id: int | None = None
    reason: Literal["incorrect", "ambiguous", "too_obscure", "other"]
    note: str | None = Field(None, max_length=500)


@router.post("/api/questions/{question_id}/flag", status_code=201)
def flag(question_id: int, body: FlagRequest, state: AppState = Depends(get_state)) -> dict:
    _q(service.flag, state.db, question_id, body.user_id, body.reason, body.note)
    return {"flagged": True}


class ReviewRequest(BaseModel):
    action: Literal["approve", "retire"]
    note: str | None = Field(None, max_length=500)


@router.post("/api/questions/{question_id}/review")
def review(question_id: int, body: ReviewRequest, state: AppState = Depends(get_state)) -> dict:
    return _q(service.review, state.db, question_id, body.action, body.note)


@router.get("/api/questions/{question_id}")
def question_detail(question_id: int, state: AppState = Depends(get_state)) -> dict:
    """The full record, answer and evidence included (for review, not for play)."""
    return _q(service.detail, state.db, question_id)


@router.get("/api/questions")
def question_bank(
    status: str | None = None, category: str | None = None, template: str | None = None,
    film_id: int | None = None, q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), state: AppState = Depends(get_state),
) -> dict:
    return service.bank(state.db, status=status, category=category, template=template, film_id=film_id,
                        q=q, limit=limit, offset=offset)


@router.get("/api/question-bank/stats")
def bank_stats(user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    if user_id is not None:
        require_user(state, user_id)
    out = service.stats(state.db, user_id)
    runner = state.questions
    out["generator"] = {
        "running": bool(runner and runner.running),
        "last_error": runner.last_error if runner else None,
        "last_report": runner.last_report.__dict__ if runner and runner.last_report else None,
    }
    return out


@router.post("/api/question-bank/generate", status_code=202)
def generate(state: AppState = Depends(get_state)) -> dict:
    """Re-verify the bank and generate questions for any new metadata (runs in the background)."""
    return {"started": bool(state.questions and state.questions.start())}
