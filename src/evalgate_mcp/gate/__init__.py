"""The gate core. Same fixture format and gates as github.com/mojopoly/evalgate, vendored so the
server installs from PyPI with one command."""

from evalgate_mcp.gate.fixtures import Fixture, load_fixtures
from evalgate_mcp.gate.gate import Gates, Report, Result, run
from evalgate_mcp.gate.scorer import Scored, Scorer

__all__ = ["Fixture", "Gates", "Report", "Result", "Scored", "Scorer", "load_fixtures", "run"]
