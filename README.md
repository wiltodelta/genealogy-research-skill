# genealogy-research-skill

[![CI](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-1f3347.svg)](LICENSE)
[![Python 3.11+ stdlib core](https://img.shields.io/badge/Python-3.11%2B%20stdlib%20core-1d5b96.svg)](pyproject.toml)
[![Agent Skills](https://img.shields.io/badge/Works%20with-Claude%20Code%20%7C%20Codex%20%7C%20Cursor%20%7C%20Antigravity%20%7C%20OpenClaw%20%7C%20Grok-0f172a.svg)](#install-as-an-agent-skill-recommended)

by [Victor Kuznetsov](https://wiltodelta.com/) · [Live interactive demo](https://wiltodelta.com/projects/genealogy-research-skill/demo/) · [Project page](https://wiltodelta.com/projects/genealogy-research-skill/) · [Russian (README.ru.md)](README.ru.md) · [Changelog](CHANGELOG.md) · [Terms](TERMS.md) · [Privacy](PRIVACY.md)

**Evidence-first AI genealogy skill for coding agents.** Trace ancestors across worldwide archives, run local peer-reviewed DNA and demographic math, audit proof chains in one canonical GEDCOM 5.5.1 file, and publish privacy-safe interactive HTML family atlases and SVG fan charts.

```bash
npx skills add wiltodelta/genealogy-research-skill
```

Works with **Claude Code**, **Codex**, **Cursor**, **Antigravity**, **OpenClaw / Clawdbot**, **Grok Build**, and **Gemini CLI**. Core CLI scripts use **Python 3.11+ standard library only** - zero hidden binaries, zero cloud lock-in, fail-closed living-person redaction, and a CI-tested eval suite.

## Visual showcase (generated directly by the skill's CLI)

Built from the public historical [Darwin-Wedgwood GEDCOM](examples/darwin_wedgwood/darwin_wedgwood.ged) (1730-1943), where Charles Darwin married his first cousin Emma Wedgwood (`Colleau F = 0.0625`, generation-3 `Cazes implex I(3) = 0.25`, `12/14` edges proved with 2+ independent sources). Explore the [live interactive atlas and fan chart overlays](https://wiltodelta.com/projects/genealogy-research-skill/demo/) on `wiltodelta.com` or reproduce them locally with the commands below.

| Pedigree collapse overlay (`--overlay collapse`) | Proof-strength & citation gaps (`--overlay gaps`) |
| --- | --- |
| ![Darwin-Wedgwood pedigree collapse radial SVG fan chart](assets/preview-fan-collapse.png) | ![Darwin-Wedgwood proof gaps radial SVG fan chart](assets/preview-fan-gaps.png) |

![Interactive standalone HTML family atlas with PAGE-level source citations and proof-strength connectors](assets/preview-atlas.png)

## Why a dedicated skill instead of a plain LLM chat?

| Common failure mode in plain LLM chat | How `genealogy-research-skill` solves it |
| --- | --- |
| Confuses homonyms or hallucinates kinship links | **Blind Record Check** (`>=2` independent non-name facts), Fellegi-Sunter LLR + ABE runner-up margin guard, and explicit `rejected-match` logs |
| Uploading raw DNA kits to third-party servers | **Local stdlib Python DNA engine**: BanyanDNA-lite, CREST/Bonsai 2nd-degree, Leeds/Leiden ICW, parental subtraction, Viterbi visual phasing, VCF trio |
| Accidentally leaking living relatives' names, dates, or SNPs | **Fail-closed privacy gate**: living people redacted by default across HTML atlas, SVG fan charts, `.gdz`/`.gpkg` bundles, plus raw `rsID` zero-leakage check |
| Fragile chat notes that break GEDCOM or overwrite scans | **Lossless byte-preserving GEDCOM 5.5.1 patcher** with Merge/Edit Risk Gate, SHA-256 media manifest, and hard safety block on AI-editing archival documents |

## Architecture

```mermaid
flowchart TD
    A["Worldwide & ex-USSR archives (IIIF, FamilySearch, Yandex Archive, AIS portals, Pamyat Naroda, GWAR)"] --> V["Blind Record Check, paleography & demographic gates"]
    B["DNA exports (23andMe, MyHeritage, FTDNA, GEDmatch, Familio, VCF trio, Y-SNP, mtDNA)"] --> D["scripts/dna_triangulate.py + dna_advanced.py"]
    C["Relatives crowdsourcing & elder oral history"] --> V
    D --> G["Canonical GEDCOM 5.5.1 + SHA-256/MD5 media manifest"]
    V --> G
    G --> VAL["scripts/gedcom_tool.py validate & check (Proof Engine + Demography)"]
    VAL -->|New leads & Review Cards| A
    VAL --> EX1["GEDCOM 7.0, Gramps XML, .gdz / .gpkg bundles & SVG Fan Chart"]
    VAL --> EX2["scripts/build_atlas.py (Standalone HTML Atlas + C2PA Photo Lightbox + Living Redaction)"]
```

## Worked example: which Petr Vetrov belongs in the tree?

Our fictional family remembers Petr Ivanovich Vetrov from Sosnovka. The 1892 parish register lists two boys named Petr Vetrov.

| Folio | Birth as recorded | Parents | Father's village |
| --- | --- | --- | --- |
| [14](tests/fixtures/sample_htr_page.txt) | March 12 | Ivan and Marfa | Sosnovka |
| [15](tests/fixtures/folio_15.txt) | May 8 | Pavel and Darya | Zarechnoe |

Searching the handwriting transcripts for `Ветров` finds the older spelling `Вѣтровъ`. Folio 14 reads "Иванъ Вѣтровъ" and "Марѳа Васильева". On a real scan, compare the clerk's handwriting across nearby entries, especially the `ѳ` in Marfa (Марфа). Both transcripts here are synthetic.

Folio 14 fits the village and patronymic (`Ivanovich` = son of Ivan). Folio 15 gives different parents and a different birthday, so it stays separate. For an independent check, verify the groom's father in Petr and Elena's marriage record.

In the [sample GEDCOM](tests/fixtures/sample_family.ged), replace Petr's approximate birth year with the recorded date (`@I1@`) and cite the collection, inventory, file, and folio directly on the birth event:

```diff
 1 BIRT
-2 DATE ABT 1892
+2 DATE 12 MAR 1892
 2 PLAC Sosnovka, Synthetic Uezd
+2 SOUR @S1@
+3 PAGE f. 10, op. 1, d. 5, l. 14
```

### Run both examples locally (Git + Python 3.11+ only)

```bash
git clone https://github.com/wiltodelta/genealogy-research-skill.git
cd genealogy-research-skill

# 1. Vetrov homonym search + validation + privacy-redacted atlas (@I4@ hidden automatically)
python3 scripts/htr_search.py --term Ветров tests/fixtures/sample_htr_page.txt tests/fixtures/folio_15.txt
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out /tmp/vetrov-atlas.html

# 2. Darwin-Wedgwood proof audit (Colleau F = 0.0625, gen-3 implex = 0.25) + SVG fan chart + atlas
python3 scripts/gedcom_tool.py check examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@
python3 scripts/gedcom_tool.py fan examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@ --generations 4 --overlay collapse --out /tmp/darwin-fan.svg
python3 scripts/build_atlas.py examples/darwin_wedgwood/darwin_wedgwood.ged --places examples/darwin_wedgwood/places.json --updates examples/darwin_wedgwood/updates.json --out /tmp/darwin-atlas.html
```

## Core capabilities

### 1. GEDCOM 5.5.1 / 7.0, historical demography & proof engine
- **Deterministic validator & demography** (`scripts/gedcom_tool.py`, `scripts/demography.py`): pointer integrity, ancestor-cycle and `>2` bio-parent detection, dual-tier crisp/fuzzy biological bounds (Woodfield et al. non-twin IBI, Eijkemans maternal sterility, Hajnal marriage norms), Whipple/ABCC/Myers age-heaping, Fleury-Henry `MF/MO/EF/EO` family classes, pre-1900 completeness, and regional surname-stabilization cutoffs.
- **Proof Engine & Factoid prosopography** (`scripts/proof_engine.py`): proof-chain audit (`check`) with blast-radius ranking, sparse Cholesky inbreeding (Colleau $F$) and Cazes implex $I(g)$, two-layer `factoids` source-independence & cycle audit, living-safe relative `questions`, relationship + Wright's $F$ + Shared cM v4 calculator (`rel`), lossless byte-preserving `patch` (with Merge/Edit Risk Gate + unified diff + two-tier backups), multi-calendar `calendar` converter (Julian/Gregorian, French Republican, Hebrew gematria, Church Slavonic), SHA-256/MD5 media manifest + `verify-manifest`, printable `report` (`ahnentafel`, `family-book`), and `export` (`gramps-xml`, `gedcom7`, `json`, `csv`) / `bundle` (`.gdz`, `.gpkg`).
- **Self-contained SVG Fan Chart** (`scripts/gedcom_tool.py fan`): radial print-ready SVG ancestor charts with `--overlay gaps|xdna|collapse` and default living-person redaction.

### 2. Local genetic genealogy math
- **Population genetics & IBD suite** (`scripts/dna_triangulate.py`, `scripts/dna_advanced.py`): BanyanDNA-lite 22-chromosome sex-specific (Bhérer) + crossover-interference (Caballero) simulator with $\sqrt{f}$ Cholesky MVN (`banyan`), 2nd-degree CREST + Bonsai discriminator (`crest-2nd`), ERSA 2.0 / Durand pile-up filter (`filter-ibd`), DRUID ancestor IBD union (`ancestor-ibd`), `hapROH` consanguinity vs. endogamy audit (`roh-audit`), stratified NPE priors (`npe-prior`), Louvain+Leiden ICW clustering (`leiden-icw`), Fibonacci X-DNA filter (`xdna-filter`), Helgason-calibrated Y-DNA Poisson-Gamma TMRCA (`ydna-tmrca`), and 16-state 3-sibling Viterbi HMM Visual Phasing (`visual-phase`).
- **Everyday DNA workflows**: IBD segment triangulation across standard, Familio, MyHeritage, FTDNA, GEDmatch, and 23andMe exports, Leeds 90-400 cM clustering, parental subtraction (`subtract`), Y-SNP/mtDNA compatibility, and `.vcf`/`.vcf.gz` trio Mendelian screening & phasing.

### 3. Worldwide archives, probabilistic record linkage & IIIF
- **Global two-level regional hub** (`references/regions/INDEX.md`): modular routes across North America, UK/Ireland, Western/Northern/Eastern Europe, ex-USSR/Russian Empire (Russia, Ukraine, Belarus, Baltics, Moldova, Caucasus, Central Asia), Latin America, Middle East, East/South Asia, Africa, and diaspora communities, plus BCG Genealogical Proof Standard, FAN Club, elder oral-history protocols, and external genealogy MCP interop (Gramps, Open Archives, WikiTree, Geneanet, Geni, GEDKeeper).
- **Global probabilistic record linkage** (`scripts/match_score.py`): Fellegi-Sunter LLR with TF & polyphyletic surname priors, 2-step household-anchored `household-rank` (IPUMS MLP / ABE-EI), ABE homonym runner-up margin guard, lightweight Beider-Morse (BMPM), Daitch-Mokotoff Soundex, Double Metaphone, Jaro-Winkler, and 10 global naming systems.
- **Universal IIIF & archival OCR workflows** (`scripts/iiif_fetch.py`, `scripts/htr_search.py`, `scripts/bulk_ocr.py`, `scripts/scan_montage.py`, `scripts/gwar.py`, `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py`, `scripts/frontier_crawler.py`): SSRF-guarded IIIF v2/v3 fetcher (BnF Gallica, LOC, Vatican, Bodleian, British Library, Europeana, Polona, Riksarkivet, Digitalarkivet), pre-reform Cyrillic HTR search, Yandex Archive / AIS / Pamyat Naroda / GWAR workflows, FamilySearch GedcomX offline parser, and 4-tier Wikidata/Commons frontier crawler.

### 4. Interactive HTML atlas, photo restoration & crowdsourcing
- **Standalone static HTML atlas** (`scripts/build_atlas.py`): clickable parent/spouse/child tree navigation with solid vs. dashed proof-strength connectors, dedicated Photo Gallery, PAGE-level source citations, SVG place map, military/repression timeline, dated updates feed, 3-way photo lightbox (`Original | Restored | Color`) with FADGI/C2PA provenance badges, strict DOM/CSP safety, raw SNP `rsID` zero-leakage gate, and fail-closed living-person redaction.
- **Safe historical photo restoration** (`scripts/restore_photos.py`, `references/photo-restoration.md`): 7-category classification with hard blocks preventing generative edits on archival documents and artworks, deterministic OpenCV `baseline` or 2-step monochrome-then-colorization pipeline with human HTML QA gate, and `verify-restorations`.
- **Progressive-disclosure UX & evals** (`SKILL.md`, `references/blind-record-check.md`, `references/review-cards.md`, `evals/`): 4-path 5-minute onboarding, 3-bucket session summary, Human Review Cards, relatives crowdsourcing inbox (`scripts/inbox_tool.py`), and structural trigger + adversarial trap eval suites verified in CI.

## How to use with your agent

After installing the skill, open a dedicated folder for your family tree (outside this repository) and prompt your agent in English, Russian, or Ukrainian:

- **Start from plain text (no GEDCOM yet):**
  > *"My great-grandfather Petr Vetrov lived in Sosnovka (Voronezh Governorate) and was born around 1892. Start a canonical GEDCOM 5.5.1, search open online archives first in an iterative loop until you hit the online frontier, and queue login/CAPTCHA/paid portals for a joint pass."*
- **Audit an existing GEDCOM and publish a family-safe atlas:**
  > *"Validate `family.ged`, check proof chains, inbreeding, and homonyms, render a 4-generation `--overlay gaps` SVG fan chart, and build a public HTML atlas with all living relatives automatically redacted."*
- **Combine DNA exports with archival branches:**
  > *"Run parental subtraction on our Familio/MyHeritage match export for child kit `K1` and parent kit `K2`, cluster the 90-400 cM Leeds/Leiden window, and tie top matches to archival leads."*
- **Reconcile a relative's correction or photo:**
  > *"A cousin says grandma was born on 25 March 1892, while the metric book says 12 March 1892. Stage the note in the inbox, check the Julian-Gregorian offset, preserve both records without overwriting primary scans, and log an update."*

## Quickstart

### Install as an agent skill (recommended)

- **Universal (`agentskills.io` - Claude Code, Codex, Cursor, Antigravity, OpenClaw / Clawdbot, Grok Build, Copilot):**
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
# Validate GEDCOM 5.5.1 + historical demography diagnostics
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged

# Proof-chain audit, Colleau F, Cazes implex, and SVG fan chart
python3 scripts/gedcom_tool.py check examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@
python3 scripts/gedcom_tool.py fan examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@ --overlay gaps --out /tmp/fan.svg

# Export to Gramps XML or GEDCOM 7.0
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gramps-xml --out /tmp/family.gramps.xml
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gedcom7 --out /tmp/family.ged7

# Search the curated regional source catalog
python3 scripts/find_sources.py --region ukraine --record parish --year 1895

# Triangulate IBD DNA segments and check a raw trio VCF
python3 scripts/dna_triangulate.py ibd tests/fixtures/sample_dna_segments.csv --min-cm 10
python3 scripts/dna_triangulate.py trio-vcf tests/fixtures/sample_trio.vcf

# Parse a saved FamilySearch GedcomX JSON record offline
python3 scripts/familysearch_gedcomx.py tests/fixtures/sample_gedcomx.json
```

### Development & verification

```bash
bash scripts/maintain.sh
```

## Repository layout

- `SKILL.md` - concise progressive-disclosure agent skill entrypoint, core rules, workflow, and reference map.
- `references/` - modular worldwide regional, DNA, paleography, BCG GPS, and privacy guides (loaded on demand).
- `scripts/` - typed, testable Python CLI helpers + isolated `scripts/ca/` bundle for `gwar.mil.ru`.
- `examples/` - public historical showcase datasets (`examples/darwin_wedgwood/`).
- `tests/` & `evals/` - `pytest` suite using synthetic fixtures (`tests/fixtures/`) and CI trigger/trap evals.
- `LICENSE` - MIT License; see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for upstream attributions.

## Supported archives and terminology (EN / RU)

Covers historical and modern genealogy sources worldwide (North America, UK/Ireland, Western/Northern/Eastern Europe, Latin America, Middle East, Asia, Africa, diaspora) with deep specialized support for the Russian Empire and former USSR (Russia, Ukraine, Belarus, Moldova/Bessarabia, Baltics, Caucasus, Central Asia, Poland): parish metric books (*метрические книги*), revision lists (*ревизские сказки*), confession lists (*исповедные ведомости*), household and resettlement lists (*посемейные и переселенческие списки*), civil registry (*ЗАГС*), military and repression databases (*Память народа*, *GWAR*, *Открытый список*), neural-OCR portals (*Яндекс Архив*, *ГАНО*, *ГААК*, *ГАВО*, *ЦГИА СПб*, *ДАЧгО*), IIIF collections (Gallica, LOC, Vatican, Bodleian, Polona, Riksarkivet), FamilySearch unindexed films, GEDCOM 5.5.1 / 7.0 / Gramps XML, and local DNA triangulation (*ДНК-триангуляция*, Familio, MyHeritage, FTDNA, GEDmatch, 23andMe, VCF trio).

## License & attribution

Released under the [MIT License](LICENSE). Made by [Victor Kuznetsov](https://wiltodelta.com/).

Portions of the regional source catalog, specialized regional/method guides, anti-trap verification rules, isolated GWAR TLS CA bundle, and CLI helper designs are adapted under the MIT License from [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). We also acknowledge [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) by Dmitrii Ilenkov for inspiring our separate archive-request checklist and resumable OCR design.
