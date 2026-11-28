# Database

Hosaps uses a single DuckDB file, `data/hosaps.duckdb` by default; override it with `DATABASE_PATH`. Only the backend opens it.

## Migrations

Migrations are plain SQL files in `backend/app/db/migrations/NNNN_name.sql`, applied in order at startup. Each file runs in its own transaction and is recorded in `schema_migrations`.

```bash
make migrate                                   # apply pending migrations
cd backend && uv run python -m app.db.cli status
```

To change the schema, add a new numbered file. Never edit one that has already been applied to a database you care about.

## Backups

```bash
make backup        # EXPORT DATABASE → data/backups/<timestamp>/ (schema.sql + Parquet)
```

To restore, run `IMPORT DATABASE 'data/backups/<timestamp>'` in the DuckDB CLI against a new file. Copying the `.duckdb` file while the backend is stopped also works.

## Schema (Phase 1)

Migrations so far: `0001_foundation`, `0002_tmdb_tv` (adds the `tmdb_tv` metadata source).

```
users ─┬─ letterboxd_accounts (1:1)
       ├─ imports ── import_issues
       ├─ watched_films ──┐
       ├─ diary_entries ──┤
       ├─ film_ratings  ──┼── films ── film_external_ids ── metadata_sources
       └─ film_reviews  ──┘
```

| Table | Purpose | Key |
|---|---|---|
| `metadata_sources` | Registry of data sources with licence, attribution and default reliability | `id` ('tmdb', 'letterboxd', …) |
| `users` | Player profiles | `id`; `display_name` unique |
| `letterboxd_accounts` | Letterboxd username / join date from `profile.csv` | `user_id` unique |
| `films` | **One canonical record per film**, shared by all players. Holds the title as imported, the matched display data and the match state | `id` |
| `film_external_ids` | IDs in other systems: Letterboxd film URI, TMDB id, IMDb id… TMDB numbers films and TV series separately, so a film matched to a TV series (some miniseries are films on Letterboxd) uses the source `tmdb_tv` instead of `tmdb` | (`source`, `external_id`), so an ID always maps to exactly one film |
| `imports` | One row per upload, with a JSON summary | `id` |
| `import_issues` | Row-level validation errors and warnings per import | `id` |
| `watched_films` | A player's collection. A film is "watched" when it appears in any export file | (`user_id`, `film_id`) |
| `diary_entries` | Each logged viewing: date, rating, rewatch, tags | (`user_id`, `entry_key`), where `entry_key` is the Letterboxd entry URI |
| `film_ratings` | The player's current rating (0.5–5, half stars) | (`user_id`, `film_id`) |
| `film_reviews` | Review text (plain text) | (`user_id`, `entry_key`) |

The **`user_film_collection`** view gives one row per player per film, with the flags the specification asks to distinguish:
- `is_rated`, `is_reviewed`, `is_rewatched` and `liked`;
- `shared_with_count`, the number of other players who watched the film;
- `is_matched`, meaning there is enough canonical data to generate questions;
- `diary_count`, the first and last watch dates, and `last_activity_on`.

### Film match states

| `match_status` | Meaning |
|---|---|
| `pending` | Waiting for the background matcher |
| `matched` | Auto-matched to TMDB with confidence ≥ 0.90 |
| `manual` | A player chose the TMDB record |
| `ambiguous` | Several plausible candidates; stored in `match_candidates` |
| `unmatched` | No good candidate, or a player unlinked a wrong match |
| `ignored` | A player confirmed it's not on TMDB (or not a film); excluded from questions |
| `merged` | A duplicate of another film (`merged_into`). DuckDB can't delete a referenced row in the same transaction that moved its children, so the row stays as a tombstone |

### DuckDB-specific notes

- DuckDB runs an `UPDATE` on an indexed column as a delete plus an insert, which can trip foreign-key checks. Code therefore never updates primary or unique keys of referenced tables; mutable fields are kept in non-indexed columns.
- Surrogate keys use sequences.

### Coming in later phases

These tables follow the specification's entity list:
- **Phase 2 (metadata):** `people`, `film_credits`, `film_facts` (one row per fact, with source, retrieval date and confidence).
- **Phase 3 (questions):** `questions`, `question_answers`, `question_sources`.
- **Phases 4–5 (games):** `games`, `game_players`, `game_questions`, `player_answers`, `game_events` (append-only), `multiplayer_rooms`.
- **Phase 6:** `player_statistics`, `achievements`, `player_achievements`.
