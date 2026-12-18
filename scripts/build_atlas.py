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
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import configure_utf8_stdio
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
    from scripts import configure_utf8_stdio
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


def build_atlas_data(
    doc: GedcomDocument,
    places_coords: dict[str, dict[str, float]] | None = None,
    updates: list[dict[str, Any]] | None = None,
    redact_living: bool = True,
    reference_year: int | None = None,
    edition: str = "shared",
    exclude_ids: set[str] | None = None,
    include_deceased_notes: bool = False,
) -> dict[str, Any]:
    """Extract sanitized JSON payload for the interactive HTML atlas."""
    places_coords = places_coords or {}
    updates = updates or []
    excluded = exclude_ids or set()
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

    living_or_excluded: set[str] = set(excluded)
    for indi in doc.records_by_tag("INDI"):
        xref = indi.xref or ""
        if xref in excluded or (redact_living and is_living(indi, reference_year, doc)):
            living_or_excluded.add(xref)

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
            }
        )

    # Filter updates so living or excluded people never leak through updates_log.json
    safe_updates: list[dict[str, Any]] = []
    for u in updates:
        u_people = set(u.get("people_ids") or [])
        if u_people & living_or_excluded:
            continue
        blob = f"{u.get('title', '')} {u.get('summary', '')}"
        if redaction_pattern is not None and redaction_pattern.search(blob):
            continue
        safe_updates.append(
            {
                "date": str(u.get("date") or ""),
                "kind": str(u.get("kind") or ""),
                "title": str(u.get("title") or "Update"),
                "summary": str(u.get("summary") or ""),
            }
        )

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

    return {
        "edition": edition,
        "privacy_redacted": redact_living,
        "people": people,
        "families": families,
        "places": places_list,
        "timeline": timeline,
        "updates": safe_updates,
    }


def verify_atlas_isolation(html_text: str, forbidden_tokens: list[str]) -> list[str]:
    """Return any forbidden private/living tokens that leaked into rendered atlas HTML (word-boundary aware)."""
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
    return leaks


def render_atlas_html(data: dict[str, Any], title: str = "Family History Atlas") -> str:
    """Render standalone single-file HTML atlas using safe DOM APIs (zero innerHTML with user data)."""
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;">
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
  .muted {{ color: #5c6b7a; font-size: 0.9rem; margin-top: 0.2rem; }}
  .badge {{ display: inline-block; background: #e8eef5; color: #1f3347; border-radius: 4px; padding: 0.1rem 0.45rem; font-size: 0.8rem; margin-left: 0.35rem; }}
  .rel-link {{ background: none; border: none; color: #1d5b96; text-decoration: underline; cursor: pointer; padding: 0 0.25rem 0 0; font: inherit; }}
  svg.map {{ width: 100%; height: 320px; background: #f0f4f8; border: 1px solid #d9e0e7; border-radius: 6px; }}
</style>
</head>
<body>
<header>
  <h1>{safe_title}</h1>
  <p id="summary-line"></p>
</header>
<nav>
  <button class="active" data-tab="tree">Tree &amp; Directory</button>
  <button data-tab="map">Place Map</button>
  <button data-tab="timeline">Military &amp; Repression Timeline</button>
  <button data-tab="updates">Updates Feed</button>
</nav>
<main>
  <section id="panel-tree" class="panel active">
    <input id="search-box" class="search" type="search" placeholder="Filter people by name or place...">
    <div id="people-list"></div>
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
<script id="atlas-data" type="application/json">{payload}</script>
<script>
const DATA = JSON.parse(document.getElementById("atlas-data").textContent);
const PEOPLE_BY_ID = Object.fromEntries(DATA.people.map(p => [p.id, p]));
const FAM_BY_ID = Object.fromEntries(DATA.families.map(f => [f.id, f]));
let FOCUSED_ID = null;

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

function relButton(pid) {{
  const person = PEOPLE_BY_ID[pid];
  const btn = el("button", "rel-link", person ? person.name : pid);
  btn.type = "button";
  btn.addEventListener("click", () => {{
    FOCUSED_ID = pid;
    document.getElementById("search-box").value = "";
    renderPeople("");
    const target = document.getElementById("person-" + pid);
    if (target) target.scrollIntoView({{ behavior: "smooth", block: "center" }});
  }});
  return btn;
}}

function appendRelRow(parentEl, label, ids) {{
  const unique = [...new Set(ids)].filter(id => PEOPLE_BY_ID[id]);
  if (!unique.length) return;
  const row = el("div", "muted");
  row.appendChild(document.createTextNode(label + ": "));
  unique.forEach((id, idx) => {{
    if (idx > 0) row.appendChild(document.createTextNode(", "));
    row.appendChild(relButton(id));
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
      const titleRow = el("div");
      titleRow.appendChild(el("strong", "", p.name));
      const years = p.living ? "Living" : `${{p.birth_year || "?"}} - ${{p.death_year || "?"}}`;
      titleRow.appendChild(el("span", "badge", years));
      card.appendChild(titleRow);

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
      appendRelRow(card, "Parents", parents);
      appendRelRow(card, "Spouses", spouses);
      appendRelRow(card, "Children", children);

      if (p.sources && p.sources.length) {{
        card.appendChild(el("div", "muted", "Sources: " + p.sources.join("; ")));
      }}
      root.appendChild(card);
    }});
}}
document.getElementById("search-box").addEventListener("input", e => renderPeople(e.target.value));
renderPeople();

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
  placeList.appendChild(el("div", "card", `${{p.name}} (${{p.count}} events)`));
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


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gedcom", type=Path, help="Canonical GEDCOM 5.5.1 input file")
    parser.add_argument("--out", type=Path, required=True, help="Output standalone HTML path")
    parser.add_argument("--title", default="Family History Atlas", help="Atlas page title")
    parser.add_argument("--places", type=Path, default=None, help="Optional JSON mapping place names to {lat, lon}")
    parser.add_argument("--updates", type=Path, default=None, help="Optional JSON array of dated update entries")
    parser.add_argument("--edition", default="shared", help="Edition label for isolated builds")
    parser.add_argument("--exclude-id", action="append", default=[], help="Exclude specific @I...@ IDs from this edition")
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
        excluded = set(args.exclude_id)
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
        log.info("Built HTML atlas at %s (%s individuals)", args.out, len(data["people"]))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        log.error("Failed to build HTML atlas: %s", exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
