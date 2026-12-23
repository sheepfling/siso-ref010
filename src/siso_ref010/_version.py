"""Package version reported by the installed distribution metadata."""

from importlib.metadata import PackageNotFoundError, version
from typing import Final


def _distribution_version() -> str:
    try:
        return version("siso-ref010")
    except PackageNotFoundError:
        # A source checkout without an editable install has no distribution metadata.
        return "0+unknown"


__version__: Final[str] = _distribution_version()
