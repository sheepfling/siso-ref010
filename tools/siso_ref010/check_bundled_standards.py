"""Validate every packaged standard and exercise each lookup collection."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Final
from xml.etree import ElementTree

from siso_ref010 import Collection, EntityTypePrefix, SisoRef010API
from siso_ref010.catalog import BUNDLED_STANDARD_VERSIONS, ReferenceCatalog
from siso_ref010.models.codes import KindCode
from siso_ref010.models.entity import EntityType
from siso_ref010.parsing import EntityTypeXmlParser
from siso_ref010.projection import CatalogChild
from siso_ref010.snapshots import read_snapshot_bytes
from tools.siso_ref010.standard_metadata import ProvenanceArtifact, ProvenanceEntry, ProvenanceRegistry

_PACKAGE: Final[Path] = Path("src/siso_ref010")
_STANDARDS: Final[Path] = _PACKAGE / "data/standards"


def _check_checksum_manifest(entries: dict[int, ProvenanceEntry]) -> None:
    expected = {entry.file: entry.sha256 for entry in entries.values()}
    actual: dict[str, str] = {}
    for line in (_STANDARDS / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, separator, name = line.partition("  ")
        if not separator or not digest or not name or name in actual:
            raise SystemExit("SHA256SUMS.txt contains a malformed or duplicate entry")
        actual[name] = digest
    if actual != expected:
        raise SystemExit("SHA256SUMS.txt disagrees with PROVENANCE.json")


def _prefixes(catalog: ReferenceCatalog, collection: Collection) -> Iterator[EntityTypePrefix | None]:
    if collection in {Collection.COUNTRIES, Collection.KINDS}:
        yield None
    elif collection is Collection.DOMAINS:
        kinds = dict.fromkeys(kind for kind, _ in catalog.data.domains)
        for kind in kinds or (KindCode(0),):
            yield EntityTypePrefix(kind=kind)
    else:
        depth = collection.parent_count
        found = False
        for prefix in catalog.data.children_by_prefix:
            if len(prefix) == depth:
                found = True
                yield EntityTypePrefix.from_values(prefix)
        if not found:
            yield EntityTypePrefix.from_values((0,) * depth)


def _expected_choices(
    catalog: ReferenceCatalog,
    collection: Collection,
    prefix: EntityTypePrefix | None,
) -> tuple[CatalogChild, ...]:
    match collection:
        case Collection.COUNTRIES:
            rows = catalog.get_country_choices()
        case Collection.KINDS:
            rows = catalog.get_kind_choices()
        case Collection.DOMAINS:
            assert prefix is not None and prefix.kind is not None
            rows = catalog.get_domain_choices(prefix.kind)
        case Collection.CATEGORIES | Collection.SUBCATEGORIES | Collection.SPECIFICS | Collection.EXTRAS:
            rows = catalog.get_choice_rows(prefix.values if prefix is not None else ())
    return rows


def _check_version(version: int, entry: ProvenanceEntry) -> None:
    expected_path = "data/standards/editions.xz"
    if entry.bundle_file != expected_path:
        raise ValueError(f"v{version}: unexpected bundled path {entry.bundle_file!r}")
    path = _STANDARDS / f"v{version}.xml"
    xml = path.read_bytes()
    digest = hashlib.sha256(xml).hexdigest()
    if digest != entry.sha256:
        raise ValueError(f"{path.name}: SHA-256 mismatch")
    git_blob_sha1 = hashlib.sha1(b"blob " + str(len(xml)).encode() + b"\0" + xml).hexdigest()
    if git_blob_sha1 != entry.git_blob_sha1:
        raise ValueError(f"{path.name}: Git blob SHA-1 mismatch")
    if read_snapshot_bytes(version) != xml:
        raise ValueError(f"{path.name}: decompressed bundle bytes differ from the source XML")

    standard = EntityTypeXmlParser.from_file(path)
    catalog = ReferenceCatalog(standard)
    api = SisoRef010API.bundled(version)
    if standard.title != entry.title or standard.date != entry.edition_date:
        raise ValueError(f"{path.name}: embedded edition metadata disagrees with provenance")
    info = api.info()
    if info.data_version != standard.title or info.data_date != entry.edition_date.isoformat():
        raise ValueError(f"{path.name}: API info does not reflect the selected edition")
    if (
        info.counts.countries != catalog.country_count
        or info.counts.kinds != catalog.kind_count
        or info.counts.domains != catalog.domain_count
        or info.counts.categories != catalog.category_count
        or info.counts.subcategories != catalog.subcategory_count
    ):
        raise ValueError(f"{path.name}: API counts disagree with the catalog projection")

    queried: dict[str, str] = {}
    for collection in Collection:
        prefix_count = 0
        choice_count = 0
        for prefix in _prefixes(catalog, collection):
            choices = api.choices(collection, prefix)
            expected = _expected_choices(catalog, collection, prefix)
            counts = Counter(row.value for row in expected)
            if len(choices.items) != len(expected) or any(
                choice.value != row.value
                or choice.description != row.description
                or choice.ambiguous != (counts[row.value] > 1)
                for choice, row in zip(choices.items, expected, strict=True)
            ):
                raise ValueError(
                    f"{path.name}: {collection.value} query disagrees with catalog projection "
                    f"for prefix {prefix!r}"
                )
            prefix_count += 1
            choice_count += len(choices.items)
        queried[collection.value] = f"{prefix_count} prefixes/{choice_count} choices"

    search = api.search("", limit=1)
    search_expected = catalog.search_description("")
    if search.total != len(search_expected) or search.returned > 1:
        raise ValueError(f"{path.name}: search query disagrees with catalog projection")
    if search.hits and (
        str(search.hits[0].entity),
        search.hits[0].description,
    ) != next(iter(search_expected.items())):
        raise ValueError(f"{path.name}: search result disagrees with catalog projection")
    branch = standard.entity_types[0] if standard.entity_types else None
    entity = (
        EntityType(branch.kind, branch.domain, branch.country, 0, 0, 0, 0)
        if branch is not None
        else EntityType(0, 0, 0, 0, 0, 0, 0)
    )
    description = api.describe(entity)
    if description.description != catalog.get_description_of(
        entity
    ) or description.qualified_description != catalog.get_description_of(entity, True):
        raise ValueError(f"{path.name}: describe query disagrees with catalog projection")
    print(f"OK v{version} {entry.edition_date}: choices={queried} search/describe=OK")


def _check_artifacts(artifacts: list[ProvenanceArtifact]) -> None:
    if len(artifacts) != 1:
        raise SystemExit("PROVENANCE.json must record the bundled XSD artifact")
    artifact = artifacts[0]
    if artifact.kind != "xml-schema" or artifact.file != "data/SISO-REF-010.xsd":
        raise SystemExit("PROVENANCE.json has an unexpected bundled artifact")
    relative_path = Path(artifact.file)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise SystemExit("bundled artifact path must stay inside the package")
    path = _PACKAGE / relative_path
    data = path.read_bytes()
    if len(data) != artifact.bytes:
        raise ValueError("bundled XSD byte count disagrees with PROVENANCE.json")
    if hashlib.sha256(data).hexdigest() != artifact.sha256:
        raise ValueError("bundled XSD SHA-256 disagrees with PROVENANCE.json")
    git_blob_sha1 = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if git_blob_sha1 != artifact.git_blob_sha1:
        raise ValueError("bundled XSD Git blob SHA-1 disagrees with PROVENANCE.json")
    root = ElementTree.fromstring(data)
    namespace = root.attrib.get("targetNamespace")
    if namespace != artifact.schema_namespace:
        raise ValueError("bundled XSD namespace disagrees with PROVENANCE.json")


def main() -> int:
    try:
        manifest = ProvenanceRegistry.model_validate_json((_STANDARDS / "PROVENANCE.json").read_bytes())
    except (OSError, ValueError) as error:
        raise SystemExit(f"PROVENANCE.json failed validation: {error}") from error
    historical_schemas = Path("tools/siso_ref010/standards-xsds")
    if (_STANDARDS / "SOURCES.json").exists() or (historical_schemas / "SOURCES.json").exists():
        raise SystemExit("SOURCES.json is obsolete; keep source evidence in PROVENANCE.json")
    _check_artifacts(manifest.artifacts)
    entries = {entry.version: entry for entry in manifest.entries}
    if set(entries) != set(BUNDLED_STANDARD_VERSIONS):
        raise SystemExit(
            f"provenance versions {sorted(entries)} do not match bundled versions "
            f"{list(BUNDLED_STANDARD_VERSIONS)}"
        )
    if manifest.source_verification.versions != list(BUNDLED_STANDARD_VERSIONS):
        raise SystemExit("source verification versions do not match the bundled editions")
    _check_checksum_manifest(entries)

    xml_files = tuple(_STANDARDS.glob("v*.xml"))
    actual_versions = {
        int(match.group(1))
        for path in xml_files
        if (match := re.fullmatch(r"v([0-9]+)\.xml", path.name)) is not None
    }
    if actual_versions != set(BUNDLED_STANDARD_VERSIONS) or len(xml_files) != len(actual_versions):
        raise SystemExit(
            f"bundled XML files {sorted(path.name for path in xml_files)} do not match "
            f"versions {list(BUNDLED_STANDARD_VERSIONS)}"
        )

    failures = 0
    for version in BUNDLED_STANDARD_VERSIONS:
        try:
            _check_version(version, entries[version])
        except Exception as exc:
            failures += 1
            print(f"FAIL v{version}: {type(exc).__name__}: {exc}")
    print(f"Checked {len(BUNDLED_STANDARD_VERSIONS)} editions; failures={failures}")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
