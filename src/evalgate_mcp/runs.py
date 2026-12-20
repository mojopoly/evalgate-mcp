"""Saved gate runs and the diff between two of them.

A run is the report evalgate already produces plus who ran it on what. Runs are plain JSON under
`.evalgate/runs/`, named so a directory listing sorts oldest to newest. Commit them or ignore them.
"""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evalgate_mcp.gate import Report

RUN_ID = re.compile(r"^\d{8}T\d{12}(-[a-z0-9-]{1,40})?$")


def new_run_id(label: str | None = None, now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%S%f")
    slug = re.sub(r"[^a-z0-9]+", "-", (label or "").lower()).strip("-")[:40]
    return f"{stamp}-{slug}" if slug else stamp


def save_run(
    runs_dir: Path, report: Report, *, scorer: str, fixtures: str, label: str | None
) -> dict[str, Any]:
    runs_dir.mkdir(parents=True, exist_ok=True)
    run_id = new_run_id(label)
    record = {
        "run_id": run_id,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "label": label,
        "scorer": scorer,
        "fixtures_dir": fixtures,
        "gates": {"mae_max": report.gates.mae_max, "cost_max_usd": report.gates.cost_max_usd},
        **report.to_dict(),
    }
    (runs_dir / f"{run_id}.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def list_runs(runs_dir: Path) -> list[str]:
    if not runs_dir.is_dir():
        return []
    return sorted(p.stem for p in runs_dir.glob("*.json") if RUN_ID.match(p.stem))


def resolve_run_id(runs_dir: Path, ref: str) -> str:
    """Accepts a run id, `latest`, or `previous` (the run before latest)."""
    ids = list_runs(runs_dir)
    if ref in ("latest", "previous"):
        need = 1 if ref == "latest" else 2
        if len(ids) < need:
            raise KeyError(f"no {ref} run: {len(ids)} saved run(s)")
        return ids[-need]
    if not RUN_ID.match(ref):
        raise KeyError(f"not a run id: {ref}")
    if ref not in ids:
        raise KeyError(f"no saved run {ref}")
    return ref


def load_run(runs_dir: Path, ref: str) -> dict[str, Any]:
    run_id = resolve_run_id(runs_dir, ref)
    return json.loads((runs_dir / f"{run_id}.json").read_text(encoding="utf-8"))


def _error(result: dict[str, Any]) -> int | None:
    return None if result["label"] is None else abs(result["score"] - result["label"])


def _in_range(result: dict[str, Any]) -> bool | None:
    if result["expected_range"] is None:
        return None
    lo, hi = result["expected_range"]
    return lo <= result["score"] <= hi


def compare(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    """Per fixture: what got worse, what got better, what changed without crossing a line.

    Worse means a labelled fixture moved further from its label, a ranged fixture left its range,
    or a protected span is newly flagged. A candidate that fails a gate the baseline passed is a
    regression even if no single fixture got worse, for example on cost.
    """
    base = {r["id"]: r for r in baseline["results"]}
    cand = {r["id"]: r for r in candidate["results"]}
    regressions: list[dict[str, Any]] = []
    fixes: list[dict[str, Any]] = []
    moved: list[dict[str, Any]] = []

    for fid in sorted(base.keys() & cand.keys()):
        b, c = base[fid], cand[fid]
        why_worse: list[str] = []
        why_better: list[str] = []
        be, ce = _error(b), _error(c)
        if be is not None and ce is not None and be != ce:
            (why_worse if ce > be else why_better).append(f"error {be} -> {ce}")
        bi, ci = _in_range(b), _in_range(c)
        if bi is not None and ci is not None and bi != ci:
            (why_better if ci else why_worse).append(
                f"{'entered' if ci else 'left'} range {list(c['expected_range'])}"
            )
        new_hits = sorted(set(c["never_flag_hits"]) - set(b["never_flag_hits"]))
        cleared = sorted(set(b["never_flag_hits"]) - set(c["never_flag_hits"]))
        if new_hits:
            why_worse.append(f"newly flags protected {new_hits}")
        if cleared:
            why_better.append(f"stopped flagging protected {cleared}")
        row = {"id": fid, "score": [b["score"], c["score"]]}
        if why_worse:
            regressions.append(row | {"why": why_worse})
        if why_better:
            fixes.append(row | {"why": why_better})
        if not why_worse and not why_better and b["score"] != c["score"]:
            moved.append(row)

    def delta(key: str) -> float | None:
        if baseline.get(key) is None or candidate.get(key) is None:
            return None
        return round(candidate[key] - baseline[key], 6)

    gate_flipped = baseline["passed"] and not candidate["passed"]
    if regressions or gate_flipped:
        verdict = "regressed"
    elif fixes and not candidate["passed"]:
        verdict = "improved, still failing"
    elif fixes:
        verdict = "improved"
    else:
        verdict = "unchanged" if candidate["passed"] == baseline["passed"] else "now passing"

    return {
        "verdict": verdict,
        "baseline": baseline["run_id"],
        "candidate": candidate["run_id"],
        "passed": [baseline["passed"], candidate["passed"]],
        "mae": [baseline.get("mae"), candidate.get("mae")],
        "mae_delta": delta("mae"),
        "mean_cost_usd": [baseline["mean_cost_usd"], candidate["mean_cost_usd"]],
        "mean_cost_delta_usd": delta("mean_cost_usd"),
        "regressions": regressions,
        "fixes": fixes,
        "score_moved_only": moved,
        "only_in_baseline": sorted(base.keys() - cand.keys()),
        "only_in_candidate": sorted(cand.keys() - base.keys()),
        "new_gate_failures": sorted(set(candidate["failures"]) - set(baseline["failures"])),
    }
