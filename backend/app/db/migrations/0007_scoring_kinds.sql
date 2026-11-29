-- New scoring components for multiplayer: points taken by a steal, and the points a
-- player lost to one. DuckDB can't change a CHECK constraint, so the table is rebuilt.
CREATE TABLE scoring_events_new (
    id          INTEGER PRIMARY KEY DEFAULT nextval('scoring_events_id_seq'),
    game_id     INTEGER NOT NULL REFERENCES games(id),
    position    INTEGER NOT NULL,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    kind        VARCHAR NOT NULL CHECK (kind IN ('base', 'hint_penalty', 'speed', 'streak', 'no_hint', 'steal', 'stolen')),
    points      INTEGER NOT NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT current_timestamp
);
INSERT INTO scoring_events_new SELECT * FROM scoring_events;
DROP TABLE scoring_events;
ALTER TABLE scoring_events_new RENAME TO scoring_events;
CREATE INDEX scoring_events_game_idx ON scoring_events(game_id);
