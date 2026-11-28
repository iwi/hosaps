import pytest

from app.questions.answers import BadResponse, check
from app.questions.scoring import points
from app.questions.text import matches, unique_surnames


@pytest.mark.parametrize("answer", [
    "Andrei Tarkovsky", "andrei tarkovsky", "  ANDREI   TARKOVSKY!! ", "Andrey Tarkovsky",
    "Tarkovsky", "Tarkovski", "Tarkovsky, Andrei",
])
def test_name_variants_accepted(answer):
    accepted = ["Andrei Tarkovsky"]
    assert matches(answer, accepted, surname_ok=unique_surnames(accepted))


@pytest.mark.parametrize("answer", ["Kubrick", "Andrei", "", "T", "Sergei Parajanov"])
def test_wrong_names_rejected(answer):
    accepted = ["Andrei Tarkovsky"]
    assert not matches(answer, accepted, surname_ok=unique_surnames(accepted))


def test_character_names():
    assert matches("The Dude", ['Jeffrey "The Dude" Lebowski'])
    assert matches("dude", ['Jeffrey "The Dude" Lebowski'])
    assert matches("Amelie Poulain", ["Amélie Poulain"])
    assert matches("Captain Willard", ["Willard"])  # titles are ignored
    assert not matches("Coen", ["Joel Coen"], surname_ok=unique_surnames(["Joel Coen", "Ethan Coen"]))


def test_check_each_type():
    assert check("multiple_choice", {"option": "b"}, {"option": "b"}).credit == 1
    assert not check("true_false", {"option": "true"}, {"option": "false"}).correct
    assert check("free_text", {"accepted": ["Stalker"], "surnames": []}, {"text": "stalker"}).correct
    order = check("ordering", {"order": ["c", "a", "b", "d"]}, {"order": ["c", "a", "d", "b"]})
    assert (order.correct, order.credit) == (False, 0.5)
    pairs = check("matching", {"pairs": {"f0": "x", "f1": "y"}}, {"pairs": {"f0": "x", "f1": "x"}})
    assert (pairs.correct, pairs.credit) == (False, 0.5)
    exact = check("closest", {"value": 162, "tolerance": 3, "scale": 30}, {"value": 160})
    assert exact.correct and exact.credit == 1
    near = check("closest", {"value": 162, "tolerance": 3, "scale": 30}, {"value": 180})
    assert not near.correct and near.credit == 0.5  # 18 off, 15 beyond tolerance, out of 30
    assert check("closest", {"value": 1979, "tolerance": 0, "scale": 10}, {"value": 1950}).credit == 0
    with pytest.raises(BadResponse):
        check("ordering", {"order": ["a", "b"]}, {"order": ["a"]})
    with pytest.raises(BadResponse):
        check("closest", {"value": 1}, {"value": "lots"})


def test_points():
    assert points("easy", 1.0, 0) == 100
    assert points("expert", 1.0, 1) == 375
    assert points("hard", 0.5, 0) == 150
    assert points("medium", 1.0, 9) == 50  # hint penalty is capped at 75%
