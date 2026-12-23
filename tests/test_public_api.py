"""Check export declarations across the installed Python package."""

import ast
import inspect
import json
import pickle
import tomllib
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from pkgutil import walk_packages
from types import ModuleType
from typing import NewType, cast, get_args, get_origin, get_overloads, get_type_hints

import pytest
from pydantic import BaseModel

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
    assert inspect.getdoc(module)
    statements = ast.parse(inspect.getsource(module)).body
    # Skip the module docstring and its imports.
    first = next(node for node in statements[1:] if not isinstance(node, (ast.Import, ast.ImportFrom)))
    assert isinstance(first, ast.Assign)
    assert [ast.unparse(target) for target in first.targets] == ["__all__"]
    exports = module.__all__
    assert ast.literal_eval(first.value) == exports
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
    for statement in statements:
        if isinstance(statement, (ast.Assign, ast.AnnAssign)):
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            for target in targets:
                if isinstance(target, ast.Name) and not target.id.startswith("_"):
                    if get_origin(vars(module).get(target.id)) is not None:
                        assert target.id in exports
                        assert isinstance(statement, ast.AnnAssign)
                        assert ast.unparse(statement.annotation) == "TypeAlias"


def test_python_floor_matches_development_tools() -> None:
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    tests = json.loads((root / "pyright-tests.json").read_text(encoding="utf-8"))
    minimum = project["project"]["requires-python"].removeprefix(">=")
    assert project["tool"]["pyright"]["pythonVersion"] == tests["pythonVersion"] == minimum
    assert project["tool"]["ruff"]["target-version"] == "py" + minimum.replace(".", "")


def test_entity_constructors_accept_their_declared_fields() -> None:
    from siso_ref010 import EntityType, EntityTypePrefix
    from siso_ref010.models.entity import EntityPrefixFields

    signature = inspect.signature(EntityType)
    assert tuple(signature.parameters) == tuple(EntityType.model_fields)
    assert all(p.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD for p in signature.parameters.values())
    assert all(p.default is inspect.Parameter.empty for p in signature.parameters.values())
    mixed = EntityType(1, 2, country=225, category=1, subcategory=3, specific=3, extra=4)
    assert mixed == EntityType.model_validate_json(mixed.model_dump_json())
    assert mixed == EntityType(*mixed.as_tuple())

    signature = inspect.signature(EntityTypePrefix)
    assert tuple(signature.parameters) == tuple(EntityTypePrefix.model_fields)
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in signature.parameters.values())
    assert set(get_type_hints(EntityPrefixFields)) == set(signature.parameters)
    fields: EntityPrefixFields = {"kind": 1, "domain": 0, "country": None}
    prefix = EntityTypePrefix(**fields)
    assert prefix.values == (1, 0)
    assert prefix.model_dump(exclude_unset=True) == fields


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


def _public_objects() -> dict[int, object]:
    modules = [import_module(name) for name in _public_modules()]
    exports = (getattr(module, name) for module in modules for name in getattr(module, "__all__", ()))
    return {id(value): value for value in exports}


def test_public_documentation_includes_reexports_and_model_fields() -> None:
    for value in _public_objects().values():
        if inspect.isfunction(value) or inspect.isclass(value):
            assert inspect.getdoc(value), value
        if not inspect.isclass(value):
            continue
        for name, member in vars(value).items():
            if name.startswith("_"):
                continue
            if isinstance(member, (classmethod, staticmethod, property)) or inspect.isfunction(member):
                assert inspect.getdoc(getattr(value, name)), f"{value.__name__}.{name}"
        if issubclass(value, BaseModel):
            assert value.model_config.get("validate_default"), value
            for name, field in {**value.model_fields, **value.model_computed_fields}.items():
                assert field.description, f"{value.__name__}.{name}"


def test_public_annotation_types_have_a_supported_import() -> None:
    public = _public_objects()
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


def test_error_context_is_read_only_and_survives_pickling() -> None:
    nested = [1]
    supplied = {"path": nested}
    error = siso_ref010.SisoRef010ValueError("bad path", code="", context=supplied)
    supplied.clear()
    assert error.code == ""
    assert error.context["path"] is nested
    assert siso_ref010.SisoRef010Error("missing").code == "SisoRef010Error"
    error.add_note("row 2")
    restored = pickle.loads(pickle.dumps(error))
    assert type(restored) is type(error)
    assert restored.args == error.args
    assert restored.code == error.code
    assert restored.context == error.context
    assert restored.__notes__ == ["row 2"]
    for item in (error, restored):
        with pytest.raises(TypeError):
            cast(dict[str, object], item.context)["path"] = []


def test_wire_records_preserve_tuple_interoperability() -> None:
    from siso_ref010 import EntityType, EntityTypePrefix
    from siso_ref010.models.entity import EntityFields, EntityPrefixValues

    entity = EntityType(1, 3, 153, 6, 4, 2, 0)
    fields: EntityFields = entity.as_tuple()
    assert fields == (1, 3, 153, 6, 4, 2, 0)
    assert fields.country == 153 and fields.extra == 0
    assert EntityType(*fields) == entity
    assert hash(fields) == hash(tuple(fields))
    assert type(pickle.loads(pickle.dumps(fields))) is EntityFields
    prefix: EntityPrefixValues = EntityTypePrefix(kind=1, domain=0).as_tuple()
    assert prefix.domain == 0 and prefix.country is None
    assert prefix == (1, 0, None, None, None, None, None)
    assert fields._fields == prefix._fields == tuple(EntityType.model_fields)


def test_edition_iteration_preserves_order_without_reading_ahead() -> None:
    from siso_ref010 import SisoRef010API
    from siso_ref010.api import EditionAPI

    class Source:
        versions = (1, 2)

        def read_xml(self, version: int) -> bytes:
            return f'<ebv title="Edition {version}"/>'.encode()

    def versions() -> Iterator[int]:
        yield 2
        raise RuntimeError("exhausted")

    editions = SisoRef010API.iter_editions(source=Source(), versions=versions())
    first: EditionAPI = next(editions)
    version, api = first
    assert first.version == version == 2
    assert first.api is api
    assert api.inspector.title == "Edition 2"
    with pytest.raises(RuntimeError, match="exhausted"):
        next(editions)


def test_domain_rows_keep_named_choices_and_legacy_mapping_keys() -> None:
    from siso_ref010 import DomainCode, KindCode
    from siso_ref010.catalog import ReferenceCatalog
    from siso_ref010.parsing import EntityTypeXmlParser
    from siso_ref010.projection import DomainRow

    catalog = ReferenceCatalog(
        EntityTypeXmlParser.from_string(
            '<ebv><enum uid="8" name="Platform Domain" applicability="1">'
            '<enumrow value="3" description="Surface"/></enum></ebv>'
        )
    )
    row: DomainRow = catalog.data.domain_rows[0]
    kind, choice = row
    assert row.kind == kind == 1
    assert row.choice is choice is catalog.get_domain_choices(kind)[0]
    key = (KindCode(1), DomainCode(3))
    labels = catalog.get_all_domains()
    assert labels.pop(key) == "Surface"
    assert catalog.data.domains[key] == "Surface"


def test_catalog_search_preserves_named_results_and_tuple_unpacking() -> None:
    from siso_ref010 import EntityType
    from siso_ref010.catalog import QualifiedLabels, ReferenceCatalog, SearchPath
    from siso_ref010.parsing import EntityTypeXmlParser

    catalog = ReferenceCatalog(
        EntityTypeXmlParser.from_string(
            '<ebv><cet name="Entity Types"><entity kind="1" domain="3" country="153">'
            '<category value="6" description="Example"/></entity></cet></ebv>'
        )
    )
    entity = EntityType(1, 3, 153, 6, 0, 0, 0)
    labels: QualifiedLabels = catalog.qualified_labels(entity)
    assert labels.legacy == catalog.get_description_of(entity, fully_qualified=True)
    assert "Unspecified" in labels.display
    assert labels == (labels.legacy, labels.display)
    path: SearchPath = catalog.search_paths("Example")[entity.to_key(signed=False)]
    assert path == (4, ("Example",))
    assert path.depth == 4 and path.labels == ("Example",)
