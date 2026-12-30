# GEDCOM-first pipeline and static HTML atlas

Use a single canonical **UTF-8 GEDCOM 5.5.1** file as the source of truth for the entire family tree, paired with a checksummed media manifest (`media-manifest.json`). Derive portable interchange formats (Gramps XML, GEDCOM 7.0) and the interactive static HTML atlas directly from the canonical GEDCOM so data never drifts across disconnected spreadsheets.

## 1. Canonical GEDCOM 5.5.1 conventions

- **Encoding:** UTF-8 (`1 CHAR UTF-8`, no BOM required).
- **Stable IDs:** Keep `@I...@` (individuals), `@F...@` (families), `@S...@` (sources), and `@M...@` (media objects) stable across edits so external citations, DNA branch links, and relative feedback never break.
- **Source citations & independence groups:** Attach `2 SOUR @S...@` with `3 PAGE <fond, op., d., l., act/entry>` and `2 NOTE Evidence: corroborated` on verified events (`BIRT`, `CHR`, `MARR`, `DEAT`, `BURI`, `RESI`, `EVEN`). Declare `1 NOTE Independence-Group: <group-id>` on each top-level `0 @S...@ SOUR` record (this is where `gedcom_tool.py validate` reads independence groups):
  ```gedcom
  0 @S1@ SOUR
  1 TITL TsGA Moscow f. 203 op. 780 d. 123 (original metric scan)
  1 NOTE Independence-Group: tsga-moscow-203-780-123
  0 @S2@ SOUR
  1 TITL Yandex Archive OCR index of TsGA Moscow f. 203 op. 780 d. 123
  1 NOTE Independence-Group: tsga-moscow-203-780-123
  ```
- **Original vs normalized text:** Keep the primary working spelling in `1 NAME`, and record historical/dialect/pre-reform forms in `1 NAME` alternates (`2 TYPE aka`) or `NOTE`.
- **Calendars:** Use GEDCOM `@#DJULIAN@` escape or explicit `NOTE` annotations when recording Old Style dates alongside Gregorian conversions.
- **Wave-based GEDCOM quality audit:** Periodically run a dedicated hygiene pass across the canonical `.ged` file:
  1. Standardize pre-1918 Russian Empire Julian dates to Gregorian (New Style: `+12` days for 1800–1899, `+13` days for 1900–1917; verify with `scripts/gedcom_tool.py calendar`) while preserving the original Old Style date in a `NOTE`.
  2. Replace bare `1 DEAT Y` placeholders whenever an exact death date or death year is recorded, and verify no person born before ~1915 is accidentally left without a death indicator in shared atlases.
  3. Sanitize single-line tags (`1 NAME`, `2 TITL`, `2 PLAC`, `1 OCCU`, `1 NOTE`): collapse embedded newlines from copied museum/archive captions so GEDCOM 5.5.1 line structure stays valid.
  4. Audit avatar/portrait assignments so non-portrait media (scans, graves, coats of arms, buildings) never replace personal portraits.
- **Living flag:** Mark known living people explicitly (e.g., `1 RESN privacy` or `1 NOTE Living: yes`), and treat any individual without a death/burial event born fewer than 105 years ago (or with an unknown birth year and living children/spouses) as potentially living.

## 2. Deterministic validation (`scripts/gedcom_tool.py`)

Run before every export, atlas build, or milestone:

```bash
python3 scripts/gedcom_tool.py validate path/to/family.ged
```

The validator checks:
1. **Pointer integrity:** Every `FAMC`, `FAMS`, `HUSB`, `WIFE`, `CHIL`, `SOUR`, and `OBJE` reference resolves to an existing record, and reciprocal `INDI <-> FAM` links match.
2. **Chronology sanity:** Birth after death, marriage before age 12 or after death, parent younger than 13 at child's birth, or mother older than 55 at child's birth.
3. **Homonym detection:** Flags pairs of individuals with identical normalized surname + given name and birth years within 5 years, prompting explicit disambiguation.
4. **Source coverage:** Reports unsourced vital events and missing source titles.
5. **Living-person audit:** Lists individuals classified as living or potentially living so privacy isolation can be verified.

## 3. Media manifest (SHA-256 and MD5)

Store primary scans, photographs, and archival PDFs in a `media/` directory outside the skill, and maintain a deterministic checksum manifest:

```bash
python3 scripts/gedcom_tool.py manifest path/to/media --out path/to/media-manifest.json
```

Each entry records relative path, byte size, `sha256`, `md5`, and image pixel dimensions (`width`, `height`). Verify an existing manifest against disk at any time with:

```bash
python3 scripts/gedcom_tool.py verify-manifest path/to/media-manifest.json
python3 scripts/gedcom_tool.py verify-restorations path/to/restoration_manifest.json --media-manifest path/to/media-manifest.json
```

(Both `media-manifest.json` and `media_manifest.json` layouts are supported by the local manifest loader; pick one filename consistently per workspace.)

## 4. Portable interchange exports & bundles (experimental subset)

Export directly from the canonical GEDCOM 5.5.1 file (living/restricted individuals are **redacted by default** unless `--include-living` is explicitly passed for a private local backup):

```bash
# Experimental Gramps XML (.gramps.xml)
python3 scripts/gedcom_tool.py export path/to/family.ged --format gramps-xml --out path/to/family.gramps.xml

# Experimental GEDCOM 7.0 (.ged)
python3 scripts/gedcom_tool.py export path/to/family.ged --format gedcom7 --out path/to/family.ged7.ged

# Structured JSON or formula-safe CSV
python3 scripts/gedcom_tool.py export path/to/family.ged --format json --out path/to/family.json
python3 scripts/gedcom_tool.py export path/to/family.ged --format csv --out path/to/family.csv

# Portable archives: GEDZIP 7.0 (.gdz) or Gramps Package (.gpkg)
python3 scripts/gedcom_tool.py bundle path/to/family.ged --format gdz --media-dir path/to/media --restorations path/to/restoration_manifest.json --out path/to/family.gdz
```

- **Important:** `export` supports `gramps-xml`, `gedcom7`, `json`, and `csv`. `gedcom7` emits `1 SCHMA` declarations for custom `_` tags, normalizes `FORM` to IANA MIME types, rewrites `@#DJULIAN@` dates, maps `NO CHIL` to `1 NCHI 0` (preserving citations), uppercases `PEDI`/`RESN`, and merges `CONC` lines; `gramps-xml` exports an experimental subset (individuals, families, vital events, places, and source titles). Always retain the canonical GEDCOM 5.5.1 file as the archival master.
- Use `scripts/gedcom_tool.py calendar <date-or-numeral> --to gregorian|julian|french-republican|hebrew-gematria|cyrillic-numeral` for deterministic calendar and numeral conversions, and `scripts/gedcom_tool.py research-log` to record bounded negative-search coverage.

## 5. Interactive static HTML atlas (`scripts/build_atlas.py`)

Generate a self-contained static HTML atlas for sharing with relatives or hosting on static pages:

```bash
python3 scripts/build_atlas.py path/to/family.ged \
  --places path/to/places.json \
  --updates path/to/updates_log.json \
  --restorations path/to/restoration_manifest.json \
  --lang en \
  --copy-media-from path/to/archive \
  --out path/to/share_site/atlas.html
```

The atlas includes six synchronized views:
1. **Family Tree:** Interactive pan/zoom generational canvas with ancestor portraits, marriage-year labels, citation-strength connectors, pedigree-collapse markers, and a docked Person Dossier panel (showing cited sources and optional deceased notes).
2. **Photo Gallery:** Filterable portrait wall with 3-way restoration lightbox (`Original | Restored | Color`) and FADGI/C2PA provenance badges.
3. **Directory:** Searchable person index (filtering by name, birth place, and death place) with parent/spouse/child navigation and source citations.
4. **Place Map:** Offline Natural Earth SVG map of ancestral settlements with clickable resident lists and connections between recorded places (from optional `places.json` coordinates).
5. **Timeline:** Chronological view of military service (`MILT`/WWI/WWII), repression/rehabilitation, and deportation events extracted from GEDCOM events and notes.
6. **Updates:** Dated changelog of archival discoveries, DNA confirmations, and reconciled relative submissions (`updates_log.json`, maintained via `scripts/gedcom_tool.py record-update`).

### Privacy isolation for living people

By default (living-person redaction is **on** unless `--include-living` is explicitly passed for private local-only review — never pass `--include-living` for shared or public editions):
- Living and potentially living individuals (born < 105 years ago with no death/burial event, or marked `RESN privacy`) are replaced with `"Living"`.
- Their exact birth dates, places, notes, media links, and timeline entries are stripped from the embedded JSON `<script>` payload so nothing leaks even via View Source or DevTools. Verify zero leakage with `verify_atlas_isolation()` in `scripts/build_atlas.py`.
- Family topology (parent-child links) remains intact so relatives can navigate upward to deceased ancestors without exposing living family members.
