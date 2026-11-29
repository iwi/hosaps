"""Hosaps API entry point. Run with: `uv run uvicorn app.main:app --reload` (single process)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import ai, films, games, imports, metadata, questions, rooms, users
from app.api.deps import AppState
from app.config import Settings, get_settings
from app.db import Database
from app.matching.service import MatchingRunner
from app.metadata.service import EnrichmentRunner
from app.questions.engine import QuestionRunner
from app.ai.llm import ClaudeLLM
from app.ai.service import AIQuestionRunner
from app.ai.wikipedia import WikipediaClient
from app.rooms import service as room_service
from app.rooms.engine import RoomHub

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")


def create_app(settings: Settings | None = None, provider_factory=None, facts_factory=None,
               llm_factory=None, wiki_factory=None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_path)
        db.migrate()
        state = AppState(settings=settings, db=db, matcher=None,  # type: ignore[arg-type]
                         provider_factory=provider_factory, facts_factory=facts_factory)
        state.questions = QuestionRunner(db)
        # Games that were mid-play when the server stopped can't be resumed; lobbies can.
        room_service.abandon_unfinished(db)
        state.rooms = RoomHub(db, time_scale=settings.room_time_scale)
        state.ai = AIQuestionRunner(
            db,
            llm_factory or (lambda: ClaudeLLM(api_key=settings.anthropic_api_key, model=settings.ai_model)),
            wiki_factory or WikipediaClient,
        )
        state.enricher = EnrichmentRunner(
            db, state.details_provider, state.facts_provider if settings.wikidata_enabled else None,
            on_finish=state.start_questions,
        )
        state.matcher = MatchingRunner(
            db, state.provider, on_finish=state.start_enrichment
        )
        app.state.hosaps = state
        # Resume work interrupted by a restart: matching first, then metadata.
        if settings.tmdb_configured:
            pending = db.cursor().execute(
                "SELECT count(*) FROM films WHERE match_status = 'pending'"
            ).fetchone()[0]
            if pending and settings.auto_match:
                state.matcher.start()
            elif not state.start_enrichment():
                # Nothing to fetch: still re-verify the bank and fill any gaps.
                state.start_questions()
        yield
        state.rooms.stop()
        state.matcher.stop()
        state.enricher.stop()
        state.questions.stop()
        state.ai.stop()
        db.close()

    app = FastAPI(title="Hosaps API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"]
    )

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/api/config", tags=["meta"])
    def public_config() -> dict:
        """Non-secret settings the frontend needs."""
        return {
            "tmdb_configured": settings.tmdb_configured,
            "tmdb_image_base_url": settings.tmdb_image_base_url,
        }

    app.include_router(users.router)
    app.include_router(imports.router)
    app.include_router(films.router)
    app.include_router(metadata.router)
    app.include_router(questions.router)
    app.include_router(ai.router)
    app.include_router(games.router)
    app.include_router(rooms.router)
    return app


app = create_app()
