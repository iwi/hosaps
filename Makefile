# Hosaps — common tasks. Run `make help`.
.PHONY: help install backend frontend test typecheck migrate backup

help:
	@echo "make install    install backend (uv) and frontend (npm) dependencies"
	@echo "make backend    run the API on http://127.0.0.1:8765 (auto-reload)"
	@echo "make frontend   run the web app on http://localhost:5173"
	@echo "make test       run backend tests and the frontend typecheck"
	@echo "make migrate    apply database migrations"
	@echo "make backup     export the database to data/backups/<timestamp>"

install:
	cd backend && uv sync
	cd frontend && npm install

backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8765

frontend:
	cd frontend && npm run dev

test:
	cd backend && uv run pytest -q
	cd frontend && npm run typecheck

typecheck:
	cd frontend && npm run typecheck

migrate:
	cd backend && uv run python -m app.db.cli migrate

backup:
	cd backend && uv run python -m app.db.cli backup
