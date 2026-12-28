# genealogy-research-skill

by [Victor Kuznetsov](https://wiltodelta.com/) · [Project page](https://wiltodelta.com/projects/genealogy-research-skill/) · [Russian (README.ru.md)](README.ru.md) · [Terms of use](TERMS.md) · [Privacy policy](PRIVACY.md)

Trace ancestors through archival records and cite each event in GEDCOM. This skill works with Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot and Grok Build.

## Which Petr Vetrov belongs in the tree?

Our fictional family remembers Petr Ivanovich Vetrov from Sosnovka. The 1892 parish register lists two boys named Petr Vetrov.

| Folio | Birth as recorded | Parents | Father's village |
| --- | --- | --- | --- |
| [14](tests/fixtures/sample_htr_page.txt) | March 12 | Ivan and Marfa | Sosnovka |
| [15](tests/fixtures/folio_15.txt) | May 8 | Pavel and Darya | Zarechnoe |

Searching the handwriting transcripts for Ветров finds the older spelling Вѣтровъ. Folio 14 reads “Иванъ Вѣтровъ” and “Марѳа Васильева”. On a real scan, compare the clerk's handwriting across nearby entries, especially the ѳ in Marfa (Марфа). Both transcripts here are synthetic.

Folio 14 fits the village and patronymic. Ivanovich means son of Ivan. Folio 15 gives different parents and a different birthday. Keep that entry separate. For an independent check, look for the groom's father in Petr and Elena's marriage record.

In the [sample GEDCOM](tests/fixtures/sample_family.ged), replace Petr's approximate birth year with the recorded date (`@I1@`) and cite the collection, inventory, file and folio on the birth event. The marriage and child in the tree come from separate events in the example.

```diff
 1 BIRT
-2 DATE ABT 1892
+2 DATE 12 MAR 1892
 2 PLAC Sosnovka, Synthetic Uezd
+2 SOUR @S1@
+3 PAGE f. 10, op. 1, d. 5, l. 14
```

```mermaid
flowchart TD
    P["Petr Vetrov"] --> A["Alexey Vetrov"]
    E["Elena Gromova"] --> A
```

### Install and run the example

Choose one [skill installation method](#install-as-an-agent-skill-recommended). To run just the example, you only need Git and Python 3.11 or later.

```bash
git clone https://github.com/wiltodelta/genealogy-research-skill.git
cd genealogy-research-skill
python3 scripts/htr_search.py --term Ветров tests/fixtures/sample_htr_page.txt tests/fixtures/folio_15.txt
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out atlas.html
```

Search returns both folios. Validation reads the completed GEDCOM. The missing birth citation warning concerns the private person `@I4@`. Open `atlas.html` in a browser and follow Alexey's link to Petr to see the folio 14 citation.

The skill also supports DNA triangulation and research across the Russian Empire, former USSR (including Ukraine, Belarus, the Baltics, Moldova, the Caucasus and Central Asia) and diaspora communities.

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

- **GEDCOM 5.5.1 single source of truth, Demography & Proof Engine** (`scripts/gedcom_tool.py` + `scripts/demography.py` + `scripts/proof_engine.py`): deterministic validator (pointer integrity, ancestor-cycle & `>2` bio-parent detection, dual-tier crisp/fuzzy biological bounds including non-twin IBI & maternal sterility, Whipple/ABCC/Myers age-heaping, Fleury-Henry `MF/MO/EF/EO` classes, pre-1900 completeness, regional surname cutoffs), proof-chain auditor (`check` with blast-radius ranking, Colleau $F$, and Cazes implex $I(g)$), `factoids` (Factoid/Persona source-independence & cycle audit), living-safe relative interview generator (`questions`), relationship + Wright's $F$ + Shared cM v4 calculator (`rel`), lossless byte-preserving GEDCOM `patch` (with Merge/Edit Risk Gate + unified diff + two-tier backups), multi-calendar `calendar` converter, SHA-256/MD5/dimension media manifest + `verify-manifest`, `research-log`, printable `report` (`ahnentafel`, `family-book`), and `export` (`gramps-xml`, `gedcom7`, `json`, `csv`) / `bundle` (`.gdz`, `.gpkg`) with default living-person redaction.
- **Interactive static HTML atlas** (`scripts/build_atlas.py`): clickable parent/spouse/child tree navigation, dedicated **Photo Gallery** view for browsing ancestors by portrait, PAGE-level source citations, SVG place map, military/repression timeline, updates feed, restored/colorized photo support with a localized 3-way lightbox toggle (`Original | Restored | Color`) and **FADGI/C2PA provenance badges**, strict safe DOM rendering + CSP, raw SNP rsID zero-leakage gate, and fail-closed living-person privacy isolation.
- **Worldwide archives, BCG GPS, oral history & MCP interoperability** (`references/`): modular regional routes covering North America, UK/Ireland, Western/Northern/Eastern Europe, ex-USSR/Russian Empire, Latin America, Middle East, East/South Asia, and Africa, plus BCG Genealogical Proof Standard & FAN Club methodology, FamilySearch Full-Text Search HTR, structured elder oral-history interviews, and interoperability with external genealogy MCP servers (Gramps, Open Archives, WikiTree, Geneanet, Geni, GEDKeeper).
- **Progressive-Disclosure UX, Blind Record Check & Eval Suite** (`SKILL.md`, `references/regions/INDEX.md`, `references/blind-record-check.md`, `references/review-cards.md`, `evals/`): 4-path 5-minute onboarding, 3-bucket session finish UX, two-level worldwide regional hub, Human Review Cards, and structural trigger & adversarial trap eval suites validated in CI (with manual live harness benchmarks).
- **Next-Gen Genetic Genealogy Math** (`scripts/dna_triangulate.py` + `scripts/dna_advanced.py`): BanyanDNA-lite 22-chromosome sex-specific + crossover-interference simulator + $\sqrt{f}$ Cholesky MVN (`banyan`), `crest-2nd` (CREST + Bonsai 2nd-degree discriminator), `filter-ibd` (ERSA 2.0 pile-up mask & quality gate), `ancestor-ibd` (DRUID union), `roh-audit` (`hapROH` consanguinity vs. endogamy), `npe-prior` (stratified NPE rates), Louvain+Leiden ICW clustering (`leiden-icw`), Fibonacci X-DNA filter (`xdna-filter`), Y-DNA Poisson-Gamma TMRCA with Helgason `--callable-bp` normalization (`ydna-tmrca`), and 3-sibling Viterbi HMM Visual Phasing (`visual-phase`), alongside IBD triangulation, Leeds ICW, parental subtraction, and VCF trio phasing/ROH.
- **Self-Contained SVG Fan Chart & GEDCOM 7.0** (`scripts/gedcom_tool.py fan` + `export --format gedcom7`): radial print-ready SVG ancestor fan charts with `--overlay gaps|xdna|collapse`, solid vs. dashed proof-strength parent connectors in the HTML Atlas (`scripts/build_atlas.py`), and GEDCOM 7.0 `SCHMA`/`EXID`/`MEDI`/`NCHI 0`/`PEDI` export.
- **Global Probabilistic Record Linkage** (`scripts/match_score.py`): Fellegi-Sunter LLR with TF & polyphyletic surname priors, **2-step `household-rank`** (IPUMS MLP / ABE-EI), **ABE homonym runner-up margin guard**, lightweight **Beider-Morse (BMPM)**, **Daitch-Mokotoff Soundex**, **Double Metaphone**, **Jaro-Winkler**, and **10 global naming systems** (Slavic, Hispanic, Nordic, Germanic, Ashkenazi, Scottish/Irish, Arabic, East Asian, Dutch, French).
- **Universal IIIF Archival Fetcher** (`scripts/iiif_fetch.py`): IIIF Presentation API v2/v3 manifest parser, Image API full/preview/region-crop URL builder, and polite `--dry-run`-first downloader across BnF Gallica, Library of Congress, Vatican Library, Bodleian, British Library, Europeana, e-codices, ONB, BSB Munich, Polona, Riksarkivet, and Digitalarkivet.
- **Historical photo restoration & delicate colorization** (`scripts/restore_photos.py` + `references/photo-restoration.md`): 7-category photo classification (`inventory`) with hard safety guards blocking archival documents and artworks/artifacts, combined HSV + CIELAB color detection and degradation hints (sepia, 2D FFT halftone screen, Laplacian blur, low resolution), deterministic local OpenCV `baseline` restoration, two-step Gemini / Nano Banana `restore` (Pass 1 monochrome identity-locked -> Pass 2 delicate period-accurate colorization), human visual QA HTML gate, bounded-size WebP `promote`, `sync-cutouts` avatar derivation, and `scripts/gedcom_tool.py verify-restorations`.
- **Integrated DNA genealogy CLI** (`scripts/dna_triangulate.py`): IBD segment triangulation (standard, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe headers + HLA pileup warnings), Leeds Method ICW clustering (`--min-cm`/`--max-cm`/`--exclude`), parental subtraction (`subtract` on CSV or Familio JSON), Y-SNP/mtDNA compatibility, `.vcf`/`.vcf.gz` trio Mendelian screening & heterozygous phasing, and span-gated ROH detection.
- **Relatives crowdsourcing loop** (`scripts/inbox_tool.py` + `record-update`): stage family corrections and testimony with `--dry-run`, verify against primary scans, archive resolutions, and publish dated updates.
- **Modern archival & OCR workflows** (`scripts/bulk_ocr.py`, `scripts/htr_search.py`, `scripts/scan_montage.py`, `scripts/gwar.py`, `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py`): two-stage access prioritization (open/free archives first, then batched human-in-the-loop for geo-blocked/CAPTCHA/login/paid portals), Yandex Archive (including lightweight SSR triage), regional AIS portals, Pamyat Naroda, `1418museum.ru`, `poisk.re`, GWAR (with isolated host-pinned CA), Goskatalog RF museum portraits, Wikimedia Commons `imageinfo` portrait filtering, FamilySearch unindexed DGS films, BCG GPS & Evidence Analysis guides, and a curated regional catalog.
- **Continuous 4-tier frontier expansion** (`scripts/frontier_crawler.py` + `references/autonomous-frontier.md`): stdlib-only Wikidata/Commons crawler anchored on all focal `--roots` (`direct_discover` -> `direct_enrich` -> `side_discover` -> `side_enrich`), people discovery before heavy detail fetches, BFS distance ordering for collateral branches, Julian-to-Gregorian conversion, biological/license/non-portrait gates, atomic state persistence, and scheduled agentic handoff patterns for CAPTCHA/login barriers.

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
  /plugin marketplace add wiltodelta/genealogy-research-skill
  /plugin install genealogy-research@genealogy-research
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
- `LICENSE` — MIT License; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for upstream attributions.

## Supported archives and terminology (EN / RU)

Covers historical and modern genealogy sources across the Russian Empire, USSR, Russia, Ukraine, Belarus, Moldova (Bessarabia), Baltics, Caucasus, Central Asia, Poland, and diaspora communities: parish metric books (*метрические книги*), revision lists (*ревизские сказки*), confession lists (*исповедные ведомости*), household and resettlement lists (*посемейные и переселенческие списки*), civil registry (*ЗАГС*), military and repression databases (*Память народа*, *GWAR*, *Открытый список*), neural-OCR portals (*Яндекс Архив*, *ГАНО*, *ГААК*, *ГАВО*, *ЦГИА СПб*, *ДАЧгО*), FamilySearch unindexed films, GEDCOM 5.5.1 / 7.0 / Gramps XML trees, and DNA triangulation (*ДНК-триангуляция*, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe, VCF trio).

## License & attribution

Released under the [MIT License](LICENSE). Made by [Victor Kuznetsov](https://wiltodelta.com/).

Portions of the regional source catalog, specialized regional/method guides, anti-trap verification rules, isolated GWAR TLS CA bundle, and CLI helper designs are adapted under the MIT License from [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). We also acknowledge [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) by Dmitrii Ilenkov for inspiring our separate archive-request checklist and resumable OCR design.
