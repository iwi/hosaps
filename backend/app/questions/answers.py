"""Check a player's response against a stored answer. Returns credit from 0 to 1;
ordering, matching and closest-wins questions can earn partial credit."""

from __future__ import annotations

from dataclasses import dataclass

from app.questions.text import matches

OPTION_TYPES = {"multiple_choice", "true_false", "image", "odd_one_out", "connection"}


@dataclass
class Checked:
    correct: bool
    credit: float
    detail: dict


class BadResponse(ValueError):
    pass


def check(question_type: str, answer: dict, response: dict) -> Checked:
    if question_type in OPTION_TYPES:
        if "option" not in response:
            raise BadResponse("Expected {'option': id}")
        ok = response["option"] == answer["option"]
        return Checked(ok, 1.0 if ok else 0.0, {"correct_option": answer["option"]})

    if question_type == "free_text":
        text = str(response.get("text", ""))[:200]
        ok = matches(text, answer["accepted"], surname_ok=set(answer.get("surnames", [])))
        return Checked(ok, 1.0 if ok else 0.0, {"accepted": answer["accepted"]})

    if question_type == "ordering":
        order = response.get("order")
        want = answer["order"]
        if not isinstance(order, list) or sorted(order) != sorted(want):
            raise BadResponse("Expected {'order': [every item id]}")
        right = sum(a == b for a, b in zip(order, want))
        return Checked(order == want, right / len(want), {"correct_order": want, "in_place": right})

    if question_type == "matching":
        pairs = response.get("pairs")
        want = answer["pairs"]
        if not isinstance(pairs, dict):
            raise BadResponse("Expected {'pairs': {left_id: right_id}}")
        right = sum(pairs.get(k) == v for k, v in want.items())
        return Checked(right == len(want), right / len(want), {"correct_pairs": want, "right": right})

    if question_type == "closest":
        try:
            value = float(response["value"])
        except (KeyError, TypeError, ValueError):
            raise BadResponse("Expected {'value': number}") from None
        diff = abs(value - answer["value"])
        over = max(0.0, diff - answer.get("tolerance", 0))
        credit = max(0.0, 1 - over / answer.get("scale", 10))
        return Checked(over == 0, round(credit, 4), {"value": answer["value"], "off_by": round(diff, 2)})

    raise BadResponse(f"Unknown question type {question_type}")
