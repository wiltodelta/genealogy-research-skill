# MCP servers and open-source genealogy ecosystem interoperability

This skill is completely self-contained using zero-dependency Python CLI helpers (`scripts/`), and also integrates smoothly when the user has external genealogy MCP servers, desktop databases, or viewers installed.

## 1. Using external genealogy MCP servers when available

Before falling back to manual web scraping or asking the user to export files, check whether any of these MCP servers are connected in the current session:

- **Gramps / Gramps Web MCP** (`dsblank/gramps-ez-mcp`, `nikkoxgonzales/mcp-grampsweb`): Query and update a live Gramps database or self-hosted Gramps Web instance directly; still export/sync to canonical GEDCOM 5.5.1 or GEDZIP for archival backup.
- **Open Archives MCP** (`coret/openarchieven-mcp-server`): Query Dutch and Belgian historical records, census data, and document transcriptions directly via MCP.
- **WikiTree / Multi-Archive MCP** (`cyanheads/genealogy-mcp-server`): Search WikiTree profiles, Open Archives, and US vital/veteran/burial indexes.
- **Geneanet MCP** (`mgcrea/mcp-genealogy`): Search French/European public trees and indexes on Geneanet and export structured records (always corroborate community tree claims against primary departmental archive scans).
- **Geni MCP** (`raphink/geni-mcp`): Browse and cross-check collaborative Geni profiles; treat user profiles as Class C leads until backed by primary documents.
- **GEDKeeper MCP** (`Serg-Norseman/GEDKeeper`): Interact with a local GEDKeeper database.

**Governance rule:** External MCP servers follow the exact same anti-trap rules as web portals — never treat a community tree profile (WikiTree, Geneanet, Geni) as standalone proof, never upload living people's private data without explicit user consent, and record every external mutation in `updates_log.json`.

## 2. Companion open-source tools for users

- **Desktop & self-hosted databases:** **Gramps** (`gramps-project.org`) + **Gramps Web**, **webtrees** (`webtrees.net`), **GEDKeeper**, **Ancestris**.
- **IDE / Markdown-native GEDCOM editing:** **Domorium** (`domorium.com` — extensions for VS Code, JetBrains, Obsidian, and local-only web validation).
- **Visualization & static publishing:** **Topola Genealogy Viewer** (`PeWu/topola-viewer` — interactive GEDCOM/GEDZIP viewer with PDF/PNG/SVG export), **Betty** (`bartfeenstra/betty`), **ged2dot** (Graphviz), and our built-in `scripts/build_atlas.py`.
- **Archival photo organization & citations:** **Tropy** (`tropy.org`) for organizing and annotating archival scan photographs, and **Zotero** (`zotero.org`) for bibliographic citations.
