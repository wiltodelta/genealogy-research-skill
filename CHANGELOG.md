# Changelog

All notable changes to `genealogy-research-skill` are documented in this file.

## [1.0.2] - 2026-12-20

### Security
- Require Pillow 13.0.0 or later for the imaging and development extras. This fixes a TIFF decoding issue that could expose memory in scan previews.

### Changed
- Local tools now require Python 3.11 or later. If you use Python 3.10, upgrade Python and recreate your environment before processing scans.

## [1.0.1] - 2026-12-18

### Added
- `website-content.json` following the `wiltodelta.com` release-backed visitor copy contract.
- Bilingual EN/RU archival terminology and author attribution links in `README.md`, `README.ru.md`, and `pyproject.toml`.
- Project `CLAUDE.md` with release and personal-website sync rules.

### Fixed
- Removed `*$py.class` from `.gitignore` to eliminate the false-positive `MCP_FORWARDS_CREDENTIAL_ENV` finding in the Claude Plugin Directory scanner.

## [1.0.0] - 2026-12-18

### Added
- Canonical **GEDCOM 5.5.1** pipeline (`scripts/gedcom_tool.py`): deterministic pointer/chronology (BEF/AFT/ABT-aware)/homonym/independence-group/unlinked-media validator, `manifest` + `verify-manifest` (SHA-256, MD5, image dimensions), experimental `export` (`gramps-xml`, `gedcom7`) and `bundle` (`.gdz`, `.gpkg`) with default living-person redaction, `calendar` (Julian <-> Gregorian converter), `research-log` (incl. `rejected-match`), and `record-update`.
- Standalone interactive static **HTML atlas** (`scripts/build_atlas.py`): clickable parent/spouse/child tree navigation, PAGE-level citations, SVG place map, military/repression timeline, updates feed, strict DOM construction (no `innerHTML`), CSP header, and fail-closed living-person privacy isolation (word-boundary aware, scrubbing living mentions from source titles and timelines).
- Integrated **DNA genealogy CLI** (`scripts/dna_triangulate.py`): IBD triangulation (standard, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe headers + HLA pileup warnings), Leeds Method ICW clustering (`--max-cm`, `--exclude`), parental subtraction (`subtract` on CSV or Familio JSON), Y-SNP/mtDNA compatibility, `.vcf`/`.vcf.gz` trio Mendelian screening with minimum-site thresholds, heterozygous phasing, and span-gated ROH detection.
- **Relatives crowdsourcing inbox** (`scripts/inbox_tool.py`) with `--dry-run` and strict `patch_id` validation.
- **Modern archival & OCR helpers**: `scripts/bulk_ocr.py` (image folders & PDFs, pluggable VLM `--cmd` and optional `macos-vision`), `scripts/htr_search.py` (pre-reform Cyrillic + Belarusian `ў` + Latin fuzzy search), `scripts/scan_montage.py`, `scripts/gwar.py` (isolated host-pinned CA, `pages`, `cluster`), `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py` (Latin & Cyrillic catalog search with `--limit`).
- Modular guides in `references/` (BCG GPS, Evidence Analysis Process Map, two-stage open-first -> gated-portal access prioritization, Soviet 1918–1950 bridges, 10 Russian Empire revisions, Transkribus Cyrillic HTR models, endogamy/WATO/Leeds Method) and curated source catalog (`references/seed-sources.md`).
- Multi-harness packaging: `agentskills.io` `SKILL.md`, `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `gemini-extension.json`, `assets/icon.svg`, and `README.ru.md`.
- Synthetic behavioral evaluation suite (`evals/scenarios.json`) and full `pytest` + `ruff` + `pyright` CI gate.
