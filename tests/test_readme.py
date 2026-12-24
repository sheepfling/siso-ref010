"""Run the README and Python guides against the public package entry points."""

import ast
import re
from pathlib import Path
from typing import Final

import pytest

import siso_ref010

_PUBLIC_API: Final[frozenset[str]] = frozenset(
    {
        "__version__",
        "BundledEdition",
        "BundledStandards",
        "CategoryCode",
        "Collection",
        "CountryCode",
        "DomainCode",
        "EntityDescription",
        "EntityInput",
        "EntityLookupError",
        "EntityResolution",
        "ResolutionStatus",
        "SearchHit",
        "EntityFieldCode",
        "EntityKey",
        "EntityType",
        "EntityTypePrefix",
        "ExtraCode",
        "KindCode",
        "SisoRef010API",
        "SisoRef010Error",
        "SisoRef010IndexError",
        "SisoRef010TypeError",
        "SisoRef010ValueError",
        "SpecificCode",
        "SubcategoryCode",
        "decode_key",
        "encode_entity",
    }
)


def _python_examples(document: str = "README.md") -> list[str]:
    text = (Path(__file__).resolve().parents[1] / document).read_text(encoding="utf-8")
    return re.findall(r"```python\n(.*?)\n```", text, flags=re.DOTALL)


def test_top_level_exports_are_the_supported_api() -> None:
    assert set(siso_ref010.__all__) == _PUBLIC_API
    assert all(hasattr(siso_ref010, name) for name in _PUBLIC_API)
    assert not hasattr(siso_ref010, "ReferenceCatalog")
    assert not hasattr(siso_ref010, "EditionDiff")
    assert not hasattr(siso_ref010, "EntityTypeXmlParser")


def test_readme_python_examples_import_public_names() -> None:
    examples = _python_examples()
    assert examples
    imported_names = []
    for example in examples:
        for node in ast.walk(ast.parse(example)):
            if isinstance(node, ast.ImportFrom) and node.module == "siso_ref010":
                imported_names.extend(alias.name for alias in node.names)

    assert imported_names
    for name in imported_names:
        assert name in siso_ref010.__all__, f"README imports non-public name: {name}"
        assert hasattr(siso_ref010, name), f"README imports missing name: {name}"


def test_readme_python_examples_execute_independently(capsys: pytest.CaptureFixture[str]) -> None:
    for index, example in enumerate(_python_examples(), start=1):
        namespace: dict[str, object] = {"__name__": f"readme_example_{index}"}
        code = compile(ast.parse(example), f"README.md Python example {index}", "exec")
        exec(code, namespace)
    output = capsys.readouterr().out
    assert "F-16C Block 50/52\nTrue" in output
    assert "1.3.153.6.4.2.0 F803 Tromp" in output
    assert "4 F-16C Block 50/52" in output
    assert "(1, 3, 153, 6, 1) Tromp Class\n(1, 3, 153, 6, 4, 2) F803 Tromp" in output


@pytest.mark.parametrize("guide", ["docs/api.md", "docs/consumer-integration.md"])
def test_guide_examples_run_in_order(guide: str) -> None:
    examples = _python_examples(guide)
    assert examples
    namespace: dict[str, object] = {"__name__": "guide"}
    for index, example in enumerate(examples, start=1):
        exec(compile(example, f"{guide} Python example {index}", "exec"), namespace)
