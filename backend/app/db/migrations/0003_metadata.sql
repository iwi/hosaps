-- Phase 2: film metadata with provenance.
--
-- Every row below records where it came from (`source`), when (`retrieved_at`)
-- and, for facts, how much to trust it (`confidence`). Missing information is
-- simply absent: nothing is filled in or guessed.
--
-- Refreshing a film replaces its rows for that source (delete + insert), so
-- these tables use surrogate keys and plain indexes rather than unique keys
-- (DuckDB checks unique keys eagerly within a transaction).

CREATE SEQUENCE people_id_seq START 1;
CREATE TABLE people (
    id                    INTEGER PRIMARY KEY DEFAULT nextval('people_id_seq'),
    name                  VARCHAR NOT NULL,
    profile_path          VARCHAR,             -- TMDB image path
    known_for_department  VARCHAR,
    gender                VARCHAR,             -- 'female' | 'male' | 'non-binary' | NULL (unknown)
    created_at            TIMESTAMP NOT NULL DEFAULT current_timestamp,
    updated_at            TIMESTAMP NOT NULL DEFAULT current_timestamp
);

-- TMDB person ids are shared by film and TV credits.
CREATE TABLE person_external_ids (
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    external_id   VARCHAR NOT NULL,
    person_id     INTEGER NOT NULL REFERENCES people(id),
    PRIMARY KEY (source, external_id)
);
CREATE INDEX person_external_ids_person_idx ON person_external_ids(person_id);

CREATE SEQUENCE film_credits_id_seq START 1;
CREATE TABLE film_credits (
    id             INTEGER PRIMARY KEY DEFAULT nextval('film_credits_id_seq'),
    film_id        INTEGER NOT NULL REFERENCES films(id),
    person_id      INTEGER NOT NULL REFERENCES people(id),
    credit_type    VARCHAR NOT NULL CHECK (credit_type IN ('cast', 'crew')),
    department     VARCHAR,                    -- crew: 'Directing', 'Writing', 'Camera', 'Sound', …
    job            VARCHAR,                    -- crew: 'Director', 'Screenplay', 'Director of Photography', …
    character      VARCHAR,                    -- cast: character name(s)
    billing_order  INTEGER,                    -- cast: 0 = top billed
    episode_count  INTEGER,                    -- TV series only
    source         VARCHAR NOT NULL REFERENCES metadata_sources(id),
    retrieved_at   TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX film_credits_film_idx ON film_credits(film_id);
CREATE INDEX film_credits_person_idx ON film_credits(person_id);

-- One row per fact ("film_metadata" in the specification's entity list).
-- fact_type examples: runtime, genre, country, language, production_company,
-- budget, box_office, aspect_ratio, color, film_format, filming_location,
-- narrative_location, award, nomination, based_on, series, follows, keyword…
CREATE SEQUENCE film_metadata_id_seq START 1;
CREATE TABLE film_metadata (
    id            INTEGER PRIMARY KEY DEFAULT nextval('film_metadata_id_seq'),
    film_id       INTEGER NOT NULL REFERENCES films(id),
    fact_type     VARCHAR NOT NULL,
    value_text    VARCHAR,                     -- human-readable value ("1.85:1", "Academy Award for Best Picture")
    value_num     DOUBLE,                      -- numeric value where meaningful (minutes, amounts)
    value_date    DATE,
    entity_id     VARCHAR,                     -- the value's id in its source ('Q21037379', 'company/5')
    qualifiers    JSON,                        -- context: {"year": 1973, "currency": "United States dollar", "place": "worldwide"}
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    source_url    VARCHAR,                     -- where a person can check the fact
    confidence    DOUBLE NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    retrieved_at  TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX film_metadata_film_idx ON film_metadata(film_id);
CREATE INDEX film_metadata_type_idx ON film_metadata(fact_type);

CREATE SEQUENCE film_images_id_seq START 1;
CREATE TABLE film_images (
    id            INTEGER PRIMARY KEY DEFAULT nextval('film_images_id_seq'),
    film_id       INTEGER NOT NULL REFERENCES films(id),
    kind          VARCHAR NOT NULL CHECK (kind IN ('poster', 'backdrop')),   -- backdrops are stills from the film
    file_path     VARCHAR NOT NULL,            -- TMDB image path
    width         INTEGER,
    height        INTEGER,
    language      VARCHAR,                     -- NULL = no text in the image
    vote_average  DOUBLE,
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    retrieved_at  TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX film_images_film_idx ON film_images(film_id);

-- Which sources have been fetched for each film, and how it went.
CREATE TABLE film_enrichment (
    film_id     INTEGER NOT NULL REFERENCES films(id),
    source      VARCHAR NOT NULL REFERENCES metadata_sources(id),
    status      VARCHAR NOT NULL CHECK (status IN ('done', 'not_found', 'failed')),
    error       VARCHAR,
    fetched_at  TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (film_id, source)
);

-- What each film has, for choosing which questions are possible (Phase 3).
CREATE VIEW film_metadata_coverage AS
SELECT
    f.id AS film_id,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.job = 'Director') AS directors,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.credit_type = 'cast') AS cast_members,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.credit_type = 'cast' AND c.character IS NOT NULL) AS characters,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.department = 'Writing') AS writers,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.job = 'Director of Photography') AS cinematographers,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.job IN ('Original Music Composer', 'Music')) AS composers,
    (SELECT count(*) FROM film_credits c WHERE c.film_id = f.id AND c.job = 'Editor') AS editors,
    (SELECT count(DISTINCT fact_type) FROM film_metadata m WHERE m.film_id = f.id) AS fact_types,
    (SELECT count(*) FROM film_metadata m WHERE m.film_id = f.id AND m.fact_type IN ('award', 'nomination')) AS awards,
    (SELECT count(*) FROM film_images i WHERE i.film_id = f.id AND i.kind = 'backdrop') AS stills,
    (SELECT count(*) FROM film_images i WHERE i.film_id = f.id AND i.kind = 'poster') AS posters
FROM films f
WHERE f.match_status IN ('matched', 'manual');
