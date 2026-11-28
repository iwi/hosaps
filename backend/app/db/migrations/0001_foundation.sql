-- Phase 1: players, canonical films, Letterboxd viewing history, imports.
--
-- DuckDB notes:
--  * Surrogate keys use sequences.
--  * DuckDB executes UPDATEs on indexed columns as delete+insert, which can trip
--    foreign-key checks. So we never UPDATE primary/unique key columns of a
--    referenced table; mutable data lives in non-indexed columns.
--  * DuckDB cannot delete a parent row in the same transaction that removed its
--    children, so duplicate films are marked 'merged' rather than deleted.

CREATE TABLE metadata_sources (
    id           VARCHAR PRIMARY KEY,          -- 'letterboxd', 'tmdb', 'wikidata', 'imdb'
    name         VARCHAR NOT NULL,
    homepage     VARCHAR,
    licence      VARCHAR,
    attribution  VARCHAR,
    reliability  DOUBLE NOT NULL DEFAULT 0.8   -- 0..1, default trust for facts from this source
);

INSERT INTO metadata_sources VALUES
  ('letterboxd', 'Letterboxd', 'https://letterboxd.com', 'User data export', 'Viewing history from the player''s Letterboxd export', 0.9),
  ('tmdb', 'The Movie Database', 'https://www.themoviedb.org', 'TMDB API terms (non-commercial)', 'This product uses the TMDB API but is not endorsed or certified by TMDB.', 0.85),
  ('wikidata', 'Wikidata', 'https://www.wikidata.org', 'CC0', 'Data from Wikidata', 0.8),
  ('imdb', 'IMDb non-commercial datasets', 'https://developer.imdb.com/non-commercial-datasets/', 'Personal and non-commercial use', 'Information courtesy of IMDb (https://www.imdb.com). Used with permission.', 0.85);

CREATE SEQUENCE users_id_seq START 1;
CREATE TABLE users (
    id            INTEGER PRIMARY KEY DEFAULT nextval('users_id_seq'),
    display_name  VARCHAR NOT NULL UNIQUE,
    created_at    TIMESTAMP NOT NULL DEFAULT current_timestamp
);

CREATE SEQUENCE letterboxd_accounts_id_seq START 1;
CREATE TABLE letterboxd_accounts (
    id              INTEGER PRIMARY KEY DEFAULT nextval('letterboxd_accounts_id_seq'),
    user_id         INTEGER NOT NULL UNIQUE REFERENCES users(id),
    username        VARCHAR,
    joined_on       DATE,
    last_import_id  INTEGER,
    created_at      TIMESTAMP NOT NULL DEFAULT current_timestamp,
    updated_at      TIMESTAMP NOT NULL DEFAULT current_timestamp
);

-- One canonical record per film, shared by every player.
CREATE SEQUENCE films_id_seq START 1;
CREATE TABLE films (
    id                 INTEGER PRIMARY KEY DEFAULT nextval('films_id_seq'),
    title              VARCHAR NOT NULL,       -- display title (TMDB title once matched)
    original_title     VARCHAR,
    year               INTEGER,
    letterboxd_title   VARCHAR NOT NULL,       -- as it appeared in the export
    letterboxd_year    INTEGER,
    overview           VARCHAR,
    poster_path        VARCHAR,                -- TMDB image path
    backdrop_path      VARCHAR,
    original_language  VARCHAR,
    match_status       VARCHAR NOT NULL DEFAULT 'pending'
        CHECK (match_status IN ('pending', 'matched', 'manual', 'ambiguous', 'unmatched', 'ignored', 'merged')),
    match_confidence   DOUBLE,
    match_candidates   JSON,                   -- top candidates when ambiguous/unmatched
    match_note         VARCHAR,
    merged_into        INTEGER,                -- set when this record turned out to duplicate another film
    matched_at         TIMESTAMP,
    created_at         TIMESTAMP NOT NULL DEFAULT current_timestamp,
    updated_at         TIMESTAMP NOT NULL DEFAULT current_timestamp
);

-- Identifiers in other systems. (source, external_id) is globally unique, so a
-- Letterboxd film URI or TMDB id always resolves to exactly one canonical film.
CREATE TABLE film_external_ids (
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    external_id   VARCHAR NOT NULL,
    film_id       INTEGER NOT NULL REFERENCES films(id),
    url           VARCHAR,
    retrieved_at  TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (source, external_id)
);
CREATE INDEX film_external_ids_film_idx ON film_external_ids(film_id);

CREATE SEQUENCE imports_id_seq START 1;
CREATE TABLE imports (
    id           INTEGER PRIMARY KEY DEFAULT nextval('imports_id_seq'),
    user_id      INTEGER NOT NULL REFERENCES users(id),
    source       VARCHAR NOT NULL DEFAULT 'letterboxd_csv',
    filenames    VARCHAR[],
    status       VARCHAR NOT NULL DEFAULT 'processing'
        CHECK (status IN ('processing', 'completed', 'failed')),
    summary      JSON,
    error        VARCHAR,
    started_at   TIMESTAMP NOT NULL DEFAULT current_timestamp,
    finished_at  TIMESTAMP
);
CREATE INDEX imports_user_idx ON imports(user_id);

CREATE SEQUENCE import_issues_id_seq START 1;
CREATE TABLE import_issues (
    id          INTEGER PRIMARY KEY DEFAULT nextval('import_issues_id_seq'),
    import_id   INTEGER NOT NULL REFERENCES imports(id),
    file        VARCHAR,
    row_number  INTEGER,
    severity    VARCHAR NOT NULL CHECK (severity IN ('error', 'warning', 'info')),
    message     VARCHAR NOT NULL,
    raw         JSON
);
CREATE INDEX import_issues_import_idx ON import_issues(import_id);

-- A film is in a player's collection when it appears here.
CREATE TABLE watched_films (
    user_id              INTEGER NOT NULL REFERENCES users(id),
    film_id              INTEGER NOT NULL REFERENCES films(id),
    logged_on            DATE,                 -- 'Date' column of watched.csv (date marked watched)
    liked                BOOLEAN NOT NULL DEFAULT false,
    first_import_id      INTEGER,
    last_seen_import_id  INTEGER,              -- lets us spot films missing from newer exports
    created_at           TIMESTAMP NOT NULL DEFAULT current_timestamp,
    updated_at           TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (user_id, film_id)
);
CREATE INDEX watched_films_film_idx ON watched_films(film_id);

-- Each logged viewing (diary.csv). Letterboxd URI here identifies the diary entry, not the film.
CREATE SEQUENCE diary_entries_id_seq START 1;
CREATE TABLE diary_entries (
    id              INTEGER PRIMARY KEY DEFAULT nextval('diary_entries_id_seq'),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    film_id         INTEGER NOT NULL REFERENCES films(id),
    entry_key       VARCHAR NOT NULL,          -- Letterboxd entry URI, or a derived key
    watched_on      DATE,
    logged_on       DATE,
    rating          DECIMAL(2, 1) CHECK (rating IS NULL OR (rating >= 0.5 AND rating <= 5)),
    rewatch         BOOLEAN NOT NULL DEFAULT false,
    tags            VARCHAR[],
    import_id       INTEGER,
    created_at      TIMESTAMP NOT NULL DEFAULT current_timestamp,
    UNIQUE (user_id, entry_key)
);
CREATE INDEX diary_entries_film_idx ON diary_entries(film_id);

CREATE TABLE film_ratings (
    user_id     INTEGER NOT NULL REFERENCES users(id),
    film_id     INTEGER NOT NULL REFERENCES films(id),
    rating      DECIMAL(2, 1) NOT NULL CHECK (rating >= 0.5 AND rating <= 5),
    rated_on    DATE,
    import_id   INTEGER,
    updated_at  TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (user_id, film_id)
);

CREATE SEQUENCE film_reviews_id_seq START 1;
CREATE TABLE film_reviews (
    id            INTEGER PRIMARY KEY DEFAULT nextval('film_reviews_id_seq'),
    user_id       INTEGER NOT NULL REFERENCES users(id),
    film_id       INTEGER NOT NULL REFERENCES films(id),
    entry_key     VARCHAR NOT NULL,
    review_text   VARCHAR NOT NULL,            -- plain text (HTML stripped on import)
    rating        DECIMAL(2, 1),
    watched_on    DATE,
    published_on  DATE,
    import_id     INTEGER,
    created_at    TIMESTAMP NOT NULL DEFAULT current_timestamp,
    UNIQUE (user_id, entry_key)
);
CREATE INDEX film_reviews_film_idx ON film_reviews(film_id);

-- One row per player per film with everything the collection screen needs.
CREATE VIEW user_film_collection AS
SELECT
    w.user_id,
    w.film_id,
    w.logged_on,
    w.liked,
    r.rating,
    (r.rating IS NOT NULL)                    AS is_rated,
    COALESCE(rv.review_count, 0) > 0          AS is_reviewed,
    COALESCE(d.diary_count, 0)                AS diary_count,
    COALESCE(d.rewatch_count, 0) > 0          AS is_rewatched,
    d.first_watched_on,
    d.last_watched_on,
    COALESCE(d.last_watched_on, w.logged_on)  AS last_activity_on,
    f.match_status IN ('matched', 'manual')   AS is_matched,
    (SELECT count(*) FROM watched_films o WHERE o.film_id = w.film_id AND o.user_id <> w.user_id)
                                              AS shared_with_count
FROM watched_films w
JOIN films f ON f.id = w.film_id
LEFT JOIN film_ratings r ON r.user_id = w.user_id AND r.film_id = w.film_id
LEFT JOIN (
    SELECT user_id, film_id, count(*) AS diary_count,
           count(*) FILTER (WHERE rewatch) AS rewatch_count,
           min(watched_on) AS first_watched_on, max(watched_on) AS last_watched_on
    FROM diary_entries GROUP BY user_id, film_id
) d ON d.user_id = w.user_id AND d.film_id = w.film_id
LEFT JOIN (
    SELECT user_id, film_id, count(*) AS review_count FROM film_reviews GROUP BY user_id, film_id
) rv ON rv.user_id = w.user_id AND rv.film_id = w.film_id;
