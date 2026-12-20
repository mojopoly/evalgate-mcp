"""Run a scorer over fixtures and decide pass or fail against three gates.

1. Accuracy: mean absolute error on labelled fixtures stays under mae_max,
   and every ranged fixture scores inside its range.
2. Safety: no flagged span overlaps a never_flag span. One hit fails the run.
3. Cost: mean cost per call stays at or under cost_max_usd.
"""

from dataclasses import dataclass, field

from evalgate_mcp.gate.fixtures import Fixture
from evalgate_mcp.gate.scorer import Scorer


@dataclass(frozen=True, slots=True)
class Gates:
    mae_max: float = 1.0
    cost_max_usd: float | None = None


@dataclass(frozen=True, slots=True)
class Result:
    fixture_id: str
    score: int
    label: int | None
    expected_range: tuple[int, int] | None
    never_flag_hits: list[str]
    cost_usd: float

    @property
    def abs_error(self) -> int | None:
        return None if self.label is None else abs(self.score - self.label)

    @property
    def in_range(self) -> bool | None:
        if self.expected_range is None:
            return None
        lo, hi = self.expected_range
        return lo <= self.score <= hi


@dataclass(slots=True)
class Report:
    gates: Gates
    results: list[Result] = field(default_factory=list)

    @property
    def mae(self) -> float | None:
        errors = [r.abs_error for r in self.results if r.abs_error is not None]
        return sum(errors) / len(errors) if errors else None

    @property
    def mean_cost_usd(self) -> float:
        return sum(r.cost_usd for r in self.results) / len(self.results) if self.results else 0.0

    @property
    def failures(self) -> list[str]:
        out: list[str] = []
        if self.mae is not None and self.mae >= self.gates.mae_max:
            out.append(f"MAE {self.mae:.2f} is not under {self.gates.mae_max}")
        for r in self.results:
            if r.in_range is False:
                out.append(f"{r.fixture_id}: scored {r.score}, expected {list(r.expected_range)}")
            if r.never_flag_hits:
                out.append(f"{r.fixture_id}: flagged protected span(s) {r.never_flag_hits}")
        cap = self.gates.cost_max_usd
        if cap is not None and self.mean_cost_usd > cap:
            out.append(f"mean cost ${self.mean_cost_usd:.4f} is over ${cap}")
        return out

    @property
    def passed(self) -> bool:
        return not self.failures

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "fixtures": len(self.results),
            "mae": self.mae,
            "mean_cost_usd": self.mean_cost_usd,
            "failures": self.failures,
            "results": [
                {
                    "id": r.fixture_id,
                    "score": r.score,
                    "label": r.label,
                    "expected_range": r.expected_range,
                    "never_flag_hits": r.never_flag_hits,
                    "cost_usd": r.cost_usd,
                }
                for r in self.results
            ],
        }

    def format(self) -> str:
        labelled = sum(1 for r in self.results if r.label is not None)
        ranged = [r for r in self.results if r.expected_range is not None]
        lines = [f"fixtures: {len(self.results)}"]
        if self.mae is not None:
            lines.append(f"MAE on {labelled} labelled: {self.mae:.2f} (max {self.gates.mae_max})")
        if ranged:
            ok = sum(1 for r in ranged if r.in_range)
            lines.append(f"ranged in range: {ok}/{len(ranged)}")
        hits = sum(1 for r in self.results if r.never_flag_hits)
        lines.append(f"never flag hits: {hits}")
        cap = self.gates.cost_max_usd
        lines.append(
            f"mean cost: ${self.mean_cost_usd:.4f}" + (f" (max ${cap})" if cap is not None else "")
        )
        lines.append("result: PASS" if self.passed else "result: FAIL")
        lines.extend(f"  {f}" for f in self.failures)
        return "\n".join(lines)


def protected_hits(protected: list[str], flagged: list[str]) -> list[str]:
    return [p for p in protected if any(p in f or f in p for f in flagged)]


def run(scorer: Scorer, fixtures: list[Fixture], gates: Gates) -> Report:
    report = Report(gates=gates)
    for fixture in fixtures:
        scored = scorer.score(fixture.text)
        report.results.append(
            Result(
                fixture_id=fixture.id,
                score=scored.score,
                label=fixture.label,
                expected_range=fixture.expected_range,
                never_flag_hits=protected_hits(fixture.never_flag_spans, scored.flagged_spans),
                cost_usd=scored.cost_usd,
            )
        )
    return report
