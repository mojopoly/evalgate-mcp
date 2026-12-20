"""evalgate-mcp: let a coding agent run your LLM eval gate before it opens the PR."""

from evalgate_mcp.gate import Fixture, Gates, Report, Scored, Scorer, load_fixtures, run

__version__ = "0.1.0"
__all__ = ["Fixture", "Gates", "Report", "Scored", "Scorer", "load_fixtures", "run"]
