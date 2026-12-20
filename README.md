# evalgate-mcp

Your coding agent edits a prompt, the diff looks fine, and it opens the PR. Nobody ran the evals.

evalgate-mcp gives the agent the eval gate as tools. It runs the gate, diffs the run against the last one, and won't call the change done while the verdict says `regressed`. When a user reports a bad output, the agent saves it as a fixture first, watches the gate go red, then fixes the prompt.

Works with Claude Code, Cursor, Claude Desktop and any MCP client. Built on the [evalgate](https://github.com/mojopoly/evalgate) fixture format and gates.

<!-- mcp-name: io.github.mojopoly/evalgate-mcp -->

## What a regression looks like

A stricter grading prompt that also flags numbers. MAE moves from 0.00 to 0.33, well under the 1.0 limit, so an accuracy only check would wave it through. `compare_runs` doesn't:

```json
{
  "verdict": "regressed",
  "passed": [true, false],
  "mae_delta": 0.333333,
  "mean_cost_delta_usd": 0.004,
  "regressions": [
    { "id": "human-01", "score": [7, 6],
      "why": ["error 0 -> 1", "newly flags protected ['Fixed in 9 lines.']"] },
    { "id": "mixed-01", "score": [6, 5],
      "why": ["newly flags protected ['from $41k to $26k a month']"] }
  ]
}
```

That's real output from the two scorers in [`examples/writing`](examples/writing). Reproduce it with the prompt in [Try it](#try-it).

## Install

Needs [uv](https://docs.astral.sh/uv/). Run these from the repo you want to gate.

**Claude Code**

```
claude mcp add evalgate --scope project -- uvx evalgate-mcp
```

**Cursor**, in `.cursor/mcp.json`:

```json
{ "mcpServers": { "evalgate": { "command": "uvx", "args": ["evalgate-mcp"] } } }
```

**Claude Desktop**, in `claude_desktop_config.json`. Desktop doesn't launch in your repo, so pass the root:

```json
{ "mcpServers": { "evalgate": {
  "command": "uvx", "args": ["evalgate-mcp", "--root", "/path/to/your/repo"] } } }
```

The root is `--root`, then `$EVALGATE_ROOT`, then the launch directory.

## Tools

| Tool | What it does | Writes |
|---|---|---|
| `validate_fixtures` | Checks every fixture file and returns all problems at once | no |
| `run_gate` | Scores every fixture, applies accuracy, protected span and cost gates, saves the run. Streams progress per fixture | `.evalgate/runs/` |
| `compare_runs` | Diffs two runs fixture by fixture. Verdict: `regressed`, `improved`, `improved, still failing`, `now passing`, `unchanged` | no |
| `list_runs` | Recent runs with pass or fail, MAE and cost | no |
| `score_text` | Scores one string without the gates, to probe a case | no |
| `add_fixture` | Saves a new regression case. Refuses to overwrite a file or reuse an id | fixtures folder |

Plus a resource template, `evalgate://runs/{run_id}`, and a prompt, `triage_failing_gate`, which walks the agent from red to green and tells it to fix the scorer, never the labels.

`compare_runs` counts as a regression: a labelled fixture moving further from its label, a ranged fixture leaving its range, a protected span newly flagged, or a candidate failing a gate the baseline passed, cost included. Score changes that cross no line are listed under `score_moved_only` and not judged.

## Fixtures and scorers

Same format as evalgate. One JSON file per case, with a hand `label` or an `expected_range`, never both:

```json
{
  "id": "mixed-01",
  "text": "We cut cloud spend from $41k to $26k a month by deleting three staging environments nobody used. Seamless? No. Two engineers lost a day each.",
  "expected_range": [4, 7],
  "never_flag_spans": ["from $41k to $26k a month"]
}
```

A scorer is any object with `score(text)` that returns a score, the spans it flagged and what the call cost:

```python
from evalgate_mcp import Scored


class MyScorer:
    def score(self, text: str) -> Scored:
        ...
        return Scored(score=5, flagged_spans=["..."], cost_usd=0.0012)
```

Pass it to tools as `package.module:attribute`, for example `graders.post:MyScorer`. Scorers written for the evalgate library work unchanged, and so does a plain dict with the same keys. For a full Claude scorer with structured output, prompt caching and cost from the usage block, see [evalgate's example](https://github.com/mojopoly/evalgate/blob/main/examples/post_scoring/claude.py).

The scorer is imported fresh on every call with no bytecode cache, so the agent's last edit to the prompt is what runs.

## Safety model

Tool arguments come from a model, and a model can be steered by whatever it last read: a README, an issue, a fixture. So:

- Every path resolves against the workspace root. `../` out of it is refused.
- A scorer may only be imported from a file inside the root. Start with `--allow-external-scorers` to permit installed packages.
- `add_fixture` ids are restricted to letters, digits, `.`, `_` and `-`, and it never overwrites.
- `run_gate` and `score_text` are annotated as open world, because a scorer may call a paid API. Clients that confirm open world calls will confirm these.

It runs your scorer code, the same as running your tests does. Point it at repos you trust.

## Try it

```
git clone https://github.com/mojopoly/evalgate-mcp && cd evalgate-mcp
claude mcp add evalgate --scope project -- uv run evalgate-mcp
claude
```

Then ask:

> Run the gate on examples/writing/fixtures with examples.writing.stub:KeywordScorer, then with examples.writing.strict:StrictScorer, and compare the two runs.

## Develop

```
uv sync
uv run pytest        # 39 tests, including one over real stdio
uv run ruff check .
```

Releases: bump the version in `pyproject.toml` and `server.json`, push a `v*` tag. CI publishes to PyPI and lists the server in the [MCP Registry](https://registry.modelcontextprotocol.io).

## License

MIT
