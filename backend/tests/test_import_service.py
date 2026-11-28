import duckdb
import pytest

from app.importers.letterboxd import parse_export
from app.importers.service import persist_export, start_import
from tests.conftest import sample_files


def run_import(db, user_id, files=None):
    files = files or sample_files()
    import_id = start_import(db, user_id, list(files))
    return persist_export(db, user_id, import_id, parse_export(files))


def count(db, sql, params=()):
    return db.cursor().execute(sql, list(params)).fetchone()[0]


def test_first_import_populates_collection(db, user_id):
    s = run_import(db, user_id)
    assert (s.new_films, s.added_to_collection, s.ratings, s.diary_entries_new, s.reviews_new) == (25, 25, 23, 20, 3)
    assert count(db, "SELECT count(*) FROM watched_films WHERE user_id = ?", [user_id]) == 25
    assert count(db, "SELECT count(*) FROM watched_films WHERE liked") == 6
    assert count(db, "SELECT username FROM letterboxd_accounts WHERE user_id = ?", [user_id]) == "hosaps_sample"


def test_reimport_is_idempotent(db, user_id):
    run_import(db, user_id)
    s = run_import(db, user_id)
    assert (s.new_films, s.added_to_collection, s.diary_entries_new, s.reviews_new) == (0, 0, 0, 0)
    assert s.diary_entries_updated == 20
    for table, n in [("films", 25), ("watched_films", 25), ("film_ratings", 23), ("diary_entries", 20), ("film_reviews", 3)]:
        assert count(db, f"SELECT count(*) FROM {table}") == n, table


def test_reimport_updates_and_preserves(db, user_id):
    run_import(db, user_id)
    newer = {
        "watched.csv": b"Date,Name,Year,Letterboxd URI\n2019-03-02,Stalker,1979,https://boxd.it/2bNa\n2025-01-01,Nosferatu,2024,https://boxd.it/new1\n",
        "ratings.csv": b"Date,Name,Year,Letterboxd URI,Rating\n2025-01-02,Stalker,1979,https://boxd.it/2bNa,4\n",
    }
    s = run_import(db, user_id, newer)
    assert (s.new_films, s.added_to_collection) == (1, 1)
    # Films absent from the newer, partial export are preserved.
    assert count(db, "SELECT count(*) FROM watched_films WHERE user_id = ?", [user_id]) == 26
    rating = db.cursor().execute(
        "SELECT r.rating FROM film_ratings r JOIN films f ON f.id = r.film_id WHERE f.letterboxd_title = 'Stalker'"
    ).fetchone()[0]
    assert float(rating) == 4.0


def test_two_players_share_canonical_films(db, user_id):
    other = db.cursor().execute("INSERT INTO users (display_name) VALUES ('Bea') RETURNING id").fetchone()[0]
    run_import(db, user_id)
    s = run_import(db, other, {"watched.csv": b"Date,Name,Year,Letterboxd URI\n2020-01-01,Stalker,1979,https://boxd.it/2bNa\n2020-01-01,Ran,1985,\n"})
    assert (s.new_films, s.existing_films) == (0, 2)  # by URI, and by title+year without URI
    assert count(db, "SELECT count(*) FROM films") == 25
    shared = db.cursor().execute(
        "SELECT count(*) FROM user_film_collection WHERE user_id = ? AND shared_with_count > 0", [user_id]
    ).fetchone()[0]
    assert shared == 2


def test_diary_only_film_is_added(db, user_id):
    s = run_import(db, user_id, {"diary.csv": b"Date,Name,Year,Letterboxd URI,Rating,Rewatch,Tags,Watched Date\n2024-01-01,Ran,1985,https://boxd.it/e1,4,,,2023-12-31\n"})
    assert s.added_to_collection == 1
    row = db.cursor().execute("SELECT diary_count, first_watched_on FROM user_film_collection").fetchone()
    assert row[0] == 1 and str(row[1]) == "2023-12-31"


def test_issues_are_stored(db, user_id):
    files = {"ratings.csv": b"Date,Name,Year,Letterboxd URI,Rating\n2020-01-01,X,2000,https://boxd.it/a,9\n2020-01-01,Y,2000,https://boxd.it/b,3\n"}
    s = run_import(db, user_id, files)
    assert s.errors == 1
    assert count(db, "SELECT count(*) FROM import_issues WHERE severity = 'error'") == 1


def test_foreign_keys_enforced(db, user_id):
    with pytest.raises(duckdb.ConstraintException):
        db.cursor().execute("INSERT INTO watched_films (user_id, film_id) VALUES (?, 9999)", [user_id])
    with pytest.raises(duckdb.ConstraintException):
        db.cursor().execute("INSERT INTO film_ratings (user_id, film_id, rating) VALUES (9999, 1, 3)")


def test_rating_check_constraint(db, user_id):
    run_import(db, user_id)
    with pytest.raises(duckdb.ConstraintException):
        db.cursor().execute("INSERT INTO film_ratings (user_id, film_id, rating) VALUES (?, 25, 7)", [user_id])
