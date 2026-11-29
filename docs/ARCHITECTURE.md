# Architecture

```
 Browser (React + TS + Tailwind, Vite)
     │  /api (HTTP, and a WebSocket per player in a multiplayer room)
     ▼
 FastAPI backend ── single process ──────────────────────────────
     api/          HTTP routes (thin)
     importers/    Letterboxd export → validated rows → DB
     matching/     (title, year) → canonical TMDB film
     metadata/     providers behind interfaces (TMDB, Wikidata), storage, background enrichment
     questions/    question templates, generation, verification, selection, answer checking
     ai/           AI plot questions: Wikipedia plot fetcher, Claude client, generate-and-check pipeline
     games/        solo games: start, answer in order, resume, results compared with earlier games
     stats/        personal statistics and answer history, computed in DuckDB from individual answers
     rooms/        multiplayer: rooms, codes and tokens, shared films (service); live game state and timers (engine)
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

**Metadata providers sit behind interfaces** (`metadata/models.py`, `metadata/providers/`), so sources can be swapped or added. Providers return source-neutral records (`FilmDetails`, `Credit`, `Fact`, `Image`), and `metadata/service.py` stores them.
- **TMDB** (`FilmDetailsProvider`): one request per film (`append_to_response=credits,images,external_ids,keywords`; `aggregate_credits` for TV) gives cast, crew, runtime, genres, companies, countries, languages, budget, keywords, posters, stills, and the film's IMDb and Wikidata ids.
- **Wikidata** (`FactsProvider`): `wbgetentities`, 50 films per request, then one request per 50 labels (cached). It adds aspect ratio, colour, film format, awards and nominations with their year, filming and story locations, box office, budget, source works, series and sequels. Films whose TMDB record has no Wikidata id are found by IMDb id (`haswbstatement:P345`), only when exactly one item matches.
- **Background enrichment:** after matching finishes, and at startup, `EnrichmentRunner` fetches films without metadata, alternating a TMDB batch and a Wikidata batch so facts show up during the run. A full first run for about 1,350 films takes around 8 minutes. It stops cleanly on shutdown and resumes at the next start. Stored details are dropped if the film was re-matched while they were being fetched.
- **Provenance:** every fact keeps its source, a link to check it, its retrieval time and a confidence score. Missing information stays missing, and nothing is inferred.
- **Not used yet:** MusicBrainz (soundtrack and song data; its film coverage is thin) and the IMDb non-commercial datasets (bulk credits and alternative titles), which add little now that TMDB credits are in.

**The question engine is deterministic.** Questions are written from stored metadata by small templates (`questions/templates/`), never invented.
- **Templates (42):** single-film ones (director, screenwriter, composer, cinematographer, editor, who played a character, which character an actor played, release year, runtime, colour, aspect ratio, film format, filming and story locations, source work, awards won or lost, which film won an award, production country, tagline, stills, textless posters, actor photos (images come at every level: posters are easy, stills and lead actors medium, zoomed close-ups of stills and posters and supporting actors hard, tighter still close-ups expert; the full image is shown after answering); and Story & Characters: synopsis with names hidden → film, character → film, which character is in a film, plot keywords → film) and collection ones built from each player's films (odd one out, the actor in all three films, chronological order, a director's films in order, match films to directors).
- **Categories and types:** templates declare one of 10 categories (Cast & Crew, Story & Characters, Music & Sound, Production, Technical, Cinematography, Awards & Reception, Connections, Posters & Images, Firsts & Lasts) and one of 9 types (multiple choice, true/false, free text, image, ordering, matching, closest wins, odd one out, connection). Quotes and Behind the Scenes need text sources and arrive with later AI work. Audio identification is deferred, as agreed.
- **Plausible but safe wrong answers:** an actor question's wrong options are other actors from the same film; crew options are people with the same job on films from a similar era; film options come from a similar era, or deliberately far from the year when the year decides the answer. Each wrong option is recorded as evidence that must stay false.
- **Reproducible:** each template seeds its randomness with the question's key, so the same data always yields the same question.
- **Verification** is described in the database doc. Questions below 0.7 confidence (unreferenced Wikidata facts used for "didn't win" questions, for example) are kept for manual review and never served.
- **Free-text answers** are matched leniently (`questions/text.py`): accents, case, punctuation, articles and titles are ignored, small typos are tolerated, "Last, First" works, nicknames count, and a surname alone is accepted when it identifies one person unambiguously.
- **Difficulty** is two-layered. The stored level reflects obscurity (a director is easy, an editor expert, a fifth-billed actor hard). For each player it then shifts by at most one level: easier for films they rated 4.5★ or more, liked, rewatched or reviewed, or in a category where they score 80%+; harder for films last seen over 8 years ago, or a category where they score 35% or less.
- **Look-alike options** make questions harder without changing what is asked. Stills, posters, taglines, synopses, characters and plot keywords each also come in an `_alike` version one level harder, whose wrong films look like the right one. Films must match on animation and on black-and-white versus colour (either alone would give the answer away), then score on release year, shared country, language and genre. The version is only made when three films score high enough, and its explanation says what the options share. Expert still close-ups also use look-alike options when there are enough.
- **Selection** prefers the requested difficulty, unseen questions, no film twice, a spread of categories, and at most a quarter of a quiz from any one template. Matching the level wins over variety: the template and film limits are relaxed before a level further away is used. The quiz response's `off_level` counts questions that still missed the requested level, and Play says so.
- **Hints** are progressive and template-specific (initials, another film by the same person, the decade, a range, striking out two wrong options). Each costs 25% of the points, up to 75%.
- **Scoring** (`questions/scoring.py`) is configurable: easy 100, medium 200, hard 300, expert 500, times partial credit, minus 25% per hint (at most 75%). In games, correct answers can also earn bonuses, as shares of the points before hints: up to +25% for speed (full within 5 seconds, nothing after 30), +10% per correct answer in a row before it (up to +50%), and +10% without hints. A game stores its scoring rules and every component of every score (`scoring_events`), so old results stay explainable when the rules change.
- **Solo games** (`games/service.py`) fix their questions and each question's difficulty when they start, so a game can be paused and resumed, and its results replayed exactly. Answers must come in order; each one is also a normal question attempt, so statistics don't depend on games. A player has one game in progress; starting another abandons it. Film filters (release years, genres, rating range, liked only, hand-picked films) limit questions to ones whose films all pass. Results compare the score with the player's other finished games: best, average, rank, previous game and the best game of the same length.
- **Multiplayer rooms** (`rooms/`). A host opens a room and shares its five-character code (no 0/O or 1/I/L). Joining returns a secret token; only its SHA-256 hash is stored. The browser keeps it per tab (so two tabs can be two players) and sends it as the first WebSocket message and in an `X-Room-Token` header, never in a URL.
  - **Shared films:** questions use only films every player has watched and that are matched; a question qualifies only if all its films are shared. The lobby shows the shared-film overview: counts, common directors, actors, decades and genres, the highest-rated shared films, and connections (a film you split over, ratings you agree on, films you all liked, how much of the smallest collection is shared, the oldest shared film). With fewer than 5 questions available, it says why and the host can change the settings.
  - **Same questions for everyone:** in a room each question is played at its own difficulty, without the personal adjustment solo play uses. Questions any player has seen come last.
  - **Central state:** each room being played is a `LiveRoom` in the backend process (`rooms/engine.py`), with an `asyncio` lock so messages are handled one at a time. The server owns the clock (response times are measured there, fixing the solo limitation for multiplayer), checks every answer and scores it. After every change each connected player is sent a full snapshot of what they may see: never the answer before the reveal, and no score changes while a question is open, since they'd show who was right.
  - **Never stuck:** a question closes when every connected player still in the game has answered, or when its timer runs out (30 s by default, 20 s head-to-head). The answer shows for 8 s, then the next question starts by itself; the host can skip ahead. A disconnected player just misses questions. If everyone disconnects, the room pauses before the next question and resumes when someone returns; after 10 minutes with nobody connected, a game in progress is closed. If the host leaves or disconnects, the next connected player becomes host.
  - **Reconnecting:** reloading the page reconnects with the saved token and gets the current snapshot, so nothing is lost. A player who lost their token rejoins with the code (rejoining issues a new token and invalidates the old one).
  - **Modes:** *competitive*: everyone answers, game bonuses apply (speed, streak, no hints), with optional *steals* (the fastest right answer takes 25% of the question's points from each wrong answer, never below zero) and *sudden death* (a wrong or missed answer knocks you out; the game ends with one player left). *Cooperative*: one team score; difficulty climbs from easy to expert unless the host fixes one; the team loses a life when fewer than half of those who answered are right, and the game ends at zero lives. *Head-to-head*: two players; only the first right answer scores, a wrong answer locks you out of that question, and the question closes as soon as someone is right.
  - **Records:** each player gets their own `games` row with the room's questions, so room answers appear in their results, stats and history. Every score component is a `scoring_events` row (`steal` and `stolen` included), and `room_events` logs joins, leaves, disconnections, questions and the end. Rooms that were mid-game when the server stopped are closed at startup (their timers lived in memory); lobbies survive.
- **Statistics** (`stats/service.py`) are computed on request from individual answers: accuracy by category, difficulty and decade, response times, score over time, actors recognised (from the credits questions rest on), directors whose films the player knows, and films missed most.
- **Runs automatically:** after metadata fetching finishes, and at startup, the bank is re-verified and new questions are written in the background. A first run over about 1,350 films writes around 46,000 questions in about 40 seconds; later runs take about 15 seconds.

**AI plot questions are grounded and double-checked** (`ai/`). Questions about specific events need text, so they're written by Claude from each film's English Wikipedia "Plot" section (fetched through the film's Wikidata item, pinned to the exact revision, CC BY-SA 4.0 and credited with a link).
- **The model may use only the summary.** Each question must carry a verbatim quote of the passage that answers it.
- **Code checks the quote** is in the stored text (whitespace and typography aside), and checks options are distinct and the answer isn't in the question.
- **A second, blind call** answers each question from the passage without being told the answer, and says whether the passage settles it. Only questions where it is certain and agrees are kept.
- **Kept questions** go into the bank like any other (category Story & Characters, template `ai_plot`, confidence 0.8). Their evidence is the hash of the source text, so if the text changes they are retired.
- **Cost control:** runs never start by themselves. The Questions page starts a run for 5, 25 or 100 films (best-known films first), shows progress and cost, and every film's token usage and cost are logged in `ai_generation_log`. Model: Claude Opus 5.5, with server-side refusal fallbacks enabled.

**No passwords yet.** Players are profiles. The frontend remembers the selected player in `localStorage`. A room is protected by its code plus per-player tokens, but anyone who can reach the server can pick any profile. Real authentication will be designed if Hosaps is ever hosted publicly.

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
- **Films not on TMDB can't be enriched:** some shorts and obscure works fall in this group. Players can skip them, and they'll be excluded from question generation.
- **Metadata quality varies:** fame drives coverage. Classics have awards and technical facts; obscure films may have only TMDB credits. Wikidata facts without references score lower so later phases can prefer well-sourced facts.
- **Solo response times come from the browser:** the solo speed bonus trusts the time the frontend measures. Rooms time answers on the server.
- **Rooms live in one process:** live room state is in memory, so the backend must stay a single process (it already must, for DuckDB), and a restart ends games in progress.
- **Room timing includes network delay:** a player on a slow connection loses a fraction of a second on the speed bonus.
- **Achievements aren't built yet:** they're in Phase 6, and can be computed from the answers and games already stored.
- **Story, quotes, trivia and soundtracks aren't in the database yet:** no reliable structured source covers them. They are planned for the Phase 6 AI questions, grounded in fetched source text.
- **Docker isn't tested yet:** the app is Docker-compatible (one process plus a data volume), but Docker isn't installed on the development machine.
