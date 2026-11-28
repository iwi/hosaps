"""AI plot questions: start a (paid) generation run and follow its progress and cost."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.ai.service import pending_films, totals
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
