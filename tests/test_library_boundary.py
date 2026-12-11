"""ADR 0002: library code leaves display, browsers, servers and settings loading to consumers.

Covers the modules #4 rewrote; #8 extends it to the whole library.
"""

import ast
from pathlib import Path

import pytest

LIBANAF = Path(__file__).parent.parent / "libanaf"
MODULES = [
    *sorted((LIBANAF / "auth").glob("*.py")),
    LIBANAF / "invoices" / "client.py",
    LIBANAF / "invoices" / "_retry.py",
]
FORBIDDEN_IMPORTS = {"typer", "rich", "webbrowser", "werkzeug"}


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(LIBANAF)))
def test_library_module_stays_out_of_consumer_concerns(path: Path) -> None:
    tree = ast.parse(path.read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    imported |= {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    names = {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}
    names |= {alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names}

    assert not {name.split(".")[0] for name in imported} & FORBIDDEN_IMPORTS
    assert "get_settings" not in names
