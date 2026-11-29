-- Multiplayer rooms (Phase 5).
--
-- A room is joined with its code; each player gets a secret token (only its hash is
-- stored) that the browser presents to reconnect. While a room plays, the live state
-- (timers, who has answered) is held in memory by the backend; what happened is written
-- here as it happens. Every player in a room gets their own `games` row with the same
-- questions, so multiplayer answers appear in each player's results, stats and history.

-- (An early draft of migration 0007 created these tables during development; they held
-- nothing, so they are rebuilt here with the host column fixed.)
DROP TABLE IF EXISTS room_events;
DROP TABLE IF EXISTS room_players;
DROP TABLE IF EXISTS multiplayer_rooms;
DROP SEQUENCE IF EXISTS room_events_id_seq;
DROP SEQUENCE IF EXISTS rooms_id_seq;

CREATE SEQUENCE rooms_id_seq START 1;
CREATE TABLE multiplayer_rooms (
    id            INTEGER PRIMARY KEY DEFAULT nextval('rooms_id_seq'),
    code          VARCHAR NOT NULL UNIQUE,              -- what players type to join
    -- No foreign key: DuckDB can't update a foreign-key column on a row other tables
    -- reference, and the host changes when the host leaves.
    host_user_id  INTEGER NOT NULL,
    mode          VARCHAR NOT NULL CHECK (mode IN ('competitive', 'cooperative', 'head_to_head')),
    config        JSON NOT NULL,                        -- categories, difficulty, length, timer, options
    status        VARCHAR NOT NULL DEFAULT 'lobby' CHECK (status IN ('lobby', 'playing', 'finished', 'abandoned')),
    shared_films  INTEGER,                              -- films everyone had watched when the game started
    team_score    INTEGER,                              -- cooperative only
    lives_left    INTEGER,                              -- cooperative only
    end_reason    VARCHAR,                              -- 'completed', 'out_of_lives', 'last_player_standing', 'everyone_left'…
    created_at    TIMESTAMP NOT NULL DEFAULT current_timestamp,
    started_at    TIMESTAMP,
    finished_at   TIMESTAMP
);

CREATE TABLE room_players (
    room_id       INTEGER NOT NULL REFERENCES multiplayer_rooms(id),
    user_id       INTEGER NOT NULL REFERENCES users(id),
    token_hash    VARCHAR NOT NULL,                     -- sha256 of the player's room token
    joined_at     TIMESTAMP NOT NULL DEFAULT current_timestamp,
    left_at       TIMESTAMP,                            -- left or was removed by the host
    game_id       INTEGER REFERENCES games(id),         -- this player's game, once the room starts
    final_score   INTEGER,
    final_rank    INTEGER,
    eliminated_at INTEGER,                              -- sudden death: the question that knocked them out
    PRIMARY KEY (room_id, user_id)
);

-- What happened in a room, in order: joins, leaves, disconnections, questions, the end.
CREATE SEQUENCE room_events_id_seq START 1;
CREATE TABLE room_events (
    id          INTEGER PRIMARY KEY DEFAULT nextval('room_events_id_seq'),
    room_id     INTEGER NOT NULL REFERENCES multiplayer_rooms(id),
    user_id     INTEGER,
    kind        VARCHAR NOT NULL,
    detail      JSON,
    created_at  TIMESTAMP NOT NULL DEFAULT current_timestamp
);
CREATE INDEX room_events_room_idx ON room_events(room_id);
