"""Compare bundled edition bytes with their recorded HTTPS upstream sources.

This verifies byte identity against the registry. It does not verify a publisher
signature or authenticate a hosting account.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Final, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from tools.siso_ref010.standard_metadata import ProvenanceRegistry

_REGISTRY: Final[Path] = Path("src/siso_ref010/data/standards/PROVENANCE.json")
_MAX_DOWNLOAD_BYTES: Final[int] = 50 * 1024 * 1024
_MAX_EDITION_XML_BYTES: Final[int] = 50 * 1024 * 1024
_MAX_ARCHIVE_XML_BYTES: Final[int] = 50 * 1024 * 1024
_ALLOWED_HOSTS: Final[frozenset[str]] = frozenset(
    {
        "downloads.sourceforge.net",
        "raw.githubusercontent.com",
        "sourceforge.net",
        "svn.code.sf.net",
        "sisostandards.org",
        "www.sisostandards.org",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class _Download:
    payload: bytes
    final_url: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _EditionPayload:
    xml: bytes
    archive_member: str | None = None


def _read_https(url: str) -> _Download:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS:
        raise ValueError(f"Source URL uses an unapproved host or scheme: {url}")
    request = Request(url, headers={"User-Agent": "siso-ref010-provenance-check/1"})
    with urlopen(request, timeout=60) as response:
        final_url = cast(str, response.geturl())
        final_host = urlsplit(final_url).hostname
        if final_host not in _ALLOWED_HOSTS:
            raise ValueError(f"Source redirected to an unapproved host: {final_url}")
        payload = response.read(_MAX_DOWNLOAD_BYTES + 1)
    if len(payload) > _MAX_DOWNLOAD_BYTES:
        raise ValueError(f"Source download exceeds {_MAX_DOWNLOAD_BYTES} bytes: {url}")
    return _Download(payload=payload, final_url=final_url)


def _git_blob_sha1(payload: bytes) -> str:
    header = f"blob {len(payload)}\0".encode("ascii")
    return hashlib.sha1(header + payload).hexdigest()


def _edition_payload(payload: bytes, url: str, expected_sha256: str) -> _EditionPayload:
    if not urlsplit(url).path.casefold().endswith(".zip"):
        return _EditionPayload(xml=payload)
    matches: list[_EditionPayload] = []
    total_xml_bytes = 0
    try:
        with ZipFile(BytesIO(payload)) as archive:
            for info in archive.infolist():
                if info.filename.casefold().endswith(".xml"):
                    if info.file_size > _MAX_EDITION_XML_BYTES:
                        raise ValueError(
                            f"XML member exceeds {_MAX_EDITION_XML_BYTES} uncompressed bytes: "
                            f"{info.filename} ({info.file_size} bytes)"
                        )
                    total_xml_bytes += info.file_size
                    if total_xml_bytes > _MAX_ARCHIVE_XML_BYTES:
                        raise ValueError(
                            f"XML members exceed {_MAX_ARCHIVE_XML_BYTES} aggregate uncompressed bytes"
                        )
                    with archive.open(info) as member:
                        candidate = member.read(_MAX_EDITION_XML_BYTES + 1)
                    if len(candidate) > _MAX_EDITION_XML_BYTES:
                        raise ValueError(
                            f"XML member exceeds {_MAX_EDITION_XML_BYTES} uncompressed bytes: {info.filename}"
                        )
                    if hashlib.sha256(candidate).hexdigest() == expected_sha256:
                        matches.append(_EditionPayload(xml=candidate, archive_member=info.filename))
    except BadZipFile as error:
        raise ValueError(f"Source did not contain a valid ZIP archive: {url}") from error
    if len(matches) != 1:
        raise ValueError(
            f"Expected one XML payload matching the registry hash; found {len(matches)} in {url}"
        )
    return matches[0]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--versions", type=int, nargs="+", help="editions to verify; defaults to all")
    parser.add_argument("--registry", type=Path, default=_REGISTRY)
    args = parser.parse_args()
    try:
        registry = ProvenanceRegistry.model_validate_json(args.registry.read_bytes())
    except (OSError, ValueError) as error:
        parser.error(f"Invalid provenance registry {args.registry}: {error}")
    entries = {row.version: row for row in registry.entries}
    versions = args.versions or sorted(entries)
    failures = 0
    for version in versions:
        entry = entries.get(version)
        if entry is None:
            parser.error(f"Edition v{version} is not in {args.registry}")
        unavailable: list[str] = []
        failure: str | None = None
        for index, source in enumerate((entry.primary_source, *entry.verified_mirrors)):
            source_kind = "primary" if index == 0 else "mirror"
            source_url = source.url
            try:
                download = _read_https(source_url)
            except (HTTPError, URLError, OSError) as error:
                unavailable.append(f"{source_kind} {source_url}: {error}")
                continue
            try:
                edition = _edition_payload(download.payload, source_url, entry.sha256)
            except (ValueError, BadZipFile) as error:
                failure = f"{source_kind} source payload invalid: {error}"
                break
            edition_xml = edition.xml
            sha256 = hashlib.sha256(edition_xml).hexdigest()
            git_blob = _git_blob_sha1(edition_xml)
            if len(edition_xml) != entry.bytes or sha256 != entry.sha256 or git_blob != entry.git_blob_sha1:
                failure = (
                    f"{source_kind} source identity mismatch: bytes={len(edition_xml)}, sha256={sha256}, "
                    f"git_blob_sha1={git_blob}"
                )
                break
            member = f" member={edition.archive_member}" if edition.archive_member is not None else ""
            print(
                f"PASS v{version} ({source_kind}): bytes={len(edition_xml)} sha256={sha256} "
                f"git_blob_sha1={git_blob} source={download.final_url}{member}"
            )
            if source_kind == "mirror" and unavailable:
                print(f"  verified mirror used because {unavailable[0]}")
            break
        else:
            failure = "; ".join(unavailable) or "no primary source or mirror is listed"
        if failure is not None:
            failures += 1
            print(f"FAIL v{version}: {failure}", file=sys.stderr)
    print(f"Upstream byte checks: passed={len(versions) - failures}, failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
