# API

While the backend is running, interactive OpenAPI docs are at http://127.0.0.1:8765/docs. All routes are under `/api` and return JSON. Errors look like `{"detail": "message"}`.

## Meta

| Method | Path | |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/config` | Non-secret settings for the frontend (`tmdb_configured`, image base URL) |

## Players

| Method | Path | |
|---|---|---|
| GET | `/api/users` | List players, with film counts and Letterboxd username |
| POST | `/api/users` | Create a player: `{"display_name": "Ana"}`. Returns 409 if the name is taken |
| GET | `/api/users/{id}` | Profile: collection stats, recent diary entries, films per decade |

## Imports

| Method | Path | |
|---|---|---|
| POST | `/api/users/{id}/imports` | Multipart upload, field `files`. Accepts a Letterboxd `.zip`, its CSV files, or both. Returns the import report. Returns 422 for unreadable uploads and 413 if the upload is too large |
| GET | `/api/users/{id}/imports` | Import history |
| GET | `/api/imports/{import_id}` | Report: summary counts, row-level issues, and match status of the imported films |

## Films

| Method | Path | |
|---|---|---|
| GET | `/api/users/{id}/films` | A player's collection. Query parameters are listed below the table |
| GET | `/api/films/{film_id}?user_id=` | Film detail, external IDs, `media_type` (`movie`, `tv` or null when unmatched), who watched it, plus the player's diary, rating and reviews when `user_id` is given |
| GET | `/api/films/{film_id}/search?q=&year=` | Live TMDB lookup for manual matching. `q` can be a title, a TMDB film or TV link (`themoviedb.org/movie/1398-…`, `themoviedb.org/tv/65942-…`), `tmdb:1398`, `tv:65942`, or a bare film id. A link or prefixed id is looked up directly (404 if it doesn't exist; 422 for person or collection links). A bare number is looked up as a film id *and* searched as a title, because some titles are numbers (*1917*). Title searches cover films and TV series, ranked together. Each result has `matched_by` (`tmdb_id` or `search`) and `media_type` (`movie` or `tv`) |
| POST | `/api/films/{film_id}/match` | `{"action": "match", "tmdb_id": 1398}` (add `"media_type": "tv"` for a TV series), `{"action": "ignore"}`, `{"action": "unmatch"}` (unlinks a wrong match) or `{"action": "retry"}` |
| GET | `/api/matching/status?user_id=` | Background matcher state and counts per match status |
| POST | `/api/matching/run` | Start matching any pending films |

Query parameters for `/api/users/{id}/films`:
- `q`: text search over titles.
- `filter`: one of `rated`, `unrated`, `reviewed`, `liked`, `rewatched`, `shared`, `matched`, `needs_review`.
- `sort`: one of `recent`, `title`, `year`, `year_asc`, `rating`, `watches`.
- `decade`: e.g. `1970`.
- `limit` and `offset`: paging.

## Metadata and people

| Method | Path | |
|---|---|---|
| GET | `/api/films/{film_id}/metadata` | Everything fetched for a film: `key_crew` (director, writers, cinematographer, composer… in display order), `cast` (with characters; episode counts for TV), full `crew`, `facts` grouped by type, `images` (`posters`, `stills`), `enrichment` (what was fetched from each source, and when) and `coverage` (counts used to decide which questions are possible) |
| POST | `/api/films/{film_id}/metadata/refresh` | Fetch the film's metadata again. 409 if the film isn't matched |
| GET | `/api/people/{person_id}?user_id=` | A person and all their credits on films in Hosaps; `watched` marks the player's films |
| GET | `/api/users/{id}/people?role=&limit=` | The people behind most of a player's films, with the player's average rating for their films. `role`: `director`, `cast` (top 15 billed), `writer`, `cinematographer`, `composer`, `editor` |
| GET | `/api/enrichment/status?user_id=` | Background fetching progress: `running`, `stage` (`tmdb` or `wikidata`), `matched_films`, `tmdb_pending`, counts per source and status, `last_error` |
| POST | `/api/enrichment/run` | Start fetching metadata for films that don't have it yet |

Each fact looks like:

```json
{"value_text": "Palme d'Or", "value_num": null, "value_date": null, "entity_id": "Q179808",
 "qualifiers": {"year": 2018}, "source": "wikidata",
 "source_url": "https://www.wikidata.org/wiki/Q…#P166", "confidence": 0.85, "retrieved_at": "…"}
```

## Questions and quizzes

| Method | Path | |
|---|---|---|
| GET | `/api/questions/config` | Categories, question types, difficulty levels and the scoring rules |
| POST | `/api/users/{id}/quiz` | A personalised set of questions. Body: `count` (1–50), `categories`, `difficulty` (global, or null for mixed), `category_difficulty` (per category), `types`, `seed`. Answers are never included. Each question has its personal `difficulty`, `points` and `hint_count`; image questions may carry `image.crop` (`x`, `y`, `zoom`) to show a close-up. `off_level` counts questions that missed the requested level because too few matched |
| GET | `/api/questions/{id}/hints?upto=n` | The first *n* hints, weakest first. A hint may include `eliminate` (option ids to strike out) |
| POST | `/api/questions/{id}/answer` | `{"user_id": 1, "response": …, "hints_used": 0}`. Checks, scores and records the answer, then reveals the correct answer, explanation, extra info, sources and films |
| POST | `/api/questions/{id}/flag` | `{"user_id": 1, "reason": "incorrect" \| "ambiguous" \| "too_obscure" \| "other", "note": "…"}`. Takes the question out of play until reviewed |
| POST | `/api/questions/{id}/review` | `{"action": "approve" \| "retire"}`. Manual review; resolves open flags |
| GET | `/api/questions/{id}` | Full record including answer, evidence, hints, flags (for review, not for play) |
| GET | `/api/questions?status=&category=&template=&film_id=&q=` | Browse the bank (flagged and needs-review first) |
| GET | `/api/question-bank/stats?user_id=` | Counts by status, category, type, difficulty and template; questions playable by the player; generator state |
| POST | `/api/question-bank/generate` | Re-verify the bank and generate questions for new metadata (background) |

Response shapes by question type:

| Type | `response` | Credit |
|---|---|---|
| `multiple_choice`, `true_false`, `image`, `odd_one_out`, `connection` | `{"option": "b"}` | 1 or 0 |
| `free_text` | `{"text": "tarkovsky"}` | 1 or 0, with lenient matching |
| `ordering` | `{"order": ["c", "a", "d", "b"]}` | share of items in the right place |
| `matching` | `{"pairs": {"f0": "c", "f1": "a", …}}` | share of correct pairs |
| `closest` | `{"value": 162}` | 1 within tolerance, then falling linearly to 0 |

## Solo games, statistics and history

| Method | Path | |
|---|---|---|
| GET | `/api/users/{id}/games/options` | What the film filters can offer: `genres` (with film counts), `year_min`, `year_max`, `rated_films` |
| POST | `/api/users/{id}/games/preview` | Body: `categories`, `difficulty`, `category_difficulty`, `films` (filter). Returns how many `questions` and `films` the setup draws from |
| POST | `/api/users/{id}/games` | Start a game (abandoning any in progress). Body as preview, plus `count` (1–50), `types`, `bonuses` (default true), `seed`. `films` takes `year_from`, `year_to`, `genres` (any of), `rating_min`, `rating_max`, `liked_only`, `film_ids`. Returns the game; 409 if nothing matches |
| GET | `/api/users/{id}/games/active` | The game in progress, or null |
| GET | `/api/users/{id}/games?limit=50` | Finished games, newest first, with score, correct answers, accuracy and average response time |
| GET | `/api/games/{id}` | The game: setup, scoring rules, questions (results for answered ones, never answers to the rest), `position`, `score`, `streak` |
| POST | `/api/games/{id}/answer` | `{"user_id": 1, "position": 0, "response": {...}, "hints_used": 0, "response_ms": 4200}`. Answers must come in order (409 otherwise, or once the game is over). Returns the reveal plus `breakdown` (base, hint_penalty, speed, streak, no_hint), `total_points`, `streak` and `finished` |
| POST | `/api/games/{id}/abandon` | `{"user_id": 1}` |
| GET | `/api/games/{id}/summary` | Results: totals, points by component, accuracy by category, every question with the player's answer, the reveal and its score, and `comparison` with the player's other finished games (best, average, rank, previous, best of the same length) |
| GET | `/api/users/{id}/stats` | Totals, accuracy by category, difficulty and decade, best and weakest category (from 5 answers), response times, score over time, actors recognised, directors known best, films missed most |
| GET | `/api/users/{id}/history?result=correct\|wrong&category=&limit=50&offset=0` | Every answer, newest first, with the question, correct answer, points and game |
| GET | `/api/users/{id}/history/{attempt_id}` | One past answer: the question as shown, the player's response and the full reveal |

## AI plot questions

| Method | Path | |
|---|---|---|
| POST | `/api/ai-questions/run` | `{"user_id": 1, "films": 5}`. Writes plot questions for up to that many of the player's films, best-known first, in the background. **Costs API credit.** 409 if a run is in progress |
| GET | `/api/ai-questions/status?user_id=` | `running`, `current_run` (films done, kept, rejected by reason, cost), `totals` over all runs (including average cost per film), `films_waiting`, `key_configured`, `model`, `last_error` |
| GET | `/api/ai-questions/pending?user_id=&limit=20` | The player's films that have no plot text yet, best-known first: `film_id`, `label`, `wikidata_id` |
| POST | `/api/ai-questions/import` | `{"film_id": 1, "questions": [...]}`, in the same shape the API pipeline produces. For questions written in a Claude Code session, at no API cost. The server fetches the Wikipedia plot itself and applies the same quote and structure checks; there is no blind check, so kept questions get confidence 0.75. Returns each question's rejection reason, if any |
