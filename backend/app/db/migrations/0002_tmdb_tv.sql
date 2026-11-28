-- TMDB numbers films and TV series separately (movie 1396 and tv 1396 are
-- different works), so TV ids get their own source. Letterboxd lists some
-- miniseries (e.g. Dekalog) as films, and TMDB holds them as TV.
INSERT INTO metadata_sources VALUES
  ('tmdb_tv', 'The Movie Database (TV)', 'https://www.themoviedb.org', 'TMDB API terms (non-commercial)', 'This product uses the TMDB API but is not endorsed or certified by TMDB.', 0.85);
