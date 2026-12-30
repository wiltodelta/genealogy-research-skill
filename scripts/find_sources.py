#!/usr/bin/env python3
"""Search the local curated source catalog (`references/seed-sources.md`).

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
No network access or personal data required.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date
from pathlib import Path
from typing import NamedTuple

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

REFERENCES = Path(__file__).resolve().parents[1] / "references"
REGIONS = (
    "north-america",
    "uk-ireland",
    "western-europe",
    "scandinavia",
    "latin-america",
    "middle-east",
    "asia",
    "africa",
    "oceania",
    "russia",
    "ukraine",
    "belarus",
    "lithuania",
    "baltics",
    "moldova",
    "caucasus",
    "central-asia",
    "military",
    "repression",
    "diaspora",
    "dna",
)
RECORD_HINTS: dict[str, tuple[str, ...]] = {
    "parish": (
        "parish",
        "church book",
        "metric",
        "metrical",
        "vital",
        "rabbinate",
        "agad",
        "метрик",
        "приход",
        "confession",
        "исповед",
    ),
    "revision": ("revision", "ревиз", "poll-tax", "f. 350", "f. 134"),
    "census": ("census", "перепис", "agricultural"),
    "civil": ("civil", "zags", "загс", "probate", "notarial"),
    "military": ("wwi", "wwii", "tsamo", "gwar", "pamyat", "regiment", "military"),
    "repression": ("repression", "rehabilit", "holocaust", "ostarbeiter", "deport", "memory book"),
    "newspaper": ("newspaper", "gazette", "periodical", "arcanum"),
    "dna": ("dna", "ibd", "y-snp", "mtdna", "autosomal", "chromosome"),
}
YEAR_RANGE_RE = re.compile(
    r"(?<!\d)([12]\d{3})(?:\s*[-–—]\s*([12]\d{3}|present|now)(?!\d))?",
    re.IGNORECASE,
)


class SourceRow(NamedTuple):
    line: int
    grade: str
    region: str
    label: str
    url: str
    notes: str
    raw: str


def parse_catalogue(text: str) -> list[SourceRow]:
    """Parse markdown table rows from references/seed-sources.md."""
    rows: list[SourceRow] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.startswith("|"):
            continue
        parts = [part.strip() for part in line.strip("|").split("|")]
        if len(parts) < 5:
            continue
        grade, region, label, url = parts[0], parts[1].casefold(), parts[2], parts[3]
        notes = " | ".join(parts[4:])
        if set(grade.split("/")) <= {"A", "B", "C"} and url.startswith("http"):
            rows.append(SourceRow(line_no, grade, region, label, url, notes, line))
    return rows


def _priority(row: SourceRow, record: str | None, year: int | None) -> tuple[bool, bool, int]:
    haystack = row.raw.casefold()
    rec_match = any(word in haystack for word in RECORD_HINTS.get(record or "", ()))
    year_match = False
    if year is not None:
        current_year = date.today().year
        for start_s, end_s in YEAR_RANGE_RE.findall(haystack):
            start_y = int(start_s)
            if not end_s:
                end_y = start_y
            elif end_s.lower() in {"present", "now"}:
                end_y = current_year
            else:
                end_y = int(end_s)
            if start_y <= year <= end_y:
                year_match = True
                break
    grade_rank = {"A": 3, "B": 2, "C": 1}.get(row.grade.split("/")[0], 0)
    return rec_match, year_match, grade_rank


CROSS_REGIONAL_TOPICS = {"military", "repression", "diaspora", "dna"}


def search_sources(
    rows: list[SourceRow],
    terms: list[str] | None = None,
    regions: list[str] | None = None,
    record: str | None = None,
    year: int | None = None,
) -> list[SourceRow]:
    """Filter and rank source rows by region, literal terms, record type, and year.

    When a geographic `--region` is combined with a cross-regional `--record` (e.g.
    `--region russia --record military`), cross-regional topic rows matching `--record`
    are also included so central portals like Pamyat Naroda and GWAR are never hidden.
    """
    terms = [t.casefold() for t in (terms or []) if t.strip()]
    region_set = {r.casefold() for r in (regions or [])}
    rec_hints = RECORD_HINTS.get(record or "", ())
    hits: list[SourceRow] = []
    for row in rows:
        haystack = row.raw.casefold()
        if (
            region_set
            and row.region not in region_set
            and not (record and row.region in CROSS_REGIONAL_TOPICS and any(w in haystack for w in rec_hints))
        ):
            continue
        if terms and not all(term in haystack for term in terms):
            continue
        hits.append(row)
    return sorted(hits, key=lambda r: _priority(r, record, year), reverse=True)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terms", nargs="*", help="Case-insensitive substrings required in the same row")
    parser.add_argument("--region", choices=REGIONS, action="append", help="Filter by region (repeatable)")
    parser.add_argument("--record", choices=sorted(RECORD_HINTS), help="Prioritize matching record types")
    parser.add_argument("--year", type=int, help="Prioritize rows whose date range contains this year")
    parser.add_argument("--full", action="store_true", help="Show full notes and caveats")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of ranked leads to display")
    parser.add_argument("--catalog", type=Path, default=REFERENCES / "seed-sources.md")
    args = parser.parse_args(argv)

    if not (args.terms or args.region or args.record or args.year):
        parser.error("Provide at least one search term, --region, --record, or --year")
    if args.year is not None and not (1000 <= args.year <= 2999):
        parser.error("Expected a four-digit year from 1000 to 2999")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be a positive integer")

    try:
        rows = parse_catalogue(args.catalog.read_text(encoding="utf-8"))
        hits = search_sources(rows, terms=args.terms, regions=args.region, record=args.record, year=args.year)
    except OSError as exc:
        log.error("Unable to read source catalog: %s", exc)
        return 2

    total_hits = len(hits)
    displayed = hits[: args.limit] if args.limit is not None and args.limit > 0 else hits
    sys.stdout.write(
        f"Catalog search: {total_hits} leads"
        + (f" (showing top {len(displayed)})" if len(displayed) < total_hits else "")
        + ". Verify current coverage and custodian provenance; a miss does not establish absence.\n"
    )
    for row in displayed:
        if args.full:
            sys.stdout.write(f"{row.line}: [{row.grade}] ({row.region}) {row.label} | {row.url} | {row.notes}\n")
        else:
            sys.stdout.write(f"{row.line}: [{row.grade}] ({row.region}) {row.label} | {row.url}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
