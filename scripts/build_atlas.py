#!/usr/bin/env python3
"""Build a standalone interactive static HTML family atlas from canonical GEDCOM 5.5.1.

Security & privacy guarantees:
- Strict DOM construction via textContent / createElementNS (zero innerHTML with user data) + CSP header.
- Living/restricted people redacted by default (strips names, dates, places, notes, marriage years,
  and filters updates_log.json entries referencing living or excluded people).
- Automatic fail-closed isolation check inside `main()` before writing the HTML file.
- Interactive pan/zoom generational family tree with portraits, docked person dossier,
  photo gallery with 3-way restoration lightbox, collision-free place map, and PAGE-level citations.
"""

from __future__ import annotations

import argparse
import functools
import gzip
import html
import json
import logging
import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any, TypeGuard

if __package__:
    from . import (
        RESTORATION_BLOCKED_CATEGORIES,
        atomic_write_bytes,
        configure_utf8_stdio,
        normalize_archive_rel_path,
        normalize_xref,
    )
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
    from scripts import (
        RESTORATION_BLOCKED_CATEGORIES,
        atomic_write_bytes,
        configure_utf8_stdio,
        normalize_archive_rel_path,
        normalize_xref,
    )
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
        src = normalize_archive_rel_path(src)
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
        src = normalize_archive_rel_path(str(entry.get("source_rel_path") or ""))
        if not src or src in blocked:
            continue
        rec: dict[str, str] = {}
        rest = entry.get("restored")
        if isinstance(rest, dict) and rest.get("rel_path"):
            rec["restored_src"] = normalize_archive_rel_path(str(rest["rel_path"]))
            provenance_tokens = (
                str(rest.get("method") or ""),
                str(entry.get("model") or ""),
                str(entry.get("pipeline") or ""),
            )
            is_deterministic = any(
                tok.strip().lower().startswith(("baseline", "deterministic")) for tok in provenance_tokens if tok
            )
            rec["restored_mode"] = "baseline" if is_deterministic else "ai"
        col = entry.get("colorized")
        if isinstance(col, dict) and col.get("rel_path"):
            rec["colorized_src"] = normalize_archive_rel_path(str(col["rel_path"]))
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
                "src": normalize_archive_rel_path(_child_value(obje, "FILE")),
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
                            "date": _redact_text(ev_date, redaction_pattern),
                            "person_id": xref,
                            "person_name": name,
                            "category": _redact_text(ev_type or child.tag, redaction_pattern),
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
        media_src = normalize_archive_rel_path(str(u.get("media_src") or ""))
        if media_src and media_src not in living_media_paths:
            safe_entry["media_src"] = media_src
        safe_updates.append(safe_entry)

    places_list: list[dict[str, Any]] = []
    for place_name, count in sorted(place_counts.items()):
        coord = places_coords.get(place_name, {})
        raw_lat = coord.get("lat") if isinstance(coord, dict) else None
        raw_lon = coord.get("lon") if isinstance(coord, dict) else None
        if _is_finite_coord(raw_lat) and _is_finite_coord(raw_lon):
            lat_val: float | None = float(raw_lat)
            lon_val: float | None = float(raw_lon)
        else:
            lat_val = None
            lon_val = None
        places_list.append(
            {
                "name": place_name,
                "count": count,
                "lat": lat_val,
                "lon": lon_val,
            }
        )

    map_bounds, map_polygons = _load_map_viewport_and_polygons(places_list)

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
        "map_bounds": map_bounds,
        "map_polygons": map_polygons,
        "timeline": timeline,
        "updates": safe_updates,
        "restorations": restorations_map,
        "provenance_standard": "FADGI-2023+C2PA",
    }


_MAP_PLOT_ASPECT = 684.0 / 456.0  # Matches SVG plotW / plotH (760-56-20) / (520-22-42)


@functools.lru_cache(maxsize=1)
def _load_world_polygons_cached(asset_path_str: str) -> tuple[dict[str, Any], ...]:
    """Load and cache Natural Earth 50m country polygon records once per process."""
    try:
        with gzip.open(asset_path_str, "rt", encoding="utf-8") as fh:
            records = json.load(fh)
    except (OSError, ValueError):
        return ()
    return tuple(records) if isinstance(records, list) else ()


def _is_finite_coord(val: Any) -> TypeGuard[int | float]:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _load_map_viewport_and_polygons(places: list[dict[str, Any]]) -> tuple[list[float] | None, list[dict[str, Any]]]:
    """Compute the canonical cos(midLat) aspect-locked map viewport and slice intersecting Natural Earth polygons."""
    geocoded = [p for p in places if _is_finite_coord(p.get("lat")) and _is_finite_coord(p.get("lon"))]
    if not geocoded:
        return None, []
    lats = [float(p["lat"]) for p in geocoded]
    lons = [float(p["lon"]) for p in geocoded]
    min_lat_raw, max_lat_raw = min(lats), max(lats)
    min_lon_raw, max_lon_raw = min(lons), max(lons)
    mid_lat = (min_lat_raw + max_lat_raw) / 2.0
    mid_lon = (min_lon_raw + max_lon_raw) / 2.0
    cos_lat = max(0.25, math.cos(math.radians(mid_lat)))
    lat_span = max(2.8, (max_lat_raw - min_lat_raw) * 1.48)
    lon_span = max(4.0, (max_lon_raw - min_lon_raw) * 1.56)
    cur_aspect = (lon_span * cos_lat) / lat_span
    if cur_aspect < _MAP_PLOT_ASPECT:
        lon_span = (lat_span * _MAP_PLOT_ASPECT) / cos_lat
    else:
        lat_span = (lon_span * cos_lat) / _MAP_PLOT_ASPECT
    min_lat, max_lat = mid_lat - lat_span / 2.0, mid_lat + lat_span / 2.0
    min_lon, max_lon = mid_lon - lon_span / 2.0, mid_lon + lon_span / 2.0
    bounds = [round(min_lon, 4), round(min_lat, 4), round(max_lon, 4), round(max_lat, 4)]

    asset_path = Path(__file__).resolve().parent / "data" / "world_countries_50m.json.gz"
    if not asset_path.is_file():
        return bounds, []
    sliced: list[dict[str, Any]] = []
    for rec in _load_world_polygons_cached(str(asset_path)):
        bbox = rec.get("b")
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        if bbox[2] < min_lon or bbox[0] > max_lon or bbox[3] < min_lat or bbox[1] > max_lat:
            continue
        sliced.append({"n": rec.get("n", ""), "a": rec.get("a", 0), "p": rec.get("p", [])})
    return bounds, sliced


_RAW_SNP_LEAK_RE = re.compile(r"\brs\d{5,}\b", re.IGNORECASE)


_ATLAS_JSON_RE = re.compile(
    r'<script[^>]*\bid=["\']atlas-data["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)


def _iter_json_strings(obj: Any) -> Any:
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(k, str):
                yield k
            yield from _iter_json_strings(v)
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_json_strings(item)


def verify_atlas_isolation(
    html_text: str,
    forbidden_tokens: list[str],
    *,
    check_raw_snp_leakage: bool = True,
) -> list[str]:
    """Return any forbidden private/living tokens or raw SNP rsIDs that leaked into rendered atlas HTML."""
    surfaces = [html_text]
    m_json = _ATLAS_JSON_RE.search(html_text)
    if m_json:
        try:
            parsed_payload = json.loads(m_json.group(1))
            surfaces.append("\n".join(_iter_json_strings(parsed_payload)))
        except ValueError:
            pass
    lowered_surfaces = [s.casefold() for s in surfaces]
    leaks: list[str] = []
    for tok in forbidden_tokens:
        if not tok:
            continue
        tok_cf = tok.casefold()
        if not any(tok_cf in s for s in lowered_surfaces):
            continue
        pat = re.compile(r"(?<!\w)" + re.escape(tok_cf) + r"(?!\w)")
        if any(pat.search(s) for s in lowered_surfaces):
            leaks.append(tok)
    if check_raw_snp_leakage and any(_RAW_SNP_LEAK_RE.search(s) for s in surfaces):
        leaks.append("RAW_SNP_RSID_COORDINATE_LEAK")
    return leaks


_NAV_TABS: dict[str, tuple[tuple[str, str], ...]] = {
    "en": (
        ("tree", "Family Tree"),
        ("gallery", "Photo Gallery"),
        ("directory", "Directory"),
        ("map", "Place Map"),
        ("timeline", "Timeline"),
        ("updates", "Updates"),
    ),
    "ru": (
        ("tree", "Древо"),
        ("gallery", "Фотогалерея"),
        ("directory", "Справочник"),
        ("map", "Карта мест"),
        ("timeline", "Хронология"),
        ("updates", "Обновления"),
    ),
}


_STATIC_UI: dict[str, dict[str, str]] = {
    "en": {
        "nav_label": "Atlas sections",
        "tree_region": "Interactive family tree",
        "dossier_label": "Selected person dossier",
        "places_label": "Places list",
        "legend_proved": "2+ sources cited",
        "legend_single": "0-1 source cited",
        "legend_collapse": "Shared ancestor",
        "zoom_out": "Zoom out",
        "zoom_in": "Zoom in",
        "zoom_fit": "Fit",
        "gallery_search": "Filter photo gallery by name...",
        "people_search": "Filter people by name or place...",
        "map_place": "Place (sized by events)",
        "map_routes": "Connections between recorded places",
        "close": "Close",
    },
    "ru": {
        "nav_label": "Разделы атласа",
        "tree_region": "Интерактивное семейное древо",
        "dossier_label": "Досье выбранной персоны",
        "places_label": "Список мест",
        "legend_proved": "2+ источника",
        "legend_single": "0-1 источник",
        "legend_collapse": "Общий предок",
        "zoom_out": "Уменьшить масштаб",
        "zoom_in": "Увеличить масштаб",
        "zoom_fit": "Вписать",
        "gallery_search": "Поиск в фотогалерее по имени...",
        "people_search": "Поиск по имени или месту...",
        "map_place": "Место (размер по событиям)",
        "map_routes": "Связи между зафиксированными местами",
        "close": "Закрыть",
    },
}


def render_atlas_html(data: dict[str, Any], title: str = "Family History Atlas") -> str:
    """Render standalone single-file HTML atlas using safe DOM APIs (zero innerHTML with user data)."""
    payload = (
        json.dumps(data, ensure_ascii=False, allow_nan=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    safe_title = html.escape(title)
    page_lang = "ru" if data.get("lang") == "ru" else "en"
    ui = _STATIC_UI[page_lang]
    active_attr = ' class="active"'
    nav_buttons = "\n".join(
        f'  <button type="button" role="tab"{active_attr if idx == 0 else ""} '
        f'aria-selected="{"true" if idx == 0 else "false"}" aria-controls="panel-{tab_id}" '
        f'data-tab="{tab_id}">{html.escape(tab_lbl)}</button>'
        for idx, (tab_id, tab_lbl) in enumerate(_NAV_TABS[page_lang])
    )
    return f"""<!DOCTYPE html>
<html lang="{page_lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:;">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><circle cx='8' cy='8' r='7' fill='%231b4965'/></svg>">
<title>{safe_title}</title>
<style>
  :root {{
    color-scheme: light;
    --paper: #F6F5F0;
    --surface: #FFFFFF;
    --surface-2: #EDEBE4;
    --surface-3: #E2DFD5;
    --ink: #182026;
    --ink-2: #3C4954;
    --ink-3: #5A6975;
    --line: #D4D0C5;
    --line-strong: #94A0AB;
    --accent: #1B4965;
    --accent-hover: #13354B;
    --accent-on: #FFFFFF;
    --accent-soft: #E5EFF6;
    --proved: #0F766E;
    --single: #B45309;
    --collapse: #7C3AED;
    --collapse-soft: #F3EEFF;
    --vet-bg: #F8E7E5;
    --vet-ink: #7D2420;
    --canvas-dot: #D5D1C7;
    --band-line: rgba(148, 160, 171, 0.36);
    --band-bg: rgba(246, 245, 240, 0.94);
    --float-bg: rgba(255, 255, 255, 0.92);
    --edge: #7E8E9E;
    --edge-spouse: #6B7885;
    --shadow-sm: 0 1px 3px rgba(24, 32, 38, 0.06);
    --shadow-md: 0 4px 14px rgba(24, 32, 38, 0.11);
    --map-ocean: #D9E7F2;
    --map-land: #F2EEE5;
    --map-land-stroke: #B5AE9E;
    --map-country-label: rgba(84, 92, 102, 0.52);
    --map-grid: rgba(27, 73, 101, 0.10);
    --font-serif: Charter, "Iowan Old Style", "Palatino Linotype", Georgia, serif;
    --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", system-ui, sans-serif;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      color-scheme: dark;
      --paper: #13171B;
      --surface: #1B2127;
      --surface-2: #242C34;
      --surface-3: #2E3843;
      --ink: #EDEAE2;
      --ink-2: #BCC6D0;
      --ink-3: #95A3B0;
      --line: #323D48;
      --line-strong: #536373;
      --accent: #73B3DC;
      --accent-hover: #8FC4E6;
      --accent-on: #0E1821;
      --accent-soft: rgba(115, 179, 220, 0.16);
      --proved: #34D399;
      --single: #F59E0B;
      --collapse: #A78BFA;
      --collapse-soft: rgba(167, 139, 250, 0.16);
      --vet-bg: #3D2120;
      --vet-ink: #F5ABA6;
      --canvas-dot: #2A343E;
      --band-line: rgba(130, 146, 162, 0.28);
      --band-bg: rgba(19, 23, 27, 0.92);
      --float-bg: rgba(27, 33, 39, 0.92);
      --edge: #6E7E8E;
      --edge-spouse: #8394A4;
      --shadow-sm: 0 1px 3px rgba(0, 0, 0, 0.34);
      --shadow-md: 0 6px 18px rgba(0, 0, 0, 0.45);
      --map-ocean: #0C1722;
      --map-land: #1A2836;
      --map-land-stroke: #344C63;
      --map-country-label: rgba(154, 174, 194, 0.42);
      --map-grid: rgba(115, 179, 220, 0.09);
    }}
  }}
  * {{ box-sizing: border-box; }}
  html {{ margin: 0; padding: 0; min-height: 100%; }}
  body {{ margin: 0; padding: 0; min-height: 100%; background: var(--paper); color: var(--ink); font-family: var(--font-sans); font-size: 0.875rem; line-height: 1.48; -webkit-font-smoothing: antialiased; }}
  header {{ background: var(--surface); border-bottom: 1px solid var(--line); padding: 0.75rem 1.25rem; display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 0.5rem 1.25rem; }}
  header h1 {{ margin: 0; font-family: var(--font-serif); font-size: 1.25rem; font-weight: 700; color: var(--ink); }}
  header p {{ margin: 0; color: var(--ink-3); font-size: 0.84rem; font-variant-numeric: tabular-nums; }}
  nav {{ display: flex; flex-wrap: wrap; gap: 0.35rem; padding: 0.5rem 1.25rem; background: var(--surface); border-bottom: 1px solid var(--line); }}
  nav button {{ border: 1px solid transparent; background: transparent; color: var(--ink-2); padding: 0.38rem 0.78rem; border-radius: 6px; cursor: pointer; font-size: 0.86rem; font-weight: 500; }}
  nav button:hover {{ background: var(--surface-2); color: var(--ink); }}
  nav button.active {{ background: var(--accent); color: var(--accent-on); border-color: var(--accent); }}
  main {{ max-width: 1440px; margin: 0 auto; padding: 0.85rem 1rem 1.5rem; }}
  section.panel {{ display: none; }}
  section.panel.active {{ display: block; }}
  .panel-surface {{ background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 1rem 1.2rem; box-shadow: var(--shadow-sm); }}
  /* Visual Tree + Docked Dossier Workspace */
  .tree-workspace {{ display: grid; grid-template-columns: minmax(0, 1fr) 336px; gap: 0.85rem; align-items: stretch; }}
  .tree-stage {{ position: relative; min-height: 540px; height: calc(100vh - 150px); max-height: 760px; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; background-color: var(--paper); background-image: radial-gradient(var(--canvas-dot) 0.95px, transparent 0.95px); background-size: 24px 24px; box-shadow: var(--shadow-sm); display: flex; flex-direction: column; }}
  .tree-viewport {{ position: relative; flex: 1; overflow: hidden; cursor: grab; user-select: none; touch-action: none; }}
  .tree-viewport.dragging {{ cursor: grabbing; }}
  .tree-world {{ position: absolute; top: 0; left: 0; transform-origin: 0 0; }}
  .gen-band {{ position: absolute; left: 0; right: 0; border-top: 1px dashed var(--band-line); pointer-events: none; }}
  .gen-band-label {{ position: absolute; left: 14px; top: -11px; font-size: 11px; font-weight: 600; color: var(--ink-3); background: var(--band-bg); padding: 0 7px; border-radius: 3px; font-variant-numeric: tabular-nums; }}
  .tree-edges {{ position: absolute; top: 0; left: 0; overflow: visible; pointer-events: none; }}
  .edge-path {{ fill: none; stroke: var(--edge); stroke-width: 1.7px; transition: stroke 140ms ease, opacity 140ms ease; }}
  .edge-path.proved {{ stroke: var(--proved); }}
  .edge-path.single {{ stroke: var(--single); stroke-dasharray: 5 3; }}
  .edge-path.spouse-link {{ stroke: var(--edge-spouse); stroke-dasharray: 4 3; stroke-width: 1.5px; }}
  .edge-path.edge-active {{ stroke: var(--accent); stroke-width: 2.7px; opacity: 1; }}
  .tree-edges.has-selection .edge-path:not(.edge-active) {{ opacity: 0.28; }}
  .marr-pill {{ font-size: 10px; fill: var(--ink-3); font-weight: 600; }}
  .tree-node {{ position: absolute; width: 214px; min-height: 82px; background: var(--surface); border: 1px solid var(--line); border-left: 4px solid var(--accent); border-radius: 8px; padding: 7px 9px; display: flex; align-items: flex-start; gap: 9px; cursor: pointer; box-shadow: var(--shadow-sm); text-align: left; color: var(--ink); font-family: var(--font-sans); transition: border-color 130ms ease, box-shadow 130ms ease, transform 120ms ease; }}
  .tree-node:hover {{ border-color: var(--accent); box-shadow: var(--shadow-md); }}
  .tree-node.selected {{ outline: 2px solid var(--accent); outline-offset: 1px; box-shadow: var(--shadow-md); }}
  .tree-node.lineage-collapse {{ border-left-color: var(--collapse); }}
  .tree-node.lineage-living {{ border-left-color: var(--line-strong); }}
  .node-avatar {{ width: 46px; height: 54px; border-radius: 5px; object-fit: cover; object-position: center 18%; background: var(--surface-2); flex-shrink: 0; border: 1px solid var(--line); }}
  .node-monogram {{ width: 46px; height: 54px; border-radius: 5px; background: var(--surface-2); color: var(--ink-2); display: flex; align-items: center; justify-content: center; font-family: var(--font-serif); font-weight: 700; font-size: 15px; flex-shrink: 0; border: 1px solid var(--line); }}
  .node-body {{ min-width: 0; flex: 1; }}
  .node-name {{ font-family: var(--font-serif); font-size: 13.5px; font-weight: 700; line-height: 1.2; color: var(--ink); margin: 0 0 2px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
  .node-dates {{ font-size: 11px; color: var(--ink-2); font-variant-numeric: tabular-nums; }}
  .node-place {{ font-size: 10.5px; color: var(--ink-3); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 1px; }}
  .node-badges {{ display: flex; flex-wrap: wrap; gap: 3px; margin-top: 4px; }}
  .mini-badge {{ font-size: 10px; font-weight: 600; padding: 1px 5px; border-radius: 3px; line-height: 1.35; background: var(--surface-2); color: var(--ink-2); font-variant-numeric: tabular-nums; }}
  .mini-badge.collapse {{ background: var(--collapse-soft); color: var(--collapse); }}
  .mini-badge.vet {{ background: var(--vet-bg); color: var(--vet-ink); }}
  .mini-badge.restored {{ background: var(--accent-soft); color: var(--accent); }}
  .canvas-float-controls {{ position: absolute; right: 12px; bottom: 12px; display: flex; align-items: center; gap: 4px; background: var(--float-bg); border: 1px solid var(--line); padding: 4px; border-radius: 8px; box-shadow: var(--shadow-md); z-index: 4; }}
  .canvas-float-controls button {{ border: 1px solid var(--line); background: var(--surface); color: var(--ink); border-radius: 5px; padding: 4px 8px; min-width: 28px; min-height: 28px; cursor: pointer; font-size: 12px; font-weight: 600; display: inline-flex; align-items: center; justify-content: center; }}
  .canvas-float-controls button:hover {{ border-color: var(--accent); color: var(--accent); }}
  .zoom-pct {{ font-size: 11px; color: var(--ink-3); font-variant-numeric: tabular-nums; min-width: 36px; text-align: center; }}
  .tree-legend, .map-legend {{ position: absolute; left: 12px; bottom: 12px; background: var(--float-bg); border: 1px solid var(--line); padding: 5px 10px; border-radius: 8px; font-size: 11px; color: var(--ink-2); display: flex; flex-wrap: wrap; gap: 6px 12px; align-items: center; box-shadow: var(--shadow-sm); z-index: 4; max-width: calc(100% - 190px); }}
  .legend-item {{ display: inline-flex; align-items: center; gap: 5px; }}
  .legend-swatch {{ width: 14px; height: 3px; border-radius: 2px; display: inline-block; flex-shrink: 0; }}
  .legend-swatch.proved {{ background: var(--proved); }}
  .legend-swatch.single {{ border-top: 2px dashed var(--single); height: 0; }}
  .legend-swatch.collapse {{ width: 9px; height: 9px; border-radius: 2px; background: var(--collapse); }}
  /* Docked Person Dossier */
  .dossier-panel {{ background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 1rem 1.05rem; box-shadow: var(--shadow-sm); overflow-y: auto; max-height: 760px; display: flex; flex-direction: column; gap: 0.75rem; overflow-wrap: anywhere; }}
  .dossier-head {{ display: flex; gap: 0.8rem; align-items: flex-start; }}
  .dossier-portrait {{ width: 78px; height: 94px; border-radius: 7px; object-fit: cover; object-position: center 18%; border: 1px solid var(--line); cursor: pointer; flex-shrink: 0; background: var(--surface-2); }}
  .dossier-monogram {{ width: 78px; height: 94px; border-radius: 7px; border: 1px solid var(--line); background: var(--surface-2); color: var(--ink-2); display: flex; align-items: center; justify-content: center; font-family: var(--font-serif); font-size: 1.55rem; font-weight: 700; flex-shrink: 0; }}
  .dossier-title {{ font-family: var(--font-serif); font-size: 1.15rem; font-weight: 700; margin: 0 0 0.25rem; line-height: 1.22; color: var(--ink); }}
  .dossier-section {{ border-top: 1px solid var(--line); padding-top: 0.65rem; }}
  .dossier-section h3 {{ margin: 0 0 0.4rem; font-size: 0.8rem; font-weight: 600; color: var(--ink-3); }}
  .dossier-sources {{ margin: 0; padding-left: 1.05rem; font-size: 0.82rem; color: var(--ink-2); display: flex; flex-direction: column; gap: 0.35rem; }}
  .rel-chips {{ display: flex; flex-wrap: wrap; gap: 0.35rem; }}
  .rel-link {{ background: var(--surface-2); border: 1px solid var(--line); color: var(--accent); border-radius: 6px; padding: 0.25rem 0.55rem; min-height: 26px; display: inline-flex; align-items: center; cursor: pointer; font: 500 0.82rem/1.35 var(--font-sans); text-decoration: none; }}
  .rel-link:hover {{ background: var(--accent-soft); border-color: var(--accent); }}
  .rel-link.proof-solid {{ border-bottom: 2px solid var(--proved); }}
  .rel-link.proof-dashed {{ border-bottom: 2px dashed var(--single); }}
  /* Directory, Gallery, Map, Timeline, Updates */
  input.search {{ width: 100%; max-width: 380px; padding: 0.48rem 0.75rem; margin-bottom: 0.9rem; border: 1px solid var(--line); border-radius: 7px; background: var(--surface); color: var(--ink); font-size: 0.9rem; }}
  .card {{ border-top: 1px solid var(--line); padding: 0.75rem 0; }}
  .card:first-child {{ border-top: none; padding-top: 0.15rem; }}
  .card.highlight {{ background: var(--accent-soft); padding: 0.75rem; border-radius: 7px; border-top: none; }}
  .card-head {{ display: flex; align-items: center; gap: 0.75rem; }}
  .avatar {{ width: 44px; height: 44px; border-radius: 6px; object-fit: cover; object-position: center 18%; border: 1px solid var(--line); cursor: pointer; flex-shrink: 0; }}
  .avatar-sm {{ width: 28px; height: 28px; border-radius: 50%; object-fit: cover; object-position: center 18%; border: 1px solid var(--line); cursor: pointer; vertical-align: middle; margin-right: 0.35rem; }}
  .gallery {{ display: flex; flex-wrap: wrap; gap: 0.5rem; margin-top: 0.45rem; }}
  .thumb-btn {{ position: relative; border: 1px solid var(--line); border-radius: 6px; padding: 0; background: var(--surface); cursor: pointer; overflow: hidden; }}
  .thumb-btn img {{ display: block; width: 72px; height: 84px; object-fit: cover; object-position: center 18%; }}
  .thumb-badge {{ position: absolute; bottom: 2px; left: 2px; right: 2px; background: rgba(24, 32, 38, 0.86); color: #fff; font-size: 0.65rem; padding: 1px 3px; border-radius: 3px; text-align: center; }}
  .muted {{ color: var(--ink-3); font-size: 0.86rem; margin-top: 0.2rem; }}
  .badge {{ display: inline-block; background: var(--surface-2); color: var(--ink-2); border-radius: 4px; padding: 0.1rem 0.45rem; font-size: 0.78rem; margin-left: 0.35rem; font-variant-numeric: tabular-nums; }}
  .badge-c2pa {{ display: inline-block; background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; border-radius: 4px; padding: 0.15rem 0.5rem; font-size: 0.78rem; }}
  .badge-c2pa.orig {{ background: #ecfdf5; color: #065f46; border-color: #10b981; }}
  .photo-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(175px, 1fr)); gap: 0.95rem; }}
  .photo-card {{ background: var(--surface); border: 1px solid var(--line); border-radius: 9px; overflow: hidden; display: flex; flex-direction: column; box-shadow: var(--shadow-sm); transition: box-shadow 130ms ease, border-color 130ms ease; }}
  .photo-card:hover {{ border-color: var(--accent); box-shadow: var(--shadow-md); }}
  .photo-card img {{ width: 100%; height: 210px; object-fit: cover; object-position: center 18%; cursor: pointer; display: block; background: var(--surface-2); }}
  .photo-card-body {{ padding: 0.6rem 0.75rem; display: flex; flex-direction: column; gap: 0.2rem; }}
  .photo-card-name {{ font-family: var(--font-serif); font-weight: 700; font-size: 0.96rem; background: none; border: none; padding: 2px 0; min-height: 24px; display: inline-flex; align-items: center; text-align: left; color: var(--ink); cursor: pointer; }}
  .photo-card-name:hover {{ color: var(--accent); text-decoration: underline; }}
  .map-workspace {{ display: grid; grid-template-columns: minmax(0, 1.65fr) minmax(290px, 1fr); gap: 1rem; align-items: start; }}
  .map-stage {{ position: relative; background: var(--surface); border: 1px solid var(--line); border-radius: 10px; overflow: hidden; box-shadow: var(--shadow-sm); }}
  svg.map {{ display: block; width: 100%; height: 560px; background: var(--map-ocean); }}
  .map-sidebar {{ background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 0.85rem 0.95rem; box-shadow: var(--shadow-sm); max-height: 560px; overflow-y: auto; }}
  .place-item {{ border-top: 1px solid var(--line); padding: 0.65rem 0.5rem; border-radius: 7px; cursor: pointer; transition: background 120ms ease; }}
  .place-item:first-child {{ border-top: none; }}
  .place-item:hover {{ background: var(--surface-2); }}
  .place-item.active {{ background: var(--accent-soft); box-shadow: inset 3px 0 0 var(--accent); }}
  .place-item-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 0.5rem; }}
  .place-item-name {{ font-weight: 600; font-size: 0.9rem; color: var(--ink); }}
  .place-coords {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.72rem; color: var(--ink-3); margin-top: 0.15rem; font-variant-numeric: tabular-nums; }}
  .resident-chips {{ display: flex; flex-wrap: wrap; gap: 0.35rem; margin-top: 0.45rem; }}
  .resident-chip {{ display: inline-flex; align-items: center; gap: 0.35rem; background: var(--surface); border: 1px solid var(--line); border-radius: 999px; padding: 0.14rem 0.52rem 0.14rem 0.2rem; font: 500 0.76rem/1.3 var(--font-sans); color: var(--ink-2); cursor: pointer; }}
  .resident-chip:hover {{ border-color: var(--accent); color: var(--accent); }}
  .resident-chip img {{ width: 20px; height: 20px; border-radius: 50%; object-fit: cover; object-position: center 18%; display: block; }}
  .resident-chip .chip-mono {{ width: 20px; height: 20px; border-radius: 50%; background: var(--surface-2); color: var(--ink-3); display: inline-flex; align-items: center; justify-content: center; font-size: 0.62rem; font-weight: 700; }}
  .legend-dot {{ width: 9px; height: 9px; border-radius: 50%; background: var(--accent); display: inline-block; flex-shrink: 0; }}
  .legend-route {{ width: 16px; border-top: 2px dashed var(--accent); opacity: 0.65; display: inline-block; flex-shrink: 0; }}
  .map-empty {{ padding: 2.25rem 1.25rem; text-align: center; color: var(--ink-3); font-size: 0.9rem; }}
  /* Lightbox */
  .lightbox {{ background: var(--surface); color: var(--ink); border: 1px solid var(--line); border-radius: 10px; max-width: 90vw; max-height: 92vh; padding: 0; overflow: auto; }}
  .lightbox::backdrop {{ background: rgba(15, 23, 34, 0.86); }}
  .lightbox-box {{ padding: 1rem 1.15rem; display: flex; flex-direction: column; align-items: center; gap: 0.6rem; }}
  .lightbox-box img {{ max-width: 82vw; max-height: 64vh; border-radius: 5px; object-fit: contain; }}
  .lightbox-top {{ width: 100%; display: flex; justify-content: space-between; align-items: center; gap: 1rem; }}
  .lightbox-top button {{ border: 1px solid var(--line); background: var(--surface-2); color: var(--ink); border-radius: 6px; padding: 0.35rem 0.75rem; min-height: 28px; cursor: pointer; }}
  .segmented:not([hidden]) {{ display: inline-flex; border: 1px solid var(--line); border-radius: 6px; overflow: hidden; }}
  .segmented button {{ min-height: 28px; border: none; background: var(--surface); color: var(--ink-2); padding: 0.38rem 0.8rem; cursor: pointer; font-size: 0.85rem; font-weight: 500; }}
  .segmented button.active {{ background: var(--accent); color: var(--accent-on); }}
  .disclaimer {{ font-size: 0.78rem; color: var(--ink-3); background: var(--surface-2); border-radius: 4px; padding: 0.25rem 0.6rem; }}
  @media (max-width: 920px) {{
    .tree-workspace, .map-workspace {{ grid-template-columns: 1fr; }}
    .tree-stage {{ height: 480px; min-height: 400px; }}
    .dossier-panel, .map-sidebar {{ max-height: none; }}
    svg.map {{ height: 380px; }}
  }}
  @media (max-width: 480px) {{
    .tree-legend {{ position: static; max-width: none; margin: 6px 8px 0; }}
    .canvas-float-controls {{ position: static; align-self: flex-end; margin: 6px 8px 8px; }}
  }}
  @media (forced-colors: active) {{
    nav button.active, .segmented button.active {{ border: 2px solid Highlight; outline: 2px solid Highlight; outline-offset: -2px; font-weight: 700; }}
    .legend-swatch, .legend-dot, .legend-route {{ forced-color-adjust: none; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    *, *::before, *::after {{ transition: none !important; animation: none !important; scroll-behavior: auto !important; }}
  }}
</style>
</head>
<body>
<header>
  <h1>{safe_title}</h1>
  <p id="summary-line"></p>
</header>
<nav role="tablist" aria-label="{html.escape(ui["nav_label"])}">
{nav_buttons}
</nav>
<main>
  <section id="panel-tree" class="panel active" role="tabpanel">
    <div class="tree-workspace">
      <div class="tree-stage">
        <div id="tree-viewport" class="tree-viewport" tabindex="0" role="region" aria-label="{html.escape(ui["tree_region"])}">
          <div id="tree-world" class="tree-world">
            <div id="tree-bands"></div>
            <svg id="tree-edges" class="tree-edges"></svg>
            <div id="tree-nodes"></div>
          </div>
        </div>
        <div class="tree-legend" id="tree-legend">
          <span class="legend-item"><span class="legend-swatch proved"></span>{html.escape(ui["legend_proved"])}</span>
          <span class="legend-item"><span class="legend-swatch single"></span>{html.escape(ui["legend_single"])}</span>
          <span class="legend-item"><span class="legend-swatch collapse"></span>{html.escape(ui["legend_collapse"])}</span>
        </div>
        <div class="canvas-float-controls">
          <button type="button" id="zoom-out" aria-label="{html.escape(ui["zoom_out"])}">&#8722;</button>
          <span id="zoom-pct" class="zoom-pct">100%</span>
          <button type="button" id="zoom-in" aria-label="{html.escape(ui["zoom_in"])}">+</button>
          <button type="button" id="zoom-fit">{html.escape(ui["zoom_fit"])}</button>
        </div>
      </div>
      <aside id="dossier-panel" class="dossier-panel" aria-label="{html.escape(ui["dossier_label"])}"></aside>
    </div>
  </section>
  <section id="panel-gallery" class="panel" role="tabpanel">
    <div class="panel-surface">
      <input id="gallery-search" class="search" type="search" aria-label="{html.escape(ui["gallery_search"])}" placeholder="{html.escape(ui["gallery_search"])}">
      <div id="photo-gallery-grid" class="photo-grid"></div>
    </div>
  </section>
  <section id="panel-directory" class="panel" role="tabpanel">
    <div class="panel-surface">
      <input id="search-box" class="search" type="search" aria-label="{html.escape(ui["people_search"])}" placeholder="{html.escape(ui["people_search"])}">
      <div id="people-list"></div>
    </div>
  </section>
  <section id="panel-map" class="panel" role="tabpanel">
    <div class="map-workspace">
      <div class="map-stage" id="map-stage">
        <svg id="place-map" class="map" viewBox="0 0 760 520"></svg>
        <div class="map-legend" id="map-legend">
          <span class="legend-item"><span class="legend-dot"></span>{html.escape(ui["map_place"])}</span>
          <span class="legend-item"><span class="legend-route"></span>{html.escape(ui["map_routes"])}</span>
        </div>
      </div>
      <aside id="place-list" class="map-sidebar" aria-label="{html.escape(ui["places_label"])}"></aside>
    </div>
  </section>
  <section id="panel-timeline" class="panel" role="tabpanel">
    <div class="panel-surface">
      <div id="timeline-list"></div>
    </div>
  </section>
  <section id="panel-updates" class="panel" role="tabpanel">
    <div class="panel-surface">
      <div id="updates-list"></div>
    </div>
  </section>
</main>
<dialog id="photo-lightbox" class="lightbox" aria-labelledby="lightbox-title">
  <div class="lightbox-box">
    <div class="lightbox-top">
      <strong id="lightbox-title"></strong>
      <button id="lightbox-close" type="button">{html.escape(ui["close"])}</button>
    </div>
    <div id="lightbox-toggle" class="segmented" hidden></div>
    <div id="lightbox-provenance" class="badge-c2pa orig"></div>
    <img id="lightbox-img" alt="">
    <div id="lightbox-disclaimer" class="disclaimer" hidden></div>
  </div>
</dialog>
<script id="atlas-data" type="application/json">{payload}</script>
<script>
const DATA = JSON.parse(document.getElementById("atlas-data").textContent);
const PEOPLE_BY_ID = Object.fromEntries(DATA.people.map(p => [p.id, p]));
const FAM_BY_ID = Object.fromEntries(DATA.families.map(f => [f.id, f]));
const RESTORATIONS = DATA.restorations || {{}};
const SVG_NS = "http://www.w3.org/2000/svg";
const UI_STRINGS = DATA.lang === "ru"
  ? {{
      original: "Оригинал",
      restored: "Реставрация",
      color: "Цвет",
      badgeBoth: "ЧБ · Цвет",
      badgeRestored: "ЧБ",
      badgeColor: "Цвет",
      disclaimer: "Реставрированная копия — канонический оригинал сохранён и доступен по клику.",
      sourcesHeading: "Источники и архивы",
      notesHeading: "Заметки",
      parents: "Родители",
      spouses: "Супруги",
      children: "Дети",
      portraitsMedia: "Портреты и медиа",
      sourcesPrefix: "Источники: ",
      living: "Живущий",
      livingRedacted: "Живущий (данные скрыты)",
      sharedAncestorTag: "Общий предок (редукция родословной)",
      clickPersonHint: "Выберите персону на древе, чтобы открыть источники, родственные связи и портреты.",
      noPortraits: "Портреты предков отсутствуют.",
      noPlaces: "Геокодированные места пока не добавлены.",
      noTimeline: "Записи военной или репрессивной хронологии отсутствуют.",
      noUpdates: "Записи ленты обновлений отсутствуют.",
      undated: "Без даты",
      moreSuffix: "ещё",
      genLabel: "Поколение",
      srcShort: "ист.",
      sharedShort: "Общий",
      militaryShort: "Воен.",
      c2paBaseline: "FADGI/C2PA: Детерминированная тональная очистка (исходный скан сохранён)",
      c2paAi: "C2PA: compositeWithTrainedAlgorithmicMedia (ИИ-реконструкция; не использовать для портретной экспертизы)",
      c2paOrig: "FADGI/C2PA: Архивный скан (неизменённый оригинал)",
      summary: (nP, nF, nM, nPl, red) =>
        `${{nP}} персон · ${{nF}} семей · ${{nM}} портретов · ${{nPl}} мест · Приватность живущих: ${{red ? "скрыто" : "открыто"}}`,
      eventsCount: n => `${{n}} соб.`,
    }}
  : {{
      original: "Original",
      restored: "Restored",
      color: "Color",
      badgeBoth: "Restored · Color",
      badgeRestored: "Restored",
      badgeColor: "Color",
      disclaimer: "Restored derivative - canonical original is preserved and accessible on click.",
      sourcesHeading: "Primary & Archival Sources",
      notesHeading: "Notes",
      parents: "Parents",
      spouses: "Spouses",
      children: "Children",
      portraitsMedia: "Portraits & Media",
      sourcesPrefix: "Sources: ",
      living: "Living",
      livingRedacted: "Living (privacy redacted)",
      sharedAncestorTag: "Pedigree collapse shared ancestor",
      clickPersonHint: "Click any person on the family tree to inspect their sources, relatives, and portraits.",
      noPortraits: "No ancestor portraits available.",
      noPlaces: "No geocoded places recorded yet.",
      noTimeline: "No military or repression timeline entries recorded.",
      noUpdates: "No updates feed entries supplied.",
      undated: "Undated",
      moreSuffix: "more",
      genLabel: "Generation",
      srcShort: "src",
      sharedShort: "Shared",
      militaryShort: "Military",
      c2paBaseline: "FADGI/C2PA: Deterministic tonal cleanup (original scan preserved)",
      c2paAi: "C2PA: compositeWithTrainedAlgorithmicMedia (AI interpretive copy; do not use for facial comparison)",
      c2paOrig: "FADGI/C2PA: Archival scan (unaltered master)",
      summary: (nP, nF, nM, nPl, red) =>
        `${{nP}} individuals · ${{nF}} families · ${{nM}} portraits · ${{nPl}} places · Living privacy: ${{red ? "redacted" : "full"}}`,
      eventsCount: n => `${{n}} ${{n === 1 ? "event" : "events"}}`,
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

function el(tag, className, text) {{
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}}

function svgEl(tag, attrs, text) {{
  const node = document.createElementNS(SVG_NS, tag);
  if (attrs) {{
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  }}
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}}

function personNameButton(pid, label) {{
  const btn = el("button", "photo-card-name", label);
  btn.type = "button";
  btn.addEventListener("click", () => focusPerson(pid));
  return btn;
}}

function shortPlace(place) {{
  if (!place) return "";
  return place.split(",").slice(0, 2).map(s => s.trim()).filter(Boolean).join(", ");
}}

function monogramOf(person) {{
  if (person.living) return "L";
  const parts = (person.name || "?").split(/\\s+/).filter(Boolean);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}}

const REL_BY_ID = Object.fromEntries(DATA.people.map(p => {{
  const parents = [];
  (p.famc || []).forEach(fid => {{
    const fam = FAM_BY_ID[fid];
    if (fam) {{
      if (fam.husb && PEOPLE_BY_ID[fam.husb]) parents.push(fam.husb);
      if (fam.wife && PEOPLE_BY_ID[fam.wife]) parents.push(fam.wife);
    }}
  }});
  const spouses = [];
  const children = [];
  (p.fams || []).forEach(fid => {{
    const fam = FAM_BY_ID[fid];
    if (fam) {{
      if (fam.husb && fam.husb !== p.id && PEOPLE_BY_ID[fam.husb]) spouses.push(fam.husb);
      if (fam.wife && fam.wife !== p.id && PEOPLE_BY_ID[fam.wife]) spouses.push(fam.wife);
      (fam.children || []).forEach(cid => {{
        if (PEOPLE_BY_ID[cid]) children.push(cid);
      }});
    }}
  }});
  return [p.id, {{
    parents: [...new Set(parents)],
    spouses: [...new Set(spouses)],
    children: [...new Set(children)],
  }}];
}}));

// Detect shared pedigree-collapse ancestors (reachable via >1 distinct ancestor paths from any person)
const SHARED_ANCESTORS = new Set();
(function detectPedigreeCollapse() {{
  DATA.people.forEach(root => {{
    const pathCounts = new Map();
    function walk(pid, depth) {{
      if (depth > 8) return;
      for (const parId of REL_BY_ID[pid].parents) {{
        const c = (pathCounts.get(parId) || 0) + 1;
        pathCounts.set(parId, c);
        if (c >= 2) {{
          SHARED_ANCESTORS.add(parId);
          continue;
        }}
        walk(parId, depth + 1);
      }}
    }}
    walk(root.id, 0);
  }});
}})();

const TIMELINE_PEOPLE = new Set(DATA.timeline.map(t => t.person_id));

const lightboxEl = document.getElementById("photo-lightbox");
const lightboxImg = document.getElementById("lightbox-img");
const lightboxTitle = document.getElementById("lightbox-title");
const lightboxToggle = document.getElementById("lightbox-toggle");
const lightboxProvenance = document.getElementById("lightbox-provenance");
const lightboxDisclaimer = document.getElementById("lightbox-disclaimer");

function setProvenanceBadge(mode) {{
  if (!lightboxProvenance) return;
  if (mode === "baseline") {{
    lightboxProvenance.className = "badge-c2pa";
    lightboxProvenance.textContent = UI_STRINGS.c2paBaseline;
  }} else if (mode === "ai") {{
    lightboxProvenance.className = "badge-c2pa";
    lightboxProvenance.textContent = UI_STRINGS.c2paAi;
  }} else {{
    lightboxProvenance.className = "badge-c2pa orig";
    lightboxProvenance.textContent = UI_STRINGS.c2paOrig;
  }}
}}

function bindPhoto(img, src, title) {{
  img.tabIndex = 0;
  img.setAttribute("role", "button");
  img.addEventListener("keydown", e => {{
    if (e.key === "Enter" || e.key === " ") {{
      e.preventDefault();
      img.click();
    }}
  }});
  img.addEventListener("click", () => openLightbox(src, title));
}}

function openLightbox(canonicalSrc, title) {{
  const deriv = RESTORATIONS[canonicalSrc] || null;
  lightboxTitle.textContent = title || canonicalSrc;
  lightboxToggle.textContent = "";

  const restMode = (deriv && deriv.restored_mode === "baseline") ? "baseline" : "ai";
  const variants = [];
  if (deriv && (deriv.restored_src || deriv.colorized_src)) {{
    variants.push({{ key: "original", label: UI_STRINGS.original, src: canonicalSrc, mode: "original" }});
    if (deriv.restored_src) variants.push({{ key: "restored", label: UI_STRINGS.restored, src: deriv.restored_src, mode: restMode }});
    if (deriv.colorized_src) variants.push({{ key: "color", label: UI_STRINGS.color, src: deriv.colorized_src, mode: "ai" }});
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
        setProvenanceBadge(v.mode);
      }});
      lightboxToggle.appendChild(btn);
    }});
    const initial = variants.find(v => v.key === defaultKey) || variants[0];
    lightboxImg.src = initial.src;
    setProvenanceBadge(initial.mode);
  }} else {{
    lightboxToggle.hidden = true;
    lightboxDisclaimer.hidden = true;
    lightboxImg.src = canonicalSrc;
    setProvenanceBadge("original");
  }}
  lightboxImg.alt = title || "";
  lightboxEl.showModal();
}}

document.getElementById("lightbox-close").addEventListener("click", () => lightboxEl.close());
lightboxEl.addEventListener("click", e => {{
  if (e.target === lightboxEl) lightboxEl.close();
}});

const portraitCount = DATA.people.filter(p => !p.living && p.media && p.media.length).length;
document.getElementById("summary-line").textContent = UI_STRINGS.summary(
  DATA.people.length,
  DATA.families.length,
  portraitCount,
  DATA.places.length,
  DATA.privacy_redacted,
);

// --- Interactive Pan/Zoom Generational Family Tree ---
const CARD_W = 214;
const CARD_H = 88;
const SPOUSE_GAP = 44;
const UNIT_GAP = 36;
const ROW_STEP = 152;
const PAD_X = 56;
const PAD_Y = 54;

const treeViewport = document.getElementById("tree-viewport");
const treeWorld = document.getElementById("tree-world");
const treeBands = document.getElementById("tree-bands");
const treeEdges = document.getElementById("tree-edges");
const treeNodes = document.getElementById("tree-nodes");
const zoomPctEl = document.getElementById("zoom-pct");

let treeScale = 1;
let treeTx = 0;
let treeTy = 0;
let lastZoomPct = -1;
let worldW = 800;
let worldH = 500;
const placedMap = new Map();
const nodeElById = new Map();
const edgesByPersonId = new Map();
let activeEdgeEls = [];

function applyTreeTransform() {{
  treeWorld.style.transform = `translate(${{treeTx.toFixed(1)}}px, ${{treeTy.toFixed(1)}}px) scale(${{treeScale.toFixed(3)}})`;
  const pct = Math.round(treeScale * 100);
  if (pct !== lastZoomPct) {{
    lastZoomPct = pct;
    zoomPctEl.textContent = `${{pct}}%`;
  }}
}}

function fitTreeToViewport() {{
  const rect = treeViewport.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const sx = (rect.width - 24) / Math.max(1, worldW);
  const sy = (rect.height - 54) / Math.max(1, worldH);
  treeScale = Math.max(0.35, Math.min(1.08, Math.min(sx, sy)));
  treeTx = (rect.width - worldW * treeScale) / 2;
  treeTy = Math.max(14, (rect.height - 34 - worldH * treeScale) / 2);
  applyTreeTransform();
}}

function computeGenerations() {{
  const gen = new Map();
  DATA.people.forEach(p => gen.set(p.id, 0));
  for (let iter = 0; iter < DATA.people.length + 2; iter++) {{
    let changed = false;
    DATA.families.forEach(fam => {{
      const parents = [fam.husb, fam.wife].filter(id => id && PEOPLE_BY_ID[id]);
      if (parents.length === 2) {{
        const gMax = Math.max(gen.get(parents[0]), gen.get(parents[1]));
        if (gen.get(parents[0]) !== gMax) {{ gen.set(parents[0], gMax); changed = true; }}
        if (gen.get(parents[1]) !== gMax) {{ gen.set(parents[1], gMax); changed = true; }}
      }}
      const pGen = parents.length ? Math.max(...parents.map(id => gen.get(id))) : -1;
      (fam.children || []).forEach(cid => {{
        if (!PEOPLE_BY_ID[cid]) return;
        const target = Math.max(gen.get(cid), pGen + 1);
        if (gen.get(cid) !== target) {{ gen.set(cid, target); changed = true; }}
      }});
    }});
    if (!changed) break;
  }}
  // Tighten founder/in-law branches downward toward their children while keeping spouses aligned
  for (let iter = 0; iter < DATA.people.length + 2; iter++) {{
    let changed = false;
    DATA.families.forEach(fam => {{
      const parents = [fam.husb, fam.wife].filter(id => id && PEOPLE_BY_ID[id]);
      const kids = (fam.children || []).filter(id => PEOPLE_BY_ID[id]);
      if (parents.length && kids.length) {{
        const minKid = Math.min(...kids.map(id => gen.get(id)));
        const target = minKid - 1;
        if (parents.every(pid => REL_BY_ID[pid].parents.length === 0 && gen.get(pid) < target)) {{
          parents.forEach(pid => {{ gen.set(pid, target); }});
          changed = true;
        }}
      }}
    }});
    if (!changed) break;
  }}
  const minG = Math.min(...gen.values());
  for (const [k, v] of gen.entries()) gen.set(k, v - minG);
  return gen;
}}

function packRow(units, targetOf) {{
  if (!units.length) return;
  const totalW = units.reduce((acc, u) => acc + u.width, 0) + UNIT_GAP * Math.max(0, units.length - 1);
  let cursor = -totalW / 2;
  units.forEach(u => {{
    const target = targetOf(u);
    const startX = target !== null ? Math.max(cursor, target - u.width / 2) : cursor;
    u.x = startX;
    cursor = startX + u.width + UNIT_GAP;
  }});
  const mid = (units[0].x + units[units.length - 1].x + units[units.length - 1].width) / 2;
  units.forEach(u => {{ u.x -= mid; }});
}}

function layoutAndRenderTree() {{
  placedMap.clear();
  nodeElById.clear();
  edgesByPersonId.clear();
  activeEdgeEls = [];
  treeBands.textContent = "";
  treeEdges.textContent = "";
  treeEdges.classList.remove("has-selection");
  treeNodes.textContent = "";
  if (!DATA.people.length) return;

  const genMap = computeGenerations();
  const maxGen = Math.max(...genMap.values());
  const byGen = Array.from({{ length: maxGen + 1 }}, () => []);
  DATA.people.forEach(p => byGen[genMap.get(p.id)].push(p.id));

  const rowUnits = [];
  for (let g = 0; g <= maxGen; g++) {{
    const seen = new Set();
    const units = [];
    const parentAvgX = new Map();
    byGen[g].forEach(id => {{
      const ps = REL_BY_ID[id].parents.filter(pid => placedMap.has(pid));
      parentAvgX.set(id, ps.length ? ps.reduce((s, pid) => s + placedMap.get(pid).cx, 0) / ps.length : Infinity);
    }});
    const sortedIds = [...byGen[g]].sort((a, b) => {{
      const xa = parentAvgX.get(a), xb = parentAvgX.get(b);
      if (xa !== xb) return xa - xb;
      return (PEOPLE_BY_ID[a].birth_year || 9999) - (PEOPLE_BY_ID[b].birth_year || 9999);
    }});

    sortedIds.forEach(pid => {{
      if (seen.has(pid)) return;
      const p = PEOPLE_BY_ID[pid];
      const sp = REL_BY_ID[pid].spouses.find(sid => !seen.has(sid) && genMap.get(sid) === g);
      if (sp) {{
        seen.add(pid);
        seen.add(sp);
        const fam = (p.fams || []).map(fid => FAM_BY_ID[fid]).find(f => f && ((f.husb === pid && f.wife === sp) || (f.husb === sp && f.wife === pid)));
        const pair = fam && fam.husb === sp ? [sp, pid] : [pid, sp];
        units.push({{ members: pair, width: CARD_W * 2 + SPOUSE_GAP }});
      }} else {{
        seen.add(pid);
        units.push({{ members: [pid], width: CARD_W }});
      }}
    }});

    units.forEach(u => {{
      const parXs = [];
      u.members.forEach(mid => {{
        REL_BY_ID[mid].parents.forEach(parId => {{
          if (placedMap.has(parId)) parXs.push(placedMap.get(parId).cx);
        }});
      }});
      u.desired = parXs.length ? parXs.reduce((a, b) => a + b, 0) / parXs.length : null;
    }});
    units.sort((a, b) => {{
      if (a.desired !== null && b.desired !== null) return a.desired - b.desired;
      if (a.desired !== null) return -1;
      if (b.desired !== null) return 1;
      return 0;
    }});
    packRow(units, u => u.desired);
    units.forEach(u => {{
      u.members.forEach((mid, idx) => {{
        const x = u.x + idx * (CARD_W + SPOUSE_GAP);
        const y = g * ROW_STEP;
        placedMap.set(mid, {{ id: mid, x, y, cx: x + CARD_W / 2, cy: y + CARD_H / 2, gen: g }});
      }});
    }});
    rowUnits.push(units);
  }}

  // Bottom-up barycenter pass so ancestor couples sit directly above their children without line crossings
  for (let g = maxGen - 1; g >= 0; g--) {{
    const units = rowUnits[g];
    if (!units || units.length < 2) continue;
    units.forEach(u => {{
      const kidXs = [];
      u.members.forEach(mid => {{
        REL_BY_ID[mid].children.forEach(cid => {{
          if (placedMap.has(cid)) kidXs.push(placedMap.get(cid).cx);
        }});
      }});
      u.bary = kidXs.length ? kidXs.reduce((a, b) => a + b, 0) / kidXs.length : u.x + u.width / 2;
    }});
    units.sort((a, b) => a.bary - b.bary);
    packRow(units, u => u.bary);
    units.forEach(u => {{
      u.members.forEach((midId, idx) => {{
        const pos = placedMap.get(midId);
        pos.x = u.x + idx * (CARD_W + SPOUSE_GAP);
        pos.cx = pos.x + CARD_W / 2;
      }});
    }});
  }}

  // Normalize coordinates in-place into positive canvas space
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const pos of placedMap.values()) {{
    minX = Math.min(minX, pos.x);
    maxX = Math.max(maxX, pos.x + CARD_W);
    minY = Math.min(minY, pos.y);
    maxY = Math.max(maxY, pos.y + CARD_H);
  }}
  const shiftX = -minX + PAD_X;
  const shiftY = -minY + PAD_Y;
  worldW = (maxX - minX) + PAD_X * 2;
  worldH = (maxY - minY) + PAD_Y * 2;
  for (const pos of placedMap.values()) {{
    pos.x += shiftX;
    pos.y += shiftY;
    pos.cx = pos.x + CARD_W / 2;
    pos.cy = pos.y + CARD_H / 2;
  }}

  treeWorld.style.width = `${{worldW}}px`;
  treeWorld.style.height = `${{worldH}}px`;
  treeEdges.setAttribute("width", String(worldW));
  treeEdges.setAttribute("height", String(worldH));

  for (let g = 0; g <= maxGen; g++) {{
    const ids = byGen[g];
    if (!ids.length) continue;
    const yrs = ids.map(id => PEOPLE_BY_ID[id].birth_year).filter(Boolean);
    const span = yrs.length ? ` · ${{Math.min(...yrs)}}-${{Math.max(...yrs)}}` : "";
    const band = el("div", "gen-band");
    band.style.top = `${{g * ROW_STEP + shiftY - 22}}px`;
    band.appendChild(el("span", "gen-band-label", `${{UI_STRINGS.genLabel}} ${{g + 1}}${{span}}`));
    treeBands.appendChild(band);
  }}

  function registerEdge(edgeNode, nodeIds) {{
    nodeIds.forEach(nid => {{
      if (!edgesByPersonId.has(nid)) edgesByPersonId.set(nid, []);
      edgesByPersonId.get(nid).push(edgeNode);
    }});
  }}

  DATA.families.forEach(fam => {{
    const h = fam.husb && placedMap.has(fam.husb) ? placedMap.get(fam.husb) : null;
    const w = fam.wife && placedMap.has(fam.wife) ? placedMap.get(fam.wife) : null;
    let anchorX, anchorY;
    if (h && w) {{
      const left = h.x < w.x ? h : w;
      const right = h.x < w.x ? w : h;
      const y = (left.cy + right.cy) / 2;
      const spPath = svgEl("path", {{
        class: "edge-path spouse-link",
        d: `M ${{(left.x + CARD_W).toFixed(1)}} ${{y.toFixed(1)}} L ${{right.x.toFixed(1)}} ${{y.toFixed(1)}}`,
      }});
      treeEdges.appendChild(spPath);
      registerEdge(spPath, [h.id, w.id]);
      anchorX = (left.x + CARD_W + right.x) / 2;
      anchorY = y;
      if (fam.marriage_year) {{
        treeEdges.appendChild(svgEl("text", {{
          class: "marr-pill",
          x: anchorX.toFixed(1),
          y: (y - 6).toFixed(1),
          "text-anchor": "middle",
        }}, `m.${{fam.marriage_year}}`));
      }}
    }} else if (h || w) {{
      const single = h || w;
      anchorX = single.cx;
      anchorY = single.y + CARD_H;
    }} else {{
      return;
    }}

    (fam.children || []).forEach(cid => {{
      const cpos = placedMap.get(cid);
      if (!cpos) return;
      const child = PEOPLE_BY_ID[cid];
      const proved = child && child.sources && child.sources.length >= 2;
      const midY = (anchorY + cpos.y) / 2;
      const path = svgEl("path", {{
        class: `edge-path ${{proved ? "proved" : "single"}}`,
        d: `M ${{anchorX.toFixed(1)}} ${{anchorY.toFixed(1)}} C ${{anchorX.toFixed(1)}} ${{midY.toFixed(1)}}, ${{cpos.cx.toFixed(1)}} ${{midY.toFixed(1)}}, ${{cpos.cx.toFixed(1)}} ${{cpos.y.toFixed(1)}}`,
      }});
      treeEdges.appendChild(path);
      const linked = [cid];
      if (h) linked.push(h.id);
      if (w) linked.push(w.id);
      registerEdge(path, linked);
    }});
  }});

  DATA.people.forEach(p => {{
    const pos = placedMap.get(p.id);
    if (!pos) return;
    let lineageCls = "";
    if (p.living) lineageCls = " lineage-living";
    else if (SHARED_ANCESTORS.has(p.id)) lineageCls = " lineage-collapse";

    const card = el("button", `tree-node${{lineageCls}}`);
    card.type = "button";
    card.dataset.pid = p.id;
    card.style.left = `${{pos.x.toFixed(1)}}px`;
    card.style.top = `${{pos.y.toFixed(1)}}px`;

    if (p.media && p.media.length) {{
      const img = document.createElement("img");
      img.className = "node-avatar";
      img.src = preferredMediaSrc(p.media[0].src);
      img.alt = p.name;
      card.appendChild(img);
    }} else {{
      card.appendChild(el("div", "node-monogram", monogramOf(p)));
    }}

    const body = el("div", "node-body");
    body.appendChild(el("div", "node-name", p.name));
    const years = p.living ? UI_STRINGS.livingRedacted : `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`;
    body.appendChild(el("div", "node-dates", years));
    const placeTxt = shortPlace(p.birth_place || p.death_place);
    if (placeTxt) body.appendChild(el("div", "node-place", placeTxt));

    const badges = el("div", "node-badges");
    if (SHARED_ANCESTORS.has(p.id)) badges.appendChild(el("span", "mini-badge collapse", UI_STRINGS.sharedShort));
    if (TIMELINE_PEOPLE.has(p.id)) badges.appendChild(el("span", "mini-badge vet", UI_STRINGS.militaryShort));
    if (p.media && p.media.length && restorationBadgeText(p.media[0].src)) {{
      badges.appendChild(el("span", "mini-badge restored", restorationBadgeText(p.media[0].src)));
    }}
    if (!p.living && p.sources && p.sources.length) {{
      badges.appendChild(el("span", "mini-badge", `${{p.sources.length}} ${{UI_STRINGS.srcShort}}`));
    }}
    if (badges.childElementCount) body.appendChild(badges);

    card.appendChild(body);
    card.addEventListener("click", () => selectPerson(p.id, false));
    nodeElById.set(p.id, card);
    treeNodes.appendChild(card);
  }});
}}

function renderDossier(pid) {{
  const panel = document.getElementById("dossier-panel");
  panel.textContent = "";
  const p = PEOPLE_BY_ID[pid];
  if (!p) {{
    panel.appendChild(el("p", "muted", UI_STRINGS.clickPersonHint));
    return;
  }}

  const head = el("div", "dossier-head");
  if (p.media && p.media.length) {{
    const img = document.createElement("img");
    img.className = "dossier-portrait";
    img.src = preferredMediaSrc(p.media[0].src);
    img.alt = p.name;
    bindPhoto(img, p.media[0].src, p.media[0].title || p.name);
    head.appendChild(img);
  }} else {{
    head.appendChild(el("div", "dossier-monogram", monogramOf(p)));
  }}
  const meta = el("div");
  meta.appendChild(el("h2", "dossier-title", p.name));
  const years = p.living ? UI_STRINGS.livingRedacted : `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`;
  meta.appendChild(el("div", "muted", years));
  const places = [p.birth_place, p.death_place].filter(Boolean);
  const uniqPlaces = places.length === 2 && places[0] === places[1] ? [places[0]] : places;
  if (uniqPlaces.length) meta.appendChild(el("div", "muted", uniqPlaces.join(" \u2192 ")));
  if (SHARED_ANCESTORS.has(p.id)) {{
    const tag = el("span", "mini-badge collapse", UI_STRINGS.sharedAncestorTag);
    tag.style.display = "inline-block";
    tag.style.marginTop = "6px";
    meta.appendChild(tag);
  }}
  head.appendChild(meta);
  panel.appendChild(head);

  const rel = REL_BY_ID[p.id];
  const parentProofClass = (p.sources && p.sources.length >= 2) ? "proof-solid" : "proof-dashed";
  [
    [UI_STRINGS.parents, rel.parents, parentProofClass],
    [UI_STRINGS.spouses, rel.spouses, ""],
    [UI_STRINGS.children, rel.children, ""],
  ].forEach(([label, ids, proofCls]) => {{
    if (!ids.length) return;
    const sec = el("div", "dossier-section");
    sec.appendChild(el("h3", "", label));
    const chips = el("div", "rel-chips");
    ids.forEach(id => chips.appendChild(relButton(id, proofCls)));
    sec.appendChild(chips);
    panel.appendChild(sec);
  }});

  if (p.media && p.media.length) {{
    const sec = el("div", "dossier-section");
    sec.appendChild(el("h3", "", UI_STRINGS.portraitsMedia));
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
    sec.appendChild(gallery);
    panel.appendChild(sec);
  }}

  const appendDossierList = (heading, items) => {{
    if (!items || !items.length) return;
    const sec = el("div", "dossier-section");
    sec.appendChild(el("h3", "", `${{heading}} (${{items.length}})`));
    const list = el("ul", "dossier-sources");
    items.forEach(item => list.appendChild(el("li", "", item)));
    sec.appendChild(list);
    panel.appendChild(sec);
  }};
  appendDossierList(UI_STRINGS.sourcesHeading, p.sources);
  appendDossierList(UI_STRINGS.notesHeading, p.notes);
}}

function selectPerson(pid, centerOnNode = false) {{
  const prevId = FOCUSED_ID;
  FOCUSED_ID = pid;
  if (prevId && nodeElById.has(prevId)) nodeElById.get(prevId).classList.remove("selected");
  if (nodeElById.has(pid)) nodeElById.get(pid).classList.add("selected");
  activeEdgeEls.forEach(e => e.classList.remove("edge-active"));
  activeEdgeEls = edgesByPersonId.get(pid) || [];
  activeEdgeEls.forEach(e => e.classList.add("edge-active"));
  treeEdges.classList.toggle("has-selection", Boolean(pid));
  if (prevId) document.getElementById("person-" + prevId)?.classList.remove("highlight");
  document.getElementById("person-" + pid)?.classList.add("highlight");
  renderDossier(pid);
  if (centerOnNode && placedMap.has(pid)) {{
    const pos = placedMap.get(pid);
    const rect = treeViewport.getBoundingClientRect();
    if (rect.width && rect.height) {{
      treeTx = rect.width / 2 - pos.cx * treeScale;
      treeTy = rect.height / 2 - pos.cy * treeScale;
      applyTreeTransform();
    }}
  }}
}}

function zoomBy(factor, pivotX, pivotY) {{
  const rect = treeViewport.getBoundingClientRect();
  const cx = pivotX !== undefined ? pivotX : rect.width / 2;
  const cy = pivotY !== undefined ? pivotY : rect.height / 2;
  const nextScale = Math.max(0.3, Math.min(2.2, treeScale * factor));
  treeTx = cx - (cx - treeTx) * (nextScale / treeScale);
  treeTy = cy - (cy - treeTy) * (nextScale / treeScale);
  treeScale = nextScale;
  applyTreeTransform();
}}

// Pan & zoom controls on the tree canvas
let dragState = null;
treeViewport.addEventListener("pointerdown", e => {{
  if (e.target.closest(".tree-node, .canvas-float-controls, .tree-legend")) return;
  dragState = {{ x: e.clientX, y: e.clientY, tx: treeTx, ty: treeTy }};
  treeViewport.classList.add("dragging");
  treeViewport.setPointerCapture(e.pointerId);
}});
treeViewport.addEventListener("pointermove", e => {{
  if (!dragState) return;
  treeTx = dragState.tx + (e.clientX - dragState.x);
  treeTy = dragState.ty + (e.clientY - dragState.y);
  applyTreeTransform();
}});
const endDrag = () => {{
  dragState = null;
  treeViewport.classList.remove("dragging");
}};
treeViewport.addEventListener("pointerup", endDrag);
treeViewport.addEventListener("pointercancel", endDrag);
treeViewport.addEventListener("wheel", e => {{
  e.preventDefault();
  const rect = treeViewport.getBoundingClientRect();
  zoomBy(e.deltaY < 0 ? 1.12 : 0.89, e.clientX - rect.left, e.clientY - rect.top);
}}, {{ passive: false }});
treeViewport.addEventListener("keydown", e => {{
  if (e.target !== treeViewport) return;
  const step = 64;
  if (e.key === "ArrowLeft") {{ treeTx += step; }}
  else if (e.key === "ArrowRight") {{ treeTx -= step; }}
  else if (e.key === "ArrowUp") {{ treeTy += step; }}
  else if (e.key === "ArrowDown") {{ treeTy -= step; }}
  else if (e.key === "+" || e.key === "=") {{ zoomBy(1.2); e.preventDefault(); return; }}
  else if (e.key === "-") {{ zoomBy(0.83); e.preventDefault(); return; }}
  else if (e.key === "0") {{ fitTreeToViewport(); e.preventDefault(); return; }}
  else {{ return; }}
  e.preventDefault();
  applyTreeTransform();
}});

document.getElementById("zoom-in").addEventListener("click", () => zoomBy(1.2));
document.getElementById("zoom-out").addEventListener("click", () => zoomBy(0.83));
document.getElementById("zoom-fit").addEventListener("click", fitTreeToViewport);
window.addEventListener("resize", fitTreeToViewport);

function activateTab(tabName, {{ fit = true }} = {{}}) {{
  document.querySelectorAll("nav button").forEach(b => {{
    const isAct = b.dataset.tab === tabName;
    b.classList.toggle("active", isAct);
    b.setAttribute("aria-selected", isAct ? "true" : "false");
  }});
  document.querySelectorAll("section.panel").forEach(p => p.classList.toggle("active", p.id === "panel-" + tabName));
  if (tabName === "tree" && fit) requestAnimationFrame(fitTreeToViewport);
  if (tabName === "map") ensurePlaceMapRendered();
}}

document.querySelectorAll("nav button").forEach(btn => {{
  btn.addEventListener("click", () => activateTab(btn.dataset.tab, {{ fit: true }}));
}});

function focusPerson(pid) {{
  const treePanel = document.getElementById("panel-tree");
  const wasHidden = treePanel && !treePanel.classList.contains("active");
  if (wasHidden) activateTab("tree", {{ fit: false }});
  selectPerson(pid, true);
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
    if (idx > 0) row.appendChild(document.createTextNode(" "));
    row.appendChild(relButton(id, proofClass));
  }});
  parentEl.appendChild(row);
}}

function renderPeople(filterText = "") {{
  const q = filterText.trim().toLowerCase();
  const root = document.getElementById("people-list");
  root.textContent = "";
  DATA.people
    .filter(
      p => !q
        || p.name.toLowerCase().includes(q)
        || (p.birth_place || "").toLowerCase().includes(q)
        || (p.death_place || "").toLowerCase().includes(q)
    )
    .forEach(p => {{
      const card = el("div", p.id === FOCUSED_ID ? "card highlight" : "card");
      card.id = "person-" + p.id;
      const head = el("div", "card-head");
      if (p.media && p.media.length) {{
        const avatar = document.createElement("img");
        avatar.className = "avatar";
        avatar.src = preferredMediaSrc(p.media[0].src);
        avatar.alt = p.name;
        bindPhoto(avatar, p.media[0].src, p.media[0].title || p.name);
        head.appendChild(avatar);
      }}
      const titleRow = el("div");
      titleRow.appendChild(personNameButton(p.id, p.name));
      const years = p.living ? UI_STRINGS.living : `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`;
      titleRow.appendChild(el("span", "badge", years));
      head.appendChild(titleRow);
      card.appendChild(head);

      const places = [p.birth_place, p.death_place].filter(Boolean).join(" \u2192 ");
      if (places) card.appendChild(el("div", "muted", places));

      const rel = REL_BY_ID[p.id];
      const parentProofClass = (p.sources && p.sources.length >= 2) ? "proof-solid" : "proof-dashed";
      appendRelRow(card, UI_STRINGS.parents, rel.parents, parentProofClass);
      appendRelRow(card, UI_STRINGS.spouses, rel.spouses);
      appendRelRow(card, UI_STRINGS.children, rel.children);

      if (p.sources && p.sources.length) {{
        card.appendChild(el("div", "muted", UI_STRINGS.sourcesPrefix + p.sources.join("; ")));
      }}
      root.appendChild(card);
    }});
}}
document.getElementById("search-box").addEventListener("input", e => renderPeople(e.target.value));

function renderPhotoGallery(filterText = "") {{
  const q = filterText.trim().toLowerCase();
  const grid = document.getElementById("photo-gallery-grid");
  grid.textContent = "";
  const withPhotos = DATA.people.filter(
    p => !p.living && p.media && p.media.length && (!q || p.name.toLowerCase().includes(q))
  );
  if (!withPhotos.length) {{
    grid.appendChild(el("p", "muted", UI_STRINGS.noPortraits));
    return;
  }}
  withPhotos.forEach(p => {{
    const card = el("div", "photo-card");
    const img = document.createElement("img");
    img.src = preferredMediaSrc(p.media[0].src);
    img.alt = p.name;
    bindPhoto(img, p.media[0].src, p.media[0].title || p.name);
    card.appendChild(img);
    const body = el("div", "photo-card-body");
    body.appendChild(personNameButton(p.id, p.name));
    body.appendChild(el("div", "muted", `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`));
    const btext = restorationBadgeText(p.media[0].src);
    if (btext) body.appendChild(el("span", "mini-badge restored", btext));
    card.appendChild(body);
    grid.appendChild(card);
  }});
}}
document.getElementById("gallery-search").addEventListener("input", e => renderPhotoGallery(e.target.value));

// Place Map with canonical Python viewport bounds, Natural Earth coastlines, and lazy rendering
const mapSvg = document.getElementById("place-map");
const placeList = document.getElementById("place-list");
const mapMarkerByName = new Map();
const placeRowByName = new Map();
let activePlaceName = null;
let placeMapRendered = false;

function selectPlace(name) {{
  if (activePlaceName && placeRowByName.has(activePlaceName)) {{
    placeRowByName.get(activePlaceName).classList.remove("active");
  }}
  if (activePlaceName && mapMarkerByName.has(activePlaceName)) {{
    mapMarkerByName.get(activePlaceName).setAttribute("stroke-width", "1.8");
  }}
  activePlaceName = name;
  if (placeRowByName.has(name)) {{
    const row = placeRowByName.get(name);
    row.classList.add("active");
    row.scrollIntoView({{ block: "nearest", behavior: "smooth" }});
  }}
  if (mapMarkerByName.has(name)) {{
    mapMarkerByName.get(name).setAttribute("stroke-width", "3.4");
  }}
}}

function formatCoord(lat, lon) {{
  const ns = lat >= 0 ? "N" : "S";
  const ew = lon >= 0 ? "E" : "W";
  return `${{Math.abs(lat).toFixed(2)}}\u00b0${{ns}}, ${{Math.abs(lon).toFixed(2)}}\u00b0${{ew}}`;
}}

function formatDegTick(val, posSuffix, negSuffix) {{
  if (Math.abs(val) < 1e-6) return "0\u00b0";
  const mag = Number.isInteger(val) ? Math.abs(val) : Math.abs(val).toFixed(1);
  return `${{mag}}\u00b0${{val > 0 ? posSuffix : negSuffix}}`;
}}

function ensurePlaceMapRendered() {{
  if (placeMapRendered) return;
  placeMapRendered = true;
  const geocoded = DATA.places.filter(p => typeof p.lat === "number" && typeof p.lon === "number");
  if (geocoded.length) {{
    const W = 760, H = 520, PAD_L = 56, PAD_R = 20, PAD_T = 22, PAD_B = 42;
    const plotW = W - PAD_L - PAD_R, plotH = H - PAD_T - PAD_B;
    let minLon, minLat, maxLon, maxLat;
    if (Array.isArray(DATA.map_bounds) && DATA.map_bounds.length === 4) {{
      [minLon, minLat, maxLon, maxLat] = DATA.map_bounds;
    }} else {{
      const lats = geocoded.map(p => p.lat), lons = geocoded.map(p => p.lon);
      minLat = Math.min(...lats) - 1.4; maxLat = Math.max(...lats) + 1.4;
      minLon = Math.min(...lons) - 2.0; maxLon = Math.max(...lons) + 2.0;
    }}
    const lonSpan = Math.max(0.01, maxLon - minLon);
    const latSpan = Math.max(0.01, maxLat - minLat);
    const projX = lon => PAD_L + ((lon - minLon) / lonSpan) * plotW;
    const projY = lat => PAD_T + plotH - ((lat - minLat) / latSpan) * plotH;

    const defs = svgEl("defs");
    const cp = svgEl("clipPath", {{ id: "map-clip" }});
    cp.appendChild(svgEl("rect", {{ x: PAD_L, y: PAD_T, width: plotW, height: plotH, rx: "4" }}));
    defs.appendChild(cp);
    mapSvg.appendChild(defs);

    const mapLayer = svgEl("g", {{ "clip-path": "url(#map-clip)" }});
    mapSvg.appendChild(mapLayer);

    // Combine all Natural Earth 50m land rings into one SVG <path>
    const countryBest = new Map();
    const landParts = [];
    (DATA.map_polygons || []).forEach(poly => {{
      const pts = poly.p || [];
      if (pts.length < 3) return;
      let sx = 0, sy = 0;
      const segs = new Array(pts.length);
      for (let i = 0; i < pts.length; i++) {{
        const px = projX(pts[i][0]), py = projY(pts[i][1]);
        sx += px; sy += py;
        segs[i] = (i === 0 ? "M" : "L") + px.toFixed(1) + " " + py.toFixed(1);
      }}
      landParts.push(segs.join("") + "Z");
      const cname = poly.n || "";
      const area = poly.a || 0;
      if (cname && (!countryBest.has(cname) || area > countryBest.get(cname).area)) {{
        countryBest.set(cname, {{ area, cx: sx / pts.length, cy: sy / pts.length }});
      }}
    }});
    if (landParts.length) {{
      mapLayer.appendChild(svgEl("path", {{
        d: landParts.join(""), fill: "var(--map-land)", stroke: "var(--map-land-stroke)",
        "stroke-width": "1.1", "stroke-linejoin": "round",
      }}));
    }}

    // Round-degree graticule lines inside plot + coordinate ticks outside
    const niceStep = span => (span <= 3 ? 0.5 : span <= 7 ? 1 : span <= 16 ? 2 : span <= 35 ? 5 : 10);
    const lonStep = niceStep(lonSpan);
    for (let lonVal = Math.ceil(minLon / lonStep) * lonStep; lonVal <= maxLon; lonVal += lonStep) {{
      const gx = projX(lonVal);
      if (gx < PAD_L + 12 || gx > W - PAD_R - 12) continue;
      mapLayer.appendChild(svgEl("line", {{ x1: gx.toFixed(1), y1: PAD_T, x2: gx.toFixed(1), y2: H - PAD_B, stroke: "var(--map-grid)" }}));
      mapSvg.appendChild(svgEl("text", {{
        x: gx.toFixed(1), y: (H - PAD_B + 16).toFixed(1), "text-anchor": "middle",
        "font-size": "10", fill: "var(--ink-3)",
      }}, formatDegTick(lonVal, "E", "W")));
    }}
    const latStep = niceStep(latSpan);
    for (let latVal = Math.ceil(minLat / latStep) * latStep; latVal <= maxLat; latVal += latStep) {{
      const gy = projY(latVal);
      if (gy < PAD_T + 10 || gy > H - PAD_B - 10) continue;
      mapLayer.appendChild(svgEl("line", {{ x1: PAD_L, y1: gy.toFixed(1), x2: W - PAD_R, y2: gy.toFixed(1), stroke: "var(--map-grid)" }}));
      mapSvg.appendChild(svgEl("text", {{
        x: (PAD_L - 8).toFixed(1), y: (gy + 3.5).toFixed(1), "text-anchor": "end",
        "font-size": "10", fill: "var(--ink-3)",
      }}, formatDegTick(latVal, "N", "S")));
    }}

    const placeCoord = new Map();
    geocoded.forEach(p => {{
      const tx = projX(p.lon), ty = projY(p.lat);
      placeCoord.set(p.name, {{ x: tx, y: ty, trueX: tx, trueY: ty, r: 6.5 + Math.min(10.5, p.count * 1.45) }});
    }});

    // Deterministic pairwise marker separation with early exit and squared-distance pre-check
    const clampPt = pt => {{
      pt.x = Math.max(PAD_L + pt.r + 3, Math.min(W - PAD_R - pt.r - 3, pt.x));
      pt.y = Math.max(PAD_T + pt.r + 3, Math.min(H - PAD_B - pt.r - 3, pt.y));
    }};
    const coordList = [...placeCoord.values()];
    for (let iter = 0; iter < 18; iter++) {{
      let moved = false;
      for (let i = 0; i < coordList.length; i++) {{
        const a = coordList[i];
        for (let j = i + 1; j < coordList.length; j++) {{
          const b = coordList[j];
          let dx = b.x - a.x, dy = b.y - a.y;
          const minDist = a.r + b.r + 3.5;
          const distSq = dx * dx + dy * dy;
          if (distSq >= minDist * minDist) continue;
          let dist = Math.sqrt(distSq);
          if (dist < 0.01) {{ dx = 1; dy = 0.3; dist = Math.hypot(dx, dy); }}
          const push = (minDist - dist) * 0.52;
          const ux = dx / dist, uy = dy / dist;
          a.x -= ux * push; a.y -= uy * push; clampPt(a);
          b.x += ux * push; b.y += uy * push; clampPt(b);
          moved = true;
        }}
      }}
      if (!moved) break;
    }}

    // Connections between recorded places (birth -> death and parent birth -> child birth)
    const routeKeys = new Set();
    const drawRoute = (fromPl, toPl) => {{
      if (!fromPl || !toPl || fromPl === toPl) return;
      if (!placeCoord.has(fromPl) || !placeCoord.has(toPl)) return;
      const key = fromPl < toPl ? `${{fromPl}}|${{toPl}}` : `${{toPl}}|${{fromPl}}`;
      if (routeKeys.has(key)) return;
      routeKeys.add(key);
      const a = placeCoord.get(fromPl), b = placeCoord.get(toPl);
      const dist = Math.hypot(b.x - a.x, b.y - a.y);
      if (dist < 22) return;
      const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
      const nx = -(b.y - a.y) / dist, ny = (b.x - a.x) / dist;
      const lift = Math.min(34, dist * 0.16);
      const d = `M ${{a.x.toFixed(1)}} ${{a.y.toFixed(1)}} Q ${{(mx + nx * lift).toFixed(1)}} ${{(my + ny * lift).toFixed(1)}} ${{b.x.toFixed(1)}} ${{b.y.toFixed(1)}}`;
      mapLayer.appendChild(svgEl("path", {{
        d, fill: "none", stroke: "var(--accent)", "stroke-width": "1.4",
        "stroke-dasharray": "4 4", opacity: "0.48",
      }}));
    }};
    DATA.people.forEach(person => {{
      if (person.living) return;
      drawRoute(person.birth_place, person.death_place);
      (REL_BY_ID[person.id]?.parents || []).forEach(parId => {{
        const par = PEOPLE_BY_ID[parId];
        if (par && !par.living) drawRoute(par.birth_place, person.birth_place);
      }});
    }});

    const placedBoxes = [];
    const overlaps = box => placedBoxes.some(b => !(box.x2 < b.x1 || box.x1 > b.x2 || box.y2 < b.y1 || box.y1 > b.y2));
    const sortedPlaces = [...geocoded].sort((a, b) => b.count - a.count);
    sortedPlaces.forEach(p => {{
      const {{ x, y, r }} = placeCoord.get(p.name);
      placedBoxes.push({{ x1: x - r - 2.5, y1: y - r - 2.5, x2: x + r + 2.5, y2: y + r + 2.5 }});
    }});

    sortedPlaces.forEach(p => {{
      const {{ x, y, trueX, trueY, r }} = placeCoord.get(p.name);
      if (Math.hypot(x - trueX, y - trueY) > 4) {{
        mapLayer.appendChild(svgEl("line", {{
          x1: trueX.toFixed(1), y1: trueY.toFixed(1), x2: x.toFixed(1), y2: y.toFixed(1),
          stroke: "var(--ink-3)", "stroke-width": "0.9", opacity: "0.55",
        }}));
      }}
      const g = svgEl("g", {{
        style: "cursor:pointer",
        tabindex: "0",
        role: "button",
        "aria-label": `${{p.name}} (${{UI_STRINGS.eventsCount(p.count)}})`,
      }});
      g.appendChild(svgEl("circle", {{
        cx: x.toFixed(1), cy: y.toFixed(1), r: (r + 5).toFixed(1),
        fill: "var(--accent)", opacity: "0.18",
      }}));
      const dot = svgEl("circle", {{
        cx: x.toFixed(1), cy: y.toFixed(1), r: r.toFixed(1),
        fill: "var(--accent)", stroke: "var(--surface)", "stroke-width": "1.8",
      }});
      g.appendChild(dot);
      if (p.count >= 2) {{
        g.appendChild(svgEl("text", {{
          x: x.toFixed(1), y: (y + 3.6).toFixed(1), "text-anchor": "middle",
          "font-size": "10", "font-weight": "700", fill: "var(--accent-on)",
        }}, String(p.count)));
      }}
      g.addEventListener("click", () => selectPlace(p.name));
      g.addEventListener("keydown", e => {{
        if (e.key === "Enter" || e.key === " ") {{ e.preventDefault(); selectPlace(p.name); }}
      }});
      mapLayer.appendChild(g);
      mapMarkerByName.set(p.name, dot);

      const shortLbl = p.name.split(",")[0];
      const estW = shortLbl.length * 6.8 + 4;
      const candidates = [
        [r + 8, 4], [-estW - r - 8, 4],
        [-estW / 2, -r - 8], [-estW / 2, r + 17],
        [r + 12, -r - 6], [-estW - r - 12, -r - 6],
        [r + 12, r + 15], [-estW - r - 12, r + 15],
        [r + 24, -22], [-estW - r - 24, -22],
        [r + 24, 26], [-estW - r - 24, 26],
        [-estW / 2, -r - 26], [-estW / 2, r + 34],
      ];
      let chosen = null;
      for (const [dx, dy] of candidates) {{
        const lx = x + dx, ly = y + dy;
        const box = {{ x1: lx - 3, y1: ly - 12, x2: lx + estW + 3, y2: ly + 4 }};
        if (box.x1 < PAD_L + 4 || box.x2 > W - PAD_R - 4 || box.y1 < PAD_T + 4 || box.y2 > H - PAD_B - 4) continue;
        if (!overlaps(box)) {{ chosen = {{ lx, ly, box }}; break; }}
      }}
      if (chosen) {{
        placedBoxes.push(chosen.box);
        const anchorX = chosen.lx > x ? chosen.lx - 3 : (chosen.lx + estW < x ? chosen.lx + estW + 1 : chosen.lx + estW / 2);
        const anchorY = chosen.ly - 4;
        if (Math.hypot(anchorX - x, anchorY - y) > r + 14) {{
          mapLayer.appendChild(svgEl("line", {{
            x1: x.toFixed(1), y1: y.toFixed(1), x2: anchorX.toFixed(1), y2: anchorY.toFixed(1),
            stroke: "var(--ink-3)", "stroke-width": "0.9", opacity: "0.65",
          }}));
        }}
        mapLayer.appendChild(svgEl("text", {{
          x: chosen.lx.toFixed(1), y: chosen.ly.toFixed(1),
          "font-size": "11.5", "font-weight": "650", fill: "var(--ink)",
          style: "cursor:pointer; paint-order:stroke; stroke:var(--map-land); stroke-width:3.2px; stroke-linejoin:round;",
        }}, shortLbl)).addEventListener("click", () => selectPlace(p.name));
      }}
    }});

    [...countryBest.entries()].sort((a, b) => b[1].area - a[1].area).forEach(([cname, info]) => {{
      if (info.area < 0.8) return;
      if (info.cx <= PAD_L + 44 || info.cx >= W - PAD_R - 44 || info.cy <= PAD_T + 24 || info.cy >= H - PAD_B - 24) return;
      const estW = cname.length * 7.6;
      const box = {{ x1: info.cx - estW / 2 - 6, y1: info.cy - 12, x2: info.cx + estW / 2 + 6, y2: info.cy + 6 }};
      if (overlaps(box)) return;
      placedBoxes.push(box);
      mapLayer.appendChild(svgEl("text", {{
        x: info.cx.toFixed(1), y: info.cy.toFixed(1), "text-anchor": "middle",
        "font-size": "11", "font-weight": "600", "letter-spacing": "0.08em",
        fill: "var(--map-country-label)",
      }}, cname.toUpperCase()));
    }});

    mapSvg.appendChild(svgEl("rect", {{
      x: PAD_L, y: PAD_T, width: plotW, height: plotH, rx: "4",
      fill: "none", stroke: "var(--line)", "stroke-width": "1",
    }}));
  }} else {{
    mapSvg.style.display = "none";
    const mapLegend = document.getElementById("map-legend");
    if (mapLegend) mapLegend.style.display = "none";
    const stage = document.getElementById("map-stage");
    if (stage) stage.appendChild(el("p", "map-empty", UI_STRINGS.noPlaces));
  }}

  const residentsByPlace = new Map();
  DATA.people.forEach(person => {{
    if (person.living) return;
    [person.birth_place, person.death_place].forEach(pl => {{
      if (!pl) return;
      if (!residentsByPlace.has(pl)) residentsByPlace.set(pl, []);
      const list = residentsByPlace.get(pl);
      if (!list.includes(person)) list.push(person);
    }});
  }});
  if (!DATA.places.length) {{
    placeList.appendChild(el("p", "muted", UI_STRINGS.noPlaces));
  }}
  [...DATA.places].sort((a, b) => (b.count - a.count) || a.name.localeCompare(b.name)).forEach(p => {{
    const item = el("div", "place-item");
    item.tabIndex = 0;
    const head = el("div", "place-item-head");
    head.appendChild(el("span", "place-item-name", p.name));
    head.appendChild(el("span", "badge", UI_STRINGS.eventsCount(p.count)));
    item.appendChild(head);
    if (typeof p.lat === "number" && typeof p.lon === "number") {{
      item.appendChild(el("div", "place-coords", formatCoord(p.lat, p.lon)));
    }}
    const residents = residentsByPlace.get(p.name) || [];
    if (residents.length) {{
      const chips = el("div", "resident-chips");
      residents.slice(0, 6).forEach(person => {{
        const chip = el("button", "resident-chip");
        chip.type = "button";
        if (person.media && person.media.length) {{
          const img = document.createElement("img");
          img.src = preferredMediaSrc(person.media[0].src);
          img.alt = person.name;
          chip.appendChild(img);
        }} else {{
          chip.appendChild(el("span", "chip-mono", monogramOf(person)));
        }}
        chip.appendChild(document.createTextNode(person.name));
        chip.addEventListener("click", e => {{ e.stopPropagation(); focusPerson(person.id); }});
        chips.appendChild(chip);
      }});
      if (residents.length > 6) {{
        chips.appendChild(el("span", "badge", `+${{residents.length - 6}} ${{UI_STRINGS.moreSuffix}}`));
      }}
      item.appendChild(chips);
    }}
    item.addEventListener("click", () => selectPlace(p.name));
    item.addEventListener("keydown", e => {{
      if (e.target !== item) return;
      if (e.key === "Enter" || e.key === " ") {{ e.preventDefault(); selectPlace(p.name); }}
    }});
    placeList.appendChild(item);
    placeRowByName.set(p.name, item);
  }});
}}

const tl = document.getElementById("timeline-list");
if (!DATA.timeline.length) {{
  tl.appendChild(el("p", "muted", UI_STRINGS.noTimeline));
}} else {{
  DATA.timeline.forEach(item => {{
    const card = el("div", "card");
    card.appendChild(el("span", "badge", item.date || item.year || UI_STRINGS.undated));
    card.appendChild(document.createTextNode(" "));
    card.appendChild(personNameButton(item.person_id, item.person_name));
    card.appendChild(document.createTextNode(` (${{item.category}})`));
    card.appendChild(el("div", "muted", `${{item.place || ""}} ${{item.detail || ""}}`.trim()));
    tl.appendChild(card);
  }});
}}

const up = document.getElementById("updates-list");
if (!DATA.updates.length) {{
  up.appendChild(el("p", "muted", UI_STRINGS.noUpdates));
}} else {{
  DATA.updates.forEach(u => {{
    const card = el("div", "card");
    if (u.media_src) {{
      const img = document.createElement("img");
      img.className = "avatar-sm";
      img.src = preferredMediaSrc(u.media_src);
      img.alt = u.title || "Update";
      bindPhoto(img, u.media_src, u.title || "Update");
      card.appendChild(img);
    }}
    if (u.date) card.appendChild(el("span", "badge", u.date));
    card.appendChild(document.createTextNode(" "));
    card.appendChild(el("strong", "", u.title || "Update"));
    card.appendChild(el("div", "muted", u.summary || ""));
    up.appendChild(card);
  }});
}}

// Initialize visual tree, default focal person (richest non-living person with portrait), and views
layoutAndRenderTree();
renderPeople();
renderPhotoGallery();
let defaultFocus = null;
let bestScore = -1;
for (const p of DATA.people) {{
  const sc = (!p.living ? 10 : 0) + ((p.media && p.media.length) ? 5 : 0) + (p.fams.length + p.famc.length) * 2 + (p.sources ? p.sources.length : 0);
  if (sc > bestScore) {{ bestScore = sc; defaultFocus = p; }}
}}
if (defaultFocus) selectPerson(defaultFocus.id, false);
requestAnimationFrame(fitTreeToViewport);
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
        if args.include_living and args.edition.casefold() != "private":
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

        atomic_write_bytes(args.out, html_text.encode("utf-8"))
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
