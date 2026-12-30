#!/usr/bin/env python3
"""GEDCOM 5.5.1 parser, validator, media manifest/verifier, bundler, calendar converter, and research ledger.

Supports:
- `validate`: pointer integrity (including NOTE/REPO/SUBM), reciprocal INDI/FAM links,
  chronology checks, Cyrillic/Slavic homonym warnings, event-level independence-group
  evidence audit, and conservative living/restricted-person audit.
- `manifest` / `verify-manifest`: build and verify SHA-256, MD5, byte size, and image dimensions.
- `export`: convert canonical GEDCOM 5.5.1 to experimental Gramps XML (`gramps-xml`) or
  GEDCOM 7.0 (`gedcom7`), redacting living/restricted individuals by default unless `--include-living`.
- `bundle`: package GEDCOM + filtered media into `.gdz` (GEDZIP) or `.gpkg` (Gramps Package)
  with living-person redaction by default and sanitized tar metadata.
- `record-update`: atomically append a dated milestone to `updates_log.json` (`--dry-run` supported).
- `calendar`: deterministic Julian (Old Style) <-> Gregorian (New Style) date conversion.
- `research-log`: record and list negative-search / call-number coverage entries (`--dry-run` supported).
"""

from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import io
import json
import logging
import re
import sys
import tarfile
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

if __package__:
    from . import (
        RESTORATION_BLOCKED_CATEGORIES,
        __version__,
        atomic_write_bytes,
        configure_utf8_stdio,
        file_sha256_and_size,
        load_media_manifest_entries,
        normalize_archive_rel_path,
        normalize_xref,
        strip_dot_slash_prefix,
    )
    from .demography import is_biological_famc
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import (
        RESTORATION_BLOCKED_CATEGORIES,
        __version__,
        atomic_write_bytes,
        configure_utf8_stdio,
        file_sha256_and_size,
        load_media_manifest_entries,
        normalize_archive_rel_path,
        normalize_xref,
        strip_dot_slash_prefix,
    )
    from scripts.demography import is_biological_famc

log = logging.getLogger(__name__)

YEAR_RE = re.compile(r"\b(1\d{3}|20\d{2})\b")
LINE_RE = re.compile(r"^(\d+)\s+(?:(@[^@]+@)\s+)?([A-Za-z0-9_]+)(?:\s?(.*))?$")
INDEP_GROUP_RE = re.compile(r"independence[-_ ]group\s*:\s*([^\s|;,]+)", re.IGNORECASE)
EVIDENCE_STATUS_RE = re.compile(
    r"evidence\s*:\s*(hypothesis|oral-testimony|single-source|corroborated|strongly-corroborated|contradicted|unresolved)",
    re.IGNORECASE,
)
RESTRICTED_RESN_TOKENS = {"privacy", "confidential", "locked"}
DEFAULT_LIVING_CUTOFF_YEARS = 105
CYR_FOLD = (
    ("ѣ", "е"),
    ("і", "и"),
    ("ї", "и"),
    ("є", "е"),
    ("ѳ", "ф"),
    ("ѵ", "и"),
    ("ё", "е"),
    ("ў", "у"),
    ("ъ", ""),
    ("ь", ""),
)


@dataclass
class GedcomNode:
    """Single parsed GEDCOM line node."""

    level: int
    tag: str
    value: str = ""
    xref: str | None = None
    line_no: int = 0
    children: list[GedcomNode] = field(default_factory=list)

    def find_all(self, tag: str) -> list[GedcomNode]:
        return [child for child in self.children if child.tag == tag]

    def find_first(self, tag: str) -> GedcomNode | None:
        for child in self.children:
            if child.tag == tag:
                return child
        return None

    def full_text(self) -> str:
        """Join node value with any CONT/CONC child lines in order."""
        parts = [self.value]
        for child in self.children:
            if child.tag == "CONT":
                parts.append("\n" + child.value)
            elif child.tag == "CONC":
                parts.append(child.value)
        return "".join(parts)


@dataclass
class GedcomDocument:
    """Parsed GEDCOM 5.5.1 document."""

    records: list[GedcomNode] = field(default_factory=list)
    by_xref: dict[str, GedcomNode] = field(default_factory=dict)

    def records_by_tag(self, tag: str) -> list[GedcomNode]:
        return [rec for rec in self.records if rec.tag == tag]


def read_gedcom_text(path: Path) -> str:
    """Decode a GEDCOM file supporting UTF-8 (with/without BOM), UTF-16, and Windows-1251."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1251")


def parse_gedcom(text: str) -> GedcomDocument:
    """Parse GEDCOM text into a tree of GedcomNode objects."""
    doc = GedcomDocument()
    stack: list[GedcomNode] = []

    for line_no, raw_line in enumerate(re.split(r"\r\n|\r|\n", text), start=1):
        line = raw_line.lstrip("\ufeff").rstrip("\r\n")
        if not line.strip():
            continue
        match = LINE_RE.match(line)
        if not match:
            raise ValueError(f"Line {line_no}: invalid GEDCOM syntax: {line!r}")
        level = int(match.group(1))
        xref = match.group(2)
        tag = match.group(3)
        value = match.group(4) or ""
        node = GedcomNode(level=level, tag=tag, value=value, xref=xref, line_no=line_no)

        if level == 0:
            doc.records.append(node)
            if xref:
                if xref in doc.by_xref:
                    raise ValueError(f"Line {line_no}: duplicate xref {xref}")
                doc.by_xref[xref] = node
            stack = [node]
        else:
            if not stack or level > stack[-1].level + 1:
                raise ValueError(f"Line {line_no}: unexpected level jump to {level}")
            while len(stack) > level:
                stack.pop()
            stack[-1].children.append(node)
            stack.append(node)
    return doc


def resolve_note_text(note_node: GedcomNode, doc: GedcomDocument | None = None) -> str:
    """Resolve inline NOTE text or pointer `1 NOTE @N1@` via doc.by_xref."""
    val = note_node.value.strip()
    if doc is not None and val.startswith("@") and val.endswith("@"):
        target = doc.by_xref.get(val)
        if target is not None and target.tag == "NOTE":
            return target.full_text()
    return note_node.full_text()


def extract_years(date_str: str | None) -> list[int]:
    """Extract all 4-digit years from a GEDCOM date string."""
    if not date_str:
        return []
    return [int(y) for y in YEAR_RE.findall(date_str)]


def extract_year(date_str: str | None) -> int | None:
    """Extract the first 4-digit year from a GEDCOM date string."""
    years = extract_years(date_str)
    return years[0] if years else None


def _fold_slavic(text: str) -> str:
    s = unicodedata.normalize("NFKC", text).casefold()
    for old, new in CYR_FOLD:
        s = s.replace(old, new)
    return " ".join(s.split())


def _homonym_surname_stem(surname: str) -> str:
    s = _fold_slavic(surname)
    if s.endswith("ская"):
        return s[:-2] + "ий"
    if len(s) >= 5 and s.endswith(("ова", "ева", "ина", "ova", "eva", "ina")):
        return s[:-1]
    return s


def normalize_name(raw_name: str) -> tuple[str, str]:
    """Split a GEDCOM NAME into normalized (given, surname)."""
    cleaned = raw_name.strip()
    surname = ""
    if "/" in cleaned:
        parts = cleaned.split("/")
        given = parts[0].strip()
        surname = parts[1].strip() if len(parts) > 1 else ""
    else:
        tokens = cleaned.split()
        given = " ".join(tokens[:-1]) if len(tokens) > 1 else cleaned
        surname = tokens[-1] if len(tokens) > 1 else ""
    return _fold_slavic(given), _fold_slavic(surname)


def display_name(indi: GedcomNode) -> str:
    """Return human-readable display name for an INDI record."""
    name_node = indi.find_first("NAME")
    if name_node is None:
        return indi.xref or "Unknown"
    return " ".join(name_node.value.replace("/", " ").split())


def event_year(record: GedcomNode, tag: str) -> int | None:
    event = record.find_first(tag)
    if event is None:
        return None
    date_node = event.find_first("DATE")
    return extract_year(date_node.value if date_node else None)


_BEF_RE = re.compile(r"\bBEF\b")
_AFT_RE = re.compile(r"\bAFT\b")
_BET_FROM_RE = re.compile(r"\b(?:BET|FROM)\b")
_APPROX_RE = re.compile(r"\b(?:ABT|EST|CAL)\b")


def _event_year_bounds(record: GedcomNode, tag: str) -> tuple[int | None, int | None]:
    """Return (earliest_possible_year, latest_possible_year) honoring GEDCOM BEF/AFT/BET/ABT modifiers."""
    event = record.find_first(tag)
    if event is None:
        return None, None
    date_node = event.find_first("DATE")
    if date_node is None:
        return None, None
    raw = date_node.value.upper()
    years = extract_years(raw)
    if not years:
        return None, None
    has_bef = bool(_BEF_RE.search(raw))
    has_aft = bool(_AFT_RE.search(raw))
    if has_aft and has_bef and len(years) >= 2:
        return min(years), max(years)
    if has_bef:
        return None, max(years)
    if has_aft:
        return min(years), None
    if len(years) >= 2 and _BET_FROM_RE.search(raw):
        return min(years), max(years)
    if _APPROX_RE.search(raw):
        return min(years) - 5, max(years) + 5
    return years[0], years[0]


_DEATH_AFFIRMATIVE_SUBTAGS = frozenset({"DATE", "PLAC", "AGE", "CAUS", "ADDR", "SOUR"})


def _has_confirmed_death(indi: GedcomNode) -> bool:
    """Return True if INDI has an affirmative DEAT or BURI assertion (not `N`, `NO DEAT`, or note-only bare DEAT)."""
    for no_ev in indi.find_all("NO"):
        if no_ev.value.strip().upper() == "DEAT":
            return False
    for tag in ("DEAT", "BURI"):
        for ev in indi.find_all(tag):
            val_up = ev.value.strip().upper()
            if val_up == "N":
                continue
            if val_up == "Y" or any(ch.tag in _DEATH_AFFIRMATIVE_SUBTAGS for ch in ev.children):
                return True
    return False


def is_living(indi: GedcomNode, reference_year: int | None = None, doc: GedcomDocument | None = None) -> bool:
    """Conservatively classify an individual as living or privacy-restricted."""
    # 1. Explicit RESN privacy/confidential/locked ALWAYS takes precedence over death/age.
    for resn in indi.find_all("RESN"):
        tokens = {tok.strip().casefold() for tok in re.split(r"[,\s;]+", resn.value) if tok.strip()}
        if tokens & RESTRICTED_RESN_TOKENS:
            return True

    for note in indi.find_all("NOTE"):
        if "living: yes" in resolve_note_text(note, doc).casefold():
            return True

    # 2. Confirmed death or burial (ignoring `1 DEAT N`)
    if _has_confirmed_death(indi):
        return False

    # 3. Age cutoff using conservative upper-bound birth year
    ref_year = reference_year if reference_year is not None else date.today().year
    for tag in ("BIRT", "CHR"):
        ev = indi.find_first(tag)
        if ev is None:
            continue
        date_node = ev.find_first("DATE")
        if date_node is None:
            continue
        upper_text = date_node.value.upper()
        if "AFT" in upper_text:
            return True
        years = extract_years(date_node.value)
        if years:
            latest_birth = max(years)
            if any(tok in upper_text for tok in ("ABT", "EST", "CAL")):
                latest_birth += 5
            return (ref_year - latest_birth) < DEFAULT_LIVING_CUTOFF_YEARS

    # 4. Multi-generation historical-parent inference: if any descendant at depth d >= 1
    # was born long enough ago that this undated ancestor would exceed the living cutoff, mark non-living.
    if doc is not None and indi.xref:
        q_desc: deque[tuple[GedcomNode, int]] = deque([(indi, 0)])
        seen_desc: set[str] = {indi.xref}
        while q_desc:
            cur_node, depth = q_desc.popleft()
            if depth >= 6:
                continue
            child_depth = depth + 1
            for fams in cur_node.find_all("FAMS"):
                fam = doc.by_xref.get(fams.value)
                if fam is None:
                    continue
                for chil_ref in fam.find_all("CHIL"):
                    child = doc.by_xref.get(chil_ref.value)
                    if child is None or not child.xref or child.xref in seen_desc:
                        continue
                    seen_desc.add(child.xref)
                    min_desc_age = max(DEFAULT_LIVING_CUTOFF_YEARS - 15 * child_depth, 60)
                    for tag in ("BIRT", "CHR"):
                        cev = child.find_first(tag)
                        if cev is None:
                            continue
                        cdate = cev.find_first("DATE")
                        if cdate is None:
                            continue
                        c_upper = cdate.value.upper()
                        if _AFT_RE.search(c_upper):
                            continue
                        cyears = extract_years(cdate.value)
                        if cyears:
                            latest_c_birth = max(cyears) + (5 if _APPROX_RE.search(c_upper) else 0)
                            if (ref_year - latest_c_birth) >= min_desc_age:
                                return False
                    q_desc.append((child, child_depth))
    return True


def _source_independence_groups(doc: GedcomDocument) -> dict[str, str]:
    """Map each SOUR xref to its declared independence group (or its own xref by default)."""
    groups: dict[str, str] = {}
    for src in doc.records_by_tag("SOUR"):
        if not src.xref:
            continue
        blob = " ".join(resolve_note_text(n, doc) for n in src.find_all("NOTE"))
        match = INDEP_GROUP_RE.search(blob)
        groups[src.xref] = match.group(1).strip() if match else src.xref
    return groups


_MONTH_DAYS: dict[str, int] = {
    "JAN": 31,
    "FEB": 28,
    "MAR": 31,
    "APR": 30,
    "MAY": 31,
    "JUN": 30,
    "JUL": 31,
    "AUG": 31,
    "SEP": 30,
    "OCT": 31,
    "NOV": 30,
    "DEC": 31,
}
_FULL_GEDCOM_DATE_RE = re.compile(
    r"(?:@#D(JULIAN|GREGORIAN)@\s+)?(?:\b(?:ABT|BEF|AFT|EST|CAL)\s+)?(\d{1,2})\s+"
    r"(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\s+(\d{3,4})\b",
    re.IGNORECASE,
)


def _is_valid_calendar_date(date_val: str) -> bool:
    """Validate day-of-month bounds for explicit DD MON YYYY GEDCOM dates (Julian & Gregorian)."""
    for m in _FULL_GEDCOM_DATE_RE.finditer(date_val):
        cal = (m.group(1) or "GREGORIAN").upper()
        day = int(m.group(2))
        mon = m.group(3).upper()
        year = int(m.group(4))
        max_day = _MONTH_DAYS[mon]
        if mon == "FEB":
            is_leap = (year % 4 == 0) if cal == "JULIAN" else ((year % 4 == 0 and year % 100 != 0) or (year % 400 == 0))
            if is_leap:
                max_day = 29
        if day < 1 or day > max_day:
            return False
    return True


def _find_ancestor_cycles(doc: GedcomDocument) -> list[str]:
    """Return sorted INDI xrefs that are their own ancestor via FAMC -> HUSB/WIFE."""
    parents_of: dict[str, list[str]] = {}
    for indi in doc.records_by_tag("INDI"):
        if not indi.xref:
            continue
        ps: list[str] = []
        for famc in indi.find_all("FAMC"):
            fam = doc.by_xref.get(famc.value)
            if fam is None or fam.tag != "FAM":
                continue
            for role in ("HUSB", "WIFE"):
                for pnode in fam.find_all(role):
                    if pnode.value in doc.by_xref:
                        ps.append(pnode.value)
        parents_of[indi.xref] = ps

    cyclic: list[str] = []
    for start in sorted(parents_of):
        stack = list(parents_of[start])
        seen: set[str] = set()
        while stack:
            cur = stack.pop()
            if cur == start:
                cyclic.append(start)
                break
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(parents_of.get(cur, ()))
    return cyclic


def validate_gedcom(doc: GedcomDocument, reference_year: int | None = None) -> dict[str, Any]:
    """Run deterministic structural, chronological, homonym, source, evidence, and privacy checks."""
    errors: list[str] = []
    warnings: list[str] = []

    individuals = doc.records_by_tag("INDI")
    families = doc.records_by_tag("FAM")
    sources = doc.records_by_tag("SOUR")
    indep_groups = _source_independence_groups(doc)

    if not doc.records or doc.records[0].tag != "HEAD":
        errors.append("Missing HEAD record at start of GEDCOM.")
    trlr_indices = [i for i, rec in enumerate(doc.records) if rec.tag == "TRLR"]
    if not trlr_indices or doc.records[-1].tag != "TRLR":
        errors.append("Missing TRLR record at end of GEDCOM.")
    if any(i < len(doc.records) - 1 for i in trlr_indices):
        errors.append("Records found after TRLR.")

    # 1. Pointer integrity & reciprocal links
    for indi in individuals:
        xref = indi.xref or "<missing-xref>"
        for famc in indi.find_all("FAMC"):
            fam = doc.by_xref.get(famc.value)
            if fam is None or fam.tag != "FAM":
                errors.append(f"{xref}: broken FAMC pointer {famc.value}")
            elif not any(c.value == xref for c in fam.find_all("CHIL")):
                errors.append(f"{xref}: FAMC {famc.value} does not list {xref} as CHIL")
        for fams in indi.find_all("FAMS"):
            fam = doc.by_xref.get(fams.value)
            if fam is None or fam.tag != "FAM":
                errors.append(f"{xref}: broken FAMS pointer {fams.value}")
            else:
                spouses = {n.value for n in fam.find_all("HUSB") + fam.find_all("WIFE")}
                if xref not in spouses:
                    errors.append(f"{xref}: FAMS {fams.value} does not list {xref} as HUSB/WIFE")

    for fam in families:
        fxref = fam.xref or "<missing-fam>"
        if not (fam.find_all("HUSB") or fam.find_all("WIFE") or fam.find_all("CHIL")):
            warnings.append(f"{fxref}: empty family record with no spouses or children")
        for role in ("HUSB", "WIFE"):
            for node in fam.find_all(role):
                target = doc.by_xref.get(node.value)
                if target is None or target.tag != "INDI":
                    errors.append(f"{fxref}: broken {role} pointer {node.value}")
                elif not any(f.value == fxref for f in target.find_all("FAMS")):
                    errors.append(f"{fxref}: {role} {node.value} missing reciprocal FAMS {fxref}")
        for child in fam.find_all("CHIL"):
            target = doc.by_xref.get(child.value)
            if target is None or target.tag != "INDI":
                errors.append(f"{fxref}: broken CHIL pointer {child.value}")
            elif not any(f.value == fxref for f in target.find_all("FAMC")):
                errors.append(f"{fxref}: CHIL {child.value} missing reciprocal FAMC {fxref}")

    def check_pointers(node: GedcomNode, owner: str) -> None:
        is_ptr_tag = node.tag in {"SOUR", "OBJE", "NOTE", "REPO", "SUBM"}
        if is_ptr_tag and node.value.startswith("@") and node.value.endswith("@"):
            target = doc.by_xref.get(node.value)
            if target is None or target.tag != node.tag:
                errors.append(f"{owner}: broken {node.tag} pointer {node.value}")
        for child in node.children:
            check_pointers(child, owner)

    for rec in doc.records:
        check_pointers(rec, rec.xref or rec.tag)

    for cyc_xref in _find_ancestor_cycles(doc):
        errors.append(f"{cyc_xref}: ancestor cycle detected (individual is their own ancestor)")

    def check_calendar_dates(node: GedcomNode, owner: str) -> None:
        if node.tag == "DATE" and node.value and not _is_valid_calendar_date(node.value):
            errors.append(f"{owner}: invalid calendar date '{node.value}'")
        for child in node.children:
            check_calendar_dates(child, owner)

    for rec in individuals + families:
        check_calendar_dates(rec, rec.xref or rec.tag)

    # 2. Chronology & event-level evidence-independence checks
    for indi in individuals:
        xref = indi.xref or "<indi>"
        b_min, b_max = _event_year_bounds(indi, "BIRT")
        d_min, d_max = _event_year_bounds(indi, "DEAT")
        if b_min is not None and d_max is not None and d_max < b_min:
            errors.append(f"{xref}: death year ({d_max}) precedes birth year ({b_min})")
        elif b_max is not None and d_min is not None and d_min - b_max > 115:
            warnings.append(f"{xref}: unusually long lifespan ({b_max}-{d_min})")

        for ev_tag in ("BIRT", "CHR", "DEAT", "BURI"):
            for ev in indi.find_all(ev_tag):
                if ev_tag in {"DEAT", "BURI"} and ev.value.strip().upper() == "N":
                    continue
                ev_sours = [s.value for s in ev.find_all("SOUR")]
                if not ev_sours and not indi.find_all("SOUR"):
                    warnings.append(f"{xref}: {ev_tag} event has no SOUR citation")
                note_blob = " ".join(resolve_note_text(n, doc) for n in ev.find_all("NOTE"))
                st_match = EVIDENCE_STATUS_RE.search(note_blob)
                if st_match and st_match.group(1).lower() in {"corroborated", "strongly-corroborated"}:
                    distinct_groups = {indep_groups.get(s, s) for s in ev_sours}
                    if len(distinct_groups) < 2:
                        errors.append(
                            f"{xref}: {ev_tag} claims {st_match.group(1)} with only "
                            f"{len(distinct_groups)} event-level independent source group(s)"
                        )

    for fam in families:
        fxref = fam.xref or "<fam>"
        m_min, m_max = _event_year_bounds(fam, "MARR")
        husb_node = fam.find_first("HUSB")
        wife_node = fam.find_first("WIFE")
        husb = doc.by_xref.get(husb_node.value) if husb_node else None
        wife = doc.by_xref.get(wife_node.value) if wife_node else None

        for label, spouse in (("HUSB", husb), ("WIFE", wife)):
            if spouse is None or (m_min is None and m_max is None):
                continue
            sb_min, _ = _event_year_bounds(spouse, "BIRT")
            _, sd_max = _event_year_bounds(spouse, "DEAT")
            if sb_min is not None and m_max is not None and m_max - sb_min < 12:
                errors.append(f"{fxref}: {label} {spouse.xref} married before age 12 ({sb_min} -> {m_max})")
            if sd_max is not None and m_min is not None and m_min > sd_max:
                errors.append(f"{fxref}: marriage ({m_min}) after {label} {spouse.xref} death ({sd_max})")

        for child_ref in fam.find_all("CHIL"):
            child = doc.by_xref.get(child_ref.value)
            if child is None:
                continue
            if any(cfamc.value == fxref and not is_biological_famc(cfamc) for cfamc in child.find_all("FAMC")):
                continue
            cb_min, cb_max = _event_year_bounds(child, "BIRT")
            if cb_min is None and cb_max is None:
                continue
            if husb is not None:
                hb_min, _ = _event_year_bounds(husb, "BIRT")
                _, hd_max = _event_year_bounds(husb, "DEAT")
                if hb_min is not None and cb_max is not None and cb_max - hb_min < 13:
                    errors.append(f"{fxref}: father {husb.xref} younger than 13 at child {child.xref} birth")
                if hd_max is not None and cb_min is not None and cb_min > hd_max + 1:
                    errors.append(f"{fxref}: child {child.xref} born ({cb_min}) >1 year after father death ({hd_max})")
            if wife is not None:
                wb_min, wb_max = _event_year_bounds(wife, "BIRT")
                _, wd_max = _event_year_bounds(wife, "DEAT")
                if wb_min is not None and cb_max is not None and cb_max - wb_min < 13:
                    errors.append(f"{fxref}: mother {wife.xref} younger than 13 at child {child.xref} birth")
                if wb_max is not None and cb_min is not None and cb_min - wb_max > 55:
                    warnings.append(f"{fxref}: mother {wife.xref} older than 55 at child {child.xref} birth")
                if wd_max is not None and cb_min is not None and cb_min > wd_max:
                    errors.append(f"{fxref}: child {child.xref} born ({cb_min}) after mother death ({wd_max})")

    # 3. Bucketed Slavic/Cyrillic-aware homonym detection
    homonym_candidates: list[dict[str, Any]] = []
    buckets: dict[tuple[str, str], list[tuple[str, str, str, int | None]]] = {}
    for indi in individuals:
        name_node = indi.find_first("NAME")
        if name_node is None or not indi.xref:
            continue
        given, surname = normalize_name(name_node.value)
        if not surname or not given:
            continue
        first_given = given.split()[0]
        stem = _homonym_surname_stem(surname)
        yr = event_year(indi, "BIRT") or event_year(indi, "CHR")
        buckets.setdefault((first_given, stem), []).append((indi.xref, given, surname, yr))

    for group in buckets.values():
        if len(group) < 2:
            continue
        for idx, (xref_a, given_a, sur_a, yr_a) in enumerate(group):
            for xref_b, given_b, sur_b, yr_b in group[idx + 1 :]:
                if yr_a is None or yr_b is None or abs(yr_a - yr_b) <= 5:
                    homonym_candidates.append(
                        {
                            "pair": [xref_a, xref_b],
                            "given": [given_a, given_b],
                            "surname": [sur_a, sur_b],
                            "years": [yr_a, yr_b],
                        }
                    )
                    warnings.append(
                        f"Potential homonym pair {xref_a} and {xref_b} "
                        f"({given_a} {sur_a} / {given_b} {sur_b}, years {yr_a}/{yr_b})"
                    )

    for src in sources:
        if src.find_first("TITL") is None:
            warnings.append(f"{src.xref or '<sour>'}: source record missing TITL")

    unlinked_ids = [
        indi.xref for indi in individuals if indi.xref and not indi.find_all("FAMC") and not indi.find_all("FAMS")
    ]
    for xref in unlinked_ids:
        warnings.append(f"{xref}: unlinked individual (no FAMC or FAMS)")

    referenced_obje: set[str] = set()

    def _collect_obje_refs(node: GedcomNode) -> None:
        if node.level > 0 and node.tag == "OBJE" and node.value.startswith("@") and node.value.endswith("@"):
            referenced_obje.add(node.value)
        for child in node.children:
            _collect_obje_refs(child)

    for rec in doc.records:
        _collect_obje_refs(rec)
    unreferenced_obje_ids = [
        obj.xref for obj in doc.records_by_tag("OBJE") if obj.xref and obj.xref not in referenced_obje
    ]
    for oxref in unreferenced_obje_ids:
        warnings.append(f"{oxref}: unreferenced OBJE record (not linked to any INDI/FAM/SOUR)")

    living_ids = [indi.xref for indi in individuals if indi.xref and is_living(indi, reference_year, doc)]

    # 4. Peer-reviewed demographic, age-heaping, biological-bound, and completeness checks
    from scripts.demography import audit_demography_and_biobounds

    demo = audit_demography_and_biobounds(
        doc,
        event_year_fn=event_year,
        event_year_bounds_fn=_event_year_bounds,
        normalize_name_fn=normalize_name,
    )
    errors.extend(demo["crisp_errors"])
    warnings.extend(demo["fuzzy_warnings"])
    warnings.extend(demo["archival_warnings"])
    warnings.extend(demo["completeness_warnings"])

    return {
        "valid": len(errors) == 0,
        "counts": {
            "individuals": len(individuals),
            "families": len(families),
            "sources": len(sources),
            "independence_groups": len(set(indep_groups.values())),
            "living_or_potentially_living": len(living_ids),
            "unlinked_individuals": len(unlinked_ids),
            "unreferenced_objects": len(unreferenced_obje_ids),
        },
        "living_ids": living_ids,
        "unlinked_ids": unlinked_ids,
        "unreferenced_obje_ids": unreferenced_obje_ids,
        "homonym_candidates": homonym_candidates,
        "demography": demo,
        "errors": errors,
        "warnings": warnings,
    }


def _all_display_names(indi: GedcomNode) -> list[str]:
    names: list[str] = []
    for node in indi.find_all("NAME"):
        cleaned = " ".join(node.value.replace("/", " ").split())
        if cleaned:
            names.append(cleaned)
    return names


def _compile_living_scrub_pattern(
    doc: GedcomDocument,
    living_set: set[str],
) -> re.Pattern[str] | None:
    deceased_blob = "\n".join(
        nm.casefold()
        for indi in doc.records_by_tag("INDI")
        if indi.xref not in living_set
        for nm in _all_display_names(indi)
    )
    tokens: list[str] = []
    for indi in doc.records_by_tag("INDI"):
        if indi.xref not in living_set:
            continue
        for nm in _all_display_names(indi):
            parts = nm.split()
            variants = [nm]
            if len(parts) >= 3:
                variants.append(" ".join(parts[:2]))
                variants.append(f"{parts[0]} {parts[-1]}")
            for tok in variants:
                if sum(ch.isalpha() for ch in tok) >= 5 and tok.casefold() not in deceased_blob:
                    tokens.append(tok)
    ordered = [re.escape(t) for t in sorted(dict.fromkeys(tokens), key=len, reverse=True)]
    if not ordered:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(ordered) + r")(?!\w)", re.IGNORECASE)


_SCRUB_TEXT_TAGS = frozenset(
    {"TITL", "NOTE", "TEXT", "PAGE", "CONT", "CONC", "OCCU", "ADDR", "AUTH", "PUBL", "ABBR", "PLAC"}
)


def _scrub_node_tree(node: GedcomNode, pattern: re.Pattern[str]) -> None:
    if node.tag in _SCRUB_TEXT_TAGS:
        has_cont_conc = any(c.tag in {"CONT", "CONC"} for c in node.children)
        if has_cont_conc:
            joined = node.full_text()
            scrubbed = pattern.sub("[Living]", joined)
            if scrubbed != joined:
                lines = scrubbed.split("\n")
                node.value = lines[0]
                non_cont = [c for c in node.children if c.tag not in {"CONT", "CONC"}]
                cont_nodes = [GedcomNode(level=node.level + 1, tag="CONT", value=ln) for ln in lines[1:]]
                node.children = cont_nodes + non_cont
        elif node.value:
            node.value = pattern.sub("[Living]", node.value)
    for child in node.children:
        if child.tag not in {"CONT", "CONC"} or node.tag not in _SCRUB_TEXT_TAGS:
            _scrub_node_tree(child, pattern)


def redact_gedcom_document(
    doc: GedcomDocument,
    reference_year: int | None = None,
    exclude_ids: set[str] | None = None,
) -> tuple[GedcomDocument, int]:
    """Return a deep copy of doc with living/restricted individuals, private notes, media, and submitter redacted."""
    cloned = copy.deepcopy(doc)
    excluded = {normalize_xref(x) for x in (exclude_ids or set())}
    living_set = {
        indi.xref
        for indi in cloned.records_by_tag("INDI")
        if indi.xref and (indi.xref in excluded or is_living(indi, reference_year, cloned))
    }
    scrub_pattern = _compile_living_scrub_pattern(cloned, living_set)

    # Collect OBJE xrefs linked to any living/excluded INDI or FAM with any living member BEFORE stripping
    living_obje_xrefs: set[str] = set()

    def _collect_obje_ptrs(node: GedcomNode) -> None:
        if node.level > 0 and node.tag == "OBJE" and node.value.startswith("@") and node.value.endswith("@"):
            living_obje_xrefs.add(node.value)
        for ch in node.children:
            _collect_obje_ptrs(ch)

    for indi in cloned.records_by_tag("INDI"):
        if not indi.xref or indi.xref in living_set:
            _collect_obje_ptrs(indi)

    for fam in cloned.records_by_tag("FAM"):
        members = [c.value for c in fam.children if c.tag in {"HUSB", "WIFE", "CHIL"}]
        if any(m in living_set for m in members):
            _collect_obje_ptrs(fam)

    def _strip_living_obje(node: GedcomNode) -> None:
        node.children = [c for c in node.children if not (c.tag == "OBJE" and c.value in living_obje_xrefs)]
        for c in node.children:
            _strip_living_obje(c)

    redacted_count = 0
    for indi in cloned.records_by_tag("INDI"):
        if not indi.xref or indi.xref in living_set:
            redacted_count += 1
            kept_links = [
                GedcomNode(level=1, tag=c.tag, value=c.value) for c in indi.children if c.tag in {"FAMC", "FAMS", "SEX"}
            ]
            indi.children = [
                GedcomNode(level=1, tag="NAME", value="Living //"),
                GedcomNode(level=1, tag="RESN", value="privacy"),
                *kept_links,
            ]
        elif living_obje_xrefs:
            _strip_living_obje(indi)

    for fam in cloned.records_by_tag("FAM"):
        members = [c.value for c in fam.children if c.tag in {"HUSB", "WIFE", "CHIL"}]
        if any(m in living_set for m in members):
            fam.children = [
                GedcomNode(level=1, tag=c.tag, value=c.value) for c in fam.children if c.tag in {"HUSB", "WIFE", "CHIL"}
            ]
        elif living_obje_xrefs:
            _strip_living_obje(fam)

    # Redact submitter contact details (ADDR/PHON/EMAIL/WWW/FAX/NOTE)
    for subm in cloned.records_by_tag("SUBM"):
        subm.children = [GedcomNode(level=1, tag="NAME", value="Redacted Submitter")]

    # Collect still-referenced top-level NOTE / OBJE / SOUR pointers transitively from surviving roots
    referenced_ptrs: set[str] = set()
    ref_queue: deque[GedcomNode] = deque()

    def _walk_refs(node: GedcomNode) -> None:
        if (
            node.level > 0
            and node.tag in {"NOTE", "OBJE", "SOUR"}
            and node.value.startswith("@")
            and node.value.endswith("@")
            and node.value not in referenced_ptrs
        ):
            referenced_ptrs.add(node.value)
            target_rec = cloned.by_xref.get(node.value)
            if target_rec is not None and target_rec.tag in {"NOTE", "OBJE", "SOUR"}:
                ref_queue.append(target_rec)
        for child in node.children:
            _walk_refs(child)

    for rec in cloned.records:
        if rec.tag not in {"NOTE", "OBJE", "SOUR"}:
            _walk_refs(rec)
    while ref_queue:
        _walk_refs(ref_queue.popleft())

    cloned.records = [
        rec
        for rec in cloned.records
        if not (rec.tag in {"NOTE", "OBJE", "SOUR"} and rec.xref and rec.xref not in referenced_ptrs)
    ]
    cloned.by_xref = {r.xref: r for r in cloned.records if r.xref}

    if scrub_pattern is not None:
        for rec in cloned.records:
            _scrub_node_tree(rec, scrub_pattern)

    return cloned, redacted_count


def _probe_image_dimensions(path: Path) -> tuple[int | None, int | None]:
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}:
        return None, None
    try:
        from PIL import Image

        with Image.open(path) as img:
            return img.size[0], img.size[1]
    except Exception as exc:
        log.debug("Could not probe image dimensions for %s: %s", path, exc)
        return None, None


def build_media_manifest(media_dir: Path) -> dict[str, Any]:
    """Compute deterministic SHA-256, MD5, byte size, and optional pixel dimensions for media files."""
    if not media_dir.is_dir():
        raise ValueError(f"Media directory not found: {media_dir}")
    entries: list[dict[str, Any]] = []
    for path in sorted(media_dir.rglob("*")):
        if not path.is_file() or path.is_symlink() or path.name.startswith("."):
            continue
        sha256 = hashlib.sha256()
        md5 = hashlib.md5()
        size = 0
        with path.open("rb") as handle:
            while chunk := handle.read(65536):
                sha256.update(chunk)
                md5.update(chunk)
                size += len(chunk)
        width, height = _probe_image_dimensions(path)
        entries.append(
            {
                "path": path.relative_to(media_dir).as_posix(),
                "bytes": size,
                "sha256": sha256.hexdigest(),
                "md5": md5.hexdigest(),
                "width": width,
                "height": height,
            }
        )
    return {"media_root": str(media_dir), "file_count": len(entries), "files": entries}


def verify_media_manifest(manifest_path: Path, media_dir: Path | None = None) -> dict[str, Any]:
    """Verify recorded SHA-256 checksums against files on disk."""
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = media_dir if media_dir is not None else Path(data["media_root"])
    missing: list[str] = []
    mismatched: list[str] = []
    verified = 0
    for entry in data.get("files", []):
        rel = entry["path"]
        target = (root / rel).resolve()
        if not target.is_file() or root.resolve() not in target.parents:
            missing.append(rel)
            continue
        sha256_h = hashlib.sha256()
        with target.open("rb") as fh:
            while chunk := fh.read(65536):
                sha256_h.update(chunk)
        actual_sha = sha256_h.hexdigest()
        if actual_sha != entry["sha256"]:
            mismatched.append(rel)
        else:
            verified += 1
    return {
        "valid": not missing and not mismatched,
        "verified": verified,
        "missing": missing,
        "mismatched": mismatched,
    }


def _load_media_manifest_index(manifest_path: Path) -> dict[str, dict[str, Any]]:
    return {
        item["rin"]: {
            "rin": item["rin"],
            "rel_path": item["rel_path"],
            "sha256": item.get("sha256"),
        }
        for item in load_media_manifest_entries(manifest_path)
    }


def verify_restoration_manifest(
    restoration_manifest_path: Path,
    media_manifest_path: Path | None = None,
    archive_root: Path | None = None,
) -> dict[str, Any]:
    """Validate restoration_manifest.json parity, blocked categories, prefixes, and derivative checksums."""
    data = json.loads(restoration_manifest_path.read_text(encoding="utf-8"))
    root = (archive_root if archive_root is not None else restoration_manifest_path.parent).resolve()
    errors: list[str] = []
    verified_derivatives = 0

    if not isinstance(data, dict):
        return {"valid": False, "checked_entries": 0, "verified_derivatives": 0, "errors": ["Root must be an object"]}

    if data.get("schema_version") != "1.0":
        errors.append(f"Unsupported schema_version: {data.get('schema_version')!r} (expected '1.0')")
    if data.get("default_view") not in {"original", "restored", "colorized"}:
        errors.append(f"Invalid default_view: {data.get('default_view')!r}")

    entries = data.get("entries")
    if not isinstance(entries, dict):
        errors.append("Missing or invalid 'entries' mapping")
        return {"valid": False, "checked_entries": 0, "verified_derivatives": 0, "errors": errors}

    media_by_rin = _load_media_manifest_index(media_manifest_path) if media_manifest_path is not None else None
    variant_specs = (
        ("restored", "media/restored/", (root / "media/restored/").resolve()),
        ("colorized", "media/colorized/", (root / "media/colorized/").resolve()),
    )

    for rin_key, entry in sorted(entries.items()):
        if not isinstance(entry, dict):
            errors.append(f"Entry {rin_key} is not a JSON object")
            continue

        entry_rin = str(entry.get("rin") or "")
        if entry_rin != rin_key:
            errors.append(f"Entry key {rin_key} does not match entry.rin {entry_rin!r}")

        category = str(entry.get("category") or "")
        if category in RESTORATION_BLOCKED_CATEGORIES:
            errors.append(f"Blocked category '{category}' is forbidden in restoration manifest (RIN {rin_key})")

        src_rel = str(entry.get("source_rel_path") or "")
        src_sha = str(entry.get("source_sha256") or "")
        if not src_rel or not src_sha:
            errors.append(f"Entry {rin_key} missing source_rel_path or source_sha256")
        else:
            src_target = (root / src_rel).resolve()
            if not src_target.is_file() or (src_target != root and root not in src_target.parents):
                errors.append(f"Source file missing or escapes archive root for {rin_key}: {src_rel}")
            else:
                actual_src_sha, _ = file_sha256_and_size(src_target)
                if actual_src_sha != src_sha:
                    errors.append(f"Source SHA-256 mismatch for {rin_key}: {src_rel}")

        if media_by_rin is not None:
            m_entry = media_by_rin.get(rin_key)
            if m_entry is None:
                errors.append(f"RIN {rin_key} not found in media_manifest.json")
            else:
                if normalize_archive_rel_path(src_rel) != m_entry["rel_path"]:
                    errors.append(f"Source path mismatch for {rin_key}: {src_rel} != {m_entry['rel_path']}")
                if m_entry.get("sha256") and m_entry["sha256"] != src_sha:
                    errors.append(f"Source SHA-256 differs from media_manifest.json for {rin_key}")

        found_variant = False
        for variant, expected_prefix, expected_dir in variant_specs:
            var_obj = entry.get(variant)
            if var_obj is None:
                continue
            found_variant = True
            if not isinstance(var_obj, dict):
                errors.append(f"Entry {rin_key}.{variant} must be an object")
                continue
            rel = str(var_obj.get("rel_path") or "")
            if not rel.startswith(expected_prefix):
                errors.append(f"Entry {rin_key}.{variant}.rel_path must start with '{expected_prefix}': got {rel!r}")
                continue
            raw_target = root / rel
            target = raw_target.resolve()
            if (
                raw_target.is_symlink()
                or not target.is_file()
                or root not in target.parents
                or expected_dir not in target.parents
            ):
                errors.append(f"Derivative file missing or escapes {expected_prefix} for {rin_key}.{variant}: {rel}")
                continue
            actual_sha, actual_size = file_sha256_and_size(target)
            if var_obj.get("bytes") != actual_size:
                errors.append(
                    f"Derivative byte size mismatch for {rin_key}.{variant}: "
                    f"expected {var_obj.get('bytes')}, got {actual_size}"
                )
            elif var_obj.get("sha256") != actual_sha:
                errors.append(f"Derivative SHA-256 mismatch for {rin_key}.{variant}: {rel}")
            else:
                verified_derivatives += 1

        if not found_variant:
            errors.append(f"Entry {rin_key} has neither 'restored' nor 'colorized' derivative")

    return {
        "valid": not errors,
        "checked_entries": len(entries),
        "verified_derivatives": verified_derivatives,
        "errors": errors,
    }


def export_gramps_xml(doc: GedcomDocument) -> str:
    """Export parsed GEDCOM 5.5.1 document into experimental Gramps XML 1.7.1 subset."""
    root = ET.Element("database", xmlns="http://gramps-project.org/xml/1.7.1/")
    header = ET.SubElement(root, "header")
    ET.SubElement(header, "created", date=date.today().isoformat(), version="5.1.0")

    events_el = ET.SubElement(root, "events")
    people_el = ET.SubElement(root, "people")
    families_el = ET.SubElement(root, "families")
    sources_el = ET.SubElement(root, "sources")
    places_el = ET.SubElement(root, "places")

    place_handles: dict[str, str] = {}
    event_counter = 0

    def get_place_handle(place_name: str) -> str:
        if place_name not in place_handles:
            handle = f"_P{len(place_handles) + 1:04d}"
            place_handles[place_name] = handle
            p_el = ET.SubElement(places_el, "placeobj", handle=handle, id=f"P{len(place_handles):04d}")
            ET.SubElement(p_el, "ptitle").text = place_name
        return place_handles[place_name]

    def add_event(ev_node: GedcomNode, ev_type: str) -> str:
        nonlocal event_counter
        event_counter += 1
        handle = f"_E{event_counter:04d}"
        e_el = ET.SubElement(events_el, "event", handle=handle, id=f"E{event_counter:04d}")
        ET.SubElement(e_el, "type").text = ev_type
        d_node = ev_node.find_first("DATE")
        if d_node and d_node.value:
            ET.SubElement(e_el, "datestr", val=d_node.value)
        p_node = ev_node.find_first("PLAC")
        if p_node and p_node.value:
            ET.SubElement(e_el, "place", hlink=get_place_handle(p_node.value))
        return handle

    for src in doc.records_by_tag("SOUR"):
        sid = (src.xref or "S0").strip("@")
        s_el = ET.SubElement(sources_el, "source", handle=f"_{sid}", id=sid)
        titl = src.find_first("TITL")
        if titl:
            ET.SubElement(s_el, "stitle").text = titl.full_text()

    ev_labels = {"BIRT": "Birth", "CHR": "Christening", "DEAT": "Death", "BURI": "Burial", "MARR": "Marriage"}

    for indi in doc.records_by_tag("INDI"):
        iid = (indi.xref or "I0").strip("@")
        p_el = ET.SubElement(people_el, "person", handle=f"_{iid}", id=iid)
        sex = indi.find_first("SEX")
        ET.SubElement(p_el, "gender").text = sex.value if sex and sex.value in {"M", "F"} else "U"
        name_node = indi.find_first("NAME")
        n_el = ET.SubElement(p_el, "name", type="Birth Name")
        if name_node:
            raw_val = name_node.value.strip()
            if "/" in raw_val:
                raw_parts = raw_val.split("/")
                first_text = raw_parts[0].strip()
                s_text = raw_parts[1].strip() if len(raw_parts) > 1 else ""
            else:
                tokens = raw_val.split()
                first_text = " ".join(tokens[:-1]) if len(tokens) > 1 else raw_val
                s_text = tokens[-1] if len(tokens) > 1 else ""
            ET.SubElement(n_el, "first").text = first_text
            if s_text:
                ET.SubElement(n_el, "surname").text = s_text
        for tag in ("BIRT", "CHR", "DEAT", "BURI"):
            ev = indi.find_first(tag)
            if ev is not None and ev.value.strip().upper() != "N":
                eh = add_event(ev, ev_labels[tag])
                ET.SubElement(p_el, "eventref", hlink=eh, role="Primary")
        for famc in indi.find_all("FAMC"):
            ET.SubElement(p_el, "childof", hlink=f"_{famc.value.strip('@')}")
        for fams in indi.find_all("FAMS"):
            ET.SubElement(p_el, "parentin", hlink=f"_{fams.value.strip('@')}")

    for fam in doc.records_by_tag("FAM"):
        fid = (fam.xref or "F0").strip("@")
        f_el = ET.SubElement(families_el, "family", handle=f"_{fid}", id=fid)
        husb = fam.find_first("HUSB")
        wife = fam.find_first("WIFE")
        if husb:
            ET.SubElement(f_el, "father", hlink=f"_{husb.value.strip('@')}")
        if wife:
            ET.SubElement(f_el, "mother", hlink=f"_{wife.value.strip('@')}")
        marr = fam.find_first("MARR")
        if marr is not None and marr.value.strip().upper() != "N":
            eh = add_event(marr, "Marriage")
            ET.SubElement(f_el, "eventref", hlink=eh, role="Family")
        for chil in fam.find_all("CHIL"):
            ET.SubElement(f_el, "childref", hlink=f"_{chil.value.strip('@')}")

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode") + "\n"


def export_gedcom7(doc: GedcomDocument) -> str:
    """Export parsed GEDCOM 5.5.1 document into normalized GEDCOM 7.0 text.

    Supports:
    - Merging CONC lines onto preceding parent/CONT line.
    - SCHMA header declaration for custom extension tags.
    - EXID external identifiers (with TYPE URI) and MEDI media-type preservation.
    - Event-only NO assertions (converting invalid `NO CHIL` to `1 NCHI 0` per GEDCOM 7.0 spec).
    - Explicit PEDI normalization (`ADOPTED`, `FOSTER`, `BIRTH`, `SEALING`) on FAMC links.
    """
    ext_tags: set[str] = set()

    def _collect_ext(node: GedcomNode) -> None:
        if node.tag.startswith("_"):
            ext_tags.add(node.tag)
        for ch in node.children:
            _collect_ext(ch)

    for rec in doc.records:
        _collect_ext(rec)

    lines: list[str] = [
        "0 HEAD",
        "1 GEDC",
        "2 VERS 7.0",
        "1 SOUR genealogy-research-skill",
        f"2 VERS {__version__}",
    ]
    if ext_tags:
        lines.append("1 SCHMA")
        for et in sorted(ext_tags):
            lines.append(f"2 TAG {et} https://github.com/wiltodelta/genealogy-research-skill/gedcom7/{et.lstrip('_')}")

    _pedi_map = {"ADOPTED": "ADOPTED", "ADOP": "ADOPTED", "FOSTER": "FOSTER", "FOST": "FOSTER", "BIRTH": "BIRTH"}
    _mime_map = {
        "JPG": "image/jpeg",
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
        "TIF": "image/tiff",
        "TIFF": "image/tiff",
        "PDF": "application/pdf",
    }

    _cal_map = {
        "JULIAN": "JULIAN",
        "HEBREW": "HEBREW",
        "FRENCH R": "FRENCH_R",
        "GREGORIAN": "",
    }
    _cal_prefix_re = re.compile(
        r"^\s*@#D(JULIAN|GREGORIAN|HEBREW|FRENCH R)@\s+(ABT|CAL|EST|BEF|AFT|BET|FROM|TO|INT)\s+(.+)$",
        flags=re.IGNORECASE,
    )
    _cal_inline_re = re.compile(r"@#D(JULIAN|GREGORIAN|HEBREW|FRENCH R)@\s*", flags=re.IGNORECASE)

    def _convert_date_to_gedcom7(raw: str) -> str:
        m = _cal_prefix_re.match(raw)
        if m:
            cal_kw = _cal_map[m.group(1).upper()]
            mod = m.group(2).upper()
            rest = _cal_inline_re.sub(
                lambda mm: f"{_cal_map[mm.group(1).upper()]} " if _cal_map[mm.group(1).upper()] else "",
                m.group(3).strip(),
            )
            prefix = f"{mod} {cal_kw} " if cal_kw else f"{mod} "
            return f"{prefix}{rest}".strip()
        return _cal_inline_re.sub(
            lambda mm: f"{_cal_map[mm.group(1).upper()]} " if _cal_map[mm.group(1).upper()] else "", raw
        ).strip()

    def emit(node: GedcomNode) -> None:
        if node.tag in {"HEAD", "TRLR", "CHAR", "CONC", "CONT"}:
            return
        # GEDCOM 7.0 forbids `NO CHIL` (NO applies only to events); emit `1 NCHI 0` preserving child SOUR/NOTE
        if node.tag == "NO" and node.value.strip().upper() == "CHIL":
            lines.append(f"{node.level} NCHI 0")
            for child in node.children:
                emit(child)
            return
        parts = [str(node.level)]
        if node.xref:
            parts.append(node.xref)
        parts.append(node.tag)
        val = node.value
        if node.tag == "PEDI" and val:
            val = _pedi_map.get(val.strip().upper(), val.strip().upper())
        elif node.tag == "DATE" and val:
            val = _convert_date_to_gedcom7(val)
        elif node.tag == "FORM" and val and "/" not in val:
            val = _mime_map.get(val.strip().upper(), val)
        elif node.tag == "RESN" and val:
            val = ", ".join(tok.strip().upper() for tok in val.split(",") if tok.strip())
        if val:
            parts.append(val)
        has_inline_val = bool(val)
        lines.append(" ".join(parts))

        for child in node.children:
            if child.tag == "CONC":
                if child.value:
                    sep = "" if has_inline_val else " "
                    lines[-1] = lines[-1] + sep + child.value
                    has_inline_val = True
            elif child.tag == "CONT":
                cont_line = f"{child.level} CONT" + (f" {child.value}" if child.value else "")
                lines.append(cont_line)
                has_inline_val = bool(child.value)
            else:
                emit(child)

    for rec in doc.records:
        emit(rec)
    lines.append("0 TRLR")
    return "\n".join(lines) + "\n"


def _referenced_media_relpaths(doc: GedcomDocument, media_dir_name: str) -> set[str]:
    """Collect normalized relative FILE paths referenced by surviving OBJE nodes in doc."""
    rels: set[str] = set()
    prefix = f"{media_dir_name.rstrip('/')}/"

    def _walk(node: GedcomNode) -> None:
        if node.tag == "FILE" and node.value:
            norm = strip_dot_slash_prefix(node.value)
            if norm.startswith(prefix):
                norm = norm[len(prefix) :]
            if norm and ".." not in Path(norm).parts and not norm.startswith("/"):
                rels.add(norm)
        for child in node.children:
            _walk(child)

    for rec in doc.records:
        _walk(rec)
    return rels


def build_bundle(
    doc: GedcomDocument,
    out_path: Path,
    bundle_format: str,
    media_dir: Path | None = None,
    redact_living: bool = True,
    dry_run: bool = False,
    force: bool = False,
    restorations_manifest: Path | None = None,
    reference_year: int | None = None,
) -> dict[str, Any]:
    """Create a portable GEDZIP 7.0 (`.gdz`) or Gramps Package (`.gpkg`) archive."""
    if redact_living:
        doc, _ = redact_gedcom_document(doc, reference_year=reference_year)
    resolved_out = out_path.resolve()
    media_files: list[Path] = []
    if media_dir is not None:
        media_dir = media_dir.resolve()
        if not media_dir.is_dir():
            raise ValueError(f"Media directory not found: {media_dir}")
        allowed_rels = _referenced_media_relpaths(doc, media_dir.name) if redact_living else None
        included_rels: set[str] = set()
        for p in sorted(media_dir.rglob("*")):
            if not p.is_file() or p.is_symlink() or p.name.startswith(".") or p.resolve() == resolved_out:
                continue
            rel_posix = p.relative_to(media_dir).as_posix()
            if allowed_rels is not None and rel_posix not in allowed_rels:
                continue
            media_files.append(p)
            included_rels.add(rel_posix)

        # Include referenced restored/colorized derivatives for every included (non-redacted) photo
        if restorations_manifest is not None and restorations_manifest.is_file():
            rest_data = json.loads(restorations_manifest.read_text(encoding="utf-8"))
            seen_paths = {p.resolve() for p in media_files}
            archive_root = media_dir.parent.resolve()
            for entry in (rest_data.get("entries") or {}).values():
                if not isinstance(entry, dict) or str(entry.get("category") or "") in RESTORATION_BLOCKED_CATEGORIES:
                    continue
                src_rel = strip_dot_slash_prefix(str(entry.get("source_rel_path") or ""))
                src_under_media = src_rel.removeprefix(f"{media_dir.name}/")
                if src_under_media not in included_rels:
                    continue
                for variant in ("restored", "colorized"):
                    var_obj = entry.get(variant)
                    if not isinstance(var_obj, dict) or not var_obj.get("rel_path"):
                        continue
                    var_rel = strip_dot_slash_prefix(str(var_obj["rel_path"]))
                    raw_cand = archive_root / var_rel
                    cand = raw_cand.resolve()
                    if (
                        not raw_cand.is_symlink()
                        and cand.is_file()
                        and media_dir in cand.parents
                        and cand not in seen_paths
                        and cand != resolved_out
                    ):
                        media_files.append(cand)
                        seen_paths.add(cand)

    summary = {
        "format": bundle_format,
        "output": str(out_path),
        "media_files": len(media_files),
        "dry_run": dry_run,
    }
    if dry_run:
        return summary

    if out_path.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing bundle without --force: {out_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if bundle_format == "gdz":
        ged7_bytes = export_gedcom7(doc).encode("utf-8")
        with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("gedcom.ged", ged7_bytes)
            if media_dir is not None:
                for path in media_files:
                    zf.write(path, arcname="media/" + path.relative_to(media_dir).as_posix())
    elif bundle_format == "gpkg":
        xml_bytes = export_gramps_xml(doc).encode("utf-8")

        def _scrub_tarinfo(ti: tarfile.TarInfo) -> tarfile.TarInfo:
            ti.uid = 0
            ti.gid = 0
            ti.uname = ""
            ti.gname = ""
            return ti

        with tarfile.open(out_path, "w:gz") as tf:
            info = _scrub_tarinfo(tarfile.TarInfo(name="data.gramps"))
            info.size = len(xml_bytes)
            tf.addfile(info, io.BytesIO(xml_bytes))
            if media_dir is not None:
                for path in media_files:
                    tf.add(path, arcname="media/" + path.relative_to(media_dir).as_posix(), filter=_scrub_tarinfo)
    else:
        raise ValueError(f"Unsupported bundle format: {bundle_format}")
    return summary


def _atomic_write_text(path: Path, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def record_update(
    log_path: Path,
    kind: str,
    title: str,
    summary: str,
    people_ids: list[str] | None = None,
    sources: list[str] | None = None,
    update_date: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Atomically append a dated milestone entry to updates_log.json."""
    existing: list[dict[str, Any]] = []
    if log_path.exists():
        loaded = json.loads(log_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            raise ValueError(f"Updates log {log_path} must be a JSON array")
        existing = loaded

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    entry: dict[str, Any] = {
        "id": f"u_{stamp}_{len(existing) + 1:03d}",
        "date": update_date or date.today().isoformat(),
        "kind": kind,
        "title": title.strip(),
        "summary": summary.strip(),
        "people_ids": [normalize_xref(pid) for pid in (people_ids or []) if str(pid).strip()],
        "sources": sources or [],
    }
    updated = [entry, *existing]
    if not dry_run:
        _atomic_write_text(log_path, json.dumps(updated, ensure_ascii=False, indent=2) + "\n")
    return {"entry": entry, "total_entries": len(updated), "dry_run": dry_run}


def _julian_to_jdn(year: int, month: int, day: int) -> int:
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    return day + (153 * m + 2) // 5 + 365 * y + y // 4 - 32083


def _jdn_to_gregorian(jdn: int) -> date:
    # Gregorian epoch JDN 1721426 == 0001-01-01
    return date(1, 1, 1) + timedelta(days=jdn - 1721426)


def _jdn_to_julian(jdn: int) -> tuple[int, int, int]:
    c = jdn + 32082
    d = (4 * c + 3) // 1461
    e = c - (1461 * d) // 4
    m = (5 * e + 2) // 153
    day = e - (153 * m + 2) // 5 + 1
    month = m + 3 - 12 * (m // 10)
    year = d - 4800 + m // 10
    return year, month, day


def _julian_gregorian_offset(jy: int, jm: int) -> int:
    """Return exact historical Gregorian-minus-Julian day offset for Julian year/month."""
    c = (jy - (1 if jm < 3 else 0)) // 100
    return c - c // 4 - 2


def convert_calendar(iso_date: str, direction: str) -> dict[str, Any]:
    """Convert exact YYYY-MM-DD between Julian (Old Style) and Gregorian (New Style)."""
    parts = iso_date.strip().split("-")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError("Expected date in YYYY-MM-DD format")
    y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
    if direction == "julian-to-gregorian":
        jdn = _julian_to_jdn(y, m, d)
        if _jdn_to_julian(jdn) != (y, m, d):
            raise ValueError(f"Invalid Julian calendar date: {iso_date}")
        try:
            greg = _jdn_to_gregorian(jdn)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Converted Gregorian date out of supported range for {iso_date}") from exc
        offset = _julian_gregorian_offset(y, m)
        return {
            "input_calendar": "julian",
            "input_date": iso_date,
            "output_calendar": "gregorian",
            "output_date": greg.isoformat(),
            "offset_days": offset,
        }
    if direction == "gregorian-to-julian":
        try:
            greg = date(y, m, d)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid Gregorian calendar date: {iso_date}") from exc
        jdn = greg.toordinal() + 1721425
        jy, jm, jd = _jdn_to_julian(jdn)
        offset = _julian_gregorian_offset(jy, jm)
        return {
            "input_calendar": "gregorian",
            "input_date": iso_date,
            "output_calendar": "julian",
            "output_date": f"{jy:04d}-{jm:02d}-{jd:02d}",
            "offset_days": offset,
        }
    raise ValueError(f"Unsupported direction: {direction}")


def append_research_log(
    log_path: Path,
    archive: str,
    call_number: str,
    years: str,
    roles_indexed: str = "",
    query_variants: list[str] | None = None,
    outcome: str = "",
    frames_read: str = "",
    control_query: str = "",
    status: str = "checked-negative",
    rejected_reason: str = "",
    person_id: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Record a bounded archival search, negative-search check, or rejected-match entry."""
    existing: list[dict[str, Any]] = []
    if log_path.exists():
        loaded = json.loads(log_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, list):
            raise ValueError(f"Research log {log_path} must be a JSON array")
        existing = loaded
    entry = {
        "logged_at": datetime.now(UTC).isoformat(),
        "status": status.strip(),
        "person_id": person_id.strip(),
        "archive": archive.strip(),
        "call_number": call_number.strip(),
        "years": years.strip(),
        "roles_indexed": roles_indexed.strip(),
        "query_variants": query_variants or [],
        "frames_read": frames_read.strip(),
        "control_query": control_query.strip(),
        "outcome": outcome.strip(),
        "rejected_reason": rejected_reason.strip(),
    }
    updated = [*existing, entry]
    if not dry_run:
        _atomic_write_text(log_path, json.dumps(updated, ensure_ascii=False, indent=2) + "\n")
    return {"entry": entry, "total_entries": len(updated), "dry_run": dry_run}


def export_json(doc: GedcomDocument) -> str:
    """Export individuals, families, and sources as clean structured JSON (preserving fuzzy dates)."""
    people: list[dict[str, Any]] = []
    for indi in doc.records_by_tag("INDI"):
        birt = indi.find_first("BIRT")
        deat = indi.find_first("DEAT")
        name_node = indi.find_first("NAME")
        sex_node = indi.find_first("SEX")
        occu_node = indi.find_first("OCCU")
        b_date = birt.find_first("DATE") if birt else None
        b_plac = birt.find_first("PLAC") if birt else None
        d_date = deat.find_first("DATE") if deat else None
        d_plac = deat.find_first("PLAC") if deat else None
        people.append(
            {
                "id": indi.xref or "",
                "name": name_node.value if name_node else "",
                "sex": sex_node.value if sex_node else "",
                "birth_date": b_date.value if b_date else "",
                "birth_place": b_plac.value if b_plac else "",
                "death_date": d_date.value if d_date else "",
                "death_place": d_plac.value if d_plac else "",
                "occupation": occu_node.value if occu_node else "",
                "famc": [n.value for n in indi.find_all("FAMC")],
                "fams": [n.value for n in indi.find_all("FAMS")],
                "sources": [n.value for n in indi.find_all("SOUR")],
            }
        )
    families: list[dict[str, Any]] = []
    for fam in doc.records_by_tag("FAM"):
        marr = fam.find_first("MARR")
        husb = fam.find_first("HUSB")
        wife = fam.find_first("WIFE")
        m_date = marr.find_first("DATE") if marr else None
        m_plac = marr.find_first("PLAC") if marr else None
        families.append(
            {
                "id": fam.xref or "",
                "husb": husb.value if husb else "",
                "wife": wife.value if wife else "",
                "children": [c.value for c in fam.find_all("CHIL")],
                "marriage_date": m_date.value if m_date else "",
                "marriage_place": m_plac.value if m_plac else "",
            }
        )
    sources = []
    for s in doc.records_by_tag("SOUR"):
        titl = s.find_first("TITL")
        sources.append({"id": s.xref or "", "title": titl.value if titl else ""})
    return json.dumps({"people": people, "families": families, "sources": sources}, ensure_ascii=False, indent=2) + "\n"


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_csv_cell(val: str) -> str:
    """Neutralize spreadsheet formula-injection triggers when exporting untrusted text to CSV."""
    if val and val[0] in _CSV_FORMULA_PREFIXES:
        return "'" + val
    return val


def export_csv(doc: GedcomDocument) -> str:
    """Export individuals as flat UTF-8 CSV preserving fuzzy GEDCOM dates as formula-safe strings."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["id", "name", "sex", "birth_date", "birth_place", "death_date", "death_place", "famc", "fams"])
    for indi in doc.records_by_tag("INDI"):
        birt = indi.find_first("BIRT")
        deat = indi.find_first("DEAT")
        name_node = indi.find_first("NAME")
        sex_node = indi.find_first("SEX")
        b_date = birt.find_first("DATE") if birt else None
        b_plac = birt.find_first("PLAC") if birt else None
        d_date = deat.find_first("DATE") if deat else None
        d_plac = deat.find_first("PLAC") if deat else None
        writer.writerow(
            [
                _safe_csv_cell(indi.xref or ""),
                _safe_csv_cell(name_node.value if name_node else ""),
                _safe_csv_cell(sex_node.value if sex_node else ""),
                _safe_csv_cell(b_date.value if b_date else ""),
                _safe_csv_cell(b_plac.value if b_plac else ""),
                _safe_csv_cell(d_date.value if d_date else ""),
                _safe_csv_cell(d_plac.value if d_plac else ""),
                _safe_csv_cell(";".join(n.value for n in indi.find_all("FAMC"))),
                _safe_csv_cell(";".join(n.value for n in indi.find_all("FAMS"))),
            ]
        )
    return buf.getvalue()


def _first_biological_famc(indi: GedcomNode) -> GedcomNode | None:
    """Return the first biological FAMC link on `indi` (skipping ADOPTED/FOSTER/STEP/SEALING)."""
    for famc in indi.find_all("FAMC"):
        if is_biological_famc(famc):
            return famc
    return None


def _collect_ahnentafel(doc: GedcomDocument, root_xref: str, max_generations: int = 12) -> list[tuple[int, GedcomNode]]:
    """Return sorted (ahnentafel_number, INDI) pairs ascending from root_xref (1=root, 2n=father, 2n+1=mother)."""
    normalized = normalize_xref(root_xref)
    root = doc.by_xref.get(normalized)
    if root is None or root.tag != "INDI":
        raise ValueError(f"Root individual {normalized} not found in GEDCOM.")
    result: list[tuple[int, GedcomNode]] = []
    queue: deque[tuple[int, int, GedcomNode]] = deque([(1, 1, root)])
    visited_at_num: set[int] = {1}
    while queue:
        num, gen, indi = queue.popleft()
        result.append((num, indi))
        if gen >= max_generations:
            continue
        famc = _first_biological_famc(indi)
        if famc is None:
            continue
        fam = doc.by_xref.get(famc.value)
        if fam is None or fam.tag != "FAM":
            continue
        for offset, role in ((0, "HUSB"), (1, "WIFE")):
            pnode = fam.find_first(role)
            if pnode is None:
                continue
            parent = doc.by_xref.get(pnode.value)
            child_num = num * 2 + offset
            if parent is not None and parent.tag == "INDI" and child_num not in visited_at_num:
                visited_at_num.add(child_num)
                queue.append((child_num, gen + 1, parent))
    result.sort(key=lambda pair: pair[0])
    return result


def build_ahnentafel_report(doc: GedcomDocument, root_xref: str, *, max_generations: int = 12) -> str:
    """Generate a printable Markdown Ahnentafel ancestor report starting at root_xref."""
    entries = _collect_ahnentafel(doc, root_xref, max_generations=max_generations)
    lines = ["# Ahnentafel Ancestor Report", ""]
    current_gen = 0
    for num, indi in entries:
        gen = num.bit_length()
        if gen != current_gen:
            current_gen = gen
            lines.extend([f"## Generation {gen}", ""])
        name_node = indi.find_first("NAME")
        name = (name_node.value if name_node else (indi.xref or "")).replace("/", "")
        birt = indi.find_first("BIRT")
        deat = indi.find_first("DEAT")
        b_dn = birt.find_first("DATE") if birt else None
        b_pn = birt.find_first("PLAC") if birt else None
        d_dn = deat.find_first("DATE") if deat else None
        d_pn = deat.find_first("PLAC") if deat else None
        b_part = f"b. {b_dn.value if b_dn else '?'}" + (f", {b_pn.value}" if b_pn else "")
        d_part = f"d. {d_dn.value if d_dn else '?'}" + (f", {d_pn.value}" if d_pn else "")
        lines.append(f"- **{num}. {name}** (`{indi.xref}`) - {b_part}; {d_part}")
    lines.append("")
    return "\n".join(lines)


def build_family_book_report(doc: GedcomDocument, root_xref: str, *, max_generations: int = 12) -> str:
    """Generate a printable Markdown Family Book biography report grouped by generation."""
    entries = _collect_ahnentafel(doc, root_xref, max_generations=max_generations)
    sour_titles: dict[str, str] = {}
    for s in doc.records_by_tag("SOUR"):
        if s.xref:
            titl = s.find_first("TITL")
            sour_titles[s.xref] = titl.value if titl else s.xref
    lines = ["# Family History Book", ""]
    current_gen = 0
    for num, indi in entries:
        gen = num.bit_length()
        if gen != current_gen:
            current_gen = gen
            lines.extend([f"## Generation {gen}", ""])
        name_node = indi.find_first("NAME")
        name = (name_node.value if name_node else (indi.xref or "")).replace("/", "")
        lines.append(f"### {num}. {name} ({indi.xref})")
        birt = indi.find_first("BIRT")
        deat = indi.find_first("DEAT")
        occu = indi.find_first("OCCU")
        if birt:
            bdn = birt.find_first("DATE")
            bpn = birt.find_first("PLAC")
            b_summary = " - ".join(p for p in (bdn.value if bdn else "", bpn.value if bpn else "") if p)
            lines.append(f"- **Birth:** {b_summary or 'recorded'}")
        if deat:
            ddn = deat.find_first("DATE")
            dpn = deat.find_first("PLAC")
            d_summary = " - ".join(p for p in (ddn.value if ddn else "", dpn.value if dpn else "") if p)
            lines.append(f"- **Death:** {d_summary or 'recorded'}")
        if occu and occu.value:
            lines.append(f"- **Occupation:** {occu.value}")
        cites: list[str] = []
        for s in indi.find_all("SOUR"):
            cites.append(sour_titles.get(s.value, s.value))
        for ev in (birt, deat):
            if ev:
                for s in ev.find_all("SOUR"):
                    title = sour_titles.get(s.value, s.value)
                    if title not in cites:
                        cites.append(title)
        if cites:
            lines.append(f"- **Sources:** {'; '.join(cites)}")
        lines.append("")
    return "\n".join(lines)


def _safe_write_output(out_path: Path, content: str, input_path: Path | None, force: bool) -> None:
    if input_path is not None and out_path.resolve() == input_path.resolve():
        raise ValueError(f"Refusing to overwrite input file in place: {out_path}")
    if out_path.exists() and not force:
        raise FileExistsError(f"Output file already exists (pass --force to replace): {out_path}")
    _atomic_write_text(out_path, content)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Validate a GEDCOM 5.5.1 file")
    p_val.add_argument("gedcom", type=Path)
    p_val.add_argument("--reference-year", type=int, default=None)
    p_val.add_argument("--summary", action="store_true", help="Print counts plus first 10 items per category")

    p_man = sub.add_parser("manifest", help="Build SHA-256/MD5/dimension manifest for a media folder")
    p_man.add_argument("media_dir", type=Path)
    p_man.add_argument("--out", type=Path, default=None)
    p_man.add_argument("--force", action="store_true")
    p_man.add_argument("--dry-run", action="store_true")

    p_vman = sub.add_parser("verify-manifest", help="Verify an existing media-manifest.json against disk")
    p_vman.add_argument("manifest_file", type=Path)
    p_vman.add_argument("--media-dir", type=Path, default=None)

    p_vrest = sub.add_parser(
        "verify-restorations",
        help="Verify restoration_manifest.json source parity, blocked categories, prefixes, and checksums",
    )
    p_vrest.add_argument("restoration_manifest", type=Path)
    p_vrest.add_argument("--media-manifest", type=Path, default=None)
    p_vrest.add_argument("--archive-root", type=Path, default=None)

    p_exp = sub.add_parser("export", help="Export GEDCOM 5.5.1 to Gramps XML, GEDCOM 7.0, JSON, or CSV")
    p_exp.add_argument("gedcom", type=Path)
    p_exp.add_argument("--format", choices=["gramps-xml", "gedcom7", "json", "csv"], required=True)
    p_exp.add_argument("--out", type=Path, default=None)
    p_exp.add_argument("--include-living", action="store_true", help="Disable default living-person redaction")
    p_exp.add_argument("--reference-year", type=int, default=None)
    p_exp.add_argument("--force", action="store_true")
    p_exp.add_argument("--dry-run", action="store_true")

    p_rep = sub.add_parser("report", help="Generate printable Markdown Ahnentafel or Family Book reports")
    p_rep.add_argument("gedcom", type=Path)
    p_rep.add_argument("--root", required=True, help="Root individual xref (e.g. @I1@ or I1)")
    p_rep.add_argument("--format", choices=["ahnentafel", "family-book"], default="ahnentafel")
    p_rep.add_argument("--max-generations", type=int, default=12)
    p_rep.add_argument("--out", type=Path, default=None)
    p_rep.add_argument("--include-living", action="store_true", help="Disable default living-person redaction")
    p_rep.add_argument("--reference-year", type=int, default=None)
    p_rep.add_argument("--force", action="store_true")
    p_rep.add_argument("--dry-run", action="store_true")

    p_bun = sub.add_parser("bundle", help="Package GEDCOM + media into .gdz (GEDZIP) or .gpkg (Gramps Package)")
    p_bun.add_argument("gedcom", type=Path)
    p_bun.add_argument("--format", choices=["gdz", "gpkg"], required=True)
    p_bun.add_argument("--media-dir", type=Path, default=None)
    p_bun.add_argument("--restorations", type=Path, default=None, help="Optional restoration_manifest.json")
    p_bun.add_argument("--out", type=Path, required=True)
    p_bun.add_argument("--include-living", action="store_true", help="Disable default living-person redaction")
    p_bun.add_argument("--reference-year", type=int, default=None)
    p_bun.add_argument("--force", action="store_true")
    p_bun.add_argument("--dry-run", action="store_true")

    p_upd = sub.add_parser("record-update", help="Append a dated milestone to updates_log.json")
    p_upd.add_argument("log_file", type=Path)
    p_upd.add_argument(
        "--kind",
        choices=["research", "family", "dna", "verification", "gap", "archival"],
        required=True,
    )
    p_upd.add_argument("--title", required=True)
    p_upd.add_argument("--summary", required=True)
    p_upd.add_argument("--people-id", action="append", default=[])
    p_upd.add_argument("--source", action="append", default=[])
    p_upd.add_argument("--date", default=None)
    p_upd.add_argument("--dry-run", action="store_true")

    p_cal = sub.add_parser(
        "calendar",
        help="Convert dates across Julian, Gregorian, French Republican, Hebrew gematria, and Cyrillic numerals",
    )
    p_cal.add_argument("iso_date", help="ISO YYYY-MM-DD date, Hebrew gematria year, or Church Slavonic numeral")
    p_cal.add_argument(
        "--to",
        choices=["gregorian", "julian", "french-republican", "hebrew-gematria", "cyrillic-numeral"],
        required=True,
    )

    p_chk = sub.add_parser("check", help="Grade ancestor proof chains and rank weakest links by blast radius")
    p_chk.add_argument("gedcom", type=Path)
    p_chk.add_argument("--root", default=None, help="Root individual xref (auto-detected if omitted)")
    p_chk.add_argument("--max-generations", type=int, default=10)

    p_q = sub.add_parser("questions", help="Generate living-safe relative interview questions from GEDCOM gaps")
    p_q.add_argument("gedcom", type=Path)
    p_q.add_argument("--root", default=None, help="Root individual xref (auto-detected if omitted)")
    p_q.add_argument("--max-generations", type=int, default=6)
    p_q.add_argument("--reference-year", type=int, default=None)
    p_q.add_argument("--out", type=Path, default=None)
    p_q.add_argument("--force", action="store_true")
    p_q.add_argument("--dry-run", action="store_true")

    p_rel = sub.add_parser("rel", help="Calculate genealogical relationship, Wright's F, and Shared cM v4 fit")
    p_rel.add_argument("gedcom", type=Path)
    p_rel.add_argument("person_a", help="First individual xref")
    p_rel.add_argument("person_b", help="Second individual xref")
    p_rel.add_argument("--cm", type=float, default=None, help="Observed shared autosomal DNA in cM")

    p_pat = sub.add_parser("patch", help="Lossless byte-preserving GEDCOM edit with diff preview and backups")
    p_pat.add_argument("gedcom", type=Path)
    p_pat.add_argument("--person", required=True, help="Target individual xref")
    p_pat.add_argument("--tag", required=True, help="Level-1 GEDCOM tag (e.g. BIRT, DEAT, OCCU, NOTE)")
    p_pat.add_argument("--subtag", default=None, help="Optional level-2 subtag (e.g. DATE, PLAC)")
    p_pat.add_argument("--value", required=True, help="Value to set")
    p_pat.add_argument("--apply", action="store_true", help="Write patched file (default is dry-run diff preview)")
    p_pat.add_argument(
        "--force-risk",
        action="store_true",
        help="Override the Merge/Edit Risk Gate when a patch introduces new crisp errors or demographic warnings",
    )

    p_fan = sub.add_parser(
        "fan", help="Render a self-contained SVG Ancestor Fan Chart with proof/X-DNA/collapse overlays"
    )
    p_fan.add_argument("gedcom", type=Path)
    p_fan.add_argument("--root", default=None, help="Root individual xref (auto-detected if omitted)")
    p_fan.add_argument("--generations", type=int, default=5)
    p_fan.add_argument("--overlay", choices=["gaps", "xdna", "collapse"], default="gaps")
    p_fan.add_argument("--include-living", action="store_true", help="Disable default living-person redaction")
    p_fan.add_argument("--reference-year", type=int, default=None)
    p_fan.add_argument("--out", type=Path, default=None)
    p_fan.add_argument("--force", action="store_true")
    p_fan.add_argument("--dry-run", action="store_true")

    p_fac = sub.add_parser(
        "factoids",
        help="Audit a Factoid/Persona JSON file for source independence, cycles, and unresolved conflicts",
    )
    p_fac.add_argument("factoids_json", type=Path)

    p_rlog = sub.add_parser("research-log", help="Record or list archival searches, negative checks, and gated leads")
    p_rlog.add_argument("log_file", type=Path)
    p_rlog.add_argument("--list", action="store_true", dest="list_entries", help="List existing entries from log_file")
    p_rlog.add_argument("--archive", default="")
    p_rlog.add_argument("--call-number", default="")
    p_rlog.add_argument("--years", default="")
    p_rlog.add_argument("--roles-indexed", default="")
    p_rlog.add_argument("--person-id", default="", help="Optional GEDCOM @I...@ ID associated with this entry")
    p_rlog.add_argument("--variant", action="append", default=[])
    p_rlog.add_argument("--frames-read", default="")
    p_rlog.add_argument("--control-query", default="")
    p_rlog.add_argument(
        "--status",
        choices=["checked-negative", "found", "rejected-match", "gap", "not-digitized", "gated"],
        default=None,
    )
    p_rlog.add_argument("--rejected-reason", default="")
    p_rlog.add_argument("--outcome", default="")
    p_rlog.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            report = validate_gedcom(doc, reference_year=args.reference_year)
            if args.summary:
                report = {
                    "valid": report["valid"],
                    "counts": report["counts"],
                    "demography": {
                        "age_heaping": report["demography"]["age_heaping"],
                        "family_classes": report["demography"]["family_classes"],
                        "completeness": report["demography"]["completeness"],
                    },
                    "errors_sample": report["errors"][:10],
                    "warnings_sample": report["warnings"][:10],
                    "homonym_candidates_sample": report["homonym_candidates"][:10],
                    "unlinked_ids_sample": report["unlinked_ids"][:10],
                }
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0 if report["valid"] else 1

        if args.command == "manifest":
            manifest = build_media_manifest(args.media_dir)
            encoded = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
            if args.out and not args.dry_run:
                _safe_write_output(args.out, encoded, None, args.force)
                log.info("Wrote media manifest (%s files) to %s", manifest["file_count"], args.out)
            else:
                sys.stdout.write(encoded)
            return 0

        if args.command == "verify-manifest":
            report = verify_media_manifest(args.manifest_file, media_dir=args.media_dir)
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0 if report["valid"] else 1

        if args.command == "verify-restorations":
            report = verify_restoration_manifest(
                args.restoration_manifest,
                media_manifest_path=args.media_manifest,
                archive_root=args.archive_root,
            )
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0 if report["valid"] else 1

        if args.command == "export":
            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            if not args.include_living:
                doc, n_redacted = redact_gedcom_document(doc, reference_year=args.reference_year)
                log.info(
                    "Redacted %s living/restricted individuals (pass --include-living for private backup)",
                    n_redacted,
                )
            if args.format == "gramps-xml":
                output = export_gramps_xml(doc)
            elif args.format == "gedcom7":
                output = export_gedcom7(doc)
            elif args.format == "json":
                output = export_json(doc)
            else:
                output = export_csv(doc)
            if args.out and not args.dry_run:
                _safe_write_output(args.out, output, args.gedcom, args.force)
                log.info("Exported %s to %s", args.format, args.out)
            elif args.dry_run:
                log.info("Dry-run: would export %s (%s bytes) to %s", args.format, len(output), args.out or "stdout")
            else:
                sys.stdout.write(output)
            return 0

        if args.command == "report":
            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            if not args.include_living:
                doc, n_redacted = redact_gedcom_document(doc, reference_year=args.reference_year)
                log.info("Redacted %s living/restricted individuals for report", n_redacted)
            output = (
                build_ahnentafel_report(doc, args.root, max_generations=args.max_generations)
                if args.format == "ahnentafel"
                else build_family_book_report(doc, args.root, max_generations=args.max_generations)
            )
            if args.out and not args.dry_run:
                _safe_write_output(args.out, output, args.gedcom, args.force)
                log.info("Wrote %s report to %s", args.format, args.out)
            elif args.dry_run:
                log.info("Dry-run: would write %s (%s bytes) to %s", args.format, len(output), args.out or "stdout")
            else:
                sys.stdout.write(output)
            return 0

        if args.command == "bundle":
            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            if args.out.resolve() == args.gedcom.resolve():
                raise ValueError("Refusing to overwrite input GEDCOM with bundle output")
            result = build_bundle(
                doc,
                args.out,
                args.format,
                media_dir=args.media_dir,
                redact_living=not args.include_living,
                dry_run=args.dry_run,
                force=args.force,
                restorations_manifest=args.restorations,
                reference_year=args.reference_year,
            )
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "record-update":
            result = record_update(
                args.log_file,
                kind=args.kind,
                title=args.title,
                summary=args.summary,
                people_ids=args.people_id,
                sources=args.source,
                update_date=args.date,
                dry_run=args.dry_run,
            )
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "calendar":
            if args.to == "gregorian" and not re.match(r"^\d{4}-\d{2}-\d{2}$", args.iso_date.strip()):
                from scripts.proof_engine import french_republican_to_gregorian

                result = french_republican_to_gregorian(args.iso_date)
            elif args.to in ("gregorian", "julian"):
                direction = "julian-to-gregorian" if args.to == "gregorian" else "gregorian-to-julian"
                result = convert_calendar(args.iso_date, direction)
            else:
                from scripts.proof_engine import (
                    decode_cyrillic_numeral,
                    decode_hebrew_gematria_year,
                    gregorian_to_french_republican,
                )

                if args.to == "french-republican":
                    result = gregorian_to_french_republican(args.iso_date)
                elif args.to == "hebrew-gematria":
                    result = decode_hebrew_gematria_year(args.iso_date)
                else:
                    result = decode_cyrillic_numeral(args.iso_date)
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0

        def _resolve_root(doc_obj: GedcomDocument, raw_root: str | None) -> str:
            if raw_root:
                return raw_root
            if "@I1@" in doc_obj.by_xref and doc_obj.by_xref["@I1@"].tag == "INDI":
                return "@I1@"
            indis = doc_obj.records_by_tag("INDI")
            with_famc = next((i.xref for i in indis if i.xref and i.find_first("FAMC") is not None), None)
            if with_famc:
                return with_famc
            if indis and indis[0].xref:
                return indis[0].xref
            raise ValueError("No INDI records found in GEDCOM to auto-select root.")

        if args.command == "check":
            from scripts.proof_engine import check_proof_chains

            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            report = check_proof_chains(doc, _resolve_root(doc, args.root), max_generations=args.max_generations)
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "questions":
            from scripts.proof_engine import generate_relative_questions

            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            md = generate_relative_questions(
                doc,
                _resolve_root(doc, args.root),
                max_generations=args.max_generations,
                reference_year=args.reference_year,
            )
            if args.out and not args.dry_run:
                _safe_write_output(args.out, md, args.gedcom, args.force)
                log.info("Wrote relative interview questions to %s", args.out)
            elif args.dry_run:
                log.info("Dry-run: would write %s bytes to %s", len(md), args.out or "stdout")
            else:
                sys.stdout.write(md)
            return 0

        if args.command == "rel":
            from scripts.proof_engine import calculate_relationship

            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            result = calculate_relationship(doc, args.person_a, args.person_b, observed_cm=args.cm)
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "patch":
            from scripts.proof_engine import patch_gedcom_lossless

            result = patch_gedcom_lossless(
                args.gedcom,
                person_xref=args.person,
                tag=args.tag,
                value=args.value,
                subtag=args.subtag,
                apply=args.apply,
                force_risk=args.force_risk,
            )
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0

        if args.command == "fan":
            from scripts.proof_engine import render_fan_chart_svg

            doc = parse_gedcom(read_gedcom_text(args.gedcom))
            svg = render_fan_chart_svg(
                doc,
                _resolve_root(doc, args.root),
                generations=args.generations,
                overlay=args.overlay,
                include_living=args.include_living,
                reference_year=args.reference_year,
            )
            if args.out and not args.dry_run:
                _safe_write_output(args.out, svg, args.gedcom, args.force)
                log.info("Wrote SVG fan chart to %s", args.out)
            elif args.dry_run:
                log.info("Dry-run: would write SVG fan chart (%s bytes) to %s", len(svg), args.out or "stdout")
            else:
                sys.stdout.write(svg)
            return 0

        if args.command == "factoids":
            from scripts.proof_engine import audit_factoids

            data = json.loads(args.factoids_json.read_text(encoding="utf-8"))
            items = data.get("factoids", data) if isinstance(data, dict) else data
            if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
                raise ValueError("Factoids JSON must be a list of factoid objects (or {'factoids': [...]})")
            report = audit_factoids(items)
            sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            return 0 if report["valid"] else 1

        if args.command == "research-log":
            if args.list_entries:
                entries = json.loads(args.log_file.read_text(encoding="utf-8")) if args.log_file.exists() else []
                if not isinstance(entries, list):
                    raise ValueError(f"Research log {args.log_file} must be a JSON array")
                if args.status:
                    entries = [e for e in entries if isinstance(e, dict) and e.get("status") == args.status]
                if args.person_id:
                    entries = [e for e in entries if isinstance(e, dict) and e.get("person_id") == args.person_id]
                payload = {"count": len(entries), "entries": entries}
                sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
                return 0
            if not (args.archive and args.call_number and args.years and args.outcome):
                raise ValueError(
                    "Recording a research-log entry requires --archive, --call-number, --years, and --outcome"
                )
            result = append_research_log(
                args.log_file,
                archive=args.archive,
                call_number=args.call_number,
                years=args.years,
                roles_indexed=args.roles_indexed,
                query_variants=args.variant,
                outcome=args.outcome,
                frames_read=args.frames_read,
                control_query=args.control_query,
                status=args.status or "checked-negative",
                rejected_reason=args.rejected_reason,
                person_id=args.person_id,
                dry_run=args.dry_run,
            )
            sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            return 0
    except (OSError, ValueError, KeyError, TypeError, OverflowError, json.JSONDecodeError) as exc:
        log.error("GEDCOM tool failed: %s", exc)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
