-- Phase 3: the question bank.
--
-- Questions are canonical (shared by all players) and generated from stored
-- metadata. Each one records the evidence it rests on, so it can be re-verified
-- whenever metadata changes; a question whose evidence no longer holds is retired.

CREATE SEQUENCE questions_id_seq START 1;
CREATE TABLE questions (
    id                   INTEGER PRIMARY KEY DEFAULT nextval('questions_id_seq'),
    dedupe_key           VARCHAR NOT NULL UNIQUE,   -- template + subject, so the same question is never generated twice
    template             VARCHAR NOT NULL,          -- generator that made it, e.g. 'director'
    category             VARCHAR NOT NULL,          -- 'cast_crew', 'technical', 'awards', …
    question_type        VARCHAR NOT NULL CHECK (question_type IN (
                             'multiple_choice', 'true_false', 'free_text', 'image', 'ordering',
                             'matching', 'closest', 'odd_one_out', 'connection')),
    difficulty           VARCHAR NOT NULL CHECK (difficulty IN ('easy', 'medium', 'hard', 'expert')),
    prompt               VARCHAR NOT NULL,
    payload              JSON NOT NULL,             -- what the player sees: options, image, items, unit…
    answer               JSON NOT NULL,             -- private: correct option / order / pairs / value
    explanation          VARCHAR NOT NULL,
    extra_info           VARCHAR,                   -- an interesting related fact shown after answering
    hints                JSON NOT NULL,             -- progressive hints, weakest first
    evidence             JSON NOT NULL,             -- facts the answer depends on (re-checked on verification)
    confidence           DOUBLE NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    verification_status  VARCHAR NOT NULL CHECK (verification_status IN (
                             'verified', 'approved', 'needs_review', 'flagged', 'retired')),
    verification_note    VARCHAR,
    times_used           INTEGER NOT NULL DEFAULT 0,
    times_correct        INTEGER NOT NULL DEFAULT 0,
    created_at           TIMESTAMP NOT NULL DEFAULT current_timestamp,
    last_verified_at     TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX questions_category_idx ON questions(category);

-- The films a question is about (one, or several for connection/ordering questions).
CREATE TABLE question_films (
    question_id  INTEGER NOT NULL REFERENCES questions(id),
    film_id      INTEGER NOT NULL REFERENCES films(id),
    PRIMARY KEY (question_id, film_id)
);
CREATE INDEX question_films_film_idx ON question_films(film_id);

-- Correct answer, other acceptable answers, and wrong options, as text.
CREATE TABLE question_answers (
    question_id  INTEGER NOT NULL REFERENCES questions(id),
    kind         VARCHAR NOT NULL CHECK (kind IN ('correct', 'accepted', 'distractor')),
    answer_text  VARCHAR NOT NULL,
    position     INTEGER NOT NULL
);
CREATE INDEX question_answers_question_idx ON question_answers(question_id);

-- Where the answer can be checked.
CREATE TABLE question_sources (
    question_id   INTEGER NOT NULL REFERENCES questions(id),
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    url           VARCHAR,
    description   VARCHAR NOT NULL,
    retrieved_at  TIMESTAMP
);
CREATE INDEX question_sources_question_idx ON question_sources(question_id);

-- Every answer a player gives, in practice or (from Phase 4) in games.
CREATE SEQUENCE question_attempts_id_seq START 1;
CREATE TABLE question_attempts (
    id            INTEGER PRIMARY KEY DEFAULT nextval('question_attempts_id_seq'),
    question_id   INTEGER NOT NULL REFERENCES questions(id),
    user_id       INTEGER NOT NULL REFERENCES users(id),
    response      JSON NOT NULL,
    is_correct    BOOLEAN NOT NULL,
    credit        DOUBLE NOT NULL,                  -- 0..1; partial credit for ordering, matching, closest
    difficulty    VARCHAR NOT NULL,                 -- the difficulty as this player experienced it
    hints_used    INTEGER NOT NULL DEFAULT 0,
    points        INTEGER NOT NULL DEFAULT 0,
    answered_at   TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX question_attempts_user_idx ON question_attempts(user_id);
CREATE INDEX question_attempts_question_idx ON question_attempts(question_id);

-- Players' reports of wrong or ambiguous questions.
CREATE SEQUENCE question_flags_id_seq START 1;
CREATE TABLE question_flags (
    id           INTEGER PRIMARY KEY DEFAULT nextval('question_flags_id_seq'),
    question_id  INTEGER NOT NULL REFERENCES questions(id),
    user_id      INTEGER REFERENCES users(id),
    reason       VARCHAR NOT NULL CHECK (reason IN ('incorrect', 'ambiguous', 'too_obscure', 'other')),
    note         VARCHAR,
    created_at   TIMESTAMP NOT NULL DEFAULT current_timestamp,
    resolved_at  TIMESTAMP,
    resolution   VARCHAR                            -- 'approved' | 'retired'
);
CREATE INDEX question_flags_question_idx ON question_flags(question_id);
