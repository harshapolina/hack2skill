"""The alignment documents must only point at code and tests that exist, so they cannot drift from the repository."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCUMENTS = [
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "SECURITY.md",
    ROOT / "docs" / "PROBLEM_ALIGNMENT.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    *sorted((ROOT / "docs" / "workflows").glob("*.md")),
]
REFERENCE = re.compile(r"`((?:agents|api|core|services|tests|tools|web)/[\w./-]+?)(?:::(\w+))?`")


def _tests_in(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def test_every_referenced_file_and_test_exists() -> None:
    """Each `path` or `path::test_name` named in the docs resolves to a real file and test function."""
    missing = []
    for document in DOCUMENTS:
        for path, test in REFERENCE.findall(document.read_text(encoding="utf-8")):
            target = ROOT / path
            if not target.exists():
                missing.append(f"{document.name}: {path}")
            elif test and test not in _tests_in(target):
                missing.append(f"{document.name}: {path}::{test}")
    assert not missing, missing


def test_every_agent_is_documented_and_every_workflow_has_a_diagram() -> None:
    """AGENTS.md covers all seven agents, and every workflow page carries a Mermaid sequence diagram."""
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for name in ("Coordinator", "Demand", "Weather & Hazard", "Inventory", "Fleet", "Route", "Dispatch"):
        assert f"| {name} |" in agents
    workflows = [page for page in DOCUMENTS if page.parent.name == "workflows" and page.name != "README.md"]
    assert len(workflows) >= 4
    assert all("sequenceDiagram" in page.read_text(encoding="utf-8") for page in workflows)
