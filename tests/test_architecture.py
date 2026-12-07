"""Enforces the layer order from the architecture blueprint.

core < db < data < services < ml < alerts < overview < ui. A module may import only from its own layer or a
lower one, so business logic never depends on the interface and the database never depends
on data-quality code.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parent.parent / "compound_intelligence"
LAYERS = ["core", "db", "data", "services", "ml", "alerts", "overview", "ui"]
RANK = {name: i for i, name in enumerate(LAYERS)}


def _project_imports(path: Path) -> set[str]:
    """Top-level sub-packages of compound_intelligence that a module imports."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    rel_parts = path.relative_to(PKG_DIR).parts
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level:  # relative import: resolve against this module's package
                base = list(rel_parts[:-1])[: len(rel_parts) - node.level]
                target = base + (node.module.split(".") if node.module else [])
                if target:
                    found.add(target[0])
                else:  # "from .. import x" at package root names sub-packages directly
                    found.update(a.name for a in node.names)
            elif node.module and node.module.startswith("compound_intelligence."):
                found.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("compound_intelligence."):
                    found.add(a.name.split(".")[1])
    return {f for f in found if f in RANK}


MODULES = sorted(p for p in PKG_DIR.rglob("*.py") if p.parent != PKG_DIR)


@pytest.mark.parametrize("path", MODULES, ids=lambda p: str(p.relative_to(PKG_DIR)))
def test_module_imports_respect_layers(path):
    layer = path.relative_to(PKG_DIR).parts[0]
    assert layer in RANK, f"{path} is outside the known layers {LAYERS}"
    bad = sorted(t for t in _project_imports(path) if RANK[t] > RANK[layer])
    assert not bad, f"{layer}/{path.name} imports higher layer(s) {bad}"


def test_core_imports_nothing_from_the_project():
    for path in (PKG_DIR / "core").rglob("*.py"):
        others = _project_imports(path) - {"core"}
        assert not others, f"core/{path.name} imports {sorted(others)}"
