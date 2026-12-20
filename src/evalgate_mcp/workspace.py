"""Everything the server touches lives under one root folder.

Tool arguments come from a model, and a model can be steered by whatever text it last read. So
paths are resolved against the root and refused if they escape it, and a scorer may only be
imported from a module file inside the root unless the operator opts out at launch.
"""

import importlib
import importlib.util
import sys
from dataclasses import dataclass
from pathlib import Path

from evalgate_mcp.gate import Scored


class WorkspaceError(ValueError):
    """A request the workspace refuses. The message is safe to show the model."""


@dataclass(frozen=True, slots=True)
class Workspace:
    root: Path
    allow_external_scorers: bool = False

    @classmethod
    def at(cls, root: str | Path, *, allow_external_scorers: bool = False) -> "Workspace":
        path = Path(root).expanduser().resolve()
        if not path.is_dir():
            raise WorkspaceError(f"root is not a directory: {path}")
        return cls(root=path, allow_external_scorers=allow_external_scorers)

    @property
    def runs_dir(self) -> Path:
        return self.root / ".evalgate" / "runs"

    def path(self, relative: str) -> Path:
        candidate = (self.root / relative).resolve()
        if not candidate.is_relative_to(self.root):
            raise WorkspaceError(f"path escapes the workspace root: {relative}")
        return candidate

    def display(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix() or "."

    def load_scorer(self, spec: str):
        """Import `package.module:attribute` fresh, so edits to a prompt show up on the next run."""
        module_name, _, attr = spec.partition(":")
        if not module_name or not attr:
            raise WorkspaceError("scorer must look like package.module:attribute")
        root = str(self.root)
        if root not in sys.path:
            sys.path.insert(0, root)
        self._forget_workspace_modules()
        importlib.invalidate_caches()
        try:
            found = importlib.util.find_spec(module_name)
        except (ImportError, ValueError) as exc:
            raise WorkspaceError(f"cannot find scorer module {module_name}: {exc}") from exc
        if found is None or found.origin is None:
            raise WorkspaceError(f"cannot find scorer module {module_name}")
        if not self.allow_external_scorers and not Path(found.origin).resolve().is_relative_to(
            self.root
        ):
            raise WorkspaceError(
                f"scorer module {module_name} lives outside the workspace root. "
                "Start the server with --allow-external-scorers to permit it."
            )
        # No bytecode cache for workspace code: a pyc is keyed on mtime and size, so an edit that
        # lands in the same second with the same length would silently run the old prompt.
        previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            module = importlib.import_module(module_name)
            target = getattr(module, attr)
        except AttributeError as exc:
            raise WorkspaceError(f"{module_name} has no attribute {attr}") from exc
        except Exception as exc:  # the user's module failed at import time
            raise WorkspaceError(f"importing {module_name} failed: {exc!r}") from exc
        finally:
            sys.dont_write_bytecode = previous
        scorer = target() if isinstance(target, type) else target
        if not callable(getattr(scorer, "score", None)):
            raise WorkspaceError(f"{spec} has no score(text) method")
        return _Checked(scorer, spec)

    def _forget_workspace_modules(self) -> None:
        for name, module in list(sys.modules.items()):
            if name == "evalgate_mcp" or name.startswith("evalgate_mcp."):
                continue  # the server itself, when the root is a checkout of this repo
            origin = getattr(module, "__file__", None)
            if origin and Path(origin).resolve().is_relative_to(self.root):
                del sys.modules[name]


@dataclass(frozen=True, slots=True)
class _Checked:
    """Wraps a user scorer so a bad return value fails with a message, not a stack trace.

    Accepts this package's Scored, the evalgate library's Scored, or a plain dict with the same
    fields, so scorers written for the library work here unchanged.
    """

    inner: object
    spec: str

    def score(self, text: str) -> Scored:
        out = self.inner.score(text)
        if isinstance(out, Scored):
            return out
        fields = out if isinstance(out, dict) else getattr(out, "__dict__", None)
        if fields is None and hasattr(out, "__slots__"):
            fields = {
                k: getattr(out, k)
                for k in ("score", "flagged_spans", "cost_usd")
                if hasattr(out, k)
            }
        if (
            not fields
            or not isinstance(fields.get("score"), int)
            or isinstance(fields["score"], bool)
        ):
            raise WorkspaceError(
                f"{self.spec} returned {type(out).__name__}, expected Scored(score=int, ...)"
            )
        return Scored(
            score=fields["score"],
            flagged_spans=list(fields.get("flagged_spans") or []),
            cost_usd=float(fields.get("cost_usd") or 0.0),
        )
