#!/usr/bin/env python3
"""Build a standalone interactive static HTML family atlas from canonical GEDCOM 5.5.1.

Security & privacy guarantees:
- Strict DOM construction via textContent / createElementNS (zero innerHTML with user data) + CSP header.
- Living/restricted people redacted by default (strips names, dates, places, notes, marriage years,
  and filters updates_log.json entries referencing living or excluded people).
- Automatic fail-closed isolation check inside `main()` before writing the HTML file.
- Real interactive parent/spouse/child navigation links and PAGE-level source citations.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
import shutil
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import RESTORATION_BLOCKED_CATEGORIES, configure_utf8_stdio, normalize_xref, strip_dot_slash_prefix
    from .gedcom_tool import (
        GedcomDocument,
        GedcomNode,
        display_name,
        event_year,
        extract_year,
        is_living,
        parse_gedcom,
        read_gedcom_text,
        resolve_note_text,
    )
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import RESTORATION_BLOCKED_CATEGORIES, configure_utf8_stdio, normalize_xref, strip_dot_slash_prefix
    from scripts.gedcom_tool import (
        GedcomDocument,
        GedcomNode,
        display_name,
        event_year,
        extract_year,
        is_living,
        parse_gedcom,
        read_gedcom_text,
        resolve_note_text,
    )

log = logging.getLogger(__name__)

TIMELINE_KEYWORDS = (
    "military",
    "wwi",
    "wwii",
    "army",
    "regiment",
    "front",
    "war",
    "repression",
    "rehabilit",
    "exile",
    "deport",
    "dekulak",
    "arrest",
    "camp",
    "nkvd",
    "воен",
    "фронт",
    "репресс",
    "реабилит",
    "ссылк",
    "раскулач",
)


def _child_value(node: GedcomNode | None, tag: str) -> str:
    if node is None:
        return ""
    child = node.find_first(tag)
    return child.value if child is not None else ""


def _living_name_variants(full_name: str) -> list[str]:
    """Return full name plus given+patronymic prefix (when >=2 tokens) for leak detection."""
    parts = full_name.split()
    variants = [full_name]
    if len(parts) >= 3:
        variants.append(" ".join(parts[:2]))
    return variants


def _collect_forbidden_tokens(
    doc: GedcomDocument,
    redact_living: bool,
    reference_year: int | None,
    excluded: set[str],
) -> list[str]:
    """Collect unique living/excluded names and private note snippets that must never leak into HTML.

    Tokens that also belong to deceased (non-redacted) individuals in the same tree are excluded
    from substring leak checks to avoid false positives on shared common names or surnames, while
    structural redaction of every living/excluded person record is enforced separately.
    """
    deceased_names_blob_parts: list[str] = []
    for indi in doc.records_by_tag("INDI"):
        xref = indi.xref or ""
        if xref in excluded or (redact_living and is_living(indi, reference_year, doc)):
            continue
        dname = display_name(indi)
        if dname and dname != xref:
            deceased_names_blob_parts.append(dname.casefold())
    deceased_names_blob = "\n".join(deceased_names_blob_parts)

    tokens: list[str] = []
    for indi in doc.records_by_tag("INDI"):
        xref = indi.xref or ""
        if xref in excluded or (redact_living and is_living(indi, reference_year, doc)):
            for name_node in indi.find_all("NAME"):
                name = " ".join(name_node.value.replace("/", " ").split())
                if name and name != xref:
                    for tok in _living_name_variants(name):
                        # Skip initials/short abbreviations and tokens already present in deceased ancestors' names
                        alpha_len = sum(ch.isalpha() for ch in tok)
                        if alpha_len >= 5 and tok.casefold() not in deceased_names_blob:
                            tokens.append(tok)
            for note in indi.find_all("NOTE"):
                txt = resolve_note_text(note, doc).strip()
                if len(txt) >= 16:
                    tokens.append(txt[:48])
    return list(dict.fromkeys(tokens))


def _compile_redaction_pattern(tokens: list[str]) -> re.Pattern[str] | None:
    """Compile a single combined word-boundary regex for fast redaction of living names."""
    ordered = [re.escape(tok) for tok in sorted(tokens, key=len, reverse=True) if tok]
    if not ordered:
        return None
    return re.compile(r"(?<!\w)(?:" + "|".join(ordered) + r")(?!\w)", re.IGNORECASE)


def _redact_text(text: str, pattern: re.Pattern[str] | None) -> str:
    if not text or pattern is None:
        return text
    return pattern.sub("[Living]", text)


def _extract_person_media(
    indi: GedcomNode,
    obje_by_xref: dict[str, dict[str, str]],
    redaction_pattern: re.Pattern[str] | None,
) -> list[dict[str, str]]:
    """Extract canonical OBJE media references for a person without mutating paths."""
    media: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in indi.find_all("OBJE"):
        src = ""
        title = ""
        if node.value and node.value in obje_by_xref:
            src = obje_by_xref[node.value]["src"]
            title = obje_by_xref[node.value]["title"]
        else:
            src = _child_value(node, "FILE")
            title = _child_value(node, "TITL")
        src = strip_dot_slash_prefix(src)
        if src and src not in seen:
            seen.add(src)
            media.append(
                {
                    "src": src,
                    "title": _redact_text(title, redaction_pattern),
                }
            )
    return media


def build_restorations_map(
    restorations_manifest: dict[str, Any] | None,
    blocked_sources: set[str] | None = None,
) -> dict[str, dict[str, str]]:
    """Build top-level `source_rel_path -> {restored_src, colorized_src}` map without mutating media items."""
    if not isinstance(restorations_manifest, dict):
        return {}
    entries = restorations_manifest.get("entries")
    if not isinstance(entries, dict):
        return {}
    blocked = blocked_sources or set()
    mapping: dict[str, dict[str, str]] = {}
    for entry in entries.values():
        if not isinstance(entry, dict):
            continue
        if str(entry.get("category") or "") in RESTORATION_BLOCKED_CATEGORIES:
            continue
        src = strip_dot_slash_prefix(str(entry.get("source_rel_path") or ""))
        if not src or src in blocked:
            continue
        rec: dict[str, str] = {}
        rest = entry.get("restored")
        if isinstance(rest, dict) and rest.get("rel_path"):
            rec["restored_src"] = strip_dot_slash_prefix(str(rest["rel_path"]))
        col = entry.get("colorized")
        if isinstance(col, dict) and col.get("rel_path"):
            rec["colorized_src"] = strip_dot_slash_prefix(str(col["rel_path"]))
        if rec:
            mapping[src] = rec
    return mapping


def collect_referenced_media_paths(data: dict[str, Any]) -> list[str]:
    """Return sorted unique relative paths of all referenced originals plus their restored/colorized derivatives."""
    restorations: dict[str, dict[str, str]] = data.get("restorations") or {}
    sources: set[str] = {
        str(m.get("src") or "").strip() for person in data.get("people") or [] for m in person.get("media") or []
    } | {str(upd.get("media_src") or "").strip() for upd in data.get("updates") or []}
    sources.discard("")

    paths: set[str] = set(sources)
    for src in sources:
        deriv = restorations.get(src)
        if not isinstance(deriv, dict):
            continue
        for key in ("restored_src", "colorized_src"):
            val = deriv.get(key)
            if val:
                paths.add(str(val))
    return sorted(paths)


def build_atlas_data(
    doc: GedcomDocument,
    places_coords: dict[str, dict[str, float]] | None = None,
    updates: list[dict[str, Any]] | None = None,
    redact_living: bool = True,
    reference_year: int | None = None,
    edition: str = "shared",
    exclude_ids: set[str] | None = None,
    include_deceased_notes: bool = False,
    restorations_manifest: dict[str, Any] | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    """Extract sanitized JSON payload for the interactive HTML atlas."""
    places_coords = places_coords or {}
    updates = updates or []
    excluded = {normalize_xref(x) for x in (exclude_ids or set())}
    for ex_id in excluded:
        if ex_id not in doc.by_xref or doc.by_xref[ex_id].tag != "INDI":
            raise ValueError(f"Excluded ID {ex_id!r} not found as an INDI record in GEDCOM")
    redaction_pattern = (
        _compile_redaction_pattern(_collect_forbidden_tokens(doc, redact_living, reference_year, excluded))
        if (redact_living or excluded)
        else None
    )

    source_titles: dict[str, str] = {}
    for src in doc.records_by_tag("SOUR"):
        if src.xref:
            titl = src.find_first("TITL")
            raw_title = titl.full_text() if titl else src.xref
            source_titles[src.xref] = _redact_text(raw_title, redaction_pattern)

    obje_by_xref: dict[str, dict[str, str]] = {}
    for obje in doc.records_by_tag("OBJE"):
        if obje.xref:
            obje_by_xref[obje.xref] = {
                "src": strip_dot_slash_prefix(_child_value(obje, "FILE")),
                "title": _child_value(obje, "TITL"),
            }

    living_or_excluded: set[str] = set(excluded)
    living_media_paths: set[str] = set()
    for indi in doc.records_by_tag("INDI"):
        xref = indi.xref or ""
        if xref in excluded or (redact_living and is_living(indi, reference_year, doc)):
            living_or_excluded.add(xref)
            for m in _extract_person_media(indi, obje_by_xref, None):
                living_media_paths.add(m["src"])

    # Build clean families first (pruning excluded xrefs and hiding living marriage years)
    families: list[dict[str, Any]] = []
    valid_fam_ids: set[str] = set()
    for fam in doc.records_by_tag("FAM"):
        fid = fam.xref or ""
        husb_raw = _child_value(fam, "HUSB") or None
        wife_raw = _child_value(fam, "WIFE") or None
        husb = None if husb_raw in excluded else husb_raw
        wife = None if wife_raw in excluded else wife_raw
        children = [c.value for c in fam.find_all("CHIL") if c.value not in excluded]
        if not (husb or wife or children):
            continue
        spouse_is_living = (redact_living or bool(excluded)) and (
            (husb_raw in living_or_excluded) or (wife_raw in living_or_excluded)
        )
        marr_year = None if spouse_is_living else event_year(fam, "MARR")
        families.append(
            {
                "id": fid,
                "husb": husb,
                "wife": wife,
                "children": children,
                "marriage_year": marr_year,
            }
        )
        valid_fam_ids.add(fid)

    people: list[dict[str, Any]] = []
    place_counts: dict[str, int] = {}
    timeline: list[dict[str, Any]] = []

    for indi in doc.records_by_tag("INDI"):
        xref = indi.xref or ""
        if xref in excluded:
            continue
        living = is_living(indi, reference_year=reference_year, doc=doc)
        famc = [n.value for n in indi.find_all("FAMC") if n.value in valid_fam_ids]
        fams = [n.value for n in indi.find_all("FAMS") if n.value in valid_fam_ids]
        if living and redact_living:
            people.append(
                {
                    "id": xref,
                    "name": "Living",
                    "living": True,
                    "birth_year": None,
                    "death_year": None,
                    "birth_place": "",
                    "death_place": "",
                    "famc": famc,
                    "fams": fams,
                    "sources": [],
                    "notes": [],
                    "media": [],
                }
            )
            continue

        name = display_name(indi)
        b_year = event_year(indi, "BIRT")
        d_year = event_year(indi, "DEAT")
        b_ev = indi.find_first("BIRT")
        d_ev = indi.find_first("DEAT")
        b_place = _redact_text(_child_value(b_ev, "PLAC"), redaction_pattern)
        d_place = _redact_text(_child_value(d_ev, "PLAC"), redaction_pattern)

        for place in (b_place, d_place):
            if place:
                place_counts[place] = place_counts.get(place, 0) + 1

        cited_sources: list[str] = []
        for child in indi.children:
            if child.tag == "SOUR" and child.value in source_titles:
                page = _redact_text(_child_value(child, "PAGE"), redaction_pattern)
                cited_sources.append(f"{source_titles[child.value]} ({page})" if page else source_titles[child.value])
            for sub in child.find_all("SOUR"):
                if sub.value in source_titles:
                    page = _redact_text(_child_value(sub, "PAGE"), redaction_pattern)
                    cited_sources.append(f"{source_titles[sub.value]} ({page})" if page else source_titles[sub.value])

        notes = (
            [_redact_text(resolve_note_text(n, doc), redaction_pattern) for n in indi.find_all("NOTE")]
            if include_deceased_notes
            else []
        )

        for child in indi.children:
            if child.tag in {"EVEN", "MILT", "_MILT", "OCCU", "RESI"}:
                ev_type = _child_value(child, "TYPE") or child.tag
                ev_date = _child_value(child, "DATE")
                ev_place = _child_value(child, "PLAC")
                ev_note = (
                    " ".join(resolve_note_text(n, doc) for n in child.find_all("NOTE"))
                    if include_deceased_notes
                    else ""
                )
                combined = f"{ev_type} {child.value} {ev_note}".casefold()
                if any(kw in combined for kw in TIMELINE_KEYWORDS):
                    timeline.append(
                        {
                            "year": extract_year(ev_date),
                            "date": ev_date,
                            "person_id": xref,
                            "person_name": name,
                            "category": ev_type or child.tag,
                            "place": _redact_text(ev_place, redaction_pattern),
                            "detail": _redact_text((child.value + " " + ev_note).strip(), redaction_pattern),
                        }
                    )

        person_media = [
            m
            for m in _extract_person_media(indi, obje_by_xref, redaction_pattern)
            if m["src"] not in living_media_paths
        ]

        people.append(
            {
                "id": xref,
                "name": name,
                "living": living,
                "birth_year": b_year,
                "death_year": d_year,
                "birth_place": b_place,
                "death_place": d_place,
                "famc": famc,
                "fams": fams,
                "sources": list(dict.fromkeys(cited_sources)),
                "notes": notes,
                "media": person_media,
            }
        )

    # Filter updates so living or excluded people never leak through updates_log.json
    safe_updates: list[dict[str, Any]] = []
    for u in updates:
        u_people = {normalize_xref(str(pid)) for pid in (u.get("people_ids") or []) if str(pid).strip()}
        if u_people & living_or_excluded:
            continue
        blob = f"{u.get('title', '')} {u.get('summary', '')}"
        if redaction_pattern is not None and redaction_pattern.search(blob):
            continue
        safe_entry: dict[str, Any] = {
            "date": str(u.get("date") or ""),
            "kind": str(u.get("kind") or ""),
            "title": str(u.get("title") or "Update"),
            "summary": str(u.get("summary") or ""),
        }
        media_src = strip_dot_slash_prefix(str(u.get("media_src") or ""))
        if media_src and media_src not in living_media_paths:
            safe_entry["media_src"] = media_src
        safe_updates.append(safe_entry)

    places_list: list[dict[str, Any]] = []
    for place_name, count in sorted(place_counts.items()):
        coord = places_coords.get(place_name, {})
        places_list.append(
            {
                "name": place_name,
                "count": count,
                "lat": coord.get("lat"),
                "lon": coord.get("lon"),
            }
        )

    timeline.sort(key=lambda item: (item["year"] is None, item["year"] or 9999, item["person_name"]))
    surviving_media_srcs = {str(m.get("src") or "").strip() for person in people for m in person.get("media") or []} | {
        str(upd.get("media_src") or "").strip() for upd in safe_updates
    }
    raw_restorations_map = build_restorations_map(restorations_manifest, blocked_sources=living_media_paths)
    restorations_map = {k: v for k, v in raw_restorations_map.items() if k in surviving_media_srcs}

    return {
        "edition": edition,
        "lang": lang if lang in {"en", "ru"} else "en",
        "privacy_redacted": redact_living,
        "people": people,
        "families": families,
        "places": places_list,
        "timeline": timeline,
        "updates": safe_updates,
        "restorations": restorations_map,
        "provenance_standard": "FADGI-2023+C2PA",
    }


_RAW_SNP_LEAK_RE = re.compile(r"\brs\d{5,}\b", re.IGNORECASE)


def verify_atlas_isolation(
    html_text: str,
    forbidden_tokens: list[str],
    *,
    check_raw_snp_leakage: bool = True,
) -> list[str]:
    """Return any forbidden private/living tokens or raw SNP rsIDs that leaked into rendered atlas HTML."""
    lowered = html_text.casefold()
    leaks: list[str] = []
    for tok in forbidden_tokens:
        if not tok:
            continue
        tok_cf = tok.casefold()
        if tok_cf not in lowered:
            continue
        if re.search(r"(?<!\w)" + re.escape(tok_cf) + r"(?!\w)", lowered):
            leaks.append(tok)
    if check_raw_snp_leakage and _RAW_SNP_LEAK_RE.search(html_text):
        leaks.append("RAW_SNP_RSID_COORDINATE_LEAK")
    return leaks


def render_atlas_html(data: dict[str, Any], title: str = "Family History Atlas") -> str:
    """Render standalone single-file HTML atlas using safe DOM APIs (zero innerHTML with user data)."""
    payload = (
        json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    safe_title = html.escape(title)
    page_lang = "ru" if data.get("lang") == "ru" else "en"
    return f"""<!DOCTYPE html>
<html lang="{page_lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:;">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><circle cx='8' cy='8' r='7' fill='%231f3347'/></svg>">
<title>{safe_title}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 0; color: #1b2430; background: #f7f8fa; }}
  header {{ background: #1f3347; color: #fff; padding: 1rem 1.5rem; }}
  header h1 {{ margin: 0 0 0.25rem; font-size: 1.4rem; }}
  header p {{ margin: 0; opacity: 0.85; font-size: 0.9rem; }}
  nav {{ display: flex; gap: 0.5rem; padding: 0.75rem 1.5rem; background: #fff; border-bottom: 1px solid #d9e0e7; }}
  nav button {{ border: 1px solid #c5cfd8; background: #fff; padding: 0.45rem 0.9rem; border-radius: 6px; cursor: pointer; }}
  nav button.active {{ background: #1f3347; color: #fff; border-color: #1f3347; }}
  main {{ max-width: 1024px; margin: 1.25rem auto; padding: 0 1.25rem 2rem; }}
  section.panel {{ display: none; background: #fff; border: 1px solid #d9e0e7; border-radius: 8px; padding: 1rem 1.25rem; }}
  section.panel.active {{ display: block; }}
  input.search {{ width: 100%; max-width: 380px; padding: 0.5rem 0.75rem; margin-bottom: 1rem; border: 1px solid #c5cfd8; border-radius: 6px; }}
  .card {{ border-top: 1px solid #eef1f5; padding: 0.75rem 0; }}
  .card.highlight {{ background: #f0f6fc; padding: 0.75rem; border-radius: 6px; }}
  .card-head {{ display: flex; align-items: center; gap: 0.75rem; }}
  .avatar {{ width: 44px; height: 44px; border-radius: 50%; object-fit: cover; border: 1px solid #d9e0e7; cursor: pointer; flex-shrink: 0; }}
  .avatar-sm {{ width: 28px; height: 28px; border-radius: 50%; object-fit: cover; border: 1px solid #d9e0e7; cursor: pointer; vertical-align: middle; margin-right: 0.35rem; }}
  .gallery {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.5rem; }}
  .thumb-btn {{ position: relative; border: 1px solid #d9e0e7; border-radius: 6px; padding: 0; background: #fff; cursor: pointer; overflow: hidden; }}
  .thumb-btn img {{ display: block; width: 72px; height: 72px; object-fit: cover; }}
  .thumb-badge {{ position: absolute; bottom: 2px; left: 2px; right: 2px; background: rgba(31,51,71,0.85); color: #fff; font-size: 0.65rem; padding: 1px 3px; border-radius: 3px; text-align: center; }}
  .muted {{ color: #5c6b7a; font-size: 0.9rem; margin-top: 0.2rem; }}
  .badge {{ display: inline-block; background: #e8eef5; color: #1f3347; border-radius: 4px; padding: 0.1rem 0.45rem; font-size: 0.8rem; margin-left: 0.35rem; }}
  .badge-c2pa {{ display: inline-block; background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; border-radius: 4px; padding: 0.15rem 0.5rem; font-size: 0.78rem; }}
  .badge-c2pa.orig {{ background: #ecfdf5; color: #065f46; border-color: #10b981; }}
  .rel-link {{ background: none; border: none; color: #1d5b96; text-decoration: underline; cursor: pointer; padding: 0 0.25rem 0 0; font: inherit; }}
  .rel-link.proof-solid {{ border-bottom: 2px solid #059669; text-decoration: none; }}
  .rel-link.proof-dashed {{ border-bottom: 2px dashed #d97706; text-decoration: none; }}
  svg.map {{ width: 100%; height: 320px; background: #f0f4f8; border: 1px solid #d9e0e7; border-radius: 6px; }}
  .lightbox {{ position: fixed; inset: 0; background: rgba(15, 23, 34, 0.85); display: none; align-items: center; justify-content: center; z-index: 1000; padding: 1rem; }}
  .lightbox.open {{ display: flex; }}
  .lightbox-box {{ background: #fff; border-radius: 10px; max-width: 90vw; max-height: 90vh; padding: 1rem; display: flex; flex-direction: column; align-items: center; gap: 0.65rem; }}
  .lightbox-box img {{ max-width: 82vw; max-height: 68vh; border-radius: 4px; object-fit: contain; }}
  .lightbox-top {{ width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 1rem; }}
  .segmented {{ display: inline-flex; border: 1px solid #c5cfd8; border-radius: 6px; overflow: hidden; }}
  .segmented button {{ border: none; background: #fff; padding: 0.35rem 0.75rem; cursor: pointer; font-size: 0.85rem; }}
  .segmented button.active {{ background: #1f3347; color: #fff; }}
  .disclaimer {{ font-size: 0.78rem; color: #5c6b7a; background: #f0f4f8; border-radius: 4px; padding: 0.25rem 0.55rem; }}
  .photo-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 0.9rem; }}
  .photo-card {{ background: #fff; border: 1px solid #d9e1e8; border-radius: 8px; overflow: hidden; display: flex; flex-direction: column; }}
  .photo-card img {{ width: 100%; height: 190px; object-fit: cover; cursor: pointer; display: block; }}
  .photo-card-body {{ padding: 0.55rem 0.7rem; display: flex; flex-direction: column; gap: 0.2rem; }}
  .photo-card-name {{ font-weight: 600; font-size: 0.9rem; background: none; border: none; padding: 0; text-align: left; color: #1f3347; cursor: pointer; }}
</style>
</head>
<body>
<header>
  <h1>{safe_title}</h1>
  <p id="summary-line"></p>
</header>
<nav>
  <button class="active" data-tab="tree">Tree &amp; Directory</button>
  <button data-tab="gallery">Photo Gallery</button>
  <button data-tab="map">Place Map</button>
  <button data-tab="timeline">Military &amp; Repression Timeline</button>
  <button data-tab="updates">Updates Feed</button>
</nav>
<main>
  <section id="panel-tree" class="panel active">
    <input id="search-box" class="search" type="search" placeholder="Filter people by name or place...">
    <div id="people-list"></div>
  </section>
  <section id="panel-gallery" class="panel">
    <input id="gallery-search" class="search" type="search" placeholder="Filter photo gallery by name...">
    <div id="photo-gallery-grid" class="photo-grid"></div>
  </section>
  <section id="panel-map" class="panel">
    <svg id="place-map" class="map" viewBox="0 0 600 300"></svg>
    <div id="place-list"></div>
  </section>
  <section id="panel-timeline" class="panel">
    <div id="timeline-list"></div>
  </section>
  <section id="panel-updates" class="panel">
    <div id="updates-list"></div>
  </section>
</main>
<div id="photo-lightbox" class="lightbox" role="dialog" aria-modal="true">
  <div class="lightbox-box">
    <div class="lightbox-top">
      <strong id="lightbox-title"></strong>
      <button id="lightbox-close" type="button">Close</button>
    </div>
    <div id="lightbox-toggle" class="segmented" hidden></div>
    <div id="lightbox-provenance" class="badge-c2pa orig"></div>
    <img id="lightbox-img" alt="">
    <div id="lightbox-disclaimer" class="disclaimer" hidden></div>
  </div>
</div>
<script id="atlas-data" type="application/json">{payload}</script>
<script>
const DATA = JSON.parse(document.getElementById("atlas-data").textContent);
const PEOPLE_BY_ID = Object.fromEntries(DATA.people.map(p => [p.id, p]));
const FAM_BY_ID = Object.fromEntries(DATA.families.map(f => [f.id, f]));
const RESTORATIONS = DATA.restorations || {{}};
const UI_STRINGS = DATA.lang === "ru"
  ? {{
      original: "Оригинал",
      restored: "Реставрация",
      color: "Цвет",
      badgeBoth: "ЧБ · Цвет",
      badgeRestored: "ЧБ",
      badgeColor: "Цвет",
      disclaimer: "Реставрированная копия — канонический оригинал сохранён и доступен по клику."
    }}
  : {{
      original: "Original",
      restored: "Restored",
      color: "Color",
      badgeBoth: "Restored · Color",
      badgeRestored: "Restored",
      badgeColor: "Color",
      disclaimer: "Restored derivative — canonical original is preserved and accessible on click."
    }};
let FOCUSED_ID = null;

function preferredMediaSrc(src) {{
  if (!src) return src;
  const entry = RESTORATIONS[src];
  if (!entry) return src;
  return entry.restored_src || entry.colorized_src || src;
}}

function restorationBadgeText(src) {{
  const entry = RESTORATIONS[src];
  if (!entry) return "";
  if (entry.restored_src && entry.colorized_src) return UI_STRINGS.badgeBoth;
  if (entry.restored_src) return UI_STRINGS.badgeRestored;
  if (entry.colorized_src) return UI_STRINGS.badgeColor;
  return "";
}}

const lightboxEl = document.getElementById("photo-lightbox");
const lightboxImg = document.getElementById("lightbox-img");
const lightboxTitle = document.getElementById("lightbox-title");
const lightboxToggle = document.getElementById("lightbox-toggle");
const lightboxProvenance = document.getElementById("lightbox-provenance");
const lightboxDisclaimer = document.getElementById("lightbox-disclaimer");

function setProvenanceBadge(isAi) {{
  if (!lightboxProvenance) return;
  if (isAi) {{
    lightboxProvenance.className = "badge-c2pa";
    lightboxProvenance.textContent = "C2PA: compositeWithTrainedAlgorithmicMedia (AI interpretive copy; do not use for facial comparison)";
  }} else {{
    lightboxProvenance.className = "badge-c2pa orig";
    lightboxProvenance.textContent = "FADGI/C2PA: Archival scan (unaltered master)";
  }}
}}

function openLightbox(canonicalSrc, title) {{
  const deriv = RESTORATIONS[canonicalSrc] || null;
  lightboxTitle.textContent = title || canonicalSrc;
  lightboxToggle.textContent = "";

  const variants = [];
  if (deriv && (deriv.restored_src || deriv.colorized_src)) {{
    variants.push({{ key: "original", label: UI_STRINGS.original, src: canonicalSrc }});
    if (deriv.restored_src) variants.push({{ key: "restored", label: UI_STRINGS.restored, src: deriv.restored_src }});
    if (deriv.colorized_src) variants.push({{ key: "color", label: UI_STRINGS.color, src: deriv.colorized_src }});
  }}

  if (variants.length > 1) {{
    const defaultKey = deriv.restored_src ? "restored" : "color";
    lightboxToggle.hidden = false;
    lightboxDisclaimer.hidden = false;
    lightboxDisclaimer.textContent = UI_STRINGS.disclaimer;
    variants.forEach(v => {{
      const btn = el("button", v.key === defaultKey ? "active" : "", v.label);
      btn.type = "button";
      btn.dataset.variant = v.key;
      btn.addEventListener("click", () => {{
        lightboxToggle.querySelectorAll("button").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        lightboxImg.src = v.src;
        lightboxDisclaimer.hidden = v.key === "original";
        setProvenanceBadge(v.key !== "original");
      }});
      lightboxToggle.appendChild(btn);
    }});
    const initial = variants.find(v => v.key === defaultKey) || variants[0];
    lightboxImg.src = initial.src;
    setProvenanceBadge(initial.key !== "original");
  }} else {{
    lightboxToggle.hidden = true;
    lightboxDisclaimer.hidden = true;
    lightboxImg.src = canonicalSrc;
    setProvenanceBadge(false);
  }}
  lightboxImg.alt = title || "";
  lightboxEl.classList.add("open");
}}

document.getElementById("lightbox-close").addEventListener("click", () => lightboxEl.classList.remove("open"));
lightboxEl.addEventListener("click", e => {{
  if (e.target === lightboxEl) lightboxEl.classList.remove("open");
}});

document.getElementById("summary-line").textContent =
  `${{DATA.people.length}} individuals | ${{DATA.families.length}} families | ${{DATA.places.length}} places | Edition: ${{DATA.edition}} | Living privacy: ${{DATA.privacy_redacted ? "redacted" : "full"}}`;

document.querySelectorAll("nav button").forEach(btn => {{
  btn.addEventListener("click", () => {{
    document.querySelectorAll("nav button").forEach(b => b.classList.remove("active"));
    document.querySelectorAll("section.panel").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("panel-" + btn.dataset.tab).classList.add("active");
  }});
}});

function el(tag, className, text) {{
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}}

function focusPerson(pid) {{
  const treeBtn = document.querySelector('nav button[data-tab="tree"]');
  if (treeBtn) treeBtn.click();
  FOCUSED_ID = pid;
  const box = document.getElementById("search-box");
  if (box) box.value = "";
  renderPeople("");
  const target = document.getElementById("person-" + pid);
  if (target) target.scrollIntoView({{ behavior: "smooth", block: "center" }});
}}

function relButton(pid, proofClass = "") {{
  const person = PEOPLE_BY_ID[pid];
  const cls = proofClass ? "rel-link " + proofClass : "rel-link";
  const btn = el("button", cls, person ? person.name : pid);
  btn.type = "button";
  btn.addEventListener("click", () => focusPerson(pid));
  return btn;
}}

function appendRelRow(parentEl, label, ids, proofClass = "") {{
  const unique = [...new Set(ids)].filter(id => PEOPLE_BY_ID[id]);
  if (!unique.length) return;
  const row = el("div", "muted");
  row.appendChild(document.createTextNode(label + ": "));
  unique.forEach((id, idx) => {{
    if (idx > 0) row.appendChild(document.createTextNode(", "));
    row.appendChild(relButton(id, proofClass));
  }});
  parentEl.appendChild(row);
}}

function renderPeople(filterText = "") {{
  const q = filterText.trim().toLowerCase();
  const root = document.getElementById("people-list");
  root.textContent = "";
  DATA.people
    .filter(p => !q || p.name.toLowerCase().includes(q) || (p.birth_place || "").toLowerCase().includes(q))
    .forEach(p => {{
      const card = el("div", p.id === FOCUSED_ID ? "card highlight" : "card");
      card.id = "person-" + p.id;
      const head = el("div", "card-head");
      if (p.media && p.media.length) {{
        const avatar = document.createElement("img");
        avatar.className = "avatar";
        avatar.src = preferredMediaSrc(p.media[0].src);
        avatar.alt = p.name;
        avatar.addEventListener("click", () => openLightbox(p.media[0].src, p.media[0].title || p.name));
        head.appendChild(avatar);
      }}
      const titleRow = el("div");
      titleRow.appendChild(el("strong", "", p.name));
      const years = p.living ? "Living" : `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`;
      titleRow.appendChild(el("span", "badge", years));
      head.appendChild(titleRow);
      card.appendChild(head);

      const places = [p.birth_place, p.death_place].filter(Boolean).join(" -> ");
      if (places) card.appendChild(el("div", "muted", places));

      const parents = [];
      (p.famc || []).forEach(fid => {{
        const fam = FAM_BY_ID[fid];
        if (fam) {{
          if (fam.husb) parents.push(fam.husb);
          if (fam.wife) parents.push(fam.wife);
        }}
      }});
      const spouses = [];
      const children = [];
      (p.fams || []).forEach(fid => {{
        const fam = FAM_BY_ID[fid];
        if (fam) {{
          if (fam.husb && fam.husb !== p.id) spouses.push(fam.husb);
          if (fam.wife && fam.wife !== p.id) spouses.push(fam.wife);
          (fam.children || []).forEach(cid => children.push(cid));
        }}
      }});
      const parentProofClass = (p.sources && p.sources.length >= 2) ? "proof-solid" : "proof-dashed";
      appendRelRow(card, "Parents", parents, parentProofClass);
      appendRelRow(card, "Spouses", spouses);
      appendRelRow(card, "Children", children);

      if (p.sources && p.sources.length) {{
        card.appendChild(el("div", "muted", "Sources: " + p.sources.join("; ")));
      }}
      if (p.media && p.media.length) {{
        const gallery = el("div", "gallery");
        p.media.forEach(m => {{
          const btn = el("button", "thumb-btn");
          btn.type = "button";
          const img = document.createElement("img");
          img.src = preferredMediaSrc(m.src);
          img.alt = m.title || p.name;
          btn.appendChild(img);
          const btext = restorationBadgeText(m.src);
          if (btext) btn.appendChild(el("span", "thumb-badge", btext));
          btn.addEventListener("click", () => openLightbox(m.src, m.title || p.name));
          gallery.appendChild(btn);
        }});
        card.appendChild(gallery);
      }}
      root.appendChild(card);
    }});
}}
document.getElementById("search-box").addEventListener("input", e => renderPeople(e.target.value));
renderPeople();

function renderPhotoGallery(filterText = "") {{
  const q = filterText.trim().toLowerCase();
  const grid = document.getElementById("photo-gallery-grid");
  grid.textContent = "";
  const withPhotos = DATA.people.filter(
    p => !p.living && p.media && p.media.length && (!q || p.name.toLowerCase().includes(q))
  );
  if (!withPhotos.length) {{
    grid.appendChild(el("p", "muted", "No ancestor portraits available."));
    return;
  }}
  withPhotos.forEach(p => {{
    const card = el("div", "photo-card");
    const img = document.createElement("img");
    img.src = preferredMediaSrc(p.media[0].src);
    img.alt = p.name;
    img.addEventListener("click", () => openLightbox(p.media[0].src, p.media[0].title || p.name));
    card.appendChild(img);
    const body = el("div", "photo-card-body");
    const nameBtn = el("button", "photo-card-name", p.name);
    nameBtn.type = "button";
    nameBtn.addEventListener("click", () => focusPerson(p.id));
    body.appendChild(nameBtn);
    body.appendChild(el("div", "muted", `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`));
    const btext = restorationBadgeText(p.media[0].src);
    if (btext) body.appendChild(el("span", "badge", btext));
    card.appendChild(body);
    grid.appendChild(card);
  }});
}}
document.getElementById("gallery-search").addEventListener("input", e => renderPhotoGallery(e.target.value));
renderPhotoGallery();

const mapSvg = document.getElementById("place-map");
const placeList = document.getElementById("place-list");
const SVG_NS = "http://www.w3.org/2000/svg";
const geocoded = DATA.places.filter(p => typeof p.lat === "number" && typeof p.lon === "number");
if (geocoded.length) {{
  const lats = geocoded.map(p => p.lat), lons = geocoded.map(p => p.lon);
  const minLat = Math.min(...lats) - 1, maxLat = Math.max(...lats) + 1;
  const minLon = Math.min(...lons) - 1, maxLon = Math.max(...lons) + 1;
  geocoded.forEach(p => {{
    const x = 40 + ((p.lon - minLon) / Math.max(0.01, maxLon - minLon)) * 520;
    const y = 260 - ((p.lat - minLat) / Math.max(0.01, maxLat - minLat)) * 220;
    const circle = document.createElementNS(SVG_NS, "circle");
    circle.setAttribute("cx", x.toFixed(1));
    circle.setAttribute("cy", y.toFixed(1));
    circle.setAttribute("r", String(4 + Math.min(8, p.count)));
    circle.setAttribute("fill", "#1f3347");
    circle.setAttribute("opacity", "0.85");
    mapSvg.appendChild(circle);
    const label = document.createElementNS(SVG_NS, "text");
    label.setAttribute("x", (x + 8).toFixed(1));
    label.setAttribute("y", (y + 4).toFixed(1));
    label.setAttribute("font-size", "11");
    label.setAttribute("fill", "#1b2430");
    label.textContent = `${{p.name}} (${{p.count}})`;
    mapSvg.appendChild(label);
  }});
}}
DATA.places.forEach(p => {{
  const card = el("div", "card");
  card.appendChild(el("div", "", `${{p.name}} (${{p.count}} events)`));
  const residents = DATA.people.filter(person => (person.birth_place === p.name || person.death_place === p.name) && person.media && person.media.length);
  if (residents.length) {{
    const row = el("div", "muted");
    residents.slice(0, 6).forEach(person => {{
      const img = document.createElement("img");
      img.className = "avatar-sm";
      img.src = preferredMediaSrc(person.media[0].src);
      img.alt = person.name;
      img.addEventListener("click", () => openLightbox(person.media[0].src, person.media[0].title || person.name));
      row.appendChild(img);
    }});
    card.appendChild(row);
  }}
  placeList.appendChild(card);
}});

const tl = document.getElementById("timeline-list");
if (!DATA.timeline.length) {{
  tl.appendChild(el("p", "muted", "No military or repression timeline entries recorded."));
}} else {{
  DATA.timeline.forEach(item => {{
    const card = el("div", "card");
    card.appendChild(el("span", "badge", item.date || item.year || "Undated"));
    card.appendChild(document.createTextNode(" "));
    card.appendChild(el("strong", "", item.person_name));
    card.appendChild(document.createTextNode(` (${{item.category}})`));
    card.appendChild(el("div", "muted", `${{item.place || ""}} ${{item.detail || ""}}`.trim()));
    tl.appendChild(card);
  }});
}}

const up = document.getElementById("updates-list");
if (!DATA.updates.length) {{
  up.appendChild(el("p", "muted", "No updates feed entries supplied."));
}} else {{
  DATA.updates.forEach(u => {{
    const card = el("div", "card");
    if (u.media_src) {{
      const img = document.createElement("img");
      img.className = "avatar-sm";
      img.src = preferredMediaSrc(u.media_src);
      img.alt = u.title || "Update";
      img.addEventListener("click", () => openLightbox(u.media_src, u.title || "Update"));
      card.appendChild(img);
    }}
    if (u.date) card.appendChild(el("span", "badge", u.date));
    card.appendChild(document.createTextNode(" "));
    card.appendChild(el("strong", "", u.title || "Update"));
    card.appendChild(el("div", "muted", u.summary || ""));
    up.appendChild(card);
  }});
}}
</script>
</body>
</html>
"""


def _copy_referenced_media_for_share_site(data: dict[str, Any], source_root: Path, out_dir: Path) -> int:
    """Copy referenced original, restored, and colorized media files into a static share-site output folder."""
    src_root = source_root.resolve()
    dest_root = out_dir.resolve()
    copied = 0
    for rel in collect_referenced_media_paths(data):
        src_path = (src_root / rel).resolve()
        if not src_path.is_file() or src_root not in src_path.parents:
            continue
        dest_path = (dest_root / rel).resolve()
        if dest_root not in dest_path.parents:
            continue
        if dest_path == src_path:
            continue
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dest_path)
        copied += 1
    return copied


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gedcom", type=Path, help="Canonical GEDCOM 5.5.1 input file")
    parser.add_argument("--out", type=Path, required=True, help="Output standalone HTML path")
    parser.add_argument("--title", default="Family History Atlas", help="Atlas page title")
    parser.add_argument("--places", type=Path, default=None, help="Optional JSON mapping place names to {lat, lon}")
    parser.add_argument("--updates", type=Path, default=None, help="Optional JSON array of dated update entries")
    parser.add_argument(
        "--restorations",
        type=Path,
        default=None,
        help="Optional restoration_manifest.json mapping canonical photos to restored/colorized WebP derivatives",
    )
    parser.add_argument("--lang", choices=("en", "ru"), default="en", help="Atlas UI language (en or ru)")
    parser.add_argument(
        "--copy-media-from",
        type=Path,
        default=None,
        help="Optional archive root from which to copy referenced original, restored, and colorized media next to --out",
    )
    parser.add_argument("--edition", default="shared", help="Edition label for isolated builds")
    parser.add_argument(
        "--exclude-id", action="append", default=[], help="Exclude specific @I...@ IDs from this edition"
    )
    parser.add_argument("--include-living", action="store_true", help="Disable default living-person privacy redaction")
    parser.add_argument("--include-deceased-notes", action="store_true", help="Include raw notes of deceased people")
    parser.add_argument("--reference-year", type=int, default=None, help="Override current year for living check")
    args = parser.parse_args(argv)

    try:
        if args.edition.casefold() in {"public", "shared"} and args.include_living:
            raise ValueError(
                f"Cannot combine --edition {args.edition} with --include-living "
                "(use --edition private for local unredacted builds)"
            )
        if args.out.resolve() == args.gedcom.resolve():
            raise ValueError("Refusing to overwrite input GEDCOM with HTML atlas output")

        doc = parse_gedcom(read_gedcom_text(args.gedcom))
        places = json.loads(args.places.read_text(encoding="utf-8")) if args.places else {}
        updates = json.loads(args.updates.read_text(encoding="utf-8")) if args.updates else []
        restorations_manifest = json.loads(args.restorations.read_text(encoding="utf-8")) if args.restorations else None
        excluded = {normalize_xref(x) for x in args.exclude_id}
        redact_living = not args.include_living

        data = build_atlas_data(
            doc,
            places_coords=places,
            updates=updates,
            redact_living=redact_living,
            reference_year=args.reference_year,
            edition=args.edition,
            exclude_ids=excluded,
            include_deceased_notes=args.include_deceased_notes,
            restorations_manifest=restorations_manifest,
            lang=args.lang,
        )
        html_text = render_atlas_html(data, title=args.title)

        # Fail-closed isolation check before writing
        if redact_living or excluded:
            for person in data["people"]:
                pxref = person["id"]
                if pxref in excluded:
                    raise ValueError(f"Privacy isolation check failed; excluded ID {pxref} present in payload")
                if (
                    person["living"]
                    and redact_living
                    and (
                        person["name"] != "Living"
                        or person["birth_year"] is not None
                        or person["death_year"] is not None
                        or person["notes"]
                        or person["media"]
                    )
                ):
                    raise ValueError(f"Privacy isolation check failed; living record {pxref} not redacted")
            forbidden = _collect_forbidden_tokens(doc, redact_living, args.reference_year, excluded)
            leaks = verify_atlas_isolation(html_text, forbidden)
            if leaks:
                raise ValueError(
                    f"Privacy isolation check failed ({len(leaks)} forbidden token(s) detected; omitted from logs)"
                )

        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(html_text, encoding="utf-8")
        if args.copy_media_from is not None:
            copied = _copy_referenced_media_for_share_site(data, args.copy_media_from, args.out.parent)
            log.info("Copied %s referenced media/derivative files for share site", copied)
        log.info("Built HTML atlas at %s (%s individuals)", args.out, len(data["people"]))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.error("Failed to build HTML atlas: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
