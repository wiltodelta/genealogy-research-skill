#!/usr/bin/env python3
"""Fuzzy search across HTR/OCR page transcripts (PAGE XML, ALTO, JSON, or TXT).

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
Handles pre-reform Cyrillic (ѣ/і/ѳ/ъ), Ukrainian forms, Latin-to-Cyrillic OCR homoglyphs,
hyphenated line wraps, and adjectival surname endings (-ский/-ская/-ski/-ska).
Results locate candidate pages to inspect on the primary scan; an OCR miss never proves absence.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".xml", ".json", ".txt"}
HYPHENS = ("-", "‐", "—", "–", "¬", "=")
LATIN_HOMOGLYPHS = str.maketrans(
    {
        "a": "а",
        "e": "е",
        "o": "о",
        "p": "р",
        "c": "с",
        "x": "х",
        "y": "у",
        "k": "к",
        "m": "м",
        "t": "т",
        "h": "н",
        "b": "в",
        "i": "и",
        "u": "и",
        "n": "п",
    }
)
CYRILLIC_FOLD = (
    ("ѣ", "е"),
    ("і", "и"),
    ("ї", "и"),
    ("є", "е"),
    ("ѳ", "ф"),
    ("ѵ", "и"),
    ("ё", "е"),
    ("й", "и"),
    ("ґ", "г"),
    ("ў", "у"),
    ("ы", "и"),
    ("ъ", ""),
    ("ь", ""),
)
CYR_ADJ_ENDING = re.compile(r"(ск|цк)(ии|ая|ого|аго|ои|ою|ую|ие|их|ими|ому|ее|еи|а|и|е|о)$")
LATIN_FOLD = (("ł", "l"), ("ß", "ss"), ("æ", "ae"), ("ø", "o"), ("œ", "oe"))
LATIN_ADJ_ENDING = re.compile(r"(sk|ck|dzk)(iego|iej|iemu|ich|imi|im|ie|i|a|y|o)$")


def normalize_cyrillic(text: str) -> str:
    """Fold pre-reform Cyrillic, Ukrainian variants, and Latin homoglyphs into comparable letters."""
    folded = unicodedata.normalize("NFKC", text).lower().translate(LATIN_HOMOGLYPHS)
    for old, new in CYRILLIC_FOLD:
        folded = folded.replace(old, new)
    return re.sub(r"[^а-я]", "", folded)


def normalize_latin(text: str) -> str:
    """Fold Latin text by removing diacritics and expanding Polish/German ligatures."""
    folded = unicodedata.normalize("NFKC", text).lower()
    for old, new in LATIN_FOLD:
        folded = folded.replace(old, new)
    stripped = "".join(c for c in unicodedata.normalize("NFKD", folded) if not unicodedata.combining(c))
    return "".join(c for c in stripped if c.isalpha())


def is_latin_term(text: str) -> bool:
    """Return True when a search term is primarily Latin (ignoring Cyrillic homoglyph mixes)."""
    normalized = unicodedata.normalize("NFKC", text).lower()
    latin_chars: list[str] = []
    latin = cyrillic = 0
    for ch in normalized:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            if name.startswith("LATIN"):
                latin += 1
                latin_chars.append(ch)
            elif name.startswith("CYRILLIC"):
                cyrillic += 1
    if cyrillic and all(ord(c) in LATIN_HOMOGLYPHS for c in latin_chars):
        return False
    return latin > cyrillic


def stem_cyrillic(normalized: str) -> str:
    stemmed = CYR_ADJ_ENDING.sub(r"\1", normalized)
    if stemmed == normalized and len(normalized) >= 6:
        stemmed = re.sub(r"[аеиоуя]$", "", normalized)
    return stemmed


def stem_latin(normalized: str) -> str:
    return LATIN_ADJ_ENDING.sub(r"\1", normalized)


def default_max_edits(pattern: str) -> int:
    return 0 if len(pattern) <= 4 else len(pattern) // 4


def substring_edit_distance(pattern: str, text: str) -> int:
    """Minimum Levenshtein edit distance between pattern and any substring of text."""
    if not pattern:
        return 0
    prev = [0] * (len(text) + 1)
    for i, pc in enumerate(pattern, start=1):
        curr = [i] + [0] * len(text)
        for j, tc in enumerate(text, start=1):
            curr[j] = min(prev[j - 1] + (pc != tc), prev[j] + 1, curr[j - 1] + 1)
        prev = curr
    return min(prev)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _NoDoctypeBuilder(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ET.ParseError("XML DOCTYPE/ENTITY declarations are rejected")


def read_page_lines(path: Path) -> list[str]:
    """Read lines from a single TXT, JSON, PAGE XML, or ALTO XML transcript."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        items = data.get("lines", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError(f"{path}: expected a JSON list or object with 'lines'")
        lines: list[str] = []
        for item in items:
            if isinstance(item, str) and item.strip():
                lines.append(item.strip())
            elif isinstance(item, dict):
                text = item.get("text") or item.get("line") or ""
                if isinstance(text, str) and text.strip():
                    lines.append(text.strip())
        return lines
    if suffix == ".xml":
        parser = ET.XMLParser(target=_NoDoctypeBuilder())
        root = ET.fromstring(path.read_text(encoding="utf-8-sig"), parser=parser)
        xml_lines: list[str] = []
        for elem in root.iter():
            tag = _local_tag(elem.tag)
            if tag == "TextLine":
                # PAGE XML: prefer direct line-level <TextEquiv><Unicode> to avoid duplicating <Word> children
                line_unicodes = [
                    u.text.strip()
                    for child in elem
                    if _local_tag(child.tag) == "TextEquiv"
                    for u in child
                    if _local_tag(u.tag) == "Unicode" and u.text and u.text.strip()
                ]
                if line_unicodes:
                    xml_lines.append(" ".join(line_unicodes))
                    continue
                word_unicodes = [
                    u.text.strip() for u in elem.iter() if _local_tag(u.tag) == "Unicode" and u.text and u.text.strip()
                ]
                if word_unicodes:
                    xml_lines.append(" ".join(word_unicodes))
                else:
                    words = [
                        s.attrib.get("CONTENT", "").strip()
                        for s in elem.iter()
                        if _local_tag(s.tag) == "String" and s.attrib.get("CONTENT")
                    ]
                    if words:
                        xml_lines.append(" ".join(words))
        return xml_lines
    raise ValueError(f"Unsupported transcript file: {path}")


def _join_line_pairs(lines: list[str]) -> list[tuple[int, str]]:
    """Build searchable spans including hyphen-rejoined consecutive lines."""
    spans: list[tuple[int, str]] = []
    for idx, line in enumerate(lines, start=1):
        spans.append((idx, line))
        if idx < len(lines) and line.endswith(HYPHENS):
            joined = line.rstrip("".join(HYPHENS)) + lines[idx]
            spans.append((idx, joined))
    return spans


@dataclass
class PageHit:
    file: str
    matched_terms: int
    total_terms: int
    best_distance: int
    matches: list[dict[str, Any]] = field(default_factory=list)


def search_pages(
    paths: list[Path],
    terms: list[str],
    max_edits: int | None = None,
) -> list[PageHit]:
    """Search transcripts for pipe-separated term groups and rank pages by coverage."""
    compiled_groups: list[tuple[str, list[tuple[str, bool, int]]]] = []
    for raw_group in terms:
        variants: list[tuple[str, bool, int]] = []
        for part in raw_group.split("|"):
            part = part.strip()
            if not part:
                continue
            latin = is_latin_term(part)
            norm = stem_latin(normalize_latin(part)) if latin else stem_cyrillic(normalize_cyrillic(part))
            if norm:
                limit = max_edits if max_edits is not None else default_max_edits(norm)
                variants.append((norm, latin, limit))
        if variants:
            compiled_groups.append((raw_group, variants))

    if not compiled_groups:
        raise ValueError("Provide at least one non-empty --term")

    results: list[PageHit] = []
    for path in paths:
        lines = read_page_lines(path)
        prepared_spans = [
            (line_no, span, normalize_cyrillic(span), normalize_latin(span))
            for line_no, span in _join_line_pairs(lines)
        ]
        page_matches: list[dict[str, Any]] = []
        best_overall = 999
        for raw_group, variants in compiled_groups:
            best_for_group: dict[str, Any] | None = None
            for line_no, span, cyr_span, lat_span in prepared_spans:
                for pattern, latin, limit in variants:
                    target = lat_span if latin else cyr_span
                    if not target:
                        continue
                    dist = substring_edit_distance(pattern, target)
                    if dist <= limit and (best_for_group is None or dist < best_for_group["distance"]):
                        best_for_group = {
                            "term": raw_group,
                            "line": line_no,
                            "distance": dist,
                            "text": span,
                        }
            if best_for_group is not None:
                page_matches.append(best_for_group)
                best_overall = min(best_overall, best_for_group["distance"])
        if page_matches:
            results.append(
                PageHit(
                    file=str(path),
                    matched_terms=len(page_matches),
                    total_terms=len(compiled_groups),
                    best_distance=best_overall,
                    matches=page_matches,
                )
            )

    results.sort(key=lambda h: (-h.matched_terms, h.best_distance, h.file))
    return results


def _expand_inputs(inputs: list[Path]) -> list[Path]:
    files: list[Path] = []
    for item in inputs:
        if item.is_dir():
            dir_files = [p for p in sorted(item.rglob("*")) if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES]
            non_combined = [p for p in dir_files if p.name != "transcript.txt" and not p.name.startswith("_combined")]
            files.extend(non_combined if non_combined else dir_files)
        elif item.is_file():
            files.append(item)
        else:
            raise FileNotFoundError(f"Path not found: {item}")
    return files


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+", help="Transcript files or directories (.txt, .json, .xml)")
    parser.add_argument("--term", action="append", required=True, help="Search term or pipe-separated variants")
    parser.add_argument("--max-edits", type=int, default=None, help="Override automatic edit-distance threshold")
    parser.add_argument("--top", type=int, default=25, help="Maximum number of ranked pages to emit")
    args = parser.parse_args(argv)

    if args.top <= 0:
        parser.error("--top must be a positive integer")

    try:
        files = _expand_inputs(args.paths)
        all_hits = search_pages(files, args.term, max_edits=args.max_edits)
        hits = all_hits[: args.top]
        payload = {
            "files_scanned": len(files),
            "pages_matched": len(all_hits),
            "notice": "OCR hits locate candidate pages only; always verify readings on the primary scan.",
            "hits": [
                {
                    "file": h.file,
                    "matched_terms": h.matched_terms,
                    "total_terms": h.total_terms,
                    "best_distance": h.best_distance,
                    "matches": h.matches,
                }
                for h in hits
            ],
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0
    except (OSError, ValueError, ET.ParseError) as exc:
        log.error("HTR search failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
