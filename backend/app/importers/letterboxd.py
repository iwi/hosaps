"""Parsing and validation of the official Letterboxd data export.

Letterboxd (Settings → Data → Export your data) produces a ZIP containing, among others:

    watched.csv     Date, Name, Year, Letterboxd URI
    ratings.csv     Date, Name, Year, Letterboxd URI, Rating
    diary.csv       Date, Name, Year, Letterboxd URI, Rating, Rewatch, Tags, Watched Date
    reviews.csv     Date, Name, Year, Letterboxd URI, Rating, Rewatch, Review, Tags, Watched Date
    likes/films.csv Date, Name, Year, Letterboxd URI
    profile.csv     Date Joined, Username, ...

Gotcha: in watched/ratings/likes the URI identifies the *film*; in diary/reviews it
identifies the *diary entry or review*. Files are therefore joined on (Name, Year),
and the film URI is taken from watched/ratings/likes.

This module is pure: bytes in, `ParsedExport` out. Persistence lives in `service.py`.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from html import unescape
from pathlib import PurePosixPath

FilmKey = tuple[str, int | None]  # (Name, Year) as written in the export

KNOWN_FILES = {
    "watched.csv": "watched",
    "ratings.csv": "ratings",
    "diary.csv": "diary",
    "reviews.csv": "reviews",
    "likes/films.csv": "likes",
    "profile.csv": "profile",
}
# Folders inside an export whose files must never be mistaken for the root ones.
EXPORT_SUBFOLDERS = {"deleted", "orphaned", "lists", "likes"}
REQUIRED_COLUMNS = {
    "watched": {"Name", "Year"},
    "likes": {"Name", "Year"},
    "ratings": {"Name", "Year", "Rating"},
    "diary": {"Name", "Year"},
    "reviews": {"Name", "Year", "Review"},
    "profile": {"Username"},
}
MAX_REVIEW_CHARS = 20_000
MAX_NAME_CHARS = 500
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ImportFileError(ValueError):
    """The upload as a whole cannot be processed."""


@dataclass
class Issue:
    severity: str  # 'error' | 'warning' | 'info'
    message: str
    file: str | None = None
    row_number: int | None = None
    raw: dict | None = None


@dataclass
class WatchedRow:
    key: FilmKey
    film_uri: str | None
    logged_on: date | None


@dataclass
class RatingRow:
    key: FilmKey
    film_uri: str | None
    rating: Decimal
    rated_on: date | None


@dataclass
class DiaryRow:
    key: FilmKey
    entry_key: str
    watched_on: date | None
    logged_on: date | None
    rating: Decimal | None
    rewatch: bool
    tags: list[str]


@dataclass
class ReviewRow:
    key: FilmKey
    entry_key: str
    text: str
    rating: Decimal | None
    watched_on: date | None
    published_on: date | None


@dataclass
class ParsedExport:
    files: list[str] = field(default_factory=list)
    username: str | None = None
    joined_on: date | None = None
    watched: list[WatchedRow] = field(default_factory=list)
    ratings: list[RatingRow] = field(default_factory=list)
    diary: list[DiaryRow] = field(default_factory=list)
    reviews: list[ReviewRow] = field(default_factory=list)
    liked: set[FilmKey] = field(default_factory=set)
    issues: list[Issue] = field(default_factory=list)

    def film_uris(self) -> dict[FilmKey, str]:
        """Film URI for each (Name, Year), from the files where the URI is a film URI."""
        uris: dict[FilmKey, str] = {}
        for row in [*self.watched, *self.ratings]:
            if row.film_uri:
                uris.setdefault(row.key, row.film_uri)
        return uris

    def all_film_keys(self) -> list[FilmKey]:
        seen: dict[FilmKey, None] = {}
        for row in [*self.watched, *self.ratings, *self.diary, *self.reviews]:
            seen.setdefault(row.key, None)
        return list(seen)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "error")


# --- entry points -----------------------------------------------------------


def read_upload(uploads: list[tuple[str, bytes]], max_unzipped_bytes: int) -> dict[str, bytes]:
    """Turn uploaded files (a ZIP export and/or loose CSVs) into {export-path: bytes}."""
    files: dict[str, bytes] = {}
    for filename, data in uploads:
        if filename.lower().endswith(".zip") or data[:4] == b"PK\x03\x04":
            files.update(_read_zip(data, max_unzipped_bytes))
        elif filename.lower().endswith(".csv"):
            files[normalise_export_path(filename)] = data
        else:
            raise ImportFileError(f"{filename}: expected a Letterboxd .zip export or .csv files")
    if not files:
        raise ImportFileError("No CSV files found in the upload")
    return files


def parse_export(files: dict[str, bytes]) -> ParsedExport:
    out = ParsedExport()
    for path, data in sorted(files.items(), key=lambda kv: _file_order(kv[0])):
        try:
            text = _decode(data)
        except UnicodeDecodeError:
            out.issues.append(Issue("error", "File is not valid UTF-8 text", file=path))
            continue
        reader = csv.DictReader(io.StringIO(text))
        columns = {c.strip() for c in (reader.fieldnames or []) if c}
        kind = detect_kind(path, columns)
        if kind is None:
            out.issues.append(Issue("info", "Skipped: not a file Hosaps imports", file=path))
            continue
        missing = REQUIRED_COLUMNS[kind] - columns
        if missing:
            out.issues.append(
                Issue("error", f"Missing required column(s): {', '.join(sorted(missing))}", file=path)
            )
            continue
        out.files.append(path)
        _parse_rows(kind, path, reader, out)
    if not out.files:
        raise ImportFileError("None of the uploaded files look like a Letterboxd export")
    return out


def detect_kind(path: str, columns: set[str]) -> str | None:
    """Identify a file by its export path, falling back to its header row."""
    normalised = path.lower().lstrip("./")
    if normalised in KNOWN_FILES:
        return KNOWN_FILES[normalised]
    if normalised == "films.csv":  # likes/films.csv uploaded on its own
        return "likes"
    if "/" in normalised:  # lists/, deleted/, orphaned/ … are not imported
        return None
    if "Username" in columns and "Date Joined" in columns:
        return "profile"
    if not {"Name", "Year"} <= columns:
        return None
    if "Review" in columns:
        return "reviews"
    if "Watched Date" in columns or "Rewatch" in columns:
        return "diary"
    if "Rating" in columns:
        return "ratings"
    if "like" in normalised:
        return "likes"
    if "watchlist" in normalised:
        return None
    return "watched"


# --- row parsing --------------------------------------------------------------


def _parse_rows(kind: str, path: str, reader: csv.DictReader, out: ParsedExport) -> None:
    seen_keys: set[FilmKey] = set()
    for line_no, raw in enumerate(reader, start=2):  # header is line 1
        row = {(k or "").strip(): clean_text(v or "") for k, v in raw.items()}
        try:
            if kind == "profile":
                out.username = row.get("Username") or None
                out.joined_on = parse_date(row.get("Date Joined"))
                continue
            key = _film_key(row)
            if kind == "watched":
                if key in seen_keys:
                    out.issues.append(Issue("warning", f"Duplicate film row for {fmt_key(key)}; kept the first", path, line_no, row))
                    continue
                seen_keys.add(key)
                out.watched.append(WatchedRow(key, _uri(row), parse_date(row.get("Date"))))
            elif kind == "likes":
                out.liked.add(key)
            elif kind == "ratings":
                rating = parse_rating(row.get("Rating"))
                if rating is None:
                    raise ValueError("Rating is empty")
                if key in seen_keys:
                    out.issues.append(Issue("warning", f"Duplicate rating for {fmt_key(key)}; kept the first", path, line_no, row))
                    continue
                seen_keys.add(key)
                out.ratings.append(RatingRow(key, _uri(row), rating, parse_date(row.get("Date"))))
            elif kind == "diary":
                watched_on = parse_date(row.get("Watched Date"))
                out.diary.append(
                    DiaryRow(
                        key=key,
                        entry_key=_uri(row) or f"{fmt_key(key)}@{watched_on or row.get('Date') or line_no}",
                        watched_on=watched_on,
                        logged_on=parse_date(row.get("Date")),
                        rating=parse_rating(row.get("Rating")),
                        rewatch=row.get("Rewatch", "").lower() in {"yes", "true", "1"},
                        tags=[t.strip() for t in row.get("Tags", "").split(",") if t.strip()],
                    )
                )
            elif kind == "reviews":
                text = html_to_text(row.get("Review", ""))
                if not text:
                    raise ValueError("Review text is empty")
                if len(text) > MAX_REVIEW_CHARS:
                    text = text[:MAX_REVIEW_CHARS]
                    out.issues.append(Issue("warning", "Review truncated", path, line_no))
                out.reviews.append(
                    ReviewRow(
                        key=key,
                        entry_key=_uri(row) or f"{fmt_key(key)}@review{line_no}",
                        text=text,
                        rating=parse_rating(row.get("Rating")),
                        watched_on=parse_date(row.get("Watched Date")),
                        published_on=parse_date(row.get("Date")),
                    )
                )
        except ValueError as exc:
            out.issues.append(Issue("error", str(exc), path, line_no, row))


def _film_key(row: dict[str, str]) -> FilmKey:
    name = row.get("Name", "")
    if not name:
        raise ValueError("Film name is empty")
    if len(name) > MAX_NAME_CHARS:
        raise ValueError("Film name is too long")
    year_text = row.get("Year", "")
    if not year_text:
        return (name, None)
    if not year_text.isdigit() or not 1870 <= int(year_text) <= 2100:
        raise ValueError(f"Invalid year {year_text!r}")
    return (name, int(year_text))


def _uri(row: dict[str, str]) -> str | None:
    uri = row.get("Letterboxd URI", "")
    if not uri:
        return None
    if not re.match(r"^https?://(boxd\.it|letterboxd\.com)/", uri):
        raise ValueError(f"Unexpected Letterboxd URI {uri!r}")
    return uri


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        raise ValueError(f"Invalid date {value!r} (expected YYYY-MM-DD)") from None


def parse_rating(value: str | None) -> Decimal | None:
    if not value:
        return None
    try:
        rating = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"Invalid rating {value!r}") from None
    if not (Decimal("0.5") <= rating <= 5) or (rating * 2) % 1 != 0:
        raise ValueError(f"Rating {value!r} must be 0.5–5 in half-star steps")
    return rating


def clean_text(value: str) -> str:
    return _CONTROL_CHARS.sub("", unicodedata.normalize("NFC", value)).strip()


def html_to_text(value: str) -> str:
    """Letterboxd exports reviews with light HTML; store plain text."""
    text = re.sub(r"(?i)<br\s*/?>|</p>\s*<p>", "\n", value)
    text = re.sub(r"<[^>]+>", "", text)
    text = unescape(text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def fmt_key(key: FilmKey) -> str:
    return f"{key[0]} ({key[1]})" if key[1] else key[0]


# --- helpers ------------------------------------------------------------------


def _read_zip(data: bytes, max_unzipped_bytes: int) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ImportFileError("The ZIP file is corrupt or not a ZIP") from None
    files: dict[str, bytes] = {}
    total = 0
    with archive:
        for info in archive.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".csv"):
                continue
            parts = PurePosixPath(info.filename).parts
            if info.filename.startswith("/") or ".." in parts:
                continue  # never trust archive paths
            total += info.file_size
            if total > max_unzipped_bytes:
                raise ImportFileError("ZIP contents are too large")
            files[normalise_export_path(info.filename)] = archive.read(info)
    return files


def normalise_export_path(filename: str) -> str:
    """Path of a file relative to the export root.

    Exports are often unpacked into (or zipped with) a top-level folder, so
    `letterboxd-x-2026/likes/films.csv` → `likes/films.csv`. Only one leading
    folder is stripped, so `deleted/diary.csv` stays put and is not imported.
    """
    parts = [p for p in PurePosixPath(filename.replace("\\", "/")).parts if p not in ("", ".")]
    if not parts:
        return filename
    path = "/".join(parts)
    if path in KNOWN_FILES or len(parts) == 1:
        return path
    stripped = "/".join(parts[1:])
    if parts[0].lower() not in EXPORT_SUBFOLDERS and stripped in KNOWN_FILES:
        return stripped
    return path


def _decode(data: bytes) -> str:
    return data.decode("utf-8-sig")


def _file_order(path: str) -> int:
    order = ["profile.csv", "watched.csv", "ratings.csv", "diary.csv", "reviews.csv", "likes/films.csv"]
    return order.index(path) if path in order else len(order)
