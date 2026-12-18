# FamilySearch indexes, unindexed DGS films, and offline GedcomX parsing

*Adapted from `ex-ussr-kinship-research` (MIT License, Copyright (c) 2026 Denis Shiryaev).*

Use when searching FamilySearch historical records, navigating unindexed Digital Genealogical Spine (DGS) image groups, or parsing saved GedcomX JSON responses offline.

## 1. Scope and access discipline

- Establish historical place, parish, denomination, and target years before searching.
- Use normal targeted queries and browsing in an authorized browser session; respect [FamilySearch Terms of Use](https://www.familysearch.org/en/legal/terms) (no unauthorized bulk scraping, no bypassing Affiliate Library / FamilySearch Center restrictions).
- Distinguish **Records** (structured name index), **Full-Text Search** (machine OCR corpus), and **Explore Historical Images / Catalog** (unindexed DGS film groups). Zero results in one do not imply absence in the others.

## 2. Avoiding index traps

- **Role and field errors:** Indexed event types, sexes, and roles can be wrong (e.g., godparents indexed as parents, or father's patronymic placed in the surname column). Always verify material fields on the scan when accessible.
- **Parent-pair searches:** When a parental surname is garbled or disputed in an index, search by both parents' given names + patronymics + film/place/year range to locate siblings, then verify on images.
- **Control queries:** If a Cyrillic query returns zero unexpectedly, test a known entry in the same collection under identical settings before concluding absence.
- **Submitted genealogies (`2:1:` ARKs):** Treat FamilySearch Genealogies and attached tree profiles strictly as leads; distinguish extracted historical index entries (`1:1:` / `1:2:`) from member submissions.

## 3. Navigating unindexed DGS films

- **Multiple historical place entries:** A single ex-USSR village may appear under Imperial, interwar, Soviet, and modern place headings in Catalog and Explore Images. Check relevant historical jurisdictions.
- **DGS crosswalks:** Ukrainian call numbers can often be mapped to FamilySearch DGS numbers via Duck Inspector (`inspector.duckarchive.com`). Enter the full DGS number including leading zeros.
- **Composite films:** One DGS group often contains multiple archival files separated by target frames. Always record the call number from the nearest preceding target and title page, and map viewer frame numbers to archival folios explicitly (do not assume URL parameter `i` equals the visible 1-based frame number).
- **Wikimedia Commons mirrors:** Permitted archival scans mirrored on Wikimedia Commons share the same `independence_group` as the FamilySearch copy of the same volume; verify pagination and cover pages independently.
- **Contact strips for long runs:** For permitted local frame batches, use `scripts/scan_montage.py` to build numbered single-column contact strips before inspecting candidates at full resolution.

## 4. Offline GedcomX JSON parsing (`scripts/familysearch_gedcomx.py`)

When an authorized tool or MCP server returns a FamilySearch record as **GedcomX JSON**, save the raw JSON unchanged and parse it offline:

```bash
python3 scripts/familysearch_gedcomx.py path/to/fs-record.json --out path/to/parsed.json
```

The parser:
- Keeps person ARKs (`1:1:`), whole-record ARKs (`1:2:`), and image ARKs (`3:1:`) distinct.
- Preserves original names, roles, dates, places, relationships, and citations (including event dates that appear only in the citation text).
- Computes input-file SHA-256 for provenance without auto-merging people or promoting evidence statuses.
- Always open the underlying `3:1:` image ARK when accessible and assign the record and its scan to the same `independence_group`.
