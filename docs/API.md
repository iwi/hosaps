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
