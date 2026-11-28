from app.metadata.providers.tmdb import parse_details

MOVIE = {
    "id": 1398, "title": "Stalker", "release_date": "1979-05-25", "runtime": 162, "budget": 1000000, "revenue": 0,
    "tagline": "", "imdb_id": "tt0079944",
    "genres": [{"id": 18, "name": "Drama"}],
    "production_companies": [{"id": 30, "name": "Mosfilm", "origin_country": "SU"}],
    "production_countries": [{"iso_3166_1": "SU", "name": "Soviet Union"}],
    "spoken_languages": [{"iso_639_1": "ru", "english_name": "Russian", "name": "Pусский"}],
    "belongs_to_collection": None,
    "credits": {
        "cast": [
            {"id": 2, "name": "Anatoliy Solonitsyn", "character": "Writer", "order": 1, "gender": 2},
            {"id": 1, "name": "Aleksandr Kaydanovskiy", "character": "Stalker", "order": 0, "gender": 2},
        ],
        "crew": [
            {"id": 8452, "name": "Andrei Tarkovsky", "department": "Directing", "job": "Director"},
            {"id": 8452, "name": "Andrei Tarkovsky", "department": "Writing", "job": "Screenplay"},
            {"id": 8452, "name": "Andrei Tarkovsky", "department": "Directing", "job": "Director"},
        ],
    },
    "images": {"posters": [{"file_path": "/p.jpg", "iso_639_1": "en", "width": 1000, "height": 1500}],
               "backdrops": [{"file_path": "/b.jpg", "iso_639_1": None}]},
    "external_ids": {"imdb_id": "tt0079944", "wikidata_id": "Q200437"},
    "keywords": {"keywords": [{"id": 1, "name": "zone"}]},
}

TV = {
    "id": 42699, "name": "Dekalog", "original_name": "Dekalog", "first_air_date": "1989-12-10",
    "last_air_date": "1989-12-31", "episode_run_time": [55], "number_of_episodes": 10, "number_of_seasons": 1,
    "type": "Miniseries", "networks": [{"id": 1, "name": "TVP1"}],
    "created_by": [{"id": 1150, "name": "Krzysztof Kieślowski"}],
    "aggregate_credits": {
        "cast": [{"id": 5, "name": "Wojciech Klata", "order": 0, "total_episode_count": 1,
                  "roles": [{"character": "Pawel", "episode_count": 1}]}],
        "crew": [{"id": 1150, "name": "Krzysztof Kieślowski", "department": "Directing",
                  "jobs": [{"job": "Director", "episode_count": 10}]}],
    },
    "external_ids": {"imdb_id": "tt0092337", "wikidata_id": None},
    "keywords": {"results": [{"id": 2, "name": "ten commandments"}]},
}


def test_parse_movie_details():
    d = parse_details(MOVIE, "movie")
    assert (d.source, d.external_id) == ("tmdb", "1398")
    assert d.external_ids == {"imdb": "tt0079944", "wikidata": "Q200437"}
    cast = [c for c in d.credits if c.credit_type == "cast"]
    assert [(c.person.name, c.character) for c in cast] == [("Aleksandr Kaydanovskiy", "Stalker"), ("Anatoliy Solonitsyn", "Writer")]
    crew = [(c.person.name, c.job) for c in d.credits if c.credit_type == "crew"]
    assert crew == [("Andrei Tarkovsky", "Director"), ("Andrei Tarkovsky", "Screenplay")]  # duplicate dropped
    assert cast[0].person.gender == "male"
    facts = {(f.fact_type, f.value_text) for f in d.facts}
    assert ("runtime", "162 min") in facts and ("budget", "$1,000,000") in facts
    assert ("country", "Soviet Union") in facts and ("language", "Russian") in facts and ("keyword", "zone") in facts
    assert not any(f.fact_type in ("box_office", "tagline") for f in d.facts)  # 0 / empty means unknown
    assert all(f.source_url == "https://www.themoviedb.org/movie/1398" for f in d.facts)
    assert [(i.kind, i.language) for i in d.images] == [("poster", "en"), ("backdrop", None)]


def test_parse_tv_details():
    d = parse_details(TV, "tv")
    assert (d.source, d.external_ids) == ("tmdb_tv", {"imdb": "tt0092337"})
    jobs = {(c.person.name, c.job, c.episode_count) for c in d.credits if c.credit_type == "crew"}
    assert jobs == {("Krzysztof Kieślowski", "Creator", None), ("Krzysztof Kieślowski", "Director", 10)}
    [actor] = [c for c in d.credits if c.credit_type == "cast"]
    assert (actor.character, actor.episode_count) == ("Pawel", 1)
    facts = {(f.fact_type, f.value_text) for f in d.facts}
    assert {("tv_type", "Miniseries"), ("number_of_episodes", "10"), ("episode_runtime", "55 min"),
            ("network", "TVP1"), ("release_date", "1989-12-10"), ("keyword", "ten commandments")} <= facts
