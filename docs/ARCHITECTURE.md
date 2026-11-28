# Architecture

```
 Browser (React + TS + Tailwind, Vite)
     │  /api (HTTP; WebSockets from Phase 5)
     ▼
 FastAPI backend ── single process ──────────────────────────────
     api/          HTTP routes (thin)
     importers/    Letterboxd export → validated rows → DB
     matching/     (title, year) → canonical TMDB film
     metadata/     provider clients behind interfaces (TMDB now; Wikidata, IMDb later)
     questions/    (Phase 3) question generation & verification
     game/         (Phase 4–5) game engine, scoring, rooms
     db/           DuckDB connection, migrations, backups
     ▼
 DuckDB file (data/hosaps.duckdb)
```

## Key decisions

**One backend process owns DuckDB.** DuckDB allows a single writing process. The API therefore runs as one uvicorn process: no `--workers`. Each request uses its own cursor on a shared connection, and writes are serialised with a lock. This comfortably serves a friend group. Live multiplayer state will be held in memory in that same process and saved to DuckDB at each step, so a browser refresh or restart doesn't lose a game. *Trade-off:* scaling horizontally would mean moving to Postgres/Redis. That isn't needed for the foreseeable scope.

**The browser never touches the database or API keys.** The frontend reads only `/api`. TMDB credentials live in `.env` and are used server-side. The browser loads poster images directly from TMDB's public image CDN, which needs no key.

**Letterboxd import uses the official CSV export only.** The Letterboxd API is partner-only, and scraping breaks its terms. The importer is pure: bytes in, a validated `ParsedExport` out. Persistence is a separate step.
- *Gotcha:* in `diary.csv` and `reviews.csv`, the `Letterboxd URI` identifies the diary entry, not the film. Files are therefore joined on (Name, Year), and the film URI comes from `watched.csv` or `ratings.csv`.
- Only the export root and `likes/films.csv` are read. `deleted/`, `orphaned/`, `lists/` and the watchlist are ignored.
- ZIP entries are size-capped and path-checked. Reviews are converted from HTML to plain text, and control characters are stripped.

**Re-imports are idempotent and non-destructive.**
- Films resolve by Letterboxd film URI, then by (title, year).
- Diary entries and reviews upsert on their entry URI.
- Films missing from a newer export are kept, and `last_seen_import_id` records when each was last seen.

**Matching uses TMDB search.** Letterboxd's catalogue is built on TMDB, so matches are near-perfect. A candidate's score is 70% title similarity (accent- and article-insensitive, against both title and original title) and 30% year proximity (±1 year tolerated for festival vs. release dates).
- **Auto-accepted:** a score ≥ 0.90 that is clearly ahead of the runner-up, or a tie broken by a 3× popularity lead.
- **Needs a player:** anything else is marked `ambiguous` or `unmatched` and appears on the *Review matches* screen. There a player can search by title, or paste a TMDB ID or link to pick the exact film.
- **TV series:** Letterboxd lists some miniseries (*Dekalog*, *Pride and Prejudice* 1995) as films, but TMDB holds them as TV. When no film is a confident match, the matcher also searches TMDB TV, and players can pick a series by hand. TV ids are stored under their own source, `tmdb_tv`, because TMDB's film and TV numbering overlap.
- **Background run:** matching runs in a background thread after each import and resumes after a restart.
- **Duplicates:** if two imported titles resolve to the same TMDB film, they are merged into one canonical record.

**Metadata providers sit behind interfaces** (`metadata/providers/base.py`), so sources can be swapped or added. Phase 2 plan:
- **TMDB:** full credits, images, runtime, genres.
- **Wikidata:** awards, aspect ratio, colour, filming locations, and cross-links between IDs.
- **IMDb non-commercial datasets (optional):** bulk credits, character names and alternative titles, queried directly by DuckDB.

Every fact will be stored with its source, retrieval time and confidence. Missing information is left missing, never invented.

**No passwords yet.** Players are profiles. The frontend remembers the selected player in `localStorage`. Room codes plus per-player tokens arrive with multiplayer. Real authentication will be designed if Hosaps is ever hosted publicly.

## Repository layout

```
backend/            FastAPI app (uv project)
  app/              application code (see diagram)
  tests/            pytest suite
frontend/           React app (Vite)
  src/pages/        one file per screen
  src/components/   shared UI
  src/lib/          API client, player context, formatting
sample_data/        synthetic Letterboxd export for development
docs/               this documentation
data/               DuckDB file and backups (git-ignored)
```

## Known limitations

- **Letterboxd sync is manual:** players re-upload a fresh export to update their history.
- **Films not on TMDB can't be enriched:** some shorts, TV and obscure works fall in this group. Players can skip them, and they'll be excluded from question generation.
- **Docker isn't tested yet:** the app is Docker-compatible (one process plus a data volume), but Docker isn't installed on the development machine.
