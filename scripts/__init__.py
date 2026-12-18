"""CLI helpers and pipelines for genealogy-research-skill."""

from __future__ import annotations

import contextlib
import sys

__version__ = "1.0.0"


def configure_utf8_stdio() -> None:
    """Ensure stdout/stderr emit UTF-8 cleanly even when piped on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError):
                reconfigure(encoding="utf-8", errors="replace")
