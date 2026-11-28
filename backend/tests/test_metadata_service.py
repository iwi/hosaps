from app.matching.service import apply_match, unlink
from app.metadata.models import Fact
from app.metadata.service import EnrichmentRunner, persist_tmdb_details
from tests.conftest import FakeFacts, FakeProvider, cand, details, tv
from tests.test_matching import film_id, import_watched


def count(db, sql, params=()):
    return db.cursor().execute(sql, list(params)).fetchone()[0]


def setup_two_films(db, user_id):
    import_watched(db, user_id, "2020-01-01,Stalker,1979,https://boxd.it/a\n2020-01-01,Solaris,1972,https://boxd.it/b\n")
    s, o = film_id(db, "Stalker"), film_id(db, "Solaris")
    apply_match(db, s, cand(1398, "Stalker", 1979), status="matched", confidence=1.0)
    apply_match(db, o, cand(593, "Solaris", 1972), status="matched", confidence=1.0)
    return s, o


TARKOVSKY = (8452, "Andrei Tarkovsky")


def test_persist_is_idempotent_and_people_are_shared(db, user_id):
    s, o = setup_two_films(db, user_id)
    d = details(1398, directors=[TARKOVSKY], cast=[(1, "Aleksandr Kaydanovskiy", "Stalker")],
                facts=[("runtime", "162 min"), ("genre", "Drama")], images=3, imdb="tt0079944", wikidata="Q200437")
    assert persist_tmdb_details(db, s, d)
    assert persist_tmdb_details(db, s, d)  # refresh replaces, never duplicates
    assert persist_tmdb_details(db, o, details(593, directors=[TARKOVSKY]))
    assert count(db, "SELECT count(*) FROM film_credits WHERE film_id = ?", [s]) == 2
    assert count(db, "SELECT count(*) FROM film_metadata WHERE film_id = ?", [s]) == 2
    assert count(db, "SELECT count(*) FROM film_images WHERE film_id = ?", [s]) == 3
    assert count(db, "SELECT count(*) FROM people WHERE name = 'Andrei Tarkovsky'") == 1
    assert count(db, "SELECT count(DISTINCT film_id) FROM film_credits WHERE job = 'Director'") == 2
    ids = dict(db.cursor().execute("SELECT source, external_id FROM film_external_ids WHERE film_id = ?", [s]).fetchall())
    assert ids["imdb"] == "tt0079944" and ids["wikidata"] == "Q200437"
    # Facts carry the source's default reliability when the provider gives none.
    assert db.cursor().execute("SELECT DISTINCT source, confidence FROM film_metadata").fetchall() == [("tmdb", 0.85)]
    cov = db.cursor().execute("SELECT directors, cast_members, characters, stills FROM film_metadata_coverage WHERE film_id = ?", [s]).fetchone()
    assert cov == (1, 1, 1, 3)


def test_stale_details_are_not_stored(db, user_id):
    s, _ = setup_two_films(db, user_id)
    assert not persist_tmdb_details(db, s, details(999, directors=[TARKOVSKY]))  # not this film's TMDB id
    assert count(db, "SELECT count(*) FROM film_credits") == 0


def test_rematch_and_unlink_clear_metadata(db, user_id):
    s, _ = setup_two_films(db, user_id)
    persist_tmdb_details(db, s, details(1398, directors=[TARKOVSKY], images=2, wikidata="Q200437"))
    apply_match(db, s, tv(1398, "Stalker: The Series", 2030), status="manual", confidence=1.0)
    assert count(db, "SELECT count(*) FROM film_credits WHERE film_id = ?", [s]) == 0
    assert count(db, "SELECT count(*) FROM film_enrichment WHERE film_id = ?", [s]) == 0
    assert count(db, "SELECT count(*) FROM film_external_ids WHERE film_id = ? AND source = 'wikidata'", [s]) == 0
    persist_tmdb_details(db, s, details(1398, kind="tv", directors=[TARKOVSKY]))
    unlink(db, s)
    assert count(db, "SELECT count(*) FROM film_credits WHERE film_id = ?", [s]) == 0


def test_merge_drops_duplicate_metadata(db, user_id):
    s, o = setup_two_films(db, user_id)
    persist_tmdb_details(db, o, details(593, directors=[TARKOVSKY]))
    apply_match(db, o, cand(1398, "Stalker", 1979), status="manual", confidence=1.0)  # Solaris -> Stalker: merge
    assert db.cursor().execute("SELECT match_status FROM films WHERE id = ?", [o]).fetchone()[0] == "merged"
    assert count(db, "SELECT count(*) FROM film_credits WHERE film_id = ?", [o]) == 0


def test_runner_fetches_tmdb_then_wikidata(db, user_id):
    s, o = setup_two_films(db, user_id)
    provider = FakeProvider()
    provider.full[("tmdb", "1398")] = details(1398, directors=[TARKOVSKY], wikidata="Q200437")
    provider.full[("tmdb", "593")] = details(593, directors=[TARKOVSKY], imdb="tt0069293")  # no Wikidata id
    facts = FakeFacts(
        facts={"Q200437": [Fact("aspect_ratio", value_text="1.37:1", confidence=0.7)],
               "Q155653": [Fact("color", value_text="color")]},
        imdb={"tt0069293": "Q155653"},
    )
    runner = EnrichmentRunner(db, lambda: provider, lambda: facts)
    runner.run()
    assert runner.last_error is None and runner.processed == 4
    status = dict(db.cursor().execute("SELECT film_id || source, status FROM film_enrichment").fetchall())
    assert status == {f"{s}tmdb": "done", f"{o}tmdb": "done", f"{s}wikidata": "done", f"{o}wikidata": "done"}
    assert facts.requests == [["Q200437", "Q155653"]]  # one batched request
    rows = db.cursor().execute("SELECT film_id, fact_type, source, confidence FROM film_metadata ORDER BY film_id").fetchall()
    assert rows == [(s, "aspect_ratio", "wikidata", 0.7), (o, "color", "wikidata", 0.8)]
    # The Wikidata id found via IMDb is kept for next time.
    assert count(db, "SELECT count(*) FROM film_external_ids WHERE film_id = ? AND external_id = 'Q155653'", [o]) == 1
    runner.run()  # nothing left to do
    assert runner.processed == 0


def test_runner_records_missing_films(db, user_id):
    s, o = setup_two_films(db, user_id)
    provider = FakeProvider()  # TMDB has neither film any more
    EnrichmentRunner(db, lambda: provider, lambda: FakeFacts()).run()
    assert db.cursor().execute("SELECT DISTINCT status FROM film_enrichment").fetchall() == [("not_found",)]
