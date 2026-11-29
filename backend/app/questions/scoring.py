"""Transparent, configurable scoring.

A question is worth its difficulty's base points times the answer's credit (partial credit
for ordering, matching and closest-value questions). Hints take a share of that away. In a
game, optional bonuses are added for answering quickly, for a run of correct answers and for
answering without hints. Every component is stored as a scoring event, so a score can always
be explained.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class ScoringConfig:
    base_points: dict[str, int] = field(default_factory=lambda: {"easy": 100, "medium": 200, "hard": 300, "expert": 500})
    hint_penalty: float = 0.25          # each hint removes this share of the question's points
    max_hint_penalty: float = 0.75
    # Game bonuses, as shares of the points earned before hints. Only correct answers earn them.
    speed_bonus_max: float = 0.25       # the full bonus for answering within speed_full_seconds…
    speed_full_seconds: float = 5.0
    speed_zero_seconds: float = 30.0    # …falling to nothing at this many seconds
    streak_bonus_step: float = 0.1      # +10% per correct answer in a row before this one…
    streak_bonus_max: float = 0.5       # …up to +50%
    no_hint_bonus: float = 0.1

    def as_dict(self) -> dict:
        return asdict(self)


DEFAULT_SCORING = ScoringConfig()


def points(difficulty: str, credit: float, hints_used: int, config: ScoringConfig = DEFAULT_SCORING) -> int:
    """Base points after the hint penalty: what a question scores without bonuses."""
    penalty = min(hints_used * config.hint_penalty, config.max_hint_penalty)
    return round(config.base_points[difficulty] * credit * (1 - penalty))


def speed_share(response_ms: int | None, config: ScoringConfig = DEFAULT_SCORING) -> float:
    if response_ms is None:
        return 0.0
    seconds = max(0.0, response_ms / 1000)
    if seconds <= config.speed_full_seconds:
        return config.speed_bonus_max
    if seconds >= config.speed_zero_seconds:
        return 0.0
    left = (config.speed_zero_seconds - seconds) / (config.speed_zero_seconds - config.speed_full_seconds)
    return config.speed_bonus_max * left


def breakdown(difficulty: str, credit: float, correct: bool, hints_used: int, *, response_ms: int | None = None,
              streak: int = 0, bonuses: bool = True, config: ScoringConfig = DEFAULT_SCORING) -> dict[str, int]:
    """Each component of a game answer's score: base, hint_penalty (negative) and the bonuses."""
    earned = config.base_points[difficulty] * credit
    penalty = min(hints_used * config.hint_penalty, config.max_hint_penalty)
    parts = {"base": round(earned), "hint_penalty": -round(earned * penalty)}
    if bonuses and correct:
        parts["speed"] = round(earned * speed_share(response_ms, config))
        parts["streak"] = round(earned * min(streak * config.streak_bonus_step, config.streak_bonus_max))
        parts["no_hint"] = round(earned * config.no_hint_bonus) if hints_used == 0 else 0
    return {k: v for k, v in parts.items() if v or k == "base"}
