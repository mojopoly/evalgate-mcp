"""The MCP server: six tools, one resource template and one prompt over a workspace folder."""

import json
import re
from pathlib import Path
from typing import Annotated, Any

import anyio.to_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceNotFoundError, ToolError
from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from evalgate_mcp import __version__, runs
from evalgate_mcp.gate import Fixture, Gates, Report, Result, load_fixtures
from evalgate_mcp.gate.gate import protected_hits
from evalgate_mcp.workspace import Workspace, WorkspaceError

FIXTURE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

INSTRUCTIONS = """\
evalgate gates LLM features on hand labelled fixtures: accuracy (MAE and expected ranges),
safety (protected spans the model must never flag) and cost per call.

Typical loop after you change a prompt, model or scorer:
1. validate_fixtures on the fixtures folder.
2. run_gate. It saves the run.
3. compare_runs previous vs latest. Do not call a change done while the verdict is "regressed".
When a user reports a bad output, add_fixture it first, watch run_gate fail, then fix.
All paths are relative to the workspace root the server was started with.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
CALLS_SCORER = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)

FixturesDir = Annotated[str, Field(description="Fixtures folder, relative to the workspace root")]
ScorerSpec = Annotated[
    str, Field(description="Scorer as package.module:attribute, importable from the workspace root")
]


def build_server(workspace: Workspace) -> MCPServer:
    server = MCPServer(
        name="evalgate",
        title="evalgate",
        description="Run an LLM eval gate, diff runs and grow regression fixtures from an agent.",
        instructions=INSTRUCTIONS,
        version=__version__,
        website_url="https://github.com/mojopoly/evalgate-mcp",
    )

    def fixtures_path(relative: str) -> Path:
        try:
            path = workspace.path(relative)
        except WorkspaceError as exc:
            raise ToolError(str(exc)) from exc
        if not path.is_dir():
            raise ToolError(f"fixtures folder not found: {relative}")
        return path

    def scorer_for(spec: str):
        try:
            return workspace.load_scorer(spec)
        except WorkspaceError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(annotations=READ_ONLY)
    def validate_fixtures(fixtures_dir: FixturesDir) -> dict[str, Any]:
        """Check every fixture file and report all problems at once, not just the first."""
        folder = fixtures_path(fixtures_dir)
        good: list[Fixture] = []
        errors: list[dict[str, str]] = []
        for path in sorted(folder.glob("*.json")):
            if path.name.startswith("_"):
                continue
            try:
                good.append(Fixture.model_validate(json.loads(path.read_text(encoding="utf-8"))))
            except json.JSONDecodeError as exc:
                errors.append({"file": path.name, "error": f"invalid JSON: {exc}"})
            except ValidationError as exc:
                problems = "; ".join(e["msg"] for e in exc.errors(include_url=False))
                errors.append({"file": path.name, "error": problems})
        ids = [f.id for f in good]
        for dupe in sorted({i for i in ids if ids.count(i) > 1}):
            errors.append({"file": "*", "error": f"duplicate fixture id: {dupe}"})
        if not good and not errors:
            errors.append({"file": "*", "error": "no fixtures found"})
        return {
            "valid": not errors,
            "fixtures": len(good),
            "labelled": sum(1 for f in good if f.label is not None),
            "ranged": sum(1 for f in good if f.expected_range is not None),
            "protected_spans": sum(len(f.never_flag_spans) for f in good),
            "errors": errors,
        }

    @server.tool(annotations=CALLS_SCORER)
    async def run_gate(
        fixtures_dir: FixturesDir,
        scorer: ScorerSpec,
        ctx: Context,
        mae_max: Annotated[float, Field(gt=0, description="Fail when MAE reaches this")] = 1.0,
        cost_max_usd: Annotated[
            float | None, Field(ge=0, description="Fail when mean cost per call is over this")
        ] = None,
        label: Annotated[
            str | None, Field(max_length=40, description="Short tag for this run, like a branch")
        ] = None,
        save: Annotated[bool, Field(description="Save the run for compare_runs")] = True,
    ) -> dict[str, Any]:
        """Score every fixture with the scorer and apply the accuracy, safety and cost gates.

        The scorer is imported fresh on every call, so prompt edits are picked up. This calls the
        scorer once per fixture and can spend real money if the scorer calls a paid model.
        """
        folder = fixtures_path(fixtures_dir)
        try:
            fixtures = load_fixtures(folder)
        except (ValueError, json.JSONDecodeError) as exc:
            raise ToolError(f"fixtures are invalid, run validate_fixtures: {exc}") from exc
        instance = scorer_for(scorer)
        report = Report(gates=Gates(mae_max=mae_max, cost_max_usd=cost_max_usd))
        for done, fixture in enumerate(fixtures):
            await ctx.report_progress(done, len(fixtures), f"scoring {fixture.id}")
            try:
                scored = await anyio.to_thread.run_sync(instance.score, fixture.text)
            except WorkspaceError as exc:
                raise ToolError(str(exc)) from exc
            except Exception as exc:
                raise ToolError(f"scorer failed on fixture {fixture.id}: {exc!r}") from exc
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
        await ctx.report_progress(len(fixtures), len(fixtures), "done")
        out: dict[str, Any] = {"summary": report.format(), **report.to_dict()}
        if save:
            record = runs.save_run(
                workspace.runs_dir,
                report,
                scorer=scorer,
                fixtures=workspace.display(folder),
                label=label,
            )
            out["run_id"] = record["run_id"]
        return out

    @server.tool(annotations=CALLS_SCORER)
    def score_text(scorer: ScorerSpec, text: Annotated[str, Field(min_length=1)]) -> dict[str, Any]:
        """Score one piece of text without the gates. Use it to probe a case before saving it."""
        try:
            scored = scorer_for(scorer).score(text)
        except WorkspaceError as exc:
            raise ToolError(str(exc)) from exc
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(f"scorer failed: {exc!r}") from exc
        return {
            "score": scored.score,
            "flagged_spans": scored.flagged_spans,
            "cost_usd": scored.cost_usd,
        }

    @server.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
    def add_fixture(
        fixtures_dir: FixturesDir,
        id: Annotated[str, Field(description="Fixture id, also the file name")],
        text: Annotated[str, Field(min_length=1)],
        label: Annotated[
            int | None, Field(description="Hand score. Set this or expected_range")
        ] = None,
        expected_range: Annotated[
            list[int] | None,
            Field(min_length=2, max_length=2, description="[low, high]. Set this or label"),
        ] = None,
        never_flag_spans: Annotated[
            list[str] | None, Field(description="Exact substrings the scorer must never flag")
        ] = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Save a new regression fixture. Refuses to overwrite a file or reuse an existing id."""
        if not FIXTURE_ID.match(id):
            raise ToolError("id must be letters, digits, dot, dash or underscore, up to 80 chars")
        folder = fixtures_path(fixtures_dir)
        target = folder / f"{id}.json"
        if target.exists():
            raise ToolError(f"{workspace.display(target)} already exists")
        taken = set()
        for path in folder.glob("*.json"):
            try:
                taken.add(json.loads(path.read_text(encoding="utf-8")).get("id"))
            except (json.JSONDecodeError, AttributeError):
                continue
        if id in taken:
            raise ToolError(f"fixture id {id} is already used by another file")
        payload: dict[str, Any] = {"id": id, "text": text}
        if label is not None:
            payload["label"] = label
        if expected_range is not None:
            payload["expected_range"] = expected_range
        if never_flag_spans:
            payload["never_flag_spans"] = never_flag_spans
        if notes:
            payload["notes"] = notes
        try:
            Fixture.model_validate(payload)
        except ValidationError as exc:
            raise ToolError("; ".join(e["msg"] for e in exc.errors(include_url=False))) from exc
        target.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return {"path": workspace.display(target), "fixture": payload}

    @server.tool(annotations=READ_ONLY)
    def list_runs(limit: Annotated[int, Field(ge=1, le=100)] = 10) -> dict[str, Any]:
        """Most recent saved runs first, with pass or fail, MAE and cost."""
        ids = runs.list_runs(workspace.runs_dir)[-limit:][::-1]
        rows = []
        for run_id in ids:
            r = runs.load_run(workspace.runs_dir, run_id)
            rows.append(
                {
                    "run_id": run_id,
                    "label": r.get("label"),
                    "scorer": r.get("scorer"),
                    "passed": r["passed"],
                    "mae": r.get("mae"),
                    "mean_cost_usd": r["mean_cost_usd"],
                    "failures": len(r["failures"]),
                }
            )
        return {"runs": rows}

    @server.tool(annotations=READ_ONLY)
    def compare_runs(
        baseline: Annotated[str, Field(description="Run id, latest or previous")] = "previous",
        candidate: Annotated[str, Field(description="Run id, latest or previous")] = "latest",
    ) -> dict[str, Any]:
        """Diff two saved runs fixture by fixture. Verdict is regressed, improved or unchanged."""
        try:
            b = runs.load_run(workspace.runs_dir, baseline)
            c = runs.load_run(workspace.runs_dir, candidate)
        except KeyError as exc:
            raise ToolError(str(exc.args[0])) from exc
        return runs.compare(b, c)

    @server.resource(
        "evalgate://runs/{run_id}",
        name="run",
        description="A saved gate run as JSON",
        mime_type="application/json",
    )
    def read_run(run_id: str) -> str:
        try:
            return json.dumps(runs.load_run(workspace.runs_dir, run_id), indent=2)
        except KeyError as exc:
            raise ResourceNotFoundError(str(exc.args[0])) from exc

    @server.prompt(title="Triage a failing gate")
    def triage_failing_gate(fixtures_dir: str, scorer: str) -> str:
        """Walk an agent from a red gate to a fix without gaming the fixtures."""
        return (
            f"The eval gate for scorer {scorer} on {fixtures_dir} is failing or about to change.\n"
            "1. Call validate_fixtures. Fix broken fixture files only if they are malformed.\n"
            "2. Call run_gate with label 'before'.\n"
            "3. Group the failures: accuracy, protected span hits, cost. Protected span hits come "
            "first, they mean the model would tell a user to delete their best line.\n"
            "4. Fix the scorer or its prompt, never a fixture's label or range.\n"
            "5. Call run_gate with label 'after', then compare_runs previous vs latest.\n"
            "6. Report the verdict, the MAE and cost deltas, and every regression by id."
        )

    return server
