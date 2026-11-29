-- Solo games: what was asked, how each answer scored, and every scoring event.
--
-- A game fixes its questions when it starts, so it can be resumed and its results
-- compared with the player's earlier games. Answers still go to question_attempts
-- (one row per answer); game_answers links them to the game with the response time.

CREATE SEQUENCE games_id_seq START 1;
CREATE TABLE games (
    id              INTEGER PRIMARY KEY DEFAULT nextval('games_id_seq'),
    user_id         INTEGER NOT NULL REFERENCES users(id),
    mode            VARCHAR NOT NULL DEFAULT 'solo',
    config          JSON NOT NULL,                     -- what the player chose: categories, difficulty, film filters…
    scoring         JSON NOT NULL,                     -- the scoring rules in force, so old games stay explainable
    question_count  INTEGER NOT NULL,
    max_points      INTEGER NOT NULL,                  -- base points available, before bonuses
    status          VARCHAR NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'finished', 'abandoned')),
    started_at      TIMESTAMP NOT NULL DEFAULT current_timestamp,
    finished_at     TIMESTAMP
);
CREATE INDEX games_user_idx ON games(user_id);

CREATE TABLE game_questions (
    game_id      INTEGER NOT NULL REFERENCES games(id),
    position     INTEGER NOT NULL,                     -- 0-based order in the game
    question_id  INTEGER NOT NULL REFERENCES questions(id),
    difficulty   VARCHAR NOT NULL,                     -- as this player experienced it when the game started
    base_points  INTEGER NOT NULL,
    PRIMARY KEY (game_id, position)
);

CREATE TABLE game_answers (
    game_id      INTEGER NOT NULL REFERENCES games(id),
    position     INTEGER NOT NULL,
    attempt_id   INTEGER NOT NULL REFERENCES question_attempts(id),
    response_ms  INTEGER,                              -- from the question appearing to the answer being sent
    streak       INTEGER NOT NULL DEFAULT 0,           -- correct answers in a row before this one
    total_points INTEGER NOT NULL,                     -- with bonuses
    PRIMARY KEY (game_id, position)
);

-- Every component of every score: base, hint penalty and each bonus.
CREATE SEQUENCE scoring_events_id_seq START 1;
CREATE TABLE scoring_events (
    id          INTEGER PRIMARY KEY DEFAULT nextval('scoring_events_id_seq'),
    game_id     INTEGER NOT NULL REFERENCES games(id),
    position    INTEGER NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        VARCHAR NOT NULL CHECK (kind IN ('base', 'hint_penalty', 'speed', 'streak', 'no_hint')),
    points      INTEGER NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX scoring_events_game_idx ON scoring_events(game_id);
