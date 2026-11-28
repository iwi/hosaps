from decimal import Decimal

import pytest

from app.importers.letterboxd import (
    ImportFileError, detect_kind, html_to_text, parse_export, parse_rating, read_upload,
)
from tests.conftest import sample_files, sample_zip


def test_parses_sample_export():
    parsed = parse_export(sample_files())
    assert parsed.username == "hosaps_sample"
    assert len(parsed.watched) == 25
    assert len(parsed.ratings) == 23
    assert len(parsed.diary) == 20
    assert len(parsed.reviews) == 3
    assert ("Stalker", 1979) in parsed.liked
    assert parsed.issues == []


def test_film_uri_comes_from_watched_not_diary():
    parsed = parse_export(sample_files())
    uris = parsed.film_uris()
    assert uris[("Stalker", 1979)] == "https://boxd.it/2bNa"
    stalker_diary = [d for d in parsed.diary if d.key == ("Stalker", 1979)]
    assert {d.entry_key for d in stalker_diary} == {"https://boxd.it/e2bNa", "https://boxd.it/eR1a"}
    assert any(d.rewatch for d in stalker_diary)


def test_comma_in_title_survives_csv_quoting():
    parsed = parse_export(sample_files())
    assert ("Paris, Texas", 1984) in parsed.all_film_keys()


def test_zip_with_top_level_folder_is_flattened():
    files = read_upload([("export.zip", sample_zip())], 10**8)
    assert {"watched.csv", "diary.csv", "likes/films.csv", "profile.csv"} <= set(files)


def test_zip_path_traversal_is_ignored():
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.csv", "Name,Year\nX,2000\n")
        zf.writestr("watched.csv", "Date,Name,Year,Letterboxd URI\n2020-01-01,X,2000,https://boxd.it/a\n")
    assert set(read_upload([("e.zip", buf.getvalue())], 10**8)) == {"watched.csv"}


def test_zip_bomb_guard():
    with pytest.raises(ImportFileError):
        read_upload([("export.zip", sample_zip())], max_unzipped_bytes=100)


def test_rejects_non_letterboxd_files():
    with pytest.raises(ImportFileError):
        read_upload([("notes.txt", b"hello")], 10**8)
    with pytest.raises(ImportFileError):
        parse_export({"random.csv": b"a,b\n1,2\n"})


def test_row_validation_reports_errors_and_keeps_good_rows():
    csv = (
        "Date,Name,Year,Letterboxd URI,Rating\n"
        "2020-01-01,Good,2000,https://boxd.it/a,4.5\n"
        "2020-01-01,Bad Rating,2000,https://boxd.it/b,4.3\n"
        "2020-01-01,,2000,https://boxd.it/c,3\n"
        "not-a-date,Bad Date,2000,https://boxd.it/d,3\n"
        "2020-01-01,Bad Year,20x0,https://boxd.it/e,3\n"
        "2020-01-01,Bad URI,2000,javascript:alert(1),3\n"
    )
    parsed = parse_export({"ratings.csv": csv.encode()})
    assert [r.key for r in parsed.ratings] == [("Good", 2000)]
    assert parsed.error_count == 5
    assert {i.row_number for i in parsed.issues} == {3, 4, 5, 6, 7}


def test_duplicate_rows_are_warned_and_deduplicated():
    csv = "Date,Name,Year,Letterboxd URI\n2020-01-01,X,2000,https://boxd.it/a\n2020-02-01,X,2000,https://boxd.it/a\n"
    parsed = parse_export({"watched.csv": csv.encode()})
    assert len(parsed.watched) == 1
    assert parsed.issues[0].severity == "warning"


def test_missing_required_column():
    parsed_files = {"ratings.csv": b"Date,Name,Year\n", "watched.csv": b"Date,Name,Year\n2020-01-01,X,2000\n"}
    parsed = parse_export(parsed_files)
    assert any("Missing required column" in i.message for i in parsed.issues)


def test_bom_and_film_without_year():
    csv = "﻿Date,Name,Year,Letterboxd URI\n2020-01-01,Untitled Short,,https://boxd.it/z\n"
    parsed = parse_export({"watched.csv": csv.encode("utf-8")})
    assert parsed.watched[0].key == ("Untitled Short", None)


@pytest.mark.parametrize("path,cols,kind", [
    ("diary.csv", set(), "diary"),
    ("my-export.csv", {"Name", "Year", "Review"}, "reviews"),
    ("x.csv", {"Name", "Year", "Watched Date", "Rewatch"}, "diary"),
    ("x.csv", {"Name", "Year", "Rating"}, "ratings"),
    ("films.csv", {"Name", "Year"}, "likes"),
    ("watchlist.csv", {"Name", "Year"}, None),
    ("lists/favourites.csv", {"Name", "Year"}, None),
    ("x.csv", {"Name", "Year"}, "watched"),
])
def test_detect_kind(path, cols, kind):
    assert detect_kind(path, cols) == kind


def test_parse_rating():
    assert parse_rating("5") == Decimal("5")
    assert parse_rating("0.5") == Decimal("0.5")
    assert parse_rating("") is None
    for bad in ["0", "5.5", "3.25", "abc"]:
        with pytest.raises(ValueError):
            parse_rating(bad)


def test_review_html_is_stripped():
    assert html_to_text("A<br />B &amp; <i>C</i><script>x</script>") == "A\nB & Cx"


@pytest.mark.parametrize("given,expected", [
    ("watched.csv", "watched.csv"),
    ("letterboxd-ana-2026/watched.csv", "watched.csv"),
    ("letterboxd-ana-2026/likes/films.csv", "likes/films.csv"),
    ("letterboxd-ana-2026/deleted/diary.csv", "letterboxd-ana-2026/deleted/diary.csv"),
    ("deleted/diary.csv", "deleted/diary.csv"),
    ("C:\\Users\\ana\\diary.csv", "C:/Users/ana/diary.csv"),
])
def test_normalise_export_path(given, expected):
    from app.importers.letterboxd import normalise_export_path
    assert normalise_export_path(given) == expected


def test_deleted_entries_in_folder_upload_are_not_imported():
    files = read_upload([
        ("export/watched.csv", b"Date,Name,Year,Letterboxd URI\n2020-01-01,X,2000,https://boxd.it/a\n"),
        ("export/deleted/diary.csv", b"Date,Name,Year,Letterboxd URI,Rating,Rewatch,Tags,Watched Date\n2020-01-01,Y,2001,https://boxd.it/b,3,,,2020-01-01\n"),
    ], 10**8)
    parsed = parse_export(files)
    assert parsed.all_film_keys() == [("X", 2000)]
