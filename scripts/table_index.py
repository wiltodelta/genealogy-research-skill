#!/usr/bin/env python3
"""Search a local CSV, XLSX, or flat JSON index and group matches by explicit columns.

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
Matches or groups locate leads only; they never establish identity or kinship.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import logging
import math
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

if __package__:
    from . import atomic_write_bytes, configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import atomic_write_bytes, configure_utf8_stdio

log = logging.getLogger(__name__)

MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES = 128 * 1024 * 1024
MAX_ROWS = 100_000
MAX_COLUMNS = 256


def normalize_cell(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _drop_trailing_empty(values: list[str]) -> list[str]:
    end = len(values)
    while end and not values[end - 1].strip():
        end -= 1
    return values[:end]


def _read_csv(payload: bytes) -> tuple[list[str], list[tuple[int, list[str]]]]:
    with io.StringIO(payload.decode("utf-8-sig"), newline="") as handle:
        reader = csv.reader(handle, strict=True)
        header = next(reader, None)
        if header is None:
            raise ValueError("Empty CSV file")
        rows: list[tuple[int, list[str]]] = []
        for idx, row in enumerate(reader, start=2):
            if len(rows) >= MAX_ROWS:
                raise ValueError("CSV exceeds local row limit")
            rows.append((idx, row))
    return header, rows


def _read_json(payload: bytes, records_key: str | None) -> tuple[list[str], list[tuple[int, list[str]]]]:
    data = json.loads(payload.decode("utf-8-sig"))
    if records_key is not None:
        if not isinstance(data, dict) or records_key not in data:
            raise ValueError(f"JSON object missing records key {records_key!r}")
        data = data[records_key]
    if not isinstance(data, list):
        raise ValueError("JSON must be a list of objects (or supply --records-key)")
    if len(data) > MAX_ROWS:
        raise ValueError("JSON exceeds local row limit")
    header: list[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"JSON record {idx} must be an object")
        for key, val in item.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"JSON record {idx} contains an empty key")
            if isinstance(val, (dict, list)):
                raise ValueError(f"JSON record {idx} field {key!r}: only scalar values are supported")
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"JSON record {idx} field {key!r}: non-finite number")
            if key not in seen:
                seen.add(key)
                header.append(key)
    if not header:
        raise ValueError("JSON contains no records or fields")
    rows = [(i + 1, ["" if item.get(k) is None else str(item[k]) for k in header]) for i, item in enumerate(data)]
    return header, rows


def _read_xlsx(payload: bytes, sheet: str | None) -> tuple[list[str], list[tuple[int, list[str]]], str]:
    try:
        import openpyxl
    except ImportError as exc:
        raise ValueError("Reading .xlsx requires openpyxl and defusedxml (CSV/JSON work without them)") from exc
    if not getattr(openpyxl, "DEFUSEDXML", False):
        raise ValueError("Reading .xlsx requires defusedxml to be installed and active")
    # Guard against XLSX zip-bombs before openpyxl inflates XML streams
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > MAX_XLSX_UNCOMPRESSED_BYTES:
            raise ValueError(
                f"XLSX uncompressed payload ({total_uncompressed} bytes) exceeds "
                f"{MAX_XLSX_UNCOMPRESSED_BYTES} byte safety limit"
            )
    try:
        book = openpyxl.load_workbook(
            io.BytesIO(payload), read_only=True, data_only=True, keep_links=False, keep_vba=False
        )
    except Exception as exc:
        raise ValueError(f"Invalid or corrupted .xlsx workbook: {exc}") from exc
    try:
        if sheet is None and len(book.sheetnames) != 1:
            raise ValueError(f"Workbook has multiple sheets; specify --sheet ({book.sheetnames})")
        sheet_name = sheet or book.sheetnames[0]
        if sheet_name not in book.sheetnames:
            raise ValueError(f"Sheet {sheet_name!r} not found")
        ws = book[sheet_name]
        row_iter = ws.iter_rows(values_only=True)
        raw_header = next(row_iter, None)
        if raw_header is None:
            raise ValueError("Empty worksheet")
        header = ["" if c is None else str(c).strip() for c in raw_header]
        rows: list[tuple[int, list[str]]] = []
        for idx, raw_row in enumerate(row_iter, start=2):
            if len(rows) >= MAX_ROWS:
                raise ValueError("Worksheet exceeds local row limit")
            rows.append((idx, ["" if c is None else str(c) for c in raw_row]))
        return header, rows, sheet_name
    finally:
        book.close()


def analyze_table(
    path: Path,
    name_columns: list[str],
    variants: list[str],
    group_columns: list[str] | None = None,
    contains: bool = False,
    sheet: str | None = None,
    records_key: str | None = None,
) -> dict[str, Any]:
    """Search a local CSV/XLSX/JSON index and group matching rows."""
    group_columns = group_columns or []
    with path.open("rb") as fh:
        payload = fh.read(MAX_INPUT_BYTES + 1)
    if len(payload) > MAX_INPUT_BYTES:
        raise ValueError("Input file exceeds 32 MiB local helper limit")

    suffix = path.suffix.lower()
    used_sheet: str | None = None
    if suffix == ".csv":
        header, source_rows = _read_csv(payload)
    elif suffix == ".json":
        header, source_rows = _read_json(payload, records_key)
    elif suffix == ".xlsx":
        header, source_rows, used_sheet = _read_xlsx(payload, sheet)
    else:
        raise ValueError(f"Unsupported table format {suffix!r}; use .csv, .xlsx, or .json")

    header = [h.strip() for h in _drop_trailing_empty(header)]
    if len(header) > MAX_COLUMNS or any(not h for h in header) or len(set(header)) != len(header):
        raise ValueError("Table headers must be non-empty, unique, and within column limits")

    missing = [col for col in name_columns + group_columns if col not in header]
    if missing:
        raise ValueError(f"Missing columns: {', '.join(missing)}")

    terms = list(dict.fromkeys(normalize_cell(v) for v in variants if v.strip()))
    if not terms:
        raise ValueError("Provide at least one non-empty --variant")

    examined = 0
    matched_entries: list[dict[str, Any]] = []
    for row_num, values in source_rows:
        cleaned = _drop_trailing_empty(values) if suffix != ".json" else values
        if not cleaned:
            continue
        if len(cleaned) > len(header):
            raise ValueError(
                f"Row {row_num} has {len(cleaned)} columns, exceeding header width ({len(header)}); "
                "add missing header names or fix unescaped delimiters"
            )
        examined += 1
        padded = cleaned + [""] * (len(header) - len(cleaned))
        record = dict(zip(header, padded, strict=True))
        norm_fields = {col: normalize_cell(record[col]) for col in name_columns}
        found_terms: list[str] = []
        matched_cols: set[str] = set()
        for term in terms:
            cols = [c for c, val in norm_fields.items() if (term in val if contains else term == val)]
            if cols:
                found_terms.append(term)
                matched_cols.update(cols)
        if not found_terms and not group_columns:
            continue
        key = tuple(normalize_cell(record[col]) for col in group_columns)
        matched_entries.append(
            {
                "row": row_num,
                "values": record,
                "matched_variants": found_terms,
                "matched_columns": [c for c in name_columns if c in matched_cols],
                "_key": key,
            }
        )

    buckets: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    ungrouped: list[dict[str, Any]] = []
    for entry in matched_entries:
        key = entry.pop("_key")
        if group_columns and all(key):
            buckets[key].append(entry)
        elif entry["matched_variants"]:
            ungrouped.append(entry)

    groups = [
        {"key": dict(zip(group_columns, key, strict=True)), "rows": entries}
        for key, entries in buckets.items()
        if any(r["matched_variants"] for r in entries)
    ]

    return {
        "source": {
            "file": str(path),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "sheet": used_sheet,
        },
        "search": {
            "columns": name_columns,
            "variants": variants,
            "mode": "contains" if contains else "exact",
            "group_by": group_columns,
        },
        "rows_examined": examined,
        "groups": groups,
        "ungrouped_matches": ungrouped,
        "notice": (
            "Matches and groups are field leads only, not established identities or kinship. Verify primary scans."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--sheet", help="XLSX sheet name")
    parser.add_argument("--records-key", help="JSON array key when root is an object")
    parser.add_argument("--name-column", action="append", required=True, help="Search column (repeatable)")
    parser.add_argument("--variant", action="append", required=True, help="Spelling variant (repeatable)")
    parser.add_argument("--group-by", action="append", default=[], help="Grouping column (repeatable)")
    parser.add_argument("--contains", action="store_true", help="Substring match instead of exact field match")
    parser.add_argument("--out", type=Path, help="Output JSON path (refuses to overwrite existing files)")
    args = parser.parse_args(argv)

    try:
        result = analyze_table(
            args.file,
            name_columns=args.name_column,
            variants=args.variant,
            group_columns=args.group_by,
            contains=args.contains,
            sheet=args.sheet,
            records_key=args.records_key,
        )
        encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            if args.out.exists() or args.out.is_symlink():
                raise FileExistsError(f"Output file already exists: {args.out}")
            atomic_write_bytes(args.out, encoded.encode("utf-8"))
            log.info("Wrote table analysis to %s", args.out)
        else:
            sys.stdout.write(encoded)
        return 0
    except (OSError, ValueError, KeyError, csv.Error, zipfile.BadZipFile, ET.ParseError) as exc:
        log.error("Table index search failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
