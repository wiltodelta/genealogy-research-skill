# genealogy-research-skill

by [Victor Kuznetsov](https://wiltodelta.com/) · [Project page](https://wiltodelta.com/projects/genealogy-research-skill/) · [Russian (README.ru.md)](README.ru.md)

An open-source archival and genetic genealogy skill for AI coding and chat agents (**Claude Code**, **Codex**, **Cursor**, **Antigravity**, **OpenClaw / Clawdbot**, and **Grok Build**), covering ex-USSR, Russian Empire, Ukraine, Belarus, Baltics, Moldova, Caucasus, Central Asia, and diaspora research.

Built around a **GEDCOM 5.5.1 single source of truth**, integrated **DNA triangulation**, a **relatives crowdsourcing loop**, **modern neural-OCR archive workflows**, and **field-proven anti-trap verification rules**. Contains strictly **zero personal data** — all examples and tests run on synthetic fixtures.

## Architecture

```mermaid
flowchart TD
    A["Primary archives (Yandex Archive, regional AIS portals, Pamyat Naroda, GWAR, FamilySearch)"] --> V["Anti-trap verification & scan reading"]
    B["DNA platforms (23andMe, MyHeritage, FTDNA, GEDmatch, VCF trio, Y-SNP, mtDNA)"] --> D["scripts/dna_triangulate.py"]
    C["Relatives crowdsourcing (stories, photos, corrections)"] --> V
    D --> G["Canonical GEDCOM 5.5.1 + SHA-256/MD5 media manifest"]
    V --> G
    G --> VAL["scripts/gedcom_tool.py validate"]
    VAL -->|New leads discovered| A
    VAL --> EX1["Gramps XML & GEDCOM 7.0 export"]
    VAL --> EX2["scripts/build_atlas.py (Interactive HTML atlas + living-person redaction)"]
```

## Core capabilities

- **GEDCOM 5.5.1 single source of truth** (`scripts/gedcom_tool.py`): deterministic validator (pointer integrity, modifier-aware chronology, Slavic/Cyrillic homonyms, event-level independence groups, unlinked/orphaned media audit, conservative living-person checks), SHA-256/MD5/dimension media manifest + `verify-manifest`, deterministic Julian <-> Gregorian `calendar` converter, `research-log` (negative-search & `rejected-match` ledger), and experimental `export` (`gramps-xml`, `gedcom7`) / `bundle` (`.gdz`, `.gpkg`) with default living-person redaction.
- **Interactive static HTML atlas** (`scripts/build_atlas.py`): clickable parent/spouse/child tree navigation, PAGE-level source citations, SVG place map, military/repression timeline, updates feed, restored/colorized photo support with a localized 3-way lightbox toggle (`Original | Restored | Color`) and canonical-original disclaimer, strict safe DOM rendering + CSP, and fail-closed living-person privacy isolation (including scrubbing living mentions from source titles and timelines).
- **Historical photo restoration & delicate colorization** (`scripts/restore_photos.py` + `references/photo-restoration.md`): 7-category photo classification (`inventory`) with hard safety guards blocking archival documents and artworks/artifacts, combined HSV + CIELAB color detection and degradation hints (sepia, 2D FFT halftone screen, Laplacian blur, low resolution), deterministic local OpenCV `baseline` restoration, two-step Gemini / Nano Banana `restore` (Pass 1 monochrome identity-locked -> Pass 2 delicate period-accurate colorization), human visual QA HTML gate, bounded-size WebP `promote`, `sync-cutouts` avatar derivation, and `scripts/gedcom_tool.py verify-restorations`.
- **Integrated DNA genealogy CLI** (`scripts/dna_triangulate.py`): IBD segment triangulation (standard, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe headers + HLA pileup warnings), Leeds Method ICW clustering (`--min-cm`/`--max-cm`/`--exclude`), parental subtraction (`subtract` on CSV or Familio JSON), Y-SNP/mtDNA compatibility, `.vcf`/`.vcf.gz` trio Mendelian screening & heterozygous phasing, and span-gated ROH detection.
- **Relatives crowdsourcing loop** (`scripts/inbox_tool.py` + `record-update`): stage family corrections and testimony with `--dry-run`, verify against primary scans, archive resolutions, and publish dated updates.
- **Modern archival & OCR workflows** (`scripts/bulk_ocr.py`, `scripts/htr_search.py`, `scripts/scan_montage.py`, `scripts/gwar.py`, `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py`): two-stage access prioritization (open/free archives first, then batched human-in-the-loop for geo-blocked/CAPTCHA/login/paid portals), Yandex Archive, regional AIS portals, Pamyat Naroda, GWAR (with isolated host-pinned CA), FamilySearch unindexed DGS films, BCG GPS & Evidence Analysis guides, and a curated regional catalog.

## How to use with your agent

After installing the skill, open a dedicated folder for your family tree (outside this repository) and prompt your agent in English, Russian, or Ukrainian:

- **Start from plain text (no GEDCOM yet):**
  > *"My great-grandfather Petr Vetrov lived in Sosnovka (Voronezh Governorate) and was born around 1892. Start a canonical GEDCOM 5.5.1, search all open online archives first in an iterative loop until you hit the online frontier, and queue any login/CAPTCHA/paid portals for us to open together."*
- **Audit an existing GEDCOM and publish a family-safe atlas:**
  > *"Validate `family.ged`, check for chronological conflicts, homonyms, and unreferenced media, then build a public HTML atlas with all living relatives automatically redacted."*
- **Combine DNA exports with archival branches:**
  > *"Run parental subtraction on our Familio/MyHeritage match export for child kit `K1` and parent kit `K2`, cluster the 90–400 cM Leeds window, and tie top matches to open archival leads."*
- **Reconcile a relative's correction or photo:**
  > *"A cousin says grandma was born on 25 March 1892, while the metric book says 12 March 1892. Stage the note in the inbox, check the Julian–Gregorian offset, preserve both records without overwriting primary scans, and log an update."*

### What the agent does automatically
1. **Exhausts open, free online sources first** in a multi-sprint loop, expanding new leads (maiden surnames, godparents, regiments, resettlement origin) as each scan is read.
2. **Never invents kinship or bypasses CAPTCHAs/paywalls:** logs negative checks and `rejected-match` exclusions in `research_log.json`, and batches geo-blocked, login, CAPTCHA, or paid portals with verified call numbers for a single joint session.
3. **Keeps one canonical GEDCOM 5.5.1 + checksummed media manifest**, redacting living people by default in shared exports, `.gdz`/`.gpkg` bundles, and the standalone HTML atlas.

## Quickstart

### Install as an agent skill (recommended)

- **Universal (`agentskills.io` — Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot, Grok Build, Copilot):**
  ```bash
  npx skills add wiltodelta/genealogy-research-skill
  ```
- **Claude Code plugin marketplace:**
  ```text
  /plugin install genealogy-research --marketplace wiltodelta/genealogy-research-skill
  ```
- **Manual `git clone`:**
  ```bash
  # Claude Code
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.claude/skills/genealogy-research
  # Codex / OpenClaw (shared agentskills.io path)
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.agents/skills/genealogy-research
  # OpenClaw / Clawdbot (alternative path)
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.openclaw/skills/genealogy-research
  # Antigravity
  git clone https://github.com/wiltodelta/genealogy-research-skill ~/.gemini/config/skills/genealogy-research
  ```

### Run CLI helpers locally

Requires Python 3.11+. Core scripts use the standard library only; `pillow>=13.0.0` is optional for `scan_montage.py`, `openpyxl` + `defusedxml` are optional for `.xlsx` files in `table_index.py`, and the `restoration` extra (`pillow`, `numpy`, `opencv-python-headless`, `google-genai`) powers `restore_photos.py`.

```bash
# Validate a GEDCOM 5.5.1 file and inspect warnings/errors
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged

# Export to Gramps XML or GEDCOM 7.0
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gramps-xml --out /tmp/family.gramps.xml
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gedcom7 --out /tmp/family.ged7

# Build an interactive static HTML atlas (living people automatically redacted)
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out /tmp/atlas.html

# Search the curated regional source catalog
python3 scripts/find_sources.py --region ukraine --record parish --year 1895

# Triangulate IBD DNA segments and check a raw trio VCF
python3 scripts/dna_triangulate.py ibd tests/fixtures/sample_dna_segments.csv --min-cm 10
python3 scripts/dna_triangulate.py trio-vcf tests/fixtures/sample_trio.vcf

# Search pre-reform Cyrillic OCR/HTR pages
python3 scripts/htr_search.py tests/fixtures/sample_htr_page.txt --term "Ветров|Вѣтров"

# Parse a saved FamilySearch GedcomX JSON record offline
python3 scripts/familysearch_gedcomx.py tests/fixtures/sample_gedcomx.json
```

### Development & verification

```bash
bash scripts/maintain.sh
```

## Repository layout

- `SKILL.md` — concise agent skill entrypoint, core rules, workflow, and reference map.
- `references/` — modular domain guides (loaded on demand by the agent).
- `scripts/` — typed, testable Python CLI helpers + isolated `scripts/ca/` bundle for `gwar.mil.ru`.
- `tests/` — `pytest` suite using strictly synthetic fixtures (`tests/fixtures/`).
- `LICENSE` — MIT License with explicit upstream attribution.

## Supported archives and terminology (EN / RU)

Covers historical and modern genealogy sources across the Russian Empire, USSR, Russia, Ukraine, Belarus, Moldova (Bessarabia), Baltics, Caucasus, Central Asia, Poland, and diaspora communities: parish metric books (*метрические книги*), revision lists (*ревизские сказки*), confession lists (*исповедные ведомости*), household and resettlement lists (*посемейные и переселенческие списки*), civil registry (*ЗАГС*), military and repression databases (*Память народа*, *GWAR*, *Открытый список*), neural-OCR portals (*Яндекс Архив*, *ГАНО*, *ГААК*, *ГАВО*, *ЦГИА СПб*, *ДАЧгО*), FamilySearch unindexed films, GEDCOM 5.5.1 / 7.0 / Gramps XML trees, and DNA triangulation (*ДНК-триангуляция*, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe, VCF trio).

## License & attribution

Released under the [MIT License](LICENSE). Made by [Victor Kuznetsov](https://wiltodelta.com/).

Portions of the regional source catalog, specialized regional/method guides, anti-trap verification rules, isolated GWAR TLS CA bundle, and CLI helper designs are adapted under the MIT License from [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). We also acknowledge [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) by Dmitrii Ilenkov for inspiring our separate archive-request checklist and resumable OCR design.
