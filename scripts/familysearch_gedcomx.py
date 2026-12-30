#!/usr/bin/env python3
"""Offline parser for FamilySearch GedcomX JSON historical records.

Adapted from ex-ussr-kinship-research (MIT License, Copyright (c) 2026 Denis Shiryaev).
Preserves person ARKs (1:1:), whole-record ARKs (1:2:), and image ARKs (3:1:)
separately, extracts observed names, roles, facts, relationships, and citations,
and computes the input-file SHA-256 without modifying or auto-merging identities.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import configure_utf8_stdio

log = logging.getLogger(__name__)

ARK_RE = re.compile(r"^/ark:/61903/([123]:[12]):([A-Za-z0-9\-]+)$")
PERSISTENT_URI = "http://gedcomx.org/Persistent"


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _short_type(uri: Any) -> str:
    return _as_str(uri).rsplit("/", 1)[-1].split(",")[-1]


def extract_ark(url: Any) -> str:
    """Return `kind:SUFFIX` for a FamilySearch ARK URL, or empty string."""
    if not isinstance(url, str):
        return ""
    parsed = urllib.parse.urlsplit(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme.lower() not in {"http", "https"} or host not in {"www.familysearch.org", "familysearch.org"}:
        return ""
    match = ARK_RE.fullmatch(parsed.path)
    return f"{match.group(1)}:{match.group(2)}" if match else ""


def _extract_facts(raw_facts: Any) -> list[dict[str, str]]:
    if not isinstance(raw_facts, list):
        return []
    result: list[dict[str, str]] = []
    for fact in raw_facts:
        if not isinstance(fact, dict):
            continue
        date_obj = fact.get("date")
        place_obj = fact.get("place")
        entry = {
            "type": _short_type(fact.get("type")) or "Fact",
            "date": _as_str(date_obj.get("original")) if isinstance(date_obj, dict) else "",
            "place": _as_str(place_obj.get("original")) if isinstance(place_obj, dict) else "",
            "value": _as_str(fact.get("value")),
        }
        result.append({k: v for k, v in entry.items() if v})
    return result


def _extract_names(person: dict[str, Any]) -> list[str]:
    names: list[str] = []
    raw_names = person.get("names")
    if not isinstance(raw_names, list):
        return names
    for name in raw_names:
        if not isinstance(name, dict):
            continue
        for form in name.get("nameForms") or []:
            if not isinstance(form, dict):
                continue
            full = _as_str(form.get("fullText")).strip()
            parts = " ".join(
                _as_str(part.get("value")).strip() for part in (form.get("parts") or []) if isinstance(part, dict)
            ).strip()
            chosen = full or " ".join(parts.split())
            if chosen and chosen not in names:
                names.append(chosen)
    return names


def parse_gedcomx(document: dict[str, Any], source_sha256: str = "") -> dict[str, Any]:
    """Parse a GedcomX JSON object into a normalized offline record summary."""
    if not isinstance(document, dict):
        raise ValueError("GedcomX root must be a JSON object")

    persons: dict[str, dict[str, Any]] = {}
    for idx, raw_person in enumerate(document.get("persons") or [], start=1):
        if not isinstance(raw_person, dict):
            continue
        pid = _as_str(raw_person.get("id")) or f"local_p_{idx}"
        identifiers = raw_person.get("identifiers") or {}
        persistent = identifiers.get(PERSISTENT_URI) if isinstance(identifiers, dict) else []
        arks = [extract_ark(u) for u in (persistent or []) if extract_ark(u).startswith("1:1:")]
        raw_display = raw_person.get("display")
        display = raw_display if isinstance(raw_display, dict) else {}
        raw_gender = raw_person.get("gender")
        gender = raw_gender if isinstance(raw_gender, dict) else {}
        found_names = _extract_names(raw_person)
        persons[pid] = {
            "id": pid,
            "name": found_names[0] if found_names else "",
            "names": found_names,
            "person_ark": arks[0] if arks else "",
            "principal": raw_person.get("principal") is True,
            "indexed_role": _as_str(display.get("role")),
            "gender": _short_type(gender.get("type")),
            "facts": _extract_facts(raw_person.get("facts")),
        }

    relationships: list[dict[str, Any]] = []
    for raw_rel in document.get("relationships") or []:
        if not isinstance(raw_rel, dict):
            continue
        ends: list[str] = []
        for end_key in ("person1", "person2"):
            ref = raw_rel.get(end_key)
            resource = _as_str(ref.get("resource")) if isinstance(ref, dict) else ""
            if resource.startswith("#"):
                ends.append(resource[1:])
            else:
                ark = extract_ark(resource)
                matched = next((pid for pid, p in persons.items() if ark and p["person_ark"] == ark), resource)
                ends.append(matched)
        relationships.append(
            {
                "type": _short_type(raw_rel.get("type")),
                "person1": ends[0],
                "person2": ends[1],
                "facts": _extract_facts(raw_rel.get("facts")),
            }
        )

    record_arks: list[str] = []
    image_arks: list[str] = []
    collections: list[str] = []
    citations: list[str] = []

    for desc in document.get("sourceDescriptions") or []:
        if not isinstance(desc, dict):
            continue
        ark = extract_ark(desc.get("about"))
        titles = [_as_str(t.get("value")) for t in (desc.get("titles") or []) if isinstance(t, dict) and t.get("value")]
        cites = [
            _as_str(c.get("value")) for c in (desc.get("citations") or []) if isinstance(c, dict) and c.get("value")
        ]
        if ark.startswith("3:1:"):
            image_arks.append(ark)
        elif _short_type(desc.get("resourceType")) == "Collection":
            collections.extend(titles)
        elif ark.startswith("1:2:"):
            record_arks.append(ark)
            citations.extend(cites)
        elif ark.startswith("1:1:") and cites:
            citations.extend(cites)

    # Also check links.self for record ARK
    raw_links = document.get("links")
    links = raw_links if isinstance(raw_links, dict) else {}
    raw_self = links.get("self")
    self_link = raw_self if isinstance(raw_self, dict) else {}
    self_ark = extract_ark(self_link.get("href"))
    if self_ark.startswith("1:2:") and self_ark not in record_arks:
        record_arks.append(self_ark)

    return {
        "sha256": source_sha256,
        "record_arks": list(dict.fromkeys(record_arks)),
        "image_arks": list(dict.fromkeys(image_arks)),
        "collections": list(dict.fromkeys(collections)),
        "citations": list(dict.fromkeys(citations)),
        "persons": list(persons.values()),
        "relationships": relationships,
        "notice": (
            "Parsed from indexed GedcomX JSON. Verify material facts on the 3:1 image ARK; "
            "index and scan share one independence group."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("json_file", type=Path, help="Saved FamilySearch GedcomX JSON file")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON path")
    args = parser.parse_args(argv)

    try:
        raw = args.json_file.read_bytes()
        sha256 = hashlib.sha256(raw).hexdigest()
        doc = json.loads(raw.decode("utf-8-sig"))
        parsed = parse_gedcomx(doc, source_sha256=sha256)
        encoded = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            args.out.write_text(encoded, encoding="utf-8")
            log.info("Saved parsed GedcomX summary to %s", args.out)
        else:
            sys.stdout.write(encoded)
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.error("GedcomX parsing failed: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
