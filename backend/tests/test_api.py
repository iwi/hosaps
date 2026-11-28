from tests.conftest import sample_zip


def create_user(client, name="Ana"):
    r = client.post("/api/users", json={"display_name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_health_and_config_hide_secrets(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    cfg = client.get("/api/config").json()
    assert cfg["tmdb_configured"] is True
    assert "test" not in str(cfg)


def test_user_crud(client):
    uid = create_user(client, "  Ana   María ")
    assert client.get(f"/api/users/{uid}").json()["display_name"] == "Ana María"
    assert client.post("/api/users", json={"display_name": "Ana María"}).status_code == 409
    assert client.post("/api/users", json={"display_name": "   "}).status_code == 422
    assert client.get("/api/users/999").status_code == 404


def test_import_zip_then_browse_and_match(client):
    uid = create_user(client)
    r = client.post(f"/api/users/{uid}/imports", files=[("files", ("export.zip", sample_zip(), "application/zip"))])
    assert r.status_code == 201, r.text
    report = r.json()
    assert report["status"] == "completed"
    assert report["summary"]["films_in_export"] == 25
    assert report["match_counts"] == {"pending": 25}

    profile = client.get(f"/api/users/{uid}").json()
    assert profile["stats"]["watched"] == 25 and profile["stats"]["reviewed"] == 3
    assert profile["letterboxd"]["username"] == "hosaps_sample"

    page = client.get(f"/api/users/{uid}/films", params={"sort": "title", "limit": 5}).json()
    assert page["total"] == 25 and len(page["items"]) == 5
    assert page["items"][0]["title"] == "2001: A Space Odyssey"
    assert client.get(f"/api/users/{uid}/films", params={"filter": "reviewed"}).json()["total"] == 3
    assert client.get(f"/api/users/{uid}/films", params={"q": "solar"}).json()["total"] == 1
    assert client.get(f"/api/users/{uid}/films", params={"decade": 1970}).json()["total"] == 6
    assert client.get(f"/api/users/{uid}/films", params={"filter": "bogus"}).status_code == 422

    # Run matching synchronously with the fake provider.
    state = client.app.state.hosaps
    state.matcher.run()
    status = client.get("/api/matching/status", params={"user_id": uid}).json()
    assert status["counts"]["matched"] == 4

    stalker = client.get(f"/api/users/{uid}/films", params={"q": "Stalker"}).json()["items"][0]
    film = client.get(f"/api/films/{stalker['id']}", params={"user_id": uid}).json()
    assert film["original_title"] == "Сталкер"
    assert {e["source"] for e in film["external_ids"]} == {"letterboxd", "tmdb"}
    assert len(film["mine"]["diary"]) == 2 and film["mine"]["reviews"]

    # Manual match of an unmatched film.
    godfather = client.get(f"/api/users/{uid}/films", params={"q": "Godfather"}).json()["items"][0]
    assert godfather["match_status"] == "unmatched"
    state.matcher._provider_factory().films.append(__import__("tests.conftest", fromlist=["cand"]).cand(238, "The Godfather", 1972))
    r = client.post(f"/api/films/{godfather['id']}/match", json={"action": "match", "tmdb_id": 238})
    assert r.status_code == 200 and r.json()["match_status"] == "manual"
    r = client.post(f"/api/films/{godfather['id']}/match", json={"action": "unmatch"})
    assert r.json()["match_status"] == "unmatched" and r.json()["poster_path"] is None
    assert {e["source"] for e in r.json()["external_ids"]} == {"letterboxd"}
    r = client.post(f"/api/films/{godfather['id']}/match", json={"action": "ignore"})
    assert r.json()["match_status"] == "ignored"


def test_reimport_via_api_does_not_duplicate(client):
    uid = create_user(client)
    for _ in range(2):
        client.post(f"/api/users/{uid}/imports", files=[("files", ("export.zip", sample_zip(), "application/zip"))])
    assert client.get(f"/api/users/{uid}/films").json()["total"] == 25
    imports = client.get(f"/api/users/{uid}/imports").json()
    assert len(imports) == 2 and imports[0]["summary"]["new_films"] == 0


def test_bad_upload_is_rejected_and_recorded(client):
    uid = create_user(client)
    r = client.post(f"/api/users/{uid}/imports", files=[("files", ("x.txt", b"hello", "text/plain"))])
    assert r.status_code == 422
    [imp] = client.get(f"/api/users/{uid}/imports").json()
    assert imp["status"] == "failed"


def test_upload_size_limit(client):
    uid = create_user(client)
    client.app.state.hosaps.settings.max_upload_bytes = 10
    r = client.post(f"/api/users/{uid}/imports", files=[("files", ("w.csv", b"Date,Name,Year\n" * 5, "text/csv"))])
    assert r.status_code == 413


def test_search_by_tmdb_id_or_link(client, fake_provider):
    from tests.conftest import cand

    uid = create_user(client)
    client.post(f"/api/users/{uid}/imports", files=[("files", ("export.zip", sample_zip(), "application/zip"))])
    film_id = client.get(f"/api/users/{uid}/films", params={"q": "Godfather"}).json()["items"][0]["id"]
    fake_provider.films += [cand(238, "The Godfather", 1972), cand(530915, "1917", 2019), cand(1917, "Some Other Film", 1950)]
    url = f"/api/films/{film_id}/search"

    # A link or prefixed id is looked up directly, with no title search.
    fake_provider.searches.clear()
    for q in ("https://www.themoviedb.org/movie/238-the-godfather", "tmdb:238"):
        r = client.get(url, params={"q": q}).json()
        assert [(c["external_id"], c["matched_by"]) for c in r] == [("238", "tmdb_id")]
    assert fake_provider.searches == []
    assert client.get(url, params={"q": "tmdb:99999"}).status_code == 404
    assert client.get(url, params={"q": "https://www.themoviedb.org/person/287"}).status_code == 422

    # A bare number is both an id and a possible title; the id hit comes first.
    r = client.get(url, params={"q": "1917"}).json()
    assert [(c["external_id"], c["matched_by"]) for c in r] == [("1917", "tmdb_id"), ("530915", "search")]

    # Matching the looked-up id works as before.
    r = client.post(f"/api/films/{film_id}/match", json={"action": "match", "tmdb_id": 238})
    assert r.json()["match_status"] == "manual" and r.json()["title"] == "The Godfather"


def test_match_to_tv_series(client, fake_provider):
    from tests.conftest import cand, tv

    uid = create_user(client)
    client.post(f"/api/users/{uid}/imports", files=[("files", ("export.zip", sample_zip(), "application/zip"))])
    film_id = client.get(f"/api/users/{uid}/films", params={"q": "Godfather"}).json()["items"][0]["id"]
    # Same number, different works: TMDB numbers films and TV separately.
    fake_provider.films += [cand(238, "The Godfather", 1972), tv(238, "The Godfather Saga", 1977)]
    url = f"/api/films/{film_id}/search"

    r = client.get(url, params={"q": "https://www.themoviedb.org/tv/238-the-godfather-saga"}).json()
    assert [(c["external_id"], c["media_type"], c["matched_by"]) for c in r] == [("238", "tv", "tmdb_id")]
    assert client.get(url, params={"q": "tv:99999"}).json()["detail"] == "No TMDB TV series with id 99999"

    # A title search covers films and TV series together.
    r = client.get(url, params={"q": "The Godfather"}).json()
    assert {(c["source"], c["external_id"]) for c in r} == {("tmdb", "238"), ("tmdb_tv", "238")}
    assert r[0]["source"] == "tmdb"  # the exact title ranks first

    # Match to the film, then re-match to the series: the film's TMDB id is replaced.
    client.post(f"/api/films/{film_id}/match", json={"action": "match", "tmdb_id": 238})
    film = client.post(f"/api/films/{film_id}/match", json={"action": "match", "tmdb_id": 238, "media_type": "tv"}).json()
    assert film["media_type"] == "tv" and film["title"] == "The Godfather Saga"
    tmdb_ids = [(e["source"], e["url"]) for e in film["external_ids"] if e["source"].startswith("tmdb")]
    assert tmdb_ids == [("tmdb_tv", "https://www.themoviedb.org/tv/238")]


def test_metadata_people_and_enrichment(client, fake_provider, fake_facts):
    from app.metadata.models import Fact
    from tests.conftest import details

    uid = create_user(client)
    client.post(f"/api/users/{uid}/imports", files=[("files", ("export.zip", sample_zip(), "application/zip"))])
    tark = (8452, "Andrei Tarkovsky")
    fake_provider.full[("tmdb", "1398")] = details(
        1398, directors=[tark], cast=[(1, "Aleksandr Kaydanovskiy", "Stalker")],
        facts=[("runtime", "162 min")], images=2, wikidata="Q200437")
    fake_provider.full[("tmdb", "593")] = details(593, directors=[tark])
    fake_facts.by_qid["Q200437"] = [Fact("award", value_text="Prize of the Ecumenical Jury", qualifiers={"year": 1980})]
    state = client.app.state.hosaps
    state.matcher.run()

    status = client.get("/api/enrichment/status", params={"user_id": uid}).json()
    assert status["matched_films"] == 4 and status["tmdb_pending"] == 4 and not status["running"]
    state.enricher.run()
    status = client.get("/api/enrichment/status", params={"user_id": uid}).json()
    assert status["tmdb_pending"] == 0
    assert status["counts"]["tmdb"] == {"done": 2, "not_found": 2} and status["counts"]["wikidata"] == {"done": 1}

    stalker = client.get(f"/api/users/{uid}/films", params={"q": "Stalker"}).json()["items"][0]["id"]
    meta = client.get(f"/api/films/{stalker}/metadata").json()
    assert meta["media_type"] == "movie"
    assert meta["key_crew"][0]["job"] == "Director" and meta["key_crew"][0]["people"][0]["name"] == "Andrei Tarkovsky"
    assert meta["cast"][0]["character"] == "Stalker"
    assert meta["facts"]["runtime"][0]["source"] == "tmdb"
    assert meta["facts"]["award"][0] | {"retrieved_at": None} == {
        "value_text": "Prize of the Ecumenical Jury", "value_num": None, "value_date": None, "entity_id": None,
        "qualifiers": {"year": 1980}, "source": "wikidata", "source_url": None, "confidence": 0.8, "retrieved_at": None}
    assert len(meta["images"]["stills"]) == 2 and meta["coverage"]["directors"] == 1

    top = client.get(f"/api/users/{uid}/people", params={"role": "director"}).json()
    assert top[0]["name"] == "Andrei Tarkovsky" and top[0]["films"] == 2 and top[0]["avg_rating"] == 4.75
    assert client.get(f"/api/users/{uid}/people", params={"role": "bogus"}).status_code == 422

    person = client.get(f"/api/people/{top[0]['id']}", params={"user_id": uid}).json()
    assert person["tmdb_url"] == "https://www.themoviedb.org/person/8452"
    assert [(c["title"], c["job"], c["watched"]) for c in person["credits"]] == [
        ("Solaris", "Director", True), ("Stalker", "Director", True)]
    assert client.get("/api/people/9999").status_code == 404

    # Refresh queues the film again; unmatched films can't be refreshed.
    assert client.post(f"/api/films/{stalker}/metadata/refresh").status_code == 202
    godfather = client.get(f"/api/users/{uid}/films", params={"q": "Godfather"}).json()["items"][0]["id"]
    assert client.post(f"/api/films/{godfather}/metadata/refresh").status_code == 409


def test_quiz_api(client):
    from app.questions.engine import generate
    from tests.quiz_fixtures import build

    uid = create_user(client)
    state = client.app.state.hosaps
    build(state.db, uid)
    generate(state.db)

    cfg = client.get("/api/questions/config").json()
    assert {"easy", "expert"} <= set(cfg["difficulties"]) and cfg["scoring"]["base_points"]["expert"] == 500
    stats = client.get("/api/question-bank/stats", params={"user_id": uid}).json()
    assert stats["total"] > 50 and stats["playable_for_user"]["total"] > 0

    quiz = client.post(f"/api/users/{uid}/quiz", json={"count": 6, "seed": 4}).json()
    assert len(quiz["questions"]) == 6
    assert client.post(f"/api/users/{uid}/quiz", json={"categories": ["nope"]}).status_code == 422

    free = client.post(f"/api/users/{uid}/quiz", json={"count": 1, "types": ["free_text"], "seed": 1}).json()["questions"][0]
    hints = client.get(f"/api/questions/{free['id']}/hints", params={"upto": 2}).json()
    assert 1 <= len(hints) <= 2 and "text" in hints[0]
    full = client.get(f"/api/questions/{free['id']}").json()
    accepted = full["correct_answer"]["accepted"][0]
    r = client.post(f"/api/questions/{free['id']}/answer",
                    json={"user_id": uid, "response": {"text": accepted.upper()}, "hints_used": 0}).json()
    assert r["correct"] and r["points"] == free["points"] and r["correct_text"]
    bad = client.post(f"/api/questions/{free['id']}/answer", json={"user_id": uid, "response": {"option": "a"}})
    assert bad.status_code == 200 and bad.json()["correct"] is False  # empty text is simply wrong

    order_q = client.post(f"/api/users/{uid}/quiz", json={"count": 1, "types": ["ordering"]}).json()["questions"][0]
    assert client.post(f"/api/questions/{order_q['id']}/answer",
                       json={"user_id": uid, "response": {"order": ["a"]}}).status_code == 422

    assert client.post(f"/api/questions/{free['id']}/flag", json={"user_id": uid, "reason": "incorrect"}).status_code == 201
    listed = client.get("/api/questions", params={"status": "flagged"}).json()
    assert listed["total"] == 1 and listed["items"][0]["open_flags"] == 1
    assert client.post(f"/api/questions/{free['id']}/review", json={"action": "retire"}).json()["verification_status"] == "retired"
    assert client.get("/api/questions/999999").status_code == 404
