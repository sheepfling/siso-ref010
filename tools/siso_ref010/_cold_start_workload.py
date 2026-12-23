"""Runtime portion of the cold-start benchmark, imported inside the first timed stage."""

from __future__ import annotations

import tracemalloc
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import AbstractContextManager
from hashlib import sha256
from typing import TypedDict

import pydantic

from siso_ref010 import snapshots
from siso_ref010.api import SisoRef010API
from siso_ref010.catalog import ReferenceCatalog
from siso_ref010.models.standard import ChangeRequest, EntityTypeStandard

# The reference projection intentionally compares the parser's own builder with caching disabled.
from siso_ref010.parsing.xml import EntityTypeXmlParser, _children, _ModelBuilder  # pyright: ignore[reportPrivateUsage]


class _Result(TypedDict):
    version: int
    strategy: str
    traced: bool
    pydantic: str
    source_sha256: str
    model_sha256: str
    first_description: str
    indexed_records: int | None


def _tree_model(root: ET.Element, digest: str, *, cache: bool) -> EntityTypeStandard:
    """Reference tree projection for measurements only; inputs are verified bundled XML."""

    class UncachedBuilder(_ModelBuilder):
        def _change_request(self, minimum: str | None, maximum: str | None) -> ChangeRequest:
            return ChangeRequest.model_validate({"minimum": minimum, "maximum": maximum})

    builder = _ModelBuilder() if cache else UncachedBuilder()
    tables = _children(root, "cet")
    table = next((row for row in tables if row.get("name") == "Entity Types"), None)
    if table is None:
        table = next((row for row in tables if row.get("name") == "Comprehensive Entity Types"), None)
    if table is None:
        table = next((row for row in tables if _children(row, "entity")), None)
    return EntityTypeStandard.model_validate(
        {
            "source": builder.source_info(root),
            "date": root.get("date") or None,
            "namespace": root.tag[1:].split("}", 1)[0] if root.tag.startswith("{") else None,
            "revisions": tuple(
                builder.source_info(row)
                for group in _children(root, "revisions")
                for row in _children(group, "revision")
            ),
            "copyright_text": "\n".join(
                "".join(node.itertext()).strip() for node in _children(root, "copyright")
            ),
            "enumerations": tuple(builder.enumeration(row) for row in _children(root, "enum")),
            "entity_table": builder.source_info(table) if table is not None else None,
            "entity_types": (
                tuple(builder.entity_branch(branch) for branch in _children(table, "entity"))
                if table is not None
                else ()
            ),
            "xml_parse_succeeded": True,
            "source_sha256": digest,
        }
    )


def run(
    version: int, strategy: str, trace: bool, stage: Callable[[str], AbstractContextManager[None]]
) -> _Result:
    with stage("decompression_and_verification"):
        payload = snapshots.read_snapshot_bytes(version)
    if strategy == "stream":
        with stage("xml_and_source_models"):
            standard = EntityTypeXmlParser.from_bytes(payload)
    else:
        with stage("xml_parsing"):
            xml_string = payload.decode("utf-8-sig")
            root = ET.fromstring(xml_string)
        with stage("source_model_projection"):
            standard = _tree_model(root, sha256(payload).hexdigest(), cache=strategy == "tree-cached")
        with stage("release_xml_tree"):
            del root, xml_string
    with stage("catalog_projection"):
        catalog = ReferenceCatalog(standard)
        api = SisoRef010API(catalog)
    with stage("first_lookup"):
        description = api.describe("1.2.225.7.8.7.1").description
    with stage("query_warmup"):
        warmup = api.warmup()
    if trace:
        tracemalloc.stop()
    return {
        "version": version,
        "strategy": strategy,
        "traced": trace,
        "pydantic": pydantic.__version__,
        "source_sha256": sha256(payload).hexdigest(),
        "model_sha256": sha256(standard.model_dump_json().encode()).hexdigest(),
        "first_description": description,
        "indexed_records": warmup.indexed_records,
    }
