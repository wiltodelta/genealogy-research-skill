#!/usr/bin/env python3
"""Relatives crowdsourcing inbox CLI: submit, list, review, and archive family patches.

Keeps unverified family testimony and photo submissions separated from the canonical GEDCOM
until reconciled against primary archival or DNA records. Every mutating command supports
`--dry-run`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

if __package__:
    from . import atomic_write_bytes, configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import atomic_write_bytes, configure_utf8_stdio

log = logging.getLogger(__name__)
PATCH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def _patch_id(payload: dict[str, Any]) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:8]
    return f"p_{stamp}_{digest}"


def submit_patch(
    inbox_dir: Path,
    contributor: str,
    person_id: str,
    field_name: str,
    proposed_value: str,
    basis: str,
    notes: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Create a pending family-crowdsourcing patch file under inbox_dir/pending/."""
    payload: dict[str, Any] = {
        "contributor": contributor.strip(),
        "person_id": person_id.strip(),
        "field": field_name.strip(),
        "proposed_value": proposed_value.strip(),
        "basis": basis.strip(),
        "notes": notes.strip(),
        "status": "pending",
        "submitted_at": datetime.now(UTC).isoformat(),
    }
    pid = _patch_id(payload)
    payload["patch_id"] = pid
    target = inbox_dir / "pending" / f"{pid}.json"
    if not dry_run:
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Pending patch already exists: {target}")
        atomic_write_bytes(target, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return {"patch": payload, "path": str(target), "dry_run": dry_run}


def list_patches(inbox_dir: Path, state: str = "pending") -> list[dict[str, Any]]:
    """List patches in pending or archived state."""
    if state not in {"pending", "archived"}:
        raise ValueError(f"Invalid inbox state {state!r}; expected 'pending' or 'archived'")
    folder = inbox_dir / state
    if not folder.is_dir():
        return []
    patches: list[dict[str, Any]] = []
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        patches.append(json.loads(path.read_text(encoding="utf-8")))
    return patches


def archive_patch(
    inbox_dir: Path,
    patch_id: str,
    resolution: str,
    archival_source: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Move a reconciled patch from pending/ to archived/ with strict patch_id validation."""
    if not PATCH_ID_RE.fullmatch(patch_id):
        raise ValueError(f"Invalid patch_id (must match [A-Za-z0-9_-]{{1,80}}): {patch_id!r}")
    pending_root = (inbox_dir / "pending").resolve()
    archived_root = (inbox_dir / "archived").resolve()
    raw_src = pending_root / f"{patch_id}.json"
    if raw_src.is_symlink():
        raise ValueError(f"Refusing symlink in inbox pending/: {raw_src}")
    src = raw_src.resolve()
    dst = (archived_root / f"{patch_id}.json").resolve()
    if src.parent != pending_root or dst.parent != archived_root or src == dst:
        raise ValueError(f"Path traversal or collision rejected for patch_id {patch_id!r}")
    if not src.is_file():
        raise FileNotFoundError(f"Pending patch not found: {src}")
    if dst.exists():
        raise FileExistsError(f"Archived patch already exists: {dst}")
    data = json.loads(src.read_text(encoding="utf-8"))
    data["status"] = "archived"
    data["resolution"] = resolution.strip()
    data["archival_source"] = archival_source.strip()
    data["archived_at"] = datetime.now(UTC).isoformat()
    if not dry_run:
        atomic_write_bytes(dst, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        src.unlink()
    return {"patch": data, "archived_path": str(dst), "dry_run": dry_run}


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--inbox-dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="Root directory for crowdsourcing inbox",
    )

    parser = argparse.ArgumentParser(description=__doc__, parents=[common])
    sub = parser.add_subparsers(dest="command", required=True)

    p_sub = sub.add_parser("submit", parents=[common], help="Record a relative's proposed correction or testimony")
    p_sub.add_argument("--contributor", required=True)
    p_sub.add_argument("--person-id", required=True)
    p_sub.add_argument("--field", required=True)
    p_sub.add_argument("--value", required=True)
    p_sub.add_argument("--basis", required=True, help="firsthand-testimony, family-lore, photo-back, etc.")
    p_sub.add_argument("--notes", default="")
    p_sub.add_argument("--dry-run", action="store_true")

    p_list = sub.add_parser("list", parents=[common], help="List pending or archived patches")
    p_list.add_argument("--state", choices=["pending", "archived"], default="pending")

    p_arch = sub.add_parser("archive", parents=[common], help="Archive a verified or rejected patch")
    p_arch.add_argument("--patch-id", required=True)
    p_arch.add_argument("--resolution", required=True, help="e.g. merged-into-gedcom, kept-as-alternate-note, refuted")
    p_arch.add_argument("--source", default="", help="Primary archival or DNA citation used for verification")
    p_arch.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    inbox_dir: Path | None = getattr(args, "inbox_dir", None)
    if inbox_dir is None:
        parser.error("--inbox-dir is required (may be placed before or after the subcommand)")
    args.inbox_dir = inbox_dir
    try:
        if args.command == "submit":
            res = submit_patch(
                args.inbox_dir,
                contributor=args.contributor,
                person_id=args.person_id,
                field_name=args.field,
                proposed_value=args.value,
                basis=args.basis,
                notes=args.notes,
                dry_run=args.dry_run,
            )
        elif args.command == "list":
            patches = list_patches(args.inbox_dir, state=args.state)
            res = {"state": args.state, "count": len(patches), "patches": patches}
        else:
            res = archive_patch(
                args.inbox_dir,
                patch_id=args.patch_id,
                resolution=args.resolution,
                archival_source=args.source,
                dry_run=args.dry_run,
            )
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.error("Inbox command failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
