import json
import shutil
import sys
from pathlib import Path

import pytest

from evalgate_mcp.server import build_server
from evalgate_mcp.workspace import Workspace

EXAMPLE = Path(__file__).parent.parent / "examples" / "writing" / "fixtures"


def write_scorer(root: Path, body: str, name: str = "scorer_mod") -> str:
    (root / f"{name}.py").write_text(body, encoding="utf-8")
    return f"{name}:Scorer"


CONSTANT = """
from evalgate_mcp import Scored

class Scorer:
    def score(self, text):
        return Scored(score={score}, flagged_spans={spans}, cost_usd={cost})
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(EXAMPLE, tmp_path / "fixtures")
    shutil.copytree(EXAMPLE.parent.parent, tmp_path / "examples")
    yield tmp_path
    for name in [
        n for n, m in sys.modules.items() if str(tmp_path) in str(getattr(m, "__file__", ""))
    ]:
        del sys.modules[name]
    if str(tmp_path) in sys.path:
        sys.path.remove(str(tmp_path))


@pytest.fixture
def server(root: Path):
    return build_server(Workspace.at(root))


def data(result) -> dict:
    assert not result.is_error, result.content
    if result.structured_content is not None:
        return result.structured_content
    return json.loads(result.content[0].text)


def error_text(result) -> str:
    assert result.is_error, result
    return result.content[0].text
