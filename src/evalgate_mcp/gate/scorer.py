"""The one thing you implement: a scorer that takes text and returns a Scored."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class Scored:
    score: int
    flagged_spans: list[str] = field(default_factory=list)
    cost_usd: float = 0.0


class Scorer(Protocol):
    def score(self, text: str) -> Scored: ...
