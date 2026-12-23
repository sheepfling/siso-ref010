"""Parsing of original SISO-REF-010 XML source files."""

from .._paths import PathInput
from .xml import EntityTypeXmlParser, ParseError

__all__ = ["EntityTypeXmlParser", "ParseError", "PathInput"]
