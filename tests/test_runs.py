from datetime import UTC, datetime

import pytest

from evalgate_mcp import runs


def record(run_id, results, passed=True, failures=(), mae=None, cost=0.0):
    return {
        "run_id": run_id,
        "passed": passed,
        "failures": list(failures),
        "mae": mae,
        "mean_cost_usd": cost,
        "results": results,
    }


def res(fid, score, label=None, rng=None, hits=()):
    return {
        "id": fid,
        "score": score,
        "label": label,
        "expected_range": rng,
        "never_flag_hits": list(hits),
        "cost_usd": 0.0,
    }


def test_run_ids_sort_by_time_and_carry_a_safe_slug():
    a = runs.new_run_id("Fix/Prompt v2!", datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=UTC))
    b = runs.new_run_id(None, datetime(2026, 1, 2, 3, 4, 5, 7, tzinfo=UTC))
    assert a == "20260102T030405000006-fix-prompt-v2"
    assert a < b and runs.RUN_ID.match(a) and runs.RUN_ID.match(b)


def test_resolve_refuses_path_tricks(tmp_path):
    with pytest.raises(KeyError):
        runs.resolve_run_id(tmp_path, "../../secrets")


def test_label_error_growth_is_a_regression():
    diff = runs.compare(
        record("a", [res("x", 5, label=5)], mae=0.0),
        record("b", [res("x", 3, label=5)], mae=2.0),
    )
    assert diff["verdict"] == "regressed"
    assert diff["regressions"][0]["why"] == ["error 0 -> 2"]
    assert diff["mae_delta"] == 2.0


def test_entering_a_range_while_still_failing():
    diff = runs.compare(
        record("a", [res("x", 1, rng=[4, 7]), res("y", 1, rng=[4, 7])], passed=False),
        record("b", [res("x", 5, rng=[4, 7]), res("y", 1, rng=[4, 7])], passed=False),
    )
    assert diff["verdict"] == "improved, still failing"
    assert diff["fixes"][0]["why"] == ["entered range [4, 7]"]


def test_cost_only_failure_counts_as_regressed():
    diff = runs.compare(
        record("a", [res("x", 5, label=5)], cost=0.01),
        record("b", [res("x", 5, label=5)], passed=False, failures=["cost"], cost=0.05),
    )
    assert diff["verdict"] == "regressed"
    assert diff["regressions"] == []
    assert diff["new_gate_failures"] == ["cost"]


def test_score_moves_inside_tolerance_are_listed_not_judged():
    diff = runs.compare(
        record("a", [res("x", 5, rng=[4, 7])]), record("b", [res("x", 6, rng=[4, 7])])
    )
    assert diff["verdict"] == "unchanged"
    assert diff["score_moved_only"] == [{"id": "x", "score": [5, 6]}]


def test_added_and_removed_fixtures_are_reported():
    diff = runs.compare(record("a", [res("x", 5, label=5)]), record("b", [res("y", 5, label=5)]))
    assert diff["only_in_baseline"] == ["x"] and diff["only_in_candidate"] == ["y"]
