# Hosaps

**How well do you really know the films you've watched?**

Hosaps is a film quiz built from your own Letterboxd viewing history. Import your export, and Hosaps matches every film to a canonical record, then gathers its cast, crew, technical details, awards and images, recording where each fact came from. From that it writes tens of thousands of verified quiz questions, personalised to how well you know each film. Solo games add speed and streak bonuses, results compared with your earlier games, personal statistics and a full answer history. With friends, open a room: everyone plays on their own device, live, with questions only about films all of you have seen.

The full product specification is in [`hosaps prompt.md`](hosaps%20prompt.md).

## Status

| Phase | Scope | State |
|---|---|---|
| 1. Foundation | Project setup, DuckDB + migrations, player profiles, Letterboxd CSV import, TMDB film matching, collection browsing | **Done** |
| 2. Metadata | Cast/crew, technical data, awards, images, provenance (TMDB + Wikidata) | **Done** |
| 3. Question engine | Deterministic questions, 9 categories, 9 types, verification, personalised difficulty, hints, practice quiz | **Done** |
| 4. Solo mode | Saved, resumable games; film filters; speed, streak and no-hint bonuses; results; personal stats; question history | **Done** |
| 5. Multiplayer | Rooms with codes, a shared-film overview, live play over WebSockets; competitive (steals, sudden death), cooperative (lives, rising difficulty) and head-to-head; reconnection | **Done** |
| 6. Advanced | AI questions, Film Brain, achievements, daily challenge, Elo | Next |

## Quick start

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
cp .env.example .env        # then add your TMDB token
make install
```

Run the API and the web app in two terminals:

```bash
make backend                # http://127.0.0.1:8765  (API docs at /docs)
make frontend               # http://localhost:5173
```

Open http://localhost:5173, create a player and drop in your Letterboxd export. Matching, fetching film details and writing questions then run in the background (about 10 minutes for 1,400 films); after that, **Play** starts a quiz. To get the export: on letterboxd.com, go to **Settings → Data → Export your data**.

**Multiplayer on your home network:** run `make frontend-lan` instead of `make frontend`. It prints this computer's network address (such as `http://192.168.0.173:5173`). Everyone on the same network opens that address on their own computer, you included, so invite links work. Each player then creates a profile and imports their own Letterboxd export. If others can't connect, allow port 5173 in your firewall (for example `sudo ufw allow 5173/tcp`) and local network access in any VPN.

No export yet? Select all the files in [`sample_data/letterboxd-sample/`](sample_data/letterboxd-sample) and drop them in together. It's a synthetic 25-film history. It includes a deliberately fictional film, so you can see how unmatched films are handled.

## Tests

```bash
make test                   # backend pytest + frontend typecheck
```

The tests cover CSV parsing and validation, ZIP handling, idempotent re-imports, film resolution across players, TMDB matching (films and TV series) and duplicate merging, metadata parsing and storage (TMDB details, Wikidata claims, ranks and qualifiers), the enrichment runner, question generation and verification (including retirement when facts change), answer matching for every question type, personalised difficulty, scoring and bonuses, solo games (order, resuming, film filters, comparisons), statistics and history, database constraints, the HTTP clients (mocked) and the API end to end. The tests never call TMDB or Wikidata.

## Documentation

- [Architecture](docs/ARCHITECTURE.md): components, decisions and trade-offs
- [Database](docs/DATABASE.md): schema, migrations, backups
- [API](docs/API.md): endpoints. Interactive docs are at http://127.0.0.1:8765/docs while the backend runs.
- [Environment variables](.env.example)

## Data sources and attribution

- **Letterboxd:** the player's own data export only. Letterboxd's API is restricted to approved partners, and scraping is against its terms, so Hosaps doesn't use either.
- **TMDB:** film matching, titles, posters, stills, cast and crew, runtime, genres, companies, budget. *This product uses the TMDB API but is not endorsed or certified by TMDB.* The TMDB API is free for non-commercial use.
- **Wikidata (CC0):** aspect ratio, colour, film format, awards and nominations, filming and story locations, box office, adaptations and sequels. No key needed.
- **Wikipedia (CC BY-SA 4.0):** plot summaries used for AI-written plot questions, each linked back to the exact article revision.
- **Claude (Anthropic API, optional):** writes and checks plot questions from those summaries. Needs `ANTHROPIC_API_KEY`; runs only when started from the Questions page.
- Not used yet: MusicBrainz (soundtracks) and the IMDb non-commercial datasets. See the architecture doc.
