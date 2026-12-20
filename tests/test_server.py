import json

import pytest
from conftest import CONSTANT, data, error_text, write_scorer
from mcp import Client

pytestmark = pytest.mark.anyio

STUB = "examples.writing.stub:KeywordScorer"


async def test_lists_six_tools_a_resource_template_and_a_prompt(server):
    async with Client(server) as client:
        tools = {t.name: t for t in (await client.list_tools()).tools}
        templates = (await client.list_resource_templates()).resource_templates
        prompts = (await client.list_prompts()).prompts
    assert set(tools) == {
        "validate_fixtures",
        "run_gate",
        "score_text",
        "add_fixture",
        "list_runs",
        "compare_runs",
    }
    assert tools["validate_fixtures"].annotations.read_only_hint is True
    assert tools["run_gate"].annotations.read_only_hint is False
    assert [t.uri_template for t in templates] == ["evalgate://runs/{run_id}"]
    assert [p.name for p in prompts] == ["triage_failing_gate"]


async def test_validate_reports_every_bad_file(server, root):
    (root / "fixtures" / "bad-json.json").write_text("{nope", encoding="utf-8")
    (root / "fixtures" / "both.json").write_text(
        json.dumps({"id": "both", "text": "x", "label": 3, "expected_range": [1, 2]}),
        encoding="utf-8",
    )
    (root / "fixtures" / "dupe.json").write_text(
        json.dumps({"id": "human-01", "text": "y", "label": 3}), encoding="utf-8"
    )
    async with Client(server) as client:
        out = data(await client.call_tool("validate_fixtures", {"fixtures_dir": "fixtures"}))
    assert out["valid"] is False
    files = {e["file"] for e in out["errors"]}
    assert {"bad-json.json", "both.json", "*"} <= files
    assert any("duplicate fixture id: human-01" in e["error"] for e in out["errors"])


async def test_validate_passes_the_example_set(server):
    async with Client(server) as client:
        out = data(await client.call_tool("validate_fixtures", {"fixtures_dir": "fixtures"}))
    assert out == {
        "valid": True,
        "fixtures": 7,
        "labelled": 3,
        "ranged": 4,
        "protected_spans": 4,
        "errors": [],
    }


async def test_run_gate_passes_with_the_stub_and_saves_the_run(server, root):
    async with Client(server) as client:
        out = data(
            await client.call_tool(
                "run_gate",
                {"fixtures_dir": "fixtures", "scorer": STUB, "cost_max_usd": 0.03, "label": "main"},
            )
        )
    assert out["passed"] is True
    assert out["summary"].endswith("result: PASS")
    assert out["run_id"].endswith("-main")
    assert (root / ".evalgate" / "runs" / f"{out['run_id']}.json").exists()


async def test_run_gate_fails_on_a_protected_span_hit(server, root):
    spec = write_scorer(root, CONSTANT.format(score=7, spans=["Fixed in 9 lines."], cost=0.0))
    async with Client(server) as client:
        out = data(await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": spec}))
    assert out["passed"] is False
    assert any("human-01: flagged protected span" in f for f in out["failures"])


async def test_run_gate_reports_progress(server):
    seen: list[float] = []

    async def on_progress(progress, total, message):
        seen.append(progress)

    async with Client(server) as client:
        await client.call_tool(
            "run_gate",
            {"fixtures_dir": "fixtures", "scorer": STUB, "save": False},
            progress_callback=on_progress,
        )
    assert seen[0] == 0 and seen[-1] == 7


async def test_scorer_edits_are_picked_up_between_runs(server, root):
    spec = write_scorer(root, CONSTANT.format(score=7, spans=[], cost=0.0))
    async with Client(server) as client:
        first = data(await client.call_tool("score_text", {"scorer": spec, "text": "hi"}))
        write_scorer(root, CONSTANT.format(score=2, spans=[], cost=0.0))
        second = data(await client.call_tool("score_text", {"scorer": spec, "text": "hi"}))
    assert (first["score"], second["score"]) == (7, 2)


async def test_compare_flags_a_regression_between_runs(server, root):
    good = write_scorer(root, CONSTANT.format(score=7, spans=[], cost=0.001), "good")
    bad = write_scorer(
        root, CONSTANT.format(score=7, spans=["from $41k to $26k a month"], cost=0.05), "bad"
    )
    async with Client(server) as client:
        for spec in (good, bad):
            await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": spec})
        diff = data(await client.call_tool("compare_runs", {}))
        listed = data(await client.call_tool("list_runs", {"limit": 5}))
    assert diff["verdict"] == "regressed"
    assert [r["id"] for r in diff["regressions"]] == ["mixed-01"]
    assert diff["mean_cost_delta_usd"] == pytest.approx(0.049)
    assert [r["scorer"] for r in listed["runs"]] == [bad, good]


async def test_compare_without_two_runs_is_a_clean_error(server):
    async with Client(server) as client:
        result = await client.call_tool("compare_runs", {})
    assert "no previous run" in error_text(result)


async def test_add_fixture_writes_a_valid_file_and_refuses_reuse(server, root):
    args = {
        "fixtures_dir": "fixtures",
        "id": "bug-417",
        "text": "Churn fell from 6.1% to 4.3% after we killed the annual upsell modal.",
        "expected_range": [5, 7],
        "never_flag_spans": ["from 6.1% to 4.3%"],
        "notes": "User report: grader told them to cut the numbers",
    }
    async with Client(server) as client:
        out = data(await client.call_tool("add_fixture", args))
        again = await client.call_tool("add_fixture", args)
        reused = await client.call_tool("add_fixture", args | {"id": "human-01"})
        check = data(await client.call_tool("validate_fixtures", {"fixtures_dir": "fixtures"}))
    assert out["path"] == "fixtures/bug-417.json"
    assert "already exists" in error_text(again)
    assert "already" in error_text(reused)
    assert check["valid"] is True and check["fixtures"] == 8


async def test_add_fixture_rejects_a_span_missing_from_the_text(server):
    async with Client(server) as client:
        result = await client.call_tool(
            "add_fixture",
            {
                "fixtures_dir": "fixtures",
                "id": "x",
                "text": "abc",
                "label": 4,
                "never_flag_spans": ["zzz"],
            },
        )
    assert "never_flag span not in text" in error_text(result)


@pytest.mark.parametrize("bad_id", ["../escape", "a/b", ".hidden", ""])
async def test_add_fixture_rejects_unsafe_ids(server, bad_id):
    async with Client(server) as client:
        result = await client.call_tool(
            "add_fixture", {"fixtures_dir": "fixtures", "id": bad_id, "text": "abc", "label": 4}
        )
    assert result.is_error


async def test_paths_outside_the_root_are_refused(server):
    async with Client(server) as client:
        result = await client.call_tool("validate_fixtures", {"fixtures_dir": "../../etc"})
    assert "escapes the workspace root" in error_text(result)


async def test_scorers_outside_the_root_are_refused_by_default(server):
    async with Client(server) as client:
        result = await client.call_tool("score_text", {"scorer": "json:JSONDecoder", "text": "x"})
    assert "outside the workspace root" in error_text(result)


async def test_a_scorer_that_raises_names_the_fixture(server, root):
    spec = write_scorer(
        root,
        "class Scorer:\n    def score(self, text):\n        raise RuntimeError('rate limited')\n",
    )
    async with Client(server) as client:
        result = await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": spec})
    assert "scorer failed on fixture human-01" in error_text(result)
    assert "rate limited" in error_text(result)


async def test_a_scorer_returning_the_wrong_type_is_explained(server, root):
    spec = write_scorer(root, "class Scorer:\n    def score(self, text):\n        return 5\n")
    async with Client(server) as client:
        result = await client.call_tool("score_text", {"scorer": spec, "text": "x"})
    assert "expected Scored" in error_text(result)


async def test_a_dict_result_is_accepted(server, root):
    spec = write_scorer(
        root,
        "class Scorer:\n    def score(self, text):\n"
        "        return {'score': 3, 'flagged_spans': ['a'], 'cost_usd': 0.01}\n",
    )
    async with Client(server) as client:
        out = data(await client.call_tool("score_text", {"scorer": spec, "text": "a"}))
    assert out == {"score": 3, "flagged_spans": ["a"], "cost_usd": 0.01}


async def test_saved_runs_are_readable_as_resources(server):
    async with Client(server) as client:
        out = data(await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": STUB}))
        res = await client.read_resource(f"evalgate://runs/{out['run_id']}")
    body = json.loads(res.contents[0].text)
    assert body["run_id"] == out["run_id"] and body["scorer"] == STUB


async def test_prompt_tells_the_agent_not_to_edit_labels(server):
    async with Client(server) as client:
        prompt = await client.get_prompt(
            "triage_failing_gate", {"fixtures_dir": "fixtures", "scorer": STUB}
        )
    text = prompt.messages[0].content.text
    assert "never a fixture's label or range" in text


async def test_end_to_end_over_stdio(root):
    import sys

    from mcp import StdioServerParameters

    params = StdioServerParameters(
        command=sys.executable, args=["-m", "evalgate_mcp", "--root", str(root)], cwd=str(root)
    )
    async with Client(params) as client:
        out = data(await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": STUB}))
    assert out["passed"] is True


async def test_the_strict_example_regresses_on_protected_spans_only(server):
    async with Client(server) as client:
        for spec in (STUB, "examples.writing.strict:StrictScorer"):
            await client.call_tool("run_gate", {"fixtures_dir": "fixtures", "scorer": spec})
        diff = data(await client.call_tool("compare_runs", {}))
    assert diff["verdict"] == "regressed"
    assert diff["mae"][1] < 1.0
    assert [r["id"] for r in diff["regressions"]] == ["human-01", "mixed-01"]


async def test_root_can_be_this_repo_itself():
    from pathlib import Path

    import evalgate_mcp
    from evalgate_mcp.server import build_server
    from evalgate_mcp.workspace import Workspace

    repo = Path(__file__).parent.parent
    async with Client(build_server(Workspace.at(repo))) as client:
        out = data(await client.call_tool("score_text", {"scorer": STUB, "text": "Let's delve in"}))
    assert out["flagged_spans"] == ["delve"]
    assert __import__("sys").modules["evalgate_mcp"] is evalgate_mcp
