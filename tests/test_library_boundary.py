"""ADR 0002: library code leaves display, browsers, servers and settings loading to consumers."""

import ast
from pathlib import Path

import pytest

LIBANAF = Path(__file__).parent.parent / "libanaf"
MODULES = sorted(p for p in LIBANAF.rglob("*.py") if LIBANAF / "cli" not in p.parents and p.name != "config.py")
FORBIDDEN_IMPORTS = {"typer", "rich", "webbrowser", "werkzeug"}
# Imported locally until #6 moves the progress display to the CLI.
RICH_PENDING = {LIBANAF / "invoices" / "process.py"}


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(LIBANAF)))
def test_library_module_stays_out_of_consumer_concerns(path: Path) -> None:
    tree = ast.parse(path.read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
    called = {f.id for f in calls if isinstance(f, ast.Name)} | {f.attr for f in calls if isinstance(f, ast.Attribute)}
    forbidden = FORBIDDEN_IMPORTS - {"rich"} if path in RICH_PENDING else FORBIDDEN_IMPORTS

    assert not {name.split(".")[0] for name in imported} & forbidden
    assert "get_settings" not in called
