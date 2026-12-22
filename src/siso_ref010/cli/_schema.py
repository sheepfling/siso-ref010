"""Version shared by CLI envelopes and JSON Lines records."""

JSON_SCHEMA_VERSION = 1


def error_type(error: Exception) -> str:
    """Return a stable exception class name for the JSON error envelope."""
    if isinstance(error, TypeError):
        return "TypeError"
    if isinstance(error, ValueError):
        return "ValueError"
    if isinstance(error, IndexError):
        return "IndexError"
    return type(error).__name__
