# Changelog

All notable changes to `genealogy-research-skill` are documented in this file.

## [4.2.5] - 2027-01-02

### Security
- Require [Pillow 13.1.0](https://github.com/python-pillow/Pillow/releases/tag/13.1.0) or later for photo restoration and scan montages. It fixes a buffer overflow when resizing images and a crash in ImageMath.

## [4.2.4] - 2026-12-30

### Improved
- **Clearer GitHub presentation and showcase (`README.md`, `examples/darwin_wedgwood/README.md`)**: Added a plain-AI-chat comparison table, embedded the Darwin-Wedgwood ancestor fan chart in the README, and added a guide for the Darwin-Wedgwood showcase folder.
- **Global GitHub discovery topics (`release-meta.json`)**: Updated repository topics to highlight `genetic-genealogy` and `photo-restoration` alongside global archive, GEDCOM, DNA, and agent-skill keywords.
- **Try it live**: Explore the updated interactive family atlas, offline place map, photo restoration viewer, and ancestor fan charts at https://wiltodelta.com/projects/genealogy-research-skill/demo/.

## [4.2.3] - 2026-12-30

### Fixed & Improved
- **Keyboard navigation and accessibility across the family atlas**: Added full keyboard control for switching tabs, panning and zooming the family tree, inspecting places on the map, and opening or closing photos, with larger click targets and high-contrast / reduced-motion support.
- **Complete Russian atlas interface (`--lang ru`)**: Localized dossier sections, summary line, legends, search placeholders, lightbox controls, and empty-state messages end to end.
- **Mobile-friendly dark-mode photo restoration QA page**: Added responsive layout, dark mode, and clean narrow-screen rendering (`320px` and `390px`) with zero horizontal overflow.
- **Accessible, balanced ancestor fan charts**: Added SVG `<title>`/`<desc>` accessibility labels and balanced chart proportions across generation counts.

## [4.2.2] - 2026-12-30

### Fixed
- Check network destinations and limit downloads when fetching records from external archives.
- Validate archive paths before copying photos into a family atlas. Keep restored photos separate from the originals.
- Search the atlas by birth or death place and stop dragging when a pointer gesture is canceled.
- Keep photo controls reachable on small screens. Open photos by keyboard and return focus to the photo when the viewer closes.

## [4.2.1] - 2026-12-29

### Improved
- **Concise Website Copy (`website-content.json`)**: Shortened the website introduction and trimmed feature summaries to four brief cards matching the rest of `wiltodelta.com`, keeping detailed guides and examples on GitHub.

## [4.2.0] - 2026-12-29

### Improved
- **Plain-Language Presentation for Everyday Researchers (`README.md`, `website-content.json`, plugin manifests)**: Rewrote the README, website summary, and all 5 platform plugin descriptions around clear everyday tasks (starting from family notes, importing trees from Ancestry/MyHeritage/FamilySearch/Gramps, checking old records, and connecting DNA match lists), added a 3-step beginner setup guide for first-time terminal users, and tucked raw GEDCOM/CLI snippets under collapsible sections.
- **Single Source of Truth & Automated Release Pipeline (`release-meta.json`, `scripts/sync_release_surfaces.py`, `.github/workflows/release.yml`)**: Centralized version, descriptions, URLs, prompts, keywords, and GitHub topics in `release-meta.json`, added `--write --rebuild-demos` and `--check` enforcement in `scripts/maintain.sh` and CI (including `website-content.json` validation and `examples/darwin_wedgwood/demo/demo-meta.json` generation), and added an automated tag-triggered GitHub Release workflow.
- **Explicit Host Safety Boundaries (`SKILL.md`, `references/autonomous-frontier.md`)**: Clarified that every research pass runs only when invoked by the user with no background daemons, cron jobs, or system services.

## [4.1.1] - 2026-12-29

### Improved
- **Offline Geographic Place Map (`scripts/build_atlas.py`, `scripts/data/world_countries_50m.json.gz`)**: Added Public Domain Natural Earth 50m coastlines and country borders (automatically sliced per atlas viewport with `cos(midLat)` projection), deterministic marker de-clustering for dense regions, round-degree graticule ticks, collision-checked country labels, and clickable resident lists with `+N more` overflow indicators.
- **Accurate Provenance & Citation Labels (`scripts/build_atlas.py`)**: Distinguished deterministic tonal cleanup (`FADGI/C2PA: Deterministic tonal cleanup`) from generative AI restoration in the lightbox, aligned tree legend wording (`2+ sources cited` / `0-1 source cited`) and map legend (`Connections between recorded places`), and refined dossier typography.
- **Reader-First Documentation & Visual Identity (`README.md`, `docs/`, `assets/`, `website-content.json`)**: Reorganized `README.md` with immediate install, native Markdown Petr Vetrov homonym example, reproducible `--copy-media-from` Quickstart, paired light/dark atlas/map/lightbox screenshots, a redesigned archival `assets/icon.svg` and `assets/social-preview.png`, and split deep technical/scientific references into `docs/cli-and-architecture.md` and `docs/scientific-methods.md`.

## [4.1.0] - 2026-12-28

### Added & Upgraded
- **Interactive Visual Family Tree Atlas (`scripts/build_atlas.py`)**: Upgraded the standalone HTML atlas from a text directory to a pan/zoom generational family tree canvas with archival light/dark styling, generation ruler bands, crossing-free barycenter ancestor alignment, marriage year labels, portrait cards with pedigree-collapse (`Shared`) and proof-strength indicators, a docked Person Dossier panel, and a collision-free SVG Place Map.
- **Public-Domain Portrait Showcase (`examples/darwin_wedgwood/`)**: Added 10 verified Public Domain Wikimedia Commons portraits (WebP) plus a deterministic restored derivative of Charles Darwin's 1854 photograph (`restoration_manifest.json`) demonstrating the interactive `Original | Restored` lightbox toggle and FADGI/C2PA provenance badges.

## [4.0.1] - 2026-12-28

### Added & Improved
- **Public Showcase & Visual Previews (`examples/darwin_wedgwood/`, `assets/`)**: Added the verified historical Darwin-Wedgwood pedigree (`1730-1943`, Colleau $F = 0.0625$, generation-3 Cazes implex $I(3) = 0.25$) along with CLI-generated interactive HTML atlases, radial SVG ancestor fan charts (`collapse`, `gaps`, `xdna`), PNG preview screenshots, and a `1280x640` social preview card.
- **Global v4 Documentation & Website Sync (`README.md`, `README.ru.md`, `website-content.json`)**: Refreshed both English and Russian READMEs for Global v4 with visual previews and live demo links on `wiltodelta.com`, and updated `website-content.json` for automatic release sync.

## [4.0.0] - 2026-12-27

### Added (Peer-Reviewed Scientific Upgrade)
- **Historical Demography & Scalable DAG Engine (`scripts/demography.py`, `gedcom_tool.py`, `proof_engine.py`)**:
  - Dual-tier crisp vs. fuzzy demographic validation (Woodfield et al. 2018): non-twin inter-birth intervals (`<240` d crisp error; `240-299` d or `>60` mo pre-1920 fuzzy warning), natural maternal sterility bounds (Eijkemans et al. 2014), homonymous sibling reuse, Hajnal-zone marriage norms, and multiple biological `FAMC` rejection.
  - Corpus quality diagnostics in `validate`: Whipple's Index, ABCC, Myers' Blended Index, Fleury-Henry `MF/MO/EF/EO` family classes, pre-1900 infant mortality/sex-ratio completeness audit, and regional surname-stabilization cutoffs (1787/1804/1861/1875/1909/1934).
  - $O(n)$-memory sparse Cholesky inbreeding $F$ (Colleau/Meuwissen-Luo) and per-generation implex $I(g)$ (Cazes & Cazes 1996) in `check`, plus Merge/Edit Risk Gate (`--force-risk` override) in `patch`.
- **Household Record Linkage, BMPM & Factoid Prosopography (`match_score.py`, `proof_engine.py`)**:
  - Two-step household-anchored linkage (`household-rank`, IPUMS MLP / ABE-EI pattern) resolving maiden-to-married surname transitions and co-resident children.
  - Language-conditioned phonetic token sets (lightweight BMPM) and polyphyletic vs. monophyletic surname frequency priors (King & Jobling 2009).
  - Two-layer `Factoid / Persona` dependency auditor (`gedcom_tool.py factoids`) detecting circular `derived_from` chains, unresolved claim conflicts, and zero-weight derivative/user-tree echo chambers.
- **Population Genetics v2 (`dna_advanced.py`, `dna_triangulate.py`)**:
  - Bhérer et al. (2017) 1.6x sex-specific recombination scaling + Caballero et al. (2019) gamma-renewal crossover interference in `banyan`.
  - New CLI commands: `crest-2nd` (CREST + Bonsai 2nd-degree discriminator), `filter-ibd` (Durand/ancIBD/ERSA 2.0 pile-up mask), `ancestor-ibd` (DRUID interval union), `roh-audit` (`hapROH` consanguinity vs. endogamy), `npe-prior` (Larmuseau 2019 / Kaplanis 2018), and Helgason (2015) `--callable-bp` / `--palindromic-bp` Y-DNA TMRCA calibration.
- **Atlas C2PA Provenance, Uncertainty & Protocols (`build_atlas.py`, `references/`)**:
  - FADGI/C2PA provenance badges in photo lightbox (`Archival scan` vs. `compositeWithTrainedAlgorithmicMedia`), temporal uncertainty CSS, and raw SNP rsID zero-leakage gate in `verify_atlas_isolation`.
  - Updated paleography (HTR-vs-VLM routing, CATMuS/NFD, no blind LLM post-OCR), photo-restoration (biometric comparison ban on AI copies), DNA, and diplomatics/ICD10h references.

## [3.2.0] - 2026-12-27

### Fixed & Hardened — Full-Repository Second-Opinion Council Audit
- **Privacy & Publication Isolation (`scripts/gedcom_tool.py`, `scripts/build_atlas.py`, `scripts/__init__.py`):**
  - Replaced unsafe `.lstrip("./")` path stripping with `strip_dot_slash_prefix` (preserving `..` traversal segments for rejection and `.hidden` filenames).
  - Made `build_bundle(..., redact_living=True)` perform document redaction internally (not only in CLI), pruned living-only top-level `SOUR` records, stripped living-linked `OBJE` pointers from surviving deceased and `FAM` records, and tightened `_has_confirmed_death` to reject `1 NO DEAT` and note-only bare `1 DEAT` structures.
  - Normalized and validated `--exclude-id` in `build_atlas.py` and `people_ids` in `record_update` / `build_atlas_data`, and restricted `restorations_map` strictly to surviving public media sources.
  - Fixed `CONC` on empty-valued parent lines in `export_gedcom7` (`1 NOTE Hello` instead of `1 NOTEHello`), added `oral-testimony` to `EVIDENCE_STATUS_RE`, and expanded `.gitignore` for generated backups/manifests/crawler state.
- **Security & Crawler Integrity (`scripts/iiif_fetch.py`, `scripts/inbox_tool.py`, `scripts/frontier_crawler.py`):**
  - Hardened `validate_public_http_url` with `not ip.is_global` + IPv4-mapped IPv6 unwrapping (blocking RFC 6598 CGNAT `100.64.0.0/10`) and null-safe IIIF manifest parsing.
  - Fixed `inbox_tool.py archive_patch` to check `is_symlink()` *before* `.resolve()`.
  - Fixed `frontier_crawler.py` to skip occupied parent roles (no duplicate `FAMC`), record `spouse` family IDs in `seed_sum["fams"]`, and skip living Wikidata neighbors.
- **Proof, Linkage & DNA Polish (`scripts/proof_engine.py`, `scripts/match_score.py`, `scripts/dna_triangulate.py`):**
  - Ignored unresolved `@S...@` pointers in `_grade_parent_edge`, required explicit `sex == "F"` + biological parentage on `fan --overlay xdna`, defaulted `visual-phase --recomb-prob` to `None` (enabling Haldane distance-scaled transitions from CLI), added Polish `-ski`/`-ska`/`-cki`/`-cka` stems, `birth_year` bool/string guards, and `--min-discriminators` to `match_score.py rank`.
- **Manifests & Test Hygiene:** Updated `.codex-plugin/plugin.json` `longDescription` to Global scope, expanded recursive link checks to uppercase paths (`INDEX.md`), upgraded homonym CLI eval to run `match_score.py rank`, and renamed all test functions to subsystem names (89 tests).

## [3.1.0] - 2026-12-27

### Added & Hardened — Crawler Safety, IIIF SSRF Guard, GEDCOM 7.0 & Executable Evals
- **Autonomous Frontier Crawler (`scripts/frontier_crawler.py`):** Removed synthesized `1 DEAT Y` fabrication for pre-1915 births, anchored new `INDI` insertion before `0 TRLR` when no `FAM` exists, and stopped marking failed remote fetches as permanently enriched.
- **IIIF Security & Collection Support (`scripts/iiif_fetch.py`):** Added SSRF/private-IP destination blocking on initial requests and redirects, bounded stream reads (`10 MB` manifest / `100 MB` image), HTML/JSON error-page content-type rejection, dynamic `__version__` User-Agent, and explicit IIIF v3 `Collection` manifest detection.
- **GEDCOM Pipeline & Ergonomics (`scripts/gedcom_tool.py`, `scripts/dna_triangulate.py`, `SKILL.md`):**
  - Made `--root` optional (auto-detected) on `check`, `questions`, and `fan`.
  - Added `--gedcom <tree.ged>` direct ingestion to `dna_triangulate.py xdna-filter` (biological parentage only).
  - Fixed `build_bundle` relative `--media-dir` resolution crash with `--restorations`, safe `\r\n|\r|\n` line splitting in `parse_gedcom`, multi-generation descendant inference in `is_living`, and GEDCOM 7.0 `JULIAN` dates, IANA `FORM` MIME types, and uppercase `RESN` normalization.
- **Recursive Hygiene & Executable CLI Evals (`tests/test_evals_and_hygiene.py`):** Verified every `references/**/*.md` link recursively, verified global scope across all 5 plugin manifests, and added executable CLI golden-workflow checks for `evals/trigger_matrix.json`.

## [3.0.2] - 2026-12-27

### Fixed — Cross-Model Flagship Council P0 Audit Fixes
- **HTML Atlas (`scripts/build_atlas.py`):** Defined missing `focusPerson(pid)` (fixing `ReferenceError` on Photo Gallery clicks) and filtered `living_media_paths` out of deceased individuals' media so shared living/deceased family photos never leak into shared/public atlases.
- **Proof Engine, Patcher & Calendars (`scripts/proof_engine.py`, `scripts/gedcom_tool.py`):**
  - `check_proof_chains` now reports every non-proved ancestor edge (no longer masking deeper weak links behind an unproved root).
  - `_parent_edges` / `calculate_relationship` exclude `PEDI ADOPTED`/`FOSTER`/`SEALING` from biological kinship, reject ancestor cycles explicitly, avoid mixing parents across two `FAMC` records, align `2nd Great-Grandparent` with `SHARED_CM_V4`, and skip ordinary single-couple v4 outlier flagging on double cousins / inbred pedigrees.
  - `patch_gedcom_lossless` is now strictly byte-preserving (preserves original encoding, BOM, CRLF/LF, file mode, validates tags against `^[A-Z0-9_]+$`, and appends repeatable `SOUR`/`NOTE`/`OBJE` subtags without clobbering existing citations).
  - Added `french_republican_to_gregorian` (wired into `gedcom_tool.py calendar --to gregorian`), fixed Hebrew `ה׳` thousands prefix & `לפ״ק` suffix, and added Church Slavonic `ҁ`/`ѿ`/combining titlo handling.
- **Probabilistic Record Linkage (`scripts/match_score.py`):** Added native Unicode fallback so identical Hebrew/Arabic/CJK names match positively instead of scoring `-8.77` mismatch; unified Slavic `-ский/-ская` stems; made Hispanic surname matching positional (paternal-first); fixed shadowed `schd` and added `tch` in Daitch-Mokotoff; fixed shadowed `initial` branch; enforced Blind Record Check `accept` gate (`>=2` non-name discriminators + zero sex/year conflicts) and wired `--surname-freq` into `rank`.
- **Next-Gen DNA Math (`scripts/dna_advanced.py`, `scripts/dna_triangulate.py`):** Fixed Newman-Girvan weighted modularity (`Q == 0.0` on single-edge graph); added `--proband`/`--exclude`/`--min-icw-cm` to `leiden-icw`; upgraded `visual_phase_siblings` to the exact 16-state factored meiosis Viterbi HMM covering all 10 observable IBD triples; switched `ydna_tmrca` to a weak prior (`prior_beta_years=1e6`) + `mle_years`; auto-registered implicit founders and flipped `bf_best_vs_candidate >= 1.0` in `banyan`.
- **Global Routing & Manifests:** Updated all 5 plugin manifests to global scope, expanded `scripts/find_sources.py` `REGIONS` worldwide, fixed the broken link in `references/regions/INDEX.md`, and clarified `README.md` CI eval wording.

## [3.0.1] - 2026-12-27

### Fixed & Hardened
- **Kinship `expected_shared_cm` accuracy (`scripts/proof_engine.py`):** Fixed 2x underestimate on non-inbred relationships (`Parent/Child` now reports `3485.0 cM` and aligns with Shared cM Project v4 / $4 \phi \times 3485$).
- **Living-person redaction in `questions` & `fan` (`scripts/proof_engine.py`, `scripts/gedcom_tool.py`):** Eliminated living child/root name leakage in interview prompts and added default living-person redaction to `gedcom_tool.py fan` (`--include-living` to override).
- **SVG Ancestor Fan Chart visual layout (`scripts/proof_engine.py`):** Stacked 2-line surname-preserving labels with birth-death years, radial text orientation on outer generations (`g >= 4`) eliminating wedge overflow, and overlay-specific legends (`gaps`, `xdna`, `collapse`).
- **Deepened test suite (81 tests):** Added pedigree-collapse inbreeding ($F = 1/16$), 3-relative multivariate Cholesky BanyanDNA-lite, living-privacy guards, conflict/threshold/pagination error tests, and `capsys` JSON output verification across all new CLI subcommands.

## [3.0.0] - 2026-12-27

### Added — Progressive-Disclosure Architecture, Blind Record Check & Eval Suite
- **Progressive-Disclosure `SKILL.md` (<200 lines) & 5-Minute Onboarding:**
  - Added **4-Path 5-Minute Zero-Friction Onboarding** (GEDCOM, names/stories, scans/photos, or DNA exports) and **3-Bucket Closing UX** (Confirmed & Cited, Open Leads & Review Cards, Questions for Living Relatives).
  - Added two-level global routing hub [`references/regions/INDEX.md`](references/regions/INDEX.md) mapping every world region, naming system, calendar, and top free archive to its deep-dive guide.
- **Blind Record Check & Human Review Cards:**
  - Added [`references/blind-record-check.md`](references/blind-record-check.md) (5-step independent verification gate combining ≥2 non-trivial facts, `match_score.py rank` ABE guard, and `research-log` rejected-match discipline).
  - Added [`references/review-cards.md`](references/review-cards.md) (structured decision cards for homonyms, `[?]` paleography, DNA forks, and photo restoration QA).
- **Expanded CI Eval Suite (`evals/` + `tests/test_evals_and_hygiene.py`):**
  - Added `evals/trigger_matrix.json` (10 global positive triggers + 6 out-of-scope negative triggers) and `evals/trap_scenarios.json` (circular `independence_group`, living-person redaction, homonym merge, VLM blind self-correction, and archival-document restoration traps), enforced automatically in pytest CI.

## [2.3.0] - 2026-12-27

### Added — Next-Gen DNA Math, SVG Fan Chart & Full GEDCOM 7.0
- **Next-Gen DNA Math (`scripts/dna_advanced.py` + `scripts/dna_triangulate.py` + `tests/test_dna_advanced.py`):**
  - `banyan`: BanyanDNA-lite 22-autosome recombination simulator + $\sqrt{f}$ Cholesky multivariate-normal (MVN) hypothesis ranking with Bayes factors and posterior probabilities.
  - `leiden-icw`: Louvain + Leiden connectivity-refined ICW community detection with configurable resolution parameter $\gamma$ (`--resolution`) for endogamous populations.
  - `xdna-filter`: Fibonacci X-DNA eligible-ancestor path filter enforcing the genetic no-`M -> M` transmission rule.
  - `ydna-tmrca`: Y-DNA Poisson-Gamma TMRCA estimator with analytical mean and 95% credible interval (`bigy700` 83.3 yrs/SNP and `yfull` 144.4 yrs/SNP presets).
  - `visual-phase`: Viterbi HMM 3-sibling Visual Phasing inferring grandparental recombination breakpoints across noisy IBD windows.
- **Self-Contained SVG Ancestor Fan Chart (`gedcom_tool.py fan` + `scripts/proof_engine.py`):**
  - Renders print-ready radial SVG ancestor fan charts with `--overlay gaps` (proved/single-source/weak/missing), `--overlay xdna` (Fibonacci X-DNA), and `--overlay collapse` (pedigree collapse).
  - Added solid vs. dashed proof-strength borders on parent connectors in the interactive HTML Atlas (`scripts/build_atlas.py`).
- **Full GEDCOM 7.0 Export (`gedcom_tool.py export --format gedcom7`):**
  - Emits `1 SCHMA` declarations for custom extension tags, preserves `EXID`/`TYPE` and `MEDI`, converts invalid `NO CHIL` to `1 NCHI 0` per GEDCOM 7.0 spec, and normalizes `ADOP`/`FOST`/`BIRTH` on `FAMC` `PEDI`.

## [2.2.0] - 2026-12-27

### Added — Global Probabilistic Linkage, IIIF & Paleography 2.0
- **Global Probabilistic Record Linkage (`scripts/match_score.py` + `tests/test_match_score.py`):**
  - Multi-branch **Daitch-Mokotoff Soundex** (6-digit codes for Eastern European / Ashkenazi / German surnames), compact **Double Metaphone**, and **Jaro-Winkler** similarity.
  - **10 global naming-system normalizers:** `slavic`, `hispanic`, `nordic`, `germanic`, `ashkenazi`, `scottish_irish`, `arabic`, `east_asian`, `dutch`, and `french`.
  - **Fellegi-Sunter** log-likelihood ratio (`llr_bits` + posterior probability) with surname term-frequency (TF) weight adjustment and **Abramitzky-Boustan-Eriksson (ABE)** homonym runner-up margin guard (`rank`).
- **Universal IIIF Fetcher (`scripts/iiif_fetch.py` + `tests/test_iiif_fetch.py`):**
  - Parses IIIF Presentation API v2 and v3 manifests, detects 12 major national libraries/archives, builds Image API v2/v3 full/preview/crop URLs, and provides a polite `--dry-run`-first downloader.
- **2025-2026 Paleography & Open API Reference Upgrades:**
  - `references/paleography-and-scans.md`: HTR vs. VLM decision matrix, mandatory two-pass diplomatic transcription prompt (`temperature=0`, CATMuS discipline, no blind self-correction), and script cheat sheets (German Kurrent, English Secretary Hand, Ecclesiastical Latin, Hebrew/Yiddish, Church Slavonic numerals, Ottoman/CJK).
  - `references/western-northern-europe.md` & `references/autonomous-frontier.md`: added France INSEE MatchID, Germany GOV Historical Gazetteer, World Historical Gazetteer, Netherlands Delpher SRU, Czechia ActaPublica/DigiArchiv, Hungary Hungaricana, Australia Trove v3, and New Zealand DigitalNZ/Papers Past.

## [2.1.0] - 2026-12-27

### Added — Proof Engine & Safe GEDCOM
- **Deterministic Proof-Chain Auditor (`gedcom_tool.py check` + `scripts/proof_engine.py`):**
  - Grades every ancestor link (`proved`, `single-source`, `weak`) using event-level `independence_group` counts and computes each weak link's **blast radius** (number of ancestor nodes depending on it) plus pedigree-collapse warnings.
- **Relative Interview Question Generator (`gedcom_tool.py questions`):**
  - Generates printable Markdown interview sheets grouped by paternal/maternal line directly from GEDCOM gaps and weak proof links, automatically excluding living individuals.
- **Relationship, Kinship & Shared cM v4 Calculator (`gedcom_tool.py rel`):**
  - Computes exact multi-path Wright's kinship coefficient, inbreeding coefficient $F$, lowest common ancestors (LCAs), English relationship labels (including half-relationships and pedigree collapse), and Shared cM Project v4 plausibility assessment (`--cm`).
- **Lossless Byte-Preserving GEDCOM Patcher (`gedcom_tool.py patch`):**
  - Edits a target record in place without reformatting unrelated lines, previews a unified diff by default (`--apply` to write), validates syntax before replacing atomically, and maintains two-tier backups (`.before-patch.ged` + `.bak`).
- **Multi-Calendar & Numeral Decoders (`gedcom_tool.py calendar --to ...`):**
  - Added `french-republican` (exact historical equinox-year starts 1792-1805), `hebrew-gematria` (gravestone year decoding, e.g. `תרפ״ג` -> `5683` -> `1922/1923`), and `cyrillic-numeral` (Church Slavonic Byzantine AM years, e.g. `҂зрчз` -> `7197` -> `1688/1689`).

## [2.0.0] - 2026-12-27

### Added — Global Edition
- **Worldwide modular regional guides (`references/`):**
  - `references/north-america.md` (US & Canada: NARA, 1950 Census, Chronicling America, Reclaim The Records, SS-5, Library and Archives Canada, BAnQ).
  - `references/uk-ireland.md` (FreeBMD/FreeREG/FreeCEN, GRO, TNA UK, ScotlandsPeople, IrishGenealogy.ie, NLI Catholic registers).
  - `references/western-northern-europe.md` (France *Archives Départementales*, Germany/Austria Matricula Online, Italy Portale Antenati, Spain PARES, Netherlands/Belgium Open Archives & WieWasWie, Sweden Riksarkivet, Norway Digitalarkivet).
  - `references/latin-america-middle-east-asia-africa.md` (Latin America double-surname rules & FamilySearch/PARES, Ottoman State Archives, Israel State Archives, Chinese *Jiapu*, Japanese *Koseki*, Korean *Jokbo*, Indian Panda/FIBIS, North Africa ANOM, South Africa NASA/eGGSA).
- **World-class methodology & ecosystem guides:**
  - `references/methodology-gps-fan.md` (BCG Genealogical Proof Standard, FAN Club method, and FamilySearch Full-Text Search AI-HTR workflow).
  - `references/oral-history-interviews.md` (structured elder interview question bank, audio/voice-note intake, `oral-testimony` grading, and privacy/consent rules).
  - `references/mcp-ecosystem.md` (seamless interoperability with Gramps, Open Archives, WikiTree, Geneanet, Geni, and GEDKeeper MCP servers plus Domorium, Topola, Betty, Tropy, and Zotero).
- **Structured JSON/CSV exports & printable reports (`scripts/gedcom_tool.py`):**
  - `export --format json|csv` preserving fuzzy GEDCOM dates with default living-person redaction.
  - `report --root @I...@ --format ahnentafel|family-book` generating printable Markdown Ahnentafel tables and generation-by-generation Family History Books.
- **Interactive HTML Atlas v2 Photo Gallery (`scripts/build_atlas.py`):**
  - Added dedicated **Photo Gallery** tab (`#panel-gallery`) with live search, `preferredMediaSrc` restored/colorized badges, lightbox viewing, click-to-jump-to-person, and automatic living-person exclusion.

## [1.3.0] - 2026-12-27

### Added
- **Hardened GEDCOM 5.5.1 validator** (`scripts/gedcom_tool.py` + `tests/test_gedcom_tool.py`):
  - Ancestor cycle detection (`FAMC -> HUSB/WIFE` own-ancestor loops).
  - Exact calendar-date validation for `DD MON YYYY` dates (catching impossible dates such as `30 FEB`, `31 APR`, and Gregorian `29 FEB 1900` while accepting Julian `@#DJULIAN@ 29 FEB 1900`).
  - Empty `FAM` record warnings and trailing-record-after-`TRLR` errors.
- **Expanded international & open-API source catalog** (`references/`):
  - `references/seed-sources.md` & `references/germans-mennonites-diaspora.md`: added Matricula Online, Portale Antenati, Chronicling America, Reclaim The Records, Europeana & API, Open Archives (`openarch.nl`), Internet Archive Genealogy, WikiTree & API, mitoYDNA, and DNA Painter.
  - `references/dna-genealogy.md`: added `mitoYDNA` for free open Y-DNA/mtDNA matching.
  - `references/paleography-and-scans.md`: added self-hosted open-source HTR/OCR alternatives `eScriptorium` and `OCR4all` (PAGE XML / ALTO output compatible with `scripts/htr_search.py`).
  - `references/photo-search.md`: added Europeana as a European museum portrait counterpart to Goskatalog.
  - `references/autonomous-frontier.md`: documented open APIs for agentic discovery beyond Wikidata (`WikiTree API`, `Chronicling America API`, `Europeana Search API`, `Open Archives API`).

## [1.2.0] - 2026-12-23

### Added
- **Generic 4-tier prioritized frontier crawler** (`scripts/frontier_crawler.py` + `tests/test_frontier_crawler.py` + `references/autonomous-frontier.md`):
  - Works on any standard UTF-8 GEDCOM 5.5.1 file using Python stdlib only for HTTP (`urllib.request`, optional `Pillow`), anchored on one or more focal `--roots` IDs.
  - Enforces four strict priority tiers (`direct_discover` -> `direct_enrich` -> `side_discover` -> `side_enrich`): direct ancestors of all focal users first, people discovery before heavy detail fetches, and undirected BFS distance ordering for collateral branches.
  - Built-in verification gates: `P31=Q5` human check, biological parent-child age gap (`14-75` years), pre-1918 Julian-to-Gregorian date conversion, deduplication by Wikidata QID and `(given, surname, birth_year +-1)`, Commons `imageinfo` (`iiurlwidth=900`) open-license portrait verification with a multilingual non-portrait filename filter, atomic state persistence (`frontier_state.json`), and `--dry-run` default (`--apply` required to write).
  - Documents scheduled agentic frontier workflows (isolated detached git worktree, unrestricted archival/web source discovery within safety rules, and human-in-the-loop CAPTCHA/login handoff via `attention.json`).
- **Museum, Commons, and WWII archival workflows**:
  - `references/photo-search.md`: Goskatalog RF (`goskatalog.ru`) museum portrait search & GEDCOM single-line title sanitization, plus Wikimedia Commons `imageinfo` (`iiurlwidth=900`) and multilingual non-portrait avatar filtering.
  - `references/modern-archives.md`: lightweight Next.js SSR (`__NEXT_DATA__`) batch triage for `yandex.ru/archive/search` and complementary WWII verification via `1418museum.ru` and `poisk.re`.
  - `references/gedcom-pipeline.md`: wave-based GEDCOM quality audit checklist (pre-1918 Julian -> Gregorian standardization, `DEAT Y` cleanup, single-line tag sanitization, and portrait avatar audit).

## [1.1.0] - 2026-12-20

### Added
- **Historical photo restoration & delicate colorization pipeline** (`scripts/restore_photos.py` + `tests/test_restore_photos.py`):
  - `inventory`: classifies images under `media/photos/` into 7 categories with hard safety guards (`BLOCKED_CATEGORIES`) blocking `archival_document` and `artwork_or_artifact`, combined HSV + CIELAB (`a_std > 3.8`, `b_std > 5.5` on 256x256) color detection for warm-palette modern photos, and degradation hints (`sepia_or_yellowed`, 2D FFT `halftone_screen`, Laplacian `soft_focus_or_blur`, `low_resolution`).
  - `baseline`: deterministic local OpenCV restoration (optional FFT halftone descreening, gentle NLM denoise, CLAHE, subtle unsharp mask, monochrome neutralization) with `--dry-run` and sidecar JSON provenance without modifying canonical originals.
  - `restore`: two-step Gemini / Nano Banana (`gemini-2.5-flash-image`) pipeline (Pass 1 monochrome restoration with facial identity lock and vintage silver-gelatin grain; Pass 2 delicate period-accurate colorization built from Pass 1), reusing one `genai.Client` across a batch, refusing blocked categories even in `--dry-run`, and generating optional side-by-side HTML visual QA pages (`--qa-html`).
  - `promote`: converts human-approved images into bounded-size WebP (`quality=88`, max `1600 px` long edge, hashed in memory via `BytesIO`) under `media/restored/` and `media/colorized/`, registering them in `restoration_manifest.json` (`schema_version: "1.0"`, `default_view: "restored"`).
  - `sync-cutouts`: derives bounded `512x512` WebP avatar cutouts from promoted parent photos using `parent_rin` and `crops[].position` boxes.
- **Atlas & archive integration**:
  - `scripts/build_atlas.py`: optional `--restorations`, `--lang en|ru`, and `--copy-media-from` flags; attaches top-level `restorations` map without mutating `people[*].media`; uses `preferredMediaSrc(src)` across avatars, map cards, gallery thumbnails (`Restored · Color` / `ЧБ · Цвет` badge), and updates feed; adds localized 3-way photo lightbox (`Original | Restored | Color`) defaulting to `Restored` with a canonical-original disclaimer and automatic hiding for archival documents or photos without derivatives.
  - `scripts/gedcom_tool.py`: new `verify-restorations` subcommand validating `restoration_manifest.json` source RIN/path/SHA-256 parity, blocked-category guards, path prefixes (`media/restored/`, `media/colorized/`), and derivative byte sizes/checksums; `bundle --restorations` includes referenced restored/colorized derivatives while excluding living people's media.
- **Documentation**: added `references/photo-restoration.md` and updated `SKILL.md`, `references/gedcom-pipeline.md`, `references/photo-search.md`, `README.md`, `README.ru.md`, and `website-content.json`.
- Optional `restoration` extra in `pyproject.toml` (`pillow`, `numpy`, `opencv-python-headless`, `google-genai`).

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
