import pytest

from app.importers.letterboxd import parse_export
from app.importers.service import persist_export, start_import
from app.matching.matcher import decide, normalise_title, score, title_similarity
from app.matching.service import MatchingRunner, apply_match, match_film
from tests.conftest import FakeProvider, cand, tv


def import_watched(db, user_id, rows: str):
    files = {"watched.csv": ("Date,Name,Year,Letterboxd URI\n" + rows).encode()}
    persist_export(db, user_id, start_import(db, user_id, ["watched.csv"]), parse_export(files))


def film_id(db, title):
    return db.cursor().execute("SELECT id FROM films WHERE letterboxd_title = ?", [title]).fetchone()[0]


def test_normalise_title():
    assert normalise_title("Amélie") == "amelie"
    assert normalise_title("Paris, Texas") == "paris texas"
    assert normalise_title("Crouching Tiger & Hidden Dragon") == "crouching tiger and hidden dragon"


def test_title_similarity_handles_articles_and_accents():
    assert title_similarity("Amelie", "Amélie") == 1.0
    assert title_similarity("The Godfather", "Godfather") == 0.98
    assert title_similarity("Stalker", None) == 0.0


def test_year_matters():
    assert score("Solaris", 1972, cand(1, "Solaris", 1972)) > score("Solaris", 1972, cand(2, "Solaris", 2002))
    assert score("X", 1975, cand(1, "X", 1976)) > 0.9  # festival vs release year


def test_decide_matches_by_year():
    d = decide("Solaris", 1972, [cand(593, "Solaris", 1972), cand(2103, "Solaris", 2002)])
    assert d.status == "matched" and d.candidate.external_id == "593"


def test_decide_uses_original_title():
    d = decide("Le Fabuleux Destin d'Amélie Poulain", 2001, [cand(194, "Amélie", 2001, "Le Fabuleux Destin d'Amélie Poulain")])
    assert d.status == "matched"


def test_decide_ambiguous_on_tie():
    d = decide("Crash", 2004, [cand(1, "Crash", 2004, popularity=10), cand(2, "Crash", 2004, popularity=9)])
    assert d.status == "ambiguous" and d.candidate is None


def test_decide_popularity_breaks_lopsided_tie():
    d = decide("Parasite", 2019, [cand(1, "Parasite", 2019, popularity=100), cand(2, "Parasite", 2019, popularity=1)])
    assert d.status == "matched" and d.candidate.external_id == "1"


def test_decide_unmatched():
    assert decide("Nothing", 2000, []).status == "unmatched"
    assert decide("Completely Different", 2000, [cand(1, "Stalker", 1979)]).status == "unmatched"


def test_match_film_updates_canonical_record(db, user_id, fake_provider):
    import_watched(db, user_id, "2020-01-01,Solaris,1972,https://boxd.it/s\n2020-01-01,Nonexistent Film,2011,https://boxd.it/n\n")
    assert match_film(db, fake_provider, film_id(db, "Solaris")) == "matched"
    assert match_film(db, fake_provider, film_id(db, "Nonexistent Film")) == "unmatched"
    row = db.cursor().execute(
        "SELECT f.original_title, e.external_id FROM films f JOIN film_external_ids e ON e.film_id = f.id AND e.source = 'tmdb' WHERE f.letterboxd_title = 'Solaris'"
    ).fetchone()
    assert row == ("Солярис", "593")


def test_duplicates_are_merged(db, user_id):
    """Two Letterboxd rows resolving to the same TMDB film collapse into one canonical film."""
    import_watched(db, user_id, "2020-01-01,Amelie,2001,https://boxd.it/a1\n2020-01-01,Amélie,2001,https://boxd.it/a2\n")
    persist_export(db, user_id, start_import(db, user_id, ["r"]), parse_export({
        "ratings.csv": b"Date,Name,Year,Letterboxd URI,Rating\n2020-01-01,Amelie,2001,https://boxd.it/a1,4\n",
        "diary.csv": b"Date,Name,Year,Letterboxd URI,Rating,Rewatch,Tags,Watched Date\n2020-01-01,Amelie,2001,https://boxd.it/d1,4,,,2020-01-01\n",
    }))
    amelie = cand(194, "Amélie", 2001)
    first = apply_match(db, film_id(db, "Amélie"), amelie, status="matched", confidence=1)
    survivor = apply_match(db, film_id(db, "Amelie"), amelie, status="matched", confidence=1)
    assert survivor == first
    cur = db.cursor()
    assert cur.execute("SELECT count(*) FROM films WHERE match_status <> 'merged'").fetchone()[0] == 1
    assert cur.execute("SELECT merged_into FROM films WHERE match_status = 'merged'").fetchone()[0] == first
    assert cur.execute("SELECT count(*) FROM watched_films").fetchone()[0] == 1
    assert cur.execute("SELECT count(*) FROM film_ratings WHERE film_id = ?", [first]).fetchone()[0] == 1
    assert cur.execute("SELECT count(*) FROM diary_entries WHERE film_id = ?", [first]).fetchone()[0] == 1
    assert cur.execute("SELECT count(*) FROM film_external_ids WHERE source = 'letterboxd' AND film_id = ?", [first]).fetchone()[0] == 2


def test_runner_processes_all_pending(db, user_id, fake_provider):
    import_watched(db, user_id, "2020-01-01,Stalker,1979,https://boxd.it/1\n2020-01-01,Mulholland Drive,2001,https://boxd.it/2\n2020-01-01,Unknown,1999,https://boxd.it/3\n")
    runner = MatchingRunner(db, lambda: fake_provider)
    runner.run()
    statuses = dict(db.cursor().execute("SELECT letterboxd_title, match_status FROM films").fetchall())
    assert statuses == {"Stalker": "matched", "Mulholland Drive": "matched", "Unknown": "unmatched"}
    assert runner.processed == 3 and runner.last_error is None


def test_runner_stops_on_provider_error(db, user_id):
    from app.metadata.providers.base import ProviderError

    class Broken(FakeProvider):
        def search(self, title, year):
            raise ProviderError("TMDB returned 503")

    import_watched(db, user_id, "2020-01-01,Stalker,1979,https://boxd.it/1\n")
    runner = MatchingRunner(db, Broken)
    runner.run()
    assert runner.last_error == "TMDB returned 503"
    assert db.cursor().execute("SELECT match_status FROM films").fetchone()[0] == "pending"


def test_reimport_after_merge_resolves_to_survivor(db, user_id):
    import_watched(db, user_id, "2020-01-01,Amelie,2001,https://boxd.it/a1\n2020-01-01,Amélie,2001,https://boxd.it/a2\n")
    amelie = cand(194, "Amélie", 2001)
    first = apply_match(db, film_id(db, "Amélie"), amelie, status="matched", confidence=1)
    apply_match(db, film_id(db, "Amelie"), amelie, status="matched", confidence=1)
    import_watched(db, user_id, "2020-01-01,Amelie,2001,https://boxd.it/a1\n2020-01-01,Amelie,2001,\n")
    assert db.cursor().execute("SELECT count(*) FROM watched_films").fetchone()[0] == 1
    assert db.cursor().execute("SELECT film_id FROM watched_films").fetchone()[0] == first


def test_match_falls_back_to_tv_series(db, user_id):
    provider = FakeProvider([
        cand(1, "Dekalog: One", 1988), cand(2, "Dekalog: Two", 1988),
        tv(65942, "Dekalog", 1989, extra={"imdb_id": "tt0092337"}),
        cand(593, "Solaris", 1972),
        tv(9999, "Solaris", 1972),
    ])
    import_watched(db, user_id, "2020-01-01,Dekalog,1989,https://boxd.it/d\n2020-01-01,Solaris,1972,https://boxd.it/s\n")
    assert match_film(db, provider, film_id(db, "Dekalog")) == "matched"
    row = db.cursor().execute(
        "SELECT f.match_note, e.external_id, e.url FROM films f JOIN film_external_ids e ON e.film_id = f.id AND e.source = 'tmdb_tv' WHERE f.letterboxd_title = 'Dekalog'"
    ).fetchone()
    assert row == ("Matched to a TMDB TV series", "65942", "https://www.themoviedb.org/tv/65942")

    # A confident film match never looks at TV.
    provider.searches.clear()
    assert match_film(db, provider, film_id(db, "Solaris")) == "matched"
    assert provider.searches == [("Solaris", 1972)]
