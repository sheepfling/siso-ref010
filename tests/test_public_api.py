"""Check export declarations across the installed Python package."""

import ast
import inspect
from collections.abc import Iterator
from importlib import import_module
from pkgutil import walk_packages
from types import ModuleType
from typing import NewType, get_args, get_origin, get_overloads, get_type_hints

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
    if hasattr(module, "__path__") and not hasattr(module, "__all__"):
        # A package providing no API can have an empty initializer.
        assert not any(
            not name.startswith("_") and not isinstance(value, ModuleType)
            for name, value in vars(module).items()
        )
        return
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

    # Type aliases such as Literal and tuple[...] have no defining module
    # of their own. Check assignments, leaving dependency imports alone.
    for statement in ast.parse(inspect.getsource(module)).body:
        if isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            for target in targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    if get_origin(vars(module).get(target.id)) is not None:
                        assert target.id in exports


def test_package_reexports_are_public_at_source() -> None:
    from siso_ref010 import api

    for name in ("BundledEdition", "EnumerationNameResolution", "EnumerationNameStatus"):
        assert name in api.__all__
    assert siso_ref010.BundledEdition is api.BundledEdition


def test_xml_loaders_share_a_public_path_type() -> None:
    from siso_ref010 import SisoRef010API, parsing
    from siso_ref010.catalog import ReferenceCatalog
    from siso_ref010.parsing import EntityTypeXmlParser, PathInput

    assert "PathInput" in parsing.__all__
    for load in (SisoRef010API.from_xml, ReferenceCatalog.from_xml, EntityTypeXmlParser.from_file):
        assert get_type_hints(load)["path"] == PathInput


def _public_signatures(cls: type) -> Iterator[object]:
    """Inspect declared members, including constructors, properties and overloads."""
    yield cls
    for name, member in vars(cls).items():
        if name.startswith("_") and name not in ("__init__", "__new__", "__call__"):
            continue
        if isinstance(member, (staticmethod, classmethod)):
            member = member.__func__
        if isinstance(member, property):
            yield from (fn for fn in (member.fget, member.fset) if fn is not None)
        elif inspect.isfunction(member) and member.__module__ == cls.__module__:
            yield member
            yield from get_overloads(member)


def _check_public_type(annotation: object, public_ids: set[int], path: str) -> None:
    """A re-export counts even if a class is implemented in a private module."""
    target = get_origin(annotation) or annotation
    module = getattr(target, "__module__", "") or ""
    if module == siso_ref010.__name__ or module.startswith(siso_ref010.__name__ + "."):
        assert id(target) in public_ids, f"{path} requires an unsupported type {target!r}"
    # Callable stores its parameters as a list. NewType wraps its underlying type separately.
    arguments = annotation if isinstance(annotation, list) else get_args(annotation)
    for argument in arguments:
        _check_public_type(argument, public_ids, path)
    if isinstance(annotation, NewType):
        _check_public_type(annotation.__supertype__, public_ids, path)


def test_public_annotation_types_have_a_supported_import() -> None:
    modules = [import_module(name) for name in _public_modules()]
    exports = (getattr(module, name) for module in modules for name in getattr(module, "__all__", ()))
    public = {id(value): value for value in exports}
    public_ids = set(public)
    for value in public.values():
        if inspect.isclass(value):
            signatures = _public_signatures(value)
        elif inspect.isfunction(value):
            signatures = iter((value, *get_overloads(value)))
        else:
            _check_public_type(value, public_ids, str(value))
            continue
        for signature in signatures:
            for name, annotation in get_type_hints(signature).items():
                if inspect.isclass(signature) and name.startswith("_"):
                    continue
                _check_public_type(annotation, public_ids, f"{signature}.{name}")
