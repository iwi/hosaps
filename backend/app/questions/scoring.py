"""Transparent, configurable scoring. Phase 4 adds speed and streak bonuses on top."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class ScoringConfig:
    base_points: dict[str, int] = field(default_factory=lambda: {"easy": 100, "medium": 200, "hard": 300, "expert": 500})
    hint_penalty: float = 0.25          # each hint removes this share of the question's points
    max_hint_penalty: float = 0.75
    # Used from Phase 4 (games):
    speed_bonus_max: float = 0.25       # up to +25% for an instant answer
    streak_bonus_step: float = 0.1      # +10% per consecutive correct answer…
    streak_bonus_max: float = 0.5       # …up to +50%
    no_hint_bonus: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)


DEFAULT_SCORING = ScoringConfig()


def points(difficulty: str, credit: float, hints_used: int, config: ScoringConfig = DEFAULT_SCORING) -> int:
    penalty = min(hints_used * config.hint_penalty, config.max_hint_penalty)
    return round(config.base_points[difficulty] * credit * (1 - penalty))
