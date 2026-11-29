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

Migrations so far: `0001_foundation`, `0002_tmdb_tv` (adds the `tmdb_tv` metadata source), `0003_metadata` (people, credits, facts, images, enrichment state), `0004_questions` (question bank, attempts, flags), `0005_film_texts` (Wikipedia plot texts and the AI generation cost log).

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

## Schema (Phase 2: metadata)

```
films ─┬─ film_credits ── people ── person_external_ids
       ├─ film_metadata            (one row per fact)
       ├─ film_images
       └─ film_enrichment          (what was fetched, per source)
```

| Table | Purpose | Key |
|---|---|---|
| `people` | One record per person across all films (TMDB person ids are shared by film and TV credits) | `id` |
| `person_external_ids` | A person's id in each source | (`source`, `external_id`) |
| `film_credits` | Cast (character, billing order, TV episode count) and crew (department, job) | `id`; indexed on `film_id`, `person_id` |
| `film_metadata` | **One row per fact**: `fact_type`, a readable `value_text`, optional `value_num`/`value_date`, the value's id in its source (`entity_id`), `qualifiers` (year, place, currency…), and provenance: `source`, `source_url`, `confidence`, `retrieved_at`. This is the specification's `film_metadata` entity | `id`; indexed on `film_id`, `fact_type` |
| `film_images` | Posters and stills (TMDB backdrops), as TMDB image paths | `id` |
| `film_enrichment` | Per film and source: `done`, `not_found` or `failed`, with the error and time | (`film_id`, `source`) |

The **`film_metadata_coverage`** view counts, per matched film, its directors, cast, characters, writers, cinematographers, composers, editors, distinct fact types, awards, stills and posters. Phase 3 uses it to pick only questions a film can support.

**Fact types:** `release_date`, `runtime`, `genre`, `country`, `language`, `production_company`, `budget`, `box_office`, `tagline`, `keyword`, `series` from TMDB; `last_air_date`, `episode_runtime`, `number_of_episodes`, `number_of_seasons`, `tv_type`, `network` for TV series; `aspect_ratio`, `color`, `film_format`, `filming_location`, `narrative_location`, `award`, `nomination`, `box_office`, `budget`, `based_on`, `series`, `follows`, `followed_by` from Wikidata. A fact type can have values from both sources; both are kept.

**Confidence:** TMDB facts use the source's default reliability (0.85), except box office (0.6: crowd-sourced and often incomplete). Wikidata facts score 0.85 when the statement has a real reference, 0.7 when it has none (or only "imported from Wikipedia"), plus 0.05 for preferred rank. Deprecated statements are ignored, and where Wikidata has competing box office or budget figures only the preferred one is kept.

**Refreshing:** fetching a film again replaces its rows for that source in one transaction. Re-matching or unlinking a film deletes all of its metadata, and the enrichment runner fetches the new match.

## Schema (Phase 3: questions)

```
questions ─┬─ question_films ── films
           ├─ question_answers   (correct / accepted / distractor texts)
           ├─ question_sources   (where to check the answer)
           ├─ question_attempts ── users
           └─ question_flags    ── users
```

| Table | Purpose | Key |
|---|---|---|
| `questions` | **One canonical question**, shared by all players: template, category, type, base difficulty, prompt, `payload` (what the player sees: options, image, items…), `answer` (private), explanation, extra info, progressive `hints`, `evidence` (the facts the answer depends on), `confidence`, `verification_status`, usage counters, creation and last-verification times | `id`; `dedupe_key` unique |
| `question_films` | The film(s) a question is about. A player only gets questions whose films are all in their collection | (`question_id`, `film_id`) |
| `question_answers` | The correct answer, other acceptable answers, and wrong options, as text | indexed on `question_id` |
| `question_sources` | Source name, link and description for checking the answer | indexed on `question_id` |
| `question_attempts` | Every answer given: response, correct, credit (partial for ordering/matching/closest), the difficulty as the player experienced it, hints used, points | `id` |
| `question_flags` | Players' reports (incorrect, ambiguous, too obscure, other) and their resolution | `id` |

**Verification statuses:** `verified` (all evidence holds and confidence ≥ 0.7: playable), `approved` (playable after manual review, whatever the confidence), `needs_review` (confidence below 0.7: kept, never served), `flagged` (reported by a player: out of play until reviewed), `retired` (evidence no longer holds, or retired by a reviewer).

**Evidence** is a list such as `{"kind": "credit", "film_id": 12, "person_id": 3113, "job": "Director"}`, `{"kind": "fact", "film_id": 12, "fact_type": "color", "value": "black-and-white"}` or `{"kind": "film", "film_id": 12, "field": "year", "value": "1979"}`. Items with `"absent": true` must *not* exist: a wrong option must not secretly be right, an award "not won" must still be absent. Every new question is checked before it is stored, and the whole bank is re-checked whenever metadata changes; a question whose evidence fails is retired, and the next generation writes a corrected version under a versioned key (`colour:12#v2`).

**Deduplication:** `dedupe_key` is the template plus its subject (`director:12`, `actor_for_character:12:3113`, `odd_one_out:Director:3113`), so regenerating never duplicates a question, and usage statistics accumulate on one row.

### Source texts (AI questions)

| Table | Purpose | Key |
|---|---|---|
| `film_texts` | A film's Wikipedia plot section: article title, URL, revision id, text and its hash. A row with empty text records that no usable plot exists, so it isn't fetched again | (`film_id`, `source`, `section`) |
| `ai_generation_log` | One row per film run: model, input and output tokens, cost in US$, questions proposed and kept, and rejection reasons | `id` |

AI questions use evidence `{"kind": "text", "film_id": 12, "value": "<text hash>"}`, which holds only while that exact text is stored.

## Schema (Phase 4: solo games)

Migration `0006_games.sql`.

| Table | Purpose | Key |
|---|---|---|
| `games` | One per game: player, mode (`solo`), the setup chosen (`config` JSON: categories, difficulty, film filters, bonuses), the scoring rules in force (`scoring` JSON), question count, base points available, status (`active`, `finished`, `abandoned`), start and finish times | `id` |
| `game_questions` | The questions fixed when the game started, in order, with the difficulty the player saw and its base points | (`game_id`, `position`) |
| `game_answers` | Links each answer (`question_attempts` row) to its game position, with the response time, the streak before it and its total points including bonuses | (`game_id`, `position`) |
| `scoring_events` | Every component of every game score: `base`, `hint_penalty`, `speed`, `streak`, `no_hint` | `id` |

Statistics and history are computed from `question_attempts`, `game_answers` and `games`; there are no aggregate tables to keep in step.

## Schema (Phase 5: multiplayer)

Migrations `0007_scoring_kinds.sql` and `0008_rooms.sql`.

| Table | Purpose | Key |
|---|---|---|
| `multiplayer_rooms` | One per room: `code` (unique), current host, mode (`competitive`, `cooperative`, `head_to_head`), `config` JSON (categories, difficulty, count, time limit, reveal time, bonuses, steal, sudden death, lives), status (`lobby`, `playing`, `finished`, `abandoned`), shared films at the start, team score and lives left (cooperative), why it ended, timestamps | `id` |
| `room_players` | Who is in a room: the SHA-256 hash of their token, when they joined and left, their `games` row once it starts, final score and rank, and the question that knocked them out (sudden death) | (`room_id`, `user_id`) |
| `room_events` | Append-only log: created, joined, left, removed, connected, disconnected, started, question_closed, finished, with JSON detail | `id` |

Each player in a room gets an ordinary `games` row (`mode` set to the room's mode) with the same `game_questions`, so results, statistics and history work the same for room games. `scoring_events.kind` also allows `steal` and `stolen`; DuckDB can't change a CHECK constraint, so `0007` rebuilds that table.

`multiplayer_rooms.host_user_id` has no foreign key: the host changes when the host leaves, and DuckDB can't update a foreign-key column on a row other tables reference (see the DuckDB notes above).

### Coming in Phase 6

`player_statistics`, `achievements`, `player_achievements`, and an Elo-style rating for competitive games.
