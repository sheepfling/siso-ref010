"""Check the declared import graph, including imports behind conditional guards."""

import ast
from collections.abc import Container, Iterator
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


def _dependencies(path: Path, package: str, modules: Container[str]) -> Iterator[str]:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names if alias.name in modules)
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            for alias in node.names:
                # "from . import comparison" depends on the module directly.
                child = f"{source}.{alias.name}"
                if child in modules:
                    yield child
                elif source in modules:
                    yield source


def test_first_party_dependencies_are_directional_and_acyclic() -> None:
    root = Path(__file__).resolve().parents[1]
    modules = {
        ".".join(path.relative_to(folder.parent).with_suffix("").parts).removesuffix(".__init__"): path
        for folder in (root / "src" / "siso_ref010", root / "tools")
        for path in folder.rglob("*.py")
    }
    graph = TopologicalSorter[str]()
    for name, path in modules.items():
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        dependencies = set(_dependencies(path, package, modules))
        graph.add(name, *dependencies)
        if name.startswith("siso_ref010"):
            assert not any(dep == "tools" or dep.startswith("tools.") for dep in dependencies), (
                name,
                dependencies,
            )
        if name.startswith("siso_ref010.models"):
            assert all(
                dep.startswith("siso_ref010.models") or dep == "siso_ref010.errors" for dep in dependencies
            ), (name, dependencies)
        if not name.startswith(("tools", "siso_ref010.cli", "siso_ref010.__main__")):
            assert not any(dep.startswith("siso_ref010.cli") for dep in dependencies), (name, dependencies)
    graph.prepare()  # Raises CycleError with the offending import path.
