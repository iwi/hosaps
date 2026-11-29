# Hosaps — common tasks. Run `make help`.
.PHONY: help install backend frontend frontend-lan test typecheck migrate backup

help:
	@echo "make install    install backend (uv) and frontend (npm) dependencies"
	@echo "make backend    run the API on http://127.0.0.1:8765 (auto-reload)"
	@echo "make frontend   run the web app on http://localhost:5173"
	@echo "make frontend-lan  same, reachable from other computers on your network (multiplayer)"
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

# Multiplayer on a home network: the web app also listens on this computer's network
# addresses and passes game traffic on to the local backend, so `make backend` is unchanged.
frontend-lan:
	@echo "Players on the same network open one of these (you too, so invite links work):"
	@for ip in $$(hostname -I 2>/dev/null || ipconfig getifaddr en0 2>/dev/null); do \
	  case $$ip in *:*) ;; *) echo "  http://$$ip:5173" ;; esac; \
	done
	@echo "Not reachable? Allow port 5173 in your firewall, and local network access in any VPN."
	cd frontend && npm run dev -- --host

test:
	cd backend && uv run pytest -q
	cd frontend && npm run typecheck

typecheck:
	cd frontend && npm run typecheck

migrate:
	cd backend && uv run python -m app.db.cli migrate

backup:
	cd backend && uv run python -m app.db.cli backup
