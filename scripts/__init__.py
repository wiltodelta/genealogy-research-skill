"""CLI helpers and pipelines for genealogy-research-skill."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import stat
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

__version__ = "4.2.4"

RESTORATION_BLOCKED_CATEGORIES: frozenset[str] = frozenset({"archival_document", "artwork_or_artifact"})


def configure_utf8_stdio() -> None:
    """Ensure stdout/stderr emit UTF-8 cleanly even when piped on Windows."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(OSError):
                reconfigure(encoding="utf-8", errors="replace")


def normalize_xref(raw: str) -> str:
    """Normalize a GEDCOM xref (`I4` or `@I4@`) into canonical `@I4@` form."""
    s = raw.strip()
    if not s:
        raise ValueError("Empty GEDCOM xref")
    inner = s[1:-1] if (s.startswith("@") and s.endswith("@")) else s
    if not inner or "@" in inner or any(ch.isspace() for ch in inner):
        raise ValueError(f"Invalid GEDCOM xref: {raw!r}")
    return f"@{inner}@"


def strip_dot_slash_prefix(raw_path: str) -> str:
    """Strip leading `./` prefixes without corrupting `..` traversal segments or `.hidden` filenames."""
    cleaned = raw_path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def normalize_archive_rel_path(raw_path: str) -> str:
    """Normalize a manifest relative path into POSIX form, prefixing `media/` when relative to media root."""
    cleaned = strip_dot_slash_prefix(raw_path)
    if cleaned.startswith("photos/"):
        return f"media/{cleaned}"
    return cleaned


def file_sha256_and_size(path: Path) -> tuple[str, int]:
    """Compute SHA-256 hex digest and byte length of a file in streaming chunks."""
    sha256_h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            sha256_h.update(chunk)
            size += len(chunk)
    return sha256_h.hexdigest(), size


def julian_to_gregorian_date(year: int, month: int, day: int) -> date | None:
    """Convert a Julian calendar date (including century leap days like 1900-02-29 OS) to Gregorian date."""
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    jdn = day + (153 * m + 2) // 5 + 365 * y + y // 4 - 32083
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m2 = (5 * e + 2) // 153
    j_day = e - (153 * m2 + 2) // 5 + 1
    j_month = m2 + 3 - 12 * (m2 // 10)
    j_year = d - 4800 + m2 // 10
    if (j_year, j_month, j_day) != (year, month, day):
        return None
    try:
        return date.fromordinal(jdn - 1721425)
    except (ValueError, OverflowError):
        return None


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write raw bytes to `path` via a sibling temp file, fsync, and readable permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode: int | None = None
    with contextlib.suppress(OSError):
        st = path.lstat()
        if not stat.S_ISLNK(st.st_mode):
            existing_mode = stat.S_IMODE(st.st_mode)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix=".tmp-", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if existing_mode is not None:
            with contextlib.suppress(OSError):
                os.chmod(tmp_path, existing_mode)
        else:
            # NamedTemporaryFile uses 0600; apply standard umask-respecting 0644 readability
            umask = os.umask(0)
            os.umask(umask)
            with contextlib.suppress(OSError):
                os.chmod(tmp_path, 0o666 & ~umask)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)


def load_media_manifest_entries(manifest_path: Path) -> list[dict[str, Any]]:
    """Load media_manifest.json in any supported layout (`files`, `entries`, `items`, `media`, or list)."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        iterable = raw
    elif isinstance(raw, dict):
        if isinstance(raw.get("files"), list):
            iterable = raw["files"]
        elif isinstance(raw.get("entries"), dict):
            iterable = [{"rin": k, **v} if isinstance(v, dict) else {"rin": k} for k, v in raw["entries"].items()]
        elif isinstance(raw.get("items"), list):
            iterable = raw["items"]
        elif isinstance(raw.get("media"), list):
            iterable = raw["media"]
        else:
            iterable = []
    else:
        iterable = []

    records: list[dict[str, Any]] = []
    for item in iterable:
        if not isinstance(item, dict):
            continue
        raw_rel = str(item.get("rel_path") or item.get("path") or "").strip()
        if not raw_rel:
            continue
        rel_path = normalize_archive_rel_path(raw_rel)
        rin = str(item.get("rin") or item.get("id") or Path(rel_path).stem)
        rec = dict(item)
        rec["rin"] = rin
        rec["rel_path"] = rel_path
        records.append(rec)
    return records
