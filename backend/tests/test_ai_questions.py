import json

from app.ai.llm import Usage
from app.ai.plot_questions import generate, quote_in_source
from app.ai.service import RunReport, process_film
from app.ai.wikipedia import PlotText, extract_plot
from app.questions.engine import verify_bank
from tests.quiz_fixtures import build

PLOT = ("The Zone is a forbidden area guarded by the military. A Stalker named Stalker leaves his wife and daughter "
        "to guide two men, the Writer and the Professor, to a Room that grants a person's innermost wishes. "
        "They travel into the Zone on a railway handcar. On the way the Professor reveals he has brought a bomb "
        "to destroy the Room, fearing it could be used by evil men. In the end they never enter the Room. "
        "Back home, his daughter Monkey moves a glass across a table with her mind. " * 3)


def q(type_, question, answer, wrong, quote, accepted=()):
    return {"type": type_, "question": question, "correct_answer": answer, "accepted_answers": list(accepted),
            "wrong_options": list(wrong), "evidence_quote": quote, "explanation": "Because the plot says so.",
            "difficulty": "medium"}


class FakeLLM:
    model = "claude-opus-5-5"

    def __init__(self, questions, verdict):
        self.questions, self.verdict, self.calls = questions, verdict, []

    def json(self, system, user, schema, effort="medium"):
        self.calls.append(user)
        if "questions" in schema["properties"]:
            return {"questions": self.questions}, Usage(2000, 800, 0.024, 1)
        return {"answers": self.verdict(user)}, Usage(2500, 300, 0.016, 1)


GOOD = [
    q("multiple_choice", "What does the Professor bring into the Zone?", "A bomb", ["A camera", "A gun", "A map"],
      "the Professor reveals he has brought a bomb to destroy the Room"),
    q("free_text", "How do the three men travel into the Zone?", "A railway handcar", [],
      "They travel into the Zone on a railway handcar.", accepted=["handcar"]),
    q("true_false", "The men finally enter the Room.", "False", [], "In the end they never enter the Room."),
    # Invented: not in the summary, so the quote check must reject it.
    q("multiple_choice", "Who composed the score?", "Eduard Artemyev", ["A", "B", "C"], "Eduard Artemyev composed the score"),
    # Ambiguous according to the checker.
    q("multiple_choice", "Who is guarded by the military?", "The Zone", ["The Room", "The Writer", "Monkey"],
      "The Zone is a forbidden area guarded by the military."),
]


def honest_checker(user):
    answers = {"What does the Professor": ("A bomb", True), "How do the three": ("a railway handcar", True),
               "The men finally": ("False", True), "Who is guarded": ("The Zone", False)}
    out = []
    for line in user.splitlines():
        if line[:1].isdigit() and ". [" in line:
            idx = int(line.split(".")[0])
            text = line.split("] ", 1)[1]
            ans, certain = next(v for k, v in answers.items() if text.startswith(k))
            out.append({"index": idx, "answer": ans, "certain": certain, "issue": "" if certain else "unclear"})
    return out


def test_generate_keeps_only_grounded_and_confirmed_questions():
    llm = FakeLLM(GOOD, honest_checker)
    out = generate(llm, "Stalker (1979)", PLOT)
    assert out.proposed == 5 and len(out.kept) == 3
    assert out.rejected == {"quote_not_in_source": 1, "checker_unsure": 1}
    assert len(llm.calls) == 2 and "A bomb" not in llm.calls[1].split("Questions:")[1].split("Options")[0]
    assert round(out.usage.cost_usd, 3) == 0.04


def test_checker_disagreement_rejects():
    llm = FakeLLM(GOOD[:1], lambda user: [{"index": 0, "answer": "A gun", "certain": True, "issue": ""}])
    out = generate(llm, "Stalker (1979)", PLOT)
    assert out.kept == [] and out.rejected == {"checker_disagrees": 1}


def test_quote_check_tolerates_typography_only():
    assert quote_in_source("They travel into the Zone on a railway handcar.", PLOT)
    assert quote_in_source("They travel into the Zone  on a railway handcar.", PLOT)  # whitespace
    assert not quote_in_source("They fly into the Zone by helicopter.", PLOT)
    assert not quote_in_source("Zone", PLOT)  # too short to prove anything


def test_extract_plot():
    article = "Lead text.\n\n== Plot ==\n" + ("word " * 150) + "\n=== Ending ===\nMore.\n\n== Cast ==\nPeople."
    plot = extract_plot(article)
    assert plot.startswith("word") and "More." in plot and "People" not in plot and "===" not in plot
    assert extract_plot("== Plot ==\nToo short.\n== Cast ==\nx") is None
    assert extract_plot("== Reception ==\n" + "word " * 200) is None


class FakeWiki:
    def __init__(self, plot):
        self._plot = plot

    def plot(self, qid):
        return self._plot


def test_process_film_stores_questions_and_retires_them_when_text_changes(db, user_id):
    from app.questions import service

    ids = build(db, user_id)
    fid = ids["Stalker"]
    report = RunReport()
    plot = PlotText("Stalker (1979 film)", "https://en.wikipedia.org/wiki/Stalker_(1979_film)", 123, PLOT)
    process_film(db, FakeLLM(GOOD, honest_checker), FakeWiki(plot), fid, "Stalker (1979)", "Q200437", report)
    assert report.kept == 3 and report.films_done == 1
    rows = db.cursor().execute(
        "SELECT id, question_type, verification_status, confidence FROM questions WHERE template = 'ai_plot'").fetchall()
    assert len(rows) == 3 and {r[2] for r in rows} == {"verified"} and {r[1] for r in rows} == {"multiple_choice", "free_text", "true_false"}
    detail = service.detail(db, rows[0][0])
    assert detail["sources"][0]["url"] == "https://en.wikipedia.org/w/index.php?oldid=123"
    assert "From the plot summary" in detail["extra_info"]
    log = db.cursor().execute("SELECT proposed, kept, cost_usd, rejections FROM ai_generation_log").fetchone()
    assert log[:2] == (5, 3) and json.loads(log[3]) == {"quote_not_in_source": 1, "checker_unsure": 1}

    # Free-text answers use the lenient matcher.
    free = next(r[0] for r in rows if r[1] == "free_text")
    assert service.answer(db, free, user_id, {"text": "handcar"})["correct"]

    # If the stored text changes, questions built on the old text are retired.
    db.cursor().execute("UPDATE film_texts SET text_hash = 'changed' WHERE film_id = ?", [fid])
    assert verify_bank(db) == 3


def test_film_without_plot_is_remembered(db, user_id):
    from app.ai.service import pending_films

    ids = build(db, user_id)
    db.cursor().execute("INSERT INTO film_external_ids (source, external_id, film_id) VALUES ('wikidata', 'Q1', ?)", [ids["Ran"]])
    assert ids["Ran"] in {f for f, _, _ in pending_films(db, user_id, 100)}
    report = RunReport()
    process_film(db, FakeLLM([], honest_checker), FakeWiki(None), ids["Ran"], "Ran (1985)", "Q1", report)
    assert report.no_plot == 1
    assert ids["Ran"] not in {f for f, _, _ in pending_films(db, user_id, 100)}


def test_import_written_runs_the_code_checks(db, user_id):
    from app.ai.service import import_written, pending_films

    ids = build(db, user_id)
    fid = ids["Stalker"]
    db.cursor().execute("INSERT INTO film_external_ids (source, external_id, film_id) VALUES ('wikidata', 'Q200437', ?)", [fid])
    plot = PlotText("Stalker (1979 film)", "https://en.wikipedia.org/wiki/Stalker_(1979_film)", 123, PLOT)
    bad_options = q("multiple_choice", "Who guides the men?", "Stalker", ["Writer", "Writer"], "A Stalker named Stalker leaves")
    out = import_written(db, FakeWiki(plot), fid, [GOOD[0], GOOD[3], bad_options])
    assert out["kept"] == 1 and [r["rejected"] for r in out["results"]] == [None, "quote_not_in_source", "bad_options"]
    row = db.cursor().execute("SELECT confidence, verification_status FROM questions WHERE template = 'ai_plot'").fetchone()
    assert row == (0.75, "verified")
    assert db.cursor().execute("SELECT model, cost_usd FROM ai_generation_log").fetchone() == ("claude-code-session", 0.0)
    assert fid not in {f for f, _, _ in pending_films(db, user_id, 100)}
    from app.ai.service import totals
    assert totals(db)["films"] == 1 and totals(db)["avg_cost_per_film"] is None
