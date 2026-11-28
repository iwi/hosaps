"""AI plot questions: start a (paid) generation run and follow its progress and cost."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.ai.service import import_written, pending_films, totals
from app.ai.wikipedia import WikipediaClient
from app.metadata.providers.base import ProviderError
from app.api.deps import AppState, get_state, require_user

router = APIRouter(tags=["ai"])


class RunRequest(BaseModel):
    user_id: int
    films: int = Field(5, ge=1, le=2000)


@router.post("/api/ai-questions/run", status_code=202)
def run(body: RunRequest, state: AppState = Depends(get_state)) -> dict:
    """Write plot questions for up to `films` of the player's films (best-known first). Costs API credit."""
    require_user(state, body.user_id)
    if state.ai is None:
        raise HTTPException(503, "AI questions are not available")
    started = state.ai.start(body.user_id, body.films)
    if not started:
        raise HTTPException(409, "A run is already in progress")
    return {"started": True}


class WrittenQuestion(BaseModel):
    type: str = Field(pattern="^(multiple_choice|true_false|free_text)$")
    question: str
    correct_answer: str
    accepted_answers: list[str] = []
    wrong_options: list[str] = []
    evidence_quote: str
    explanation: str
    difficulty: str = Field(pattern="^(easy|medium|hard)$")


class ImportRequest(BaseModel):
    film_id: int
    questions: list[WrittenQuestion] = Field(min_length=1, max_length=20)


@router.get("/api/ai-questions/pending")
def pending(user_id: int, limit: int = 20, state: AppState = Depends(get_state)) -> list[dict]:
    """The player's films that have no plot questions yet, best-known first."""
    require_user(state, user_id)
    return [{"film_id": fid, "label": label, "wikidata_id": qid} for fid, label, qid in pending_films(state.db, user_id, limit)]


@router.post("/api/ai-questions/import")
def import_questions(body: ImportRequest, state: AppState = Depends(get_state)) -> dict:
    """Store plot questions written in a Claude Code session (no API cost). The plot is fetched here and
    every question must pass the same quote and structure checks as the API pipeline."""
    wiki = WikipediaClient()
    try:
        return import_written(state.db, wiki, body.film_id, [q.model_dump() for q in body.questions])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from exc
    finally:
        wiki.close()


@router.get("/api/ai-questions/status")
def status(user_id: int | None = None, state: AppState = Depends(get_state)) -> dict:
    runner = state.ai
    out = {
        "running": bool(runner and runner.running),
        "last_error": runner.last_error if runner else None,
        "current_run": runner.report.as_dict() if runner and runner.report else None,
        "totals": totals(state.db),
        "model": state.settings.ai_model,
        "key_configured": bool(state.settings.anthropic_api_key),
    }
    if user_id is not None:
        require_user(state, user_id)
        out["films_waiting"] = len(pending_films(state.db, user_id, 100_000))
    return out
