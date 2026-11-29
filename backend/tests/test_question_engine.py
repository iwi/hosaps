import json
from datetime import date

from app.matching.service import unlink
from app.metadata.models import Fact
from app.metadata.service import persist_wikidata_facts
from app.questions import service
from app.questions.engine import generate, verify_bank
from app.questions.selection import Relationship, personal_difficulty
from tests.quiz_fixtures import build


def q(db, sql, params=()):
    return db.cursor().execute(sql, list(params)).fetchall()


def test_generation_covers_types_and_is_idempotent(db, user_id):
    ids = build(db, user_id)
    report = generate(db)
    assert report.created > 50 and report.rejected == 0
    types = {t for (t,) in q(db, "SELECT DISTINCT question_type FROM questions")}
    assert {"multiple_choice", "free_text", "true_false", "image", "closest", "ordering", "odd_one_out",
            "matching"} <= types
    again = generate(db)
    assert again.created == 0 and again.already_known == report.created
    # Every question has films, a correct answer and at least one source.
    assert q(db, """SELECT count(*) FROM questions x WHERE NOT EXISTS (SELECT 1 FROM question_films f WHERE f.question_id = x.id)
                    OR NOT EXISTS (SELECT 1 FROM question_answers a WHERE a.question_id = x.id AND a.kind = 'correct')
                    OR NOT EXISTS (SELECT 1 FROM question_sources s WHERE s.question_id = x.id)""")[0][0] == 0

    [(prompt, payload, answer)] = q(db, "SELECT prompt, payload, answer FROM questions WHERE dedupe_key = ?",
                                    [f"director:{ids['Stalker']}"])
    options = {o["id"]: o["text"] for o in json.loads(payload)["options"]}
    assert prompt == "Who directed Stalker (1979)?"
    assert options[json.loads(answer)["option"]] == "Andrei Tarkovsky"
    assert "Andrei Tarkovsky" not in [t for k, t in options.items() if k != json.loads(answer)["option"]]


def test_odd_one_out_is_correct(db, user_id):
    ids = build(db, user_id)
    generate(db)
    [(payload, answer)] = q(db, "SELECT payload, answer FROM questions WHERE template = 'odd_one_out' AND prompt LIKE '%Tarkovsky%'")
    options = {o["id"]: o["text"] for o in json.loads(payload)["options"]}
    odd = options[json.loads(answer)["option"]]
    assert odd not in ("Stalker (1979)", "Solaris (1972)", "Mirror (1975)")
    tark = {"Stalker (1979)", "Solaris (1972)", "Mirror (1975)"}
    assert set(options.values()) - {odd} == tark


def test_ordering_ids_do_not_leak_the_answer(db, user_id):
    build(db, user_id)
    generate(db)
    orders = [json.loads(a)["order"] for (a,) in q(db, "SELECT answer FROM questions WHERE question_type = 'ordering'")]
    assert any(o != sorted(o) for o in orders)  # ids don't follow the answer order


def test_changed_metadata_retires_questions(db, user_id):
    ids = build(db, user_id)
    generate(db)
    key = f"colour:{ids['Persona']}"
    assert q(db, "SELECT verification_status FROM questions WHERE dedupe_key = ?", [key]) == [("verified",)]
    # Wikidata now says Persona is in colour: the black-and-white question no longer holds.
    persist_wikidata_facts(db, ids["Persona"], [Fact("color", value_text="color", confidence=0.85)])
    assert verify_bank(db) >= 1
    assert q(db, "SELECT verification_status FROM questions WHERE dedupe_key = ?", [key]) == [("retired",)]
    # The next generation replaces it with a corrected version under a new key.
    generate(db)
    assert q(db, "SELECT verification_status FROM questions WHERE dedupe_key = ?", [key + "#v2"]) == [("verified",)]
    # Unlinking a film retires everything about it.
    unlink(db, ids["Chinatown"])
    verify_bank(db)
    live = q(db, """SELECT count(*) FROM questions x JOIN question_films f ON f.question_id = x.id
                    WHERE f.film_id = ? AND x.verification_status <> 'retired'""", [ids["Chinatown"]])
    assert live == [(0,)]


def test_low_confidence_needs_review(db, user_id):
    ids = build(db, user_id)
    persist_wikidata_facts(db, ids["Vertigo"], [Fact("color", value_text="color", confidence=0.6)])
    generate(db)
    assert q(db, "SELECT verification_status FROM questions WHERE dedupe_key = ?",
             [f"colour:{ids['Vertigo']}"]) == [("needs_review",)]


def test_personal_difficulty():
    today = date(2026, 1, 1)
    loved = {1: Relationship(5.0, False, False, False, date(2025, 6, 1))}
    old = {1: Relationship(3.0, False, False, False, date(2010, 1, 1))}
    plain = {1: Relationship(3.0, False, False, False, date(2024, 1, 1))}
    assert personal_difficulty("hard", [1], loved, None, today) == "medium"
    assert personal_difficulty("hard", [1], old, None, today) == "expert"
    assert personal_difficulty("hard", [1], plain, None, today) == "hard"
    assert personal_difficulty("easy", [1], loved, None, today) == "easy"  # clamped
    assert personal_difficulty("medium", [1], plain, 0.9, today) == "easy"  # strong in this category
    assert personal_difficulty("medium", [1], loved, 0.9, today) == "easy"  # shifts are capped at one level


def test_quiz_answer_flag_review(db, user_id):
    build(db, user_id)
    generate(db)
    quiz = service.build_quiz(db, user_id, count=4, categories=["cast_crew", "technical"], seed=1)
    assert len(quiz["questions"]) == 4
    assert all("answer" not in x and "evidence" not in x for x in quiz["questions"])
    films = [r[0] for x in quiz["questions"]
             for r in q(db, "SELECT film_id FROM question_films WHERE question_id = ?", [x["id"]])]
    assert len(films) == len(set(films))  # no film twice while there are enough films
    big = service.build_quiz(db, user_id, count=12, seed=1)
    assert len(big["questions"]) == 12  # a small collection still fills the quiz, repeating films if needed

    mc = next(x for x in quiz["questions"] if x["question_type"] in ("multiple_choice", "image", "true_false"))
    right = json.loads(q(db, "SELECT answer FROM questions WHERE id = ?", [mc["id"]])[0][0])["option"]
    result = service.answer(db, mc["id"], user_id, {"option": right}, hints_used=1)
    assert result["correct"] and result["points"] == round(mc["points"] * 0.75)
    assert result["explanation"] and result["sources"] and result["films"]
    assert q(db, "SELECT times_used, times_correct FROM questions WHERE id = ?", [mc["id"]]) == [(1, 1)]

    service.flag(db, mc["id"], user_id, "ambiguous", "two answers fit")
    again = service.build_quiz(db, user_id, count=200, seed=2)
    assert mc["id"] not in {x["id"] for x in again["questions"]}  # flagged questions leave play
    assert service.review(db, mc["id"], "approve")["verification_status"] == "approved"
    assert service.detail(db, mc["id"])["flags"][0]["resolution"] == "approved"


def test_quiz_respects_categories_and_difficulty(db, user_id):
    build(db, user_id)
    generate(db)
    quiz = service.build_quiz(db, user_id, count=5, categories=["technical"], difficulty="hard", seed=3)
    assert quiz["questions"] and {x["category"] for x in quiz["questions"]} == {"technical"}
    assert quiz["questions"][0]["difficulty"] == "hard"


def test_story_questions(db, user_id):
    ids = build(db, user_id)
    generate(db)
    templates = {t for (t,) in q(db, "SELECT DISTINCT template FROM questions WHERE category = 'story'")}
    assert {"plot_to_film", "character_to_film", "character_in_film", "keywords_to_film"} <= templates

    [(prompt,)] = q(db, "SELECT prompt FROM questions WHERE dedupe_key = ?", [f"plot_to_film:{ids['Chinatown']}"])
    assert "Gittes" not in prompt and "J.J." not in prompt and "▁▁▁" in prompt  # character names hidden
    assert "private detective" in prompt

    # Wrong films never have a character with the same name.
    for payload, answer, evidence in q(db, "SELECT payload, answer, evidence FROM questions WHERE template = 'character_to_film'"):
        absent = [e for e in json.loads(evidence) if e.get("absent")]
        assert len(absent) == 3 and all(e["kind"] == "character" for e in absent)

    [(prompt,)] = q(db, "SELECT prompt FROM questions WHERE dedupe_key = ?", [f"keywords_to_film:{ids['Stalker']}"])
    assert prompt.startswith("Which film do these plot keywords describe") and sum(k in prompt for k in ("zone", "wish", "meteorite", "guide", "dystopia")) == 4


def test_image_questions_reach_hard_and_expert(db, user_id):
    build(db, user_id)
    generate(db)
    levels = dict(q(db, """SELECT template, list(DISTINCT difficulty) FROM questions WHERE category = 'images' GROUP BY 1"""))
    assert levels["still_close"] == ["expert"] and levels["still_detail"] == ["hard"]
    assert levels["poster"] == ["easy"] and levels["poster_detail"] == ["hard"]
    close = json.loads(q(db, "SELECT payload FROM questions WHERE template = 'still_close' LIMIT 1")[0][0])
    crop = close["image"]["crop"]
    assert crop["zoom"] == 3.0 and 0.3 <= crop["x"] <= 0.7 and close["image"]["path"].endswith("-2.jpg")

    quiz = service.build_quiz(db, user_id, count=5, categories=["images"], difficulty="expert", seed=1)
    assert quiz["questions"] and {x["difficulty"] for x in quiz["questions"]} <= {"hard", "expert"}
    assert quiz["off_level"] == sum(x["difficulty"] != "expert" for x in quiz["questions"])


def test_lookalike_options(db, user_id):
    import random

    from app.questions.context import GenerationContext

    ids = build(db, user_id)
    soviet = [ids["Stalker"], ids["Solaris"], ids["Mirror"]]
    for fid in soviet + [ids["Ran"]]:
        persist_wikidata_facts(db, fid, [Fact("color", value_text="color", confidence=0.85),
                                         Fact("country", value_text="Japan" if fid == ids["Ran"] else "Soviet Union"),
                                         Fact("genre", value_text="Drama")])
    persist_wikidata_facts(db, ids["Persona"], [Fact("color", value_text="black-and-white", confidence=0.85),
                                                 Fact("genre", value_text="Drama")])
    ctx = GenerationContext.load(db)
    # Colour against black-and-white gives itself away, so it never counts as a look-alike.
    assert ctx.similarity(ids["Stalker"], ids["Persona"]) is None
    # Same country, close in time and same genre beats a film from elsewhere.
    assert ctx.similarity(ids["Stalker"], ids["Mirror"]) > ctx.similarity(ids["Stalker"], ids["Ran"])
    picked = ctx.lookalike_films(random.Random(1), ids["Stalker"], k=2, min_score=4)
    assert set(picked) == {ids["Solaris"], ids["Mirror"]}
    assert ctx.lookalike_films(random.Random(1), ids["Stalker"], k=3, min_score=4) == []  # too few: no question
    assert ctx.shared_traits(soviet) == "from 1972–1979, from the Soviet Union, drama films"
