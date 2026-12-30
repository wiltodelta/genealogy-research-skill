# Scientific Methods & Local Engines

Detailed inventory of the peer-reviewed historical demography, record linkage, population-genetics, and privacy-verification engines bundled inside `genealogy-research-skill`.

## 1. Historical demography & proof engine

- **Deterministic validator & demography** (`scripts/gedcom_tool.py`, `scripts/demography.py`):
  - Pointer integrity, ancestor-cycle detection, and `>2` biological-parent rejection.
  - Dual-tier crisp vs. fuzzy biological bounds (Woodfield et al. non-twin inter-birth intervals, Eijkemans et al. natural maternal sterility bounds, homonymous sibling reuse, Hajnal-zone marriage norms).
  - Corpus quality diagnostics: Whipple's Index, ABCC, Myers' Blended Index, Fleury-Henry `MF/MO/EF/EO` family classes, pre-1900 infant mortality/sex-ratio completeness audit, and regional surname-stabilization cutoffs.
- **Proof Engine & Factoid prosopography** (`scripts/proof_engine.py`):
  - Proof-chain audit (`check`) with blast-radius ranking.
  - $O(n)$-memory sparse Cholesky inbreeding (Colleau $F$) and per-generation Cazes implex $I(g)$.
  - Two-layer `factoids` source-independence and cycle auditor preventing derivative user-tree echo chambers.
  - Lossless byte-preserving `patch` with Merge/Edit Risk Gate (`--force-risk` override), unified diff preview, and two-tier backups.
  - Multi-calendar `calendar` converter (Julian/Gregorian, French Republican, Hebrew gematria, Church Slavonic), SHA-256/MD5 media manifest + `verify-manifest`, printable `report` (`ahnentafel`, `family-book`), and `export` / `bundle` (`.gdz`, `.gpkg`).

## 2. Local genetic genealogy math

- **Population genetics & IBD suite** (`scripts/dna_triangulate.py`, `scripts/dna_advanced.py`):
  - BanyanDNA-lite 22-chromosome sex-specific (Bhérer) + crossover-interference (Caballero) simulator with $\sqrt{f}$ Cholesky MVN (`banyan`).
  - 2nd-degree CREST + Bonsai discriminator (`crest-2nd`).
  - ERSA 2.0 / Durand pile-up filter (`filter-ibd`) and DRUID ancestor IBD union (`ancestor-ibd`).
  - `hapROH` consanguinity vs. endogamy audit (`roh-audit`) and stratified NPE priors (`npe-prior`).
  - Louvain + Leiden ICW clustering (`leiden-icw`), Fibonacci X-DNA filter (`xdna-filter`), Helgason-calibrated Y-DNA Poisson-Gamma TMRCA (`ydna-tmrca`), and 16-state 3-sibling Viterbi HMM Visual Phasing (`visual-phase`).
- **Everyday DNA workflows**: IBD segment triangulation across standard, Familio, MyHeritage, FTDNA, GEDmatch, and 23andMe exports, Leeds 90-400 cM clustering, parental subtraction (`subtract`), Y-SNP/mtDNA compatibility, and `.vcf`/`.vcf.gz` trio Mendelian screening & phasing.

## 3. Worldwide archives, probabilistic record linkage & IIIF

- **Global two-level regional hub** (`references/regions/INDEX.md`): modular routes across North America, UK/Ireland, Western/Northern/Eastern Europe, ex-USSR / Russian Empire (Russia, Ukraine, Belarus, Baltics, Moldova, Caucasus, Central Asia), Latin America, Middle East, East/South Asia, Africa, and diaspora communities, plus BCG Genealogical Proof Standard, FAN Club, elder oral-history protocols, and external genealogy MCP interop (Gramps, Open Archives, WikiTree, Geneanet, Geni, GEDKeeper).
- **Probabilistic record linkage** (`scripts/match_score.py`): Fellegi-Sunter LLR with TF and polyphyletic surname priors, 2-step household-anchored `household-rank` (IPUMS MLP / ABE-EI), ABE homonym runner-up margin guard, lightweight Beider-Morse (BMPM), Daitch-Mokotoff Soundex, Double Metaphone, Jaro-Winkler, and 10 global naming systems.
- **Universal IIIF & archival OCR** (`scripts/iiif_fetch.py`, `scripts/htr_search.py`, `scripts/bulk_ocr.py`, `scripts/scan_montage.py`, `scripts/gwar.py`, `scripts/familysearch_gedcomx.py`, `scripts/table_index.py`, `scripts/find_sources.py`, `scripts/frontier_crawler.py`): DNS-pinned SSRF-guarded IIIF v2/v3 fetcher (BnF Gallica, LOC, Vatican, Bodleian, British Library, Europeana, e-codices, ONB, BSB Munich, Polona, Riksarkivet, Digitalarkivet), pre-reform Cyrillic HTR search, Yandex Archive / AIS / Pamyat Naroda / GWAR workflows, FamilySearch GedcomX offline parser, and 4-tier Wikidata/Commons frontier crawler.

## 4. Privacy isolation & historical photo restoration

- **Fail-closed publication isolation** (`scripts/build_atlas.py`, `scripts/gedcom_tool.py`): strips living people's names, dates, places, notes, media links, and timeline entries from the embedded JSON `<script>` payload and verifies zero leakage (including raw SNP `rsID` guards) via `verify_atlas_isolation()`.
- **Safe photo restoration** (`scripts/restore_photos.py`, `references/photo-restoration.md`): 7-category classification with hard safety blocks preventing generative edits on archival documents and artworks, deterministic OpenCV `baseline` or 2-step monochrome-then-colorization pipeline with human HTML QA gate, FADGI/C2PA provenance badges in the lightbox, and `verify-restorations`.
