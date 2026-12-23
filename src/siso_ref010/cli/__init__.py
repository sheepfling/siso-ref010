"""Command-line adapter, kept separate from the Python API."""

from ._app import main
from ._text import render_diff_summary

__all__ = ["main", "render_diff_summary"]
