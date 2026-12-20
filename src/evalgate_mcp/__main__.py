"""evalgate-mcp [--root DIR] [--allow-external-scorers]

Runs the server over stdio. The root defaults to $EVALGATE_ROOT, then the current directory.
"""

import argparse
import os
import sys

from evalgate_mcp import __version__
from evalgate_mcp.server import build_server
from evalgate_mcp.workspace import Workspace, WorkspaceError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalgate-mcp", description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=os.environ.get("EVALGATE_ROOT") or os.getcwd())
    parser.add_argument(
        "--allow-external-scorers",
        action="store_true",
        help="let run_gate import scorers from installed packages outside the root",
    )
    parser.add_argument("--version", action="version", version=f"evalgate-mcp {__version__}")
    args = parser.parse_args(argv)
    try:
        workspace = Workspace.at(args.root, allow_external_scorers=args.allow_external_scorers)
    except WorkspaceError as exc:
        print(f"evalgate-mcp: {exc}", file=sys.stderr)
        return 2
    build_server(workspace).run("stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
