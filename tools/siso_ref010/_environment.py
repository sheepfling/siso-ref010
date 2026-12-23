"""Process settings for checkout benchmarks and offline installation checks."""

import os
from pathlib import Path
from typing import Final

# Keep OS startup, temporary directories and locale. Do not propagate the
# parent's credentials, package indexes, interpreter overrides or user hooks.
_INHERITED_NAMES: Final[tuple[str, ...]] = (
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "WINDIR",
)


def _system_environment() -> dict[str, str]:
    return {name: os.environ[name] for name in _INHERITED_NAMES if name in os.environ}


def checkout_environment(checkout: Path) -> dict[str, str]:
    """Use the selected source tree and retain executable lookup for Git."""
    env = _system_environment()
    env["PATH"] = os.environ.get("PATH", os.defpath)
    env["PYTHONPATH"] = os.pathsep.join((str(checkout / "src"), str(checkout)))
    return env


def consumer_environment(binary: Path) -> dict[str, str]:
    """Resolve executables only from the isolated installation."""
    env = _system_environment()
    env["PATH"] = str(binary)
    env["PIP_CONFIG_FILE"] = os.devnull
    return env
