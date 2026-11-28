-- Source texts for AI-written questions, and a log of what generating them cost.
--
-- AI questions may only use facts from a stored source text: every question quotes
-- the passage that answers it, and that quote is checked against the text.

INSERT INTO metadata_sources VALUES
  ('wikipedia', 'Wikipedia', 'https://en.wikipedia.org', 'CC BY-SA 4.0',
   'Plot summaries from Wikipedia, licensed under CC BY-SA 4.0.', 0.8);

CREATE TABLE film_texts (
    film_id       INTEGER NOT NULL REFERENCES films(id),
    source        VARCHAR NOT NULL REFERENCES metadata_sources(id),
    section       VARCHAR NOT NULL,          -- 'plot'
    title         VARCHAR NOT NULL,          -- article title
    url           VARCHAR NOT NULL,
    revision_id   BIGINT,                    -- the exact revision the text came from
    text          VARCHAR NOT NULL,
    text_hash     VARCHAR NOT NULL,
    retrieved_at  TIMESTAMP NOT NULL DEFAULT current_timestamp,
    PRIMARY KEY (film_id, source, section)
);

CREATE SEQUENCE ai_generation_log_id_seq START 1;
CREATE TABLE ai_generation_log (
    id                  INTEGER PRIMARY KEY DEFAULT nextval('ai_generation_log_id_seq'),
    film_id             INTEGER NOT NULL REFERENCES films(id),
    model               VARCHAR NOT NULL,
    input_tokens        INTEGER NOT NULL,
    output_tokens       INTEGER NOT NULL,
    cost_usd            DOUBLE NOT NULL,
    proposed            INTEGER NOT NULL,     -- questions the model wrote
    kept                INTEGER NOT NULL,     -- questions that passed every check
    rejections          JSON,                 -- reason -> count
    created_at          TIMESTAMP NOT NULL DEFAULT current_timestamp
);
