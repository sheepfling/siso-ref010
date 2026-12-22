"""Check export declarations across the installed Python package."""

from importlib import import_module
from pkgutil import walk_packages

import pytest

import siso_ref010


def _public_modules() -> list[str]:
    prefix = siso_ref010.__name__ + "."
    return [siso_ref010.__name__] + [
        module.name
        for module in walk_packages(siso_ref010.__path__, prefix)
        if all(not part.startswith("_") for part in module.name.split("."))
    ]


@pytest.mark.parametrize("module_name", _public_modules())
def test_public_exports(module_name: str) -> None:
    module = import_module(module_name)
    exports = module.__all__
    assert exports and len(exports) == len(set(exports))
    for name in exports:
        assert name == "__version__" or not name.startswith("_")
        assert hasattr(module, name)

    # Conventional dependency imports need no aliases. Locally defined
    # functions and classes must either be exported or marked private.
    for name, value in vars(module).items():
        if not name.startswith("_") and getattr(value, "__module__", None) == module_name:
            assert name in exports


def test_package_reexports_are_public_at_source() -> None:
    from siso_ref010 import api

    for name in ("BundledEdition", "EnumerationNameResolution", "EnumerationNameStatus"):
        assert name in api.__all__
    assert siso_ref010.BundledEdition is api.BundledEdition
