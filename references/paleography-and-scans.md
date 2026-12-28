# Paleography, metric-book reading, and local bulk OCR

Practical guide for reading 18th–20th century ex-USSR handwritten scans, reconciling archival folios with viewer frames, and running resumable local OCR on large PDF/scan batches.

## 1. Pre-reform Cyrillic orthography & common HTR confusions

| Pre-reform letter | Modern equivalent | Typical OCR/HTR misreads |
|---|---|---|
| `Ѣ / ѣ` (yat) | `Е / е` | `б`, `в`, `ь`, `ъ` |
| `І / і` (decimal i) | `И / и` | `1`, `l`, `г`, `т` |
| `Ѳ / ѳ` (fita) | `Ф / ф` | `О`, `0`, `Ө` |
| `Ѵ / ѵ` (izhitsa) | `И / и` | `v`, `у` |
| `Ъ / ъ` (word-final hard sign) | omitted | `ь`, `в`, `б` |
| Genitive `-аго / -яго` | `-ого / -его` | Surname endings (`Ивановскаго` -> `Ивановского`) |

In cursive 19th-century Cyrillic (`скоропись`), `т` often looks like Latin `m`, `п` like `n`, `д` like `g`, and `в` like `b`. Always compare unclear letters against **known words** (month names, village names, clergy signatures) written by the same scribe on the same spread.

## 2. Standard Orthodox metric-book columns (post-1838 printed forms)

- **Part I — Births/Baptisms (`О родившихся`):** Male/Female sequential numbers, birth day, baptism day, child's given name, parents' social estate (`сословие`), residence, father's full name, mother's given name + patronymic + confession, godparents (`воспріемники`), officiating clergy.
  - **Trap:** Birth and baptism can cross month or year boundaries (e.g., born 30 Dec, baptized 2 Jan -> appears in January).
  - **Trap:** Twins share one parent entry but take two sequential numbers in their respective sex columns.
- **Part II — Marriages (`О бракосочетавшихся`):** Sequential number, marriage date, groom (estate, residence, full name, confession, first/second marriage, age), bride (same — note maiden surname vs previous married surname if widow), witnesses (`поручители` for groom and bride), clergy.
- **Part III — Deaths/Burials (`Об умерших`):** Sequential number, death day, burial day, estate/residence/full name (for children, father's name; for women, husband's name), age, cause of death (`отъ чего умеръ`), who confessed/buried, burial place.

## 3. Frame-vs-folio reconciliation

- **Never equate viewer frame number with archival folio (`лист / л.`).** One folio has recto (`л. 14`) and verso (`л. 14 об.`), and microfilms contain target cards, blank frames, retakes, and composite volumes.
- Always establish the **section title page** first, record the nearest preceding archival call number, and note `folio X -> frame Y` anchors.
- When verifying completeness of a section, compare three counts: the scribe's stated total, the arithmetic sum of sub-columns, and the actual entries inspected. Keep discrepancies in notes without altering the record.

## 4. Modern local bulk OCR & VLM workflow (`scripts/bulk_ocr.py`)

For multi-hundred-page permitted PDFs or scan folders (village history books, printed directories, NARA/Arolsen films, or handwritten runs):
1. **PDF embedded text layer first:** When given a `.pdf` input, `scripts/bulk_ocr.py` automatically extracts any embedded text layer first (`PyMuPDF` / `pypdf` / `pdftotext`) and falls back to OCR only on image-only pages (or when `--force-ocr` is set).
2. **Choose a modern OCR / VLM backend** instead of relying on legacy Tesseract alone (which struggles with pre-reform Cyrillic and handwriting):
   - **`command`** (cross-platform pluggable `--cmd "<tool> {image}"` for any local VLM such as Qwen2.5-VL / Ollama, neural OCR like Surya / PaddleOCR, or an authorized Vision LLM / Transkribus wrapper — best for 19th-century cursive handwriting).
   - **`macos-vision`** (optional macOS backend via Swift Vision framework): fast (~30 frames/min), strong on printed Cyrillic/Latin, zero Python ML dependencies.
   - **`tesseract`**: optional legacy fallback only for clean modern typescripts when nothing better is installed.
3. **Run resumable batches with `scripts/bulk_ocr.py`** (supports `--dry-run`, writes one `.txt` per frame plus `_combined_transcript.md` with `=== frame N` headers so interrupted runs resume cleanly from the last completed frame without polluting `htr_search.py`).
4. **Rank candidate pages with `scripts/htr_search.py`**, which normalizes pre-reform Cyrillic (`ѣ/і/ѳ/ѵ/ъ`), Belarusian `ў`, Latin diacritics, homoglyphs, and hyphenated line wraps.
5. **Always inspect candidate frames on the original image** (or build contact strips with `scripts/scan_montage.py` for handwritten single-column triage).

## 5. Dedicated Cyrillic HTR models (Transkribus & MultiHTR)

For large runs of 18th–early 20th century handwritten Cyrillic cursive (`скоропись` and clerical hands) where general OCR fails, **Transkribus** offers specialized public HTR models trained on historical Russian Empire documents:
- **`Russian Generic Handwriting 2`** (MultiHTR / Univ. of Freiburg + Estonian State Archives + Prozhito + JewishGen): ~5.8% CER across 19th–early 20th c. cursive; strong default starting point.
- **`Russian Generic Handwritten and Typed 1`**: ~5.5% CER on mixed handwritten/typed 18th–20th c. material (over 600k training words).
- **`Russian Civil Records` (DoJR / IAJGS)**: ~7.3% CER tuned for tabular vital registers from the Pale of Settlement, Congress Poland, Ukraine, and Imperial provinces.
- **Open-source self-hosted alternatives:** For teams that need fully local, open-source HTR/OCR without cloud credits, **eScriptorium** (`gitlab.com/scripta/escriptorium`, built on Kraken for handwritten segmentation, transcription, and custom model training) and **OCR4all** (`ocr4all.org`, tailored for historical printed books and gazettes) export standard PAGE XML / ALTO files that feed directly into `scripts/htr_search.py`.
- **Tips:** Check whether a model retains pre-1918 letters (`ѣ`, `ѳ`, `і`, terminal `ъ`) or modernizes them so downstream `htr_search.py` queries stay consistent; for a single priest's or clerk's hand across hundreds of pages, transcribing **20–50 ground-truth pages** to fine-tune a custom model routinely drops CER below 5%.


## HTR vs. VLM Decision Matrix (2025-2026)

| Scenario | Recommended Tool | Why |
|---|---|---|
| Single page or 2-5 key vital records in clean 19th-20th c. hand | Frontier VLM (2-pass diplomatic prompt, `temperature=0`) | Fast, understands tabular headers and Latin/Cyrillic/Hebrew abbreviations |
| Multi-volume parish registers, census runs, or dense Kurrent/Secretary Hand (>20 pages) | Specialized HTR (**Transkribus** PyLaia / **eScriptorium** Kraken / **OCR4all**) + `scripts/htr_search.py` | 2-5% CER after fine-tuning on 20-50 ground-truth pages; zero hallucinated names |
| Printed 19th-20th c. gazettes, directories, newspapers | Native OCR / `scripts/bulk_ocr.py` + `scripts/table_index.py` | Fast deterministic indexing across thousands of pages |

## Mandatory Two-Pass Diplomatic Prompt for VLMs

When transcribing a handwritten scan with a vision-language model:
1. **Set `temperature=0`** and crop the target entry cleanly (`scripts/iiif_fetch.py` region crop or tight image crop).
2. **Pass 1 (Diplomatic / Graphetic — CATMuS discipline):** Transcribe line-by-line *exactly* as written, preserving original spelling, archaic letters, abbreviations, and strikeouts; mark unreadable letters as `[?]`, never guess a surname from context, and **never** run a blind "fix your own OCR" self-correction pass (which silently overwrites rare surnames with common ones).
3. **Pass 2 (Structured Normalization):** In a separate block, map each diplomatic token to normalized modern spelling, Gregorian date, and role (child, parents, godparents/witnesses, residence, estate/occupation), flagging every uncertain reading for human confirmation.

## Global Script Cheat Sheets

- **German Kurrent / Sütterlin (1600-1941):** Watch `e` vs `n`/`u` (u has a curve/breve above), `c` vs `i`, long `s` (`ſ`) vs `f` vs `h`, `K` vs `R`, and Latin-script switches used for proper names/surnames inside Kurrent prose.
- **English Secretary Hand (1500-1700):** Watch `c`/`r`/`t` confusion, open-top `e` (looks like inverted `e`), `h` descending below the line, thorn `þ` rendered as `y` (`ye` = `the`), and Latinized given names in parish registers (`Gulielmus`, `Jacobus`, `Maria`, `Joannes`).
- **Ecclesiastical Latin & Catholic Registers:** Standard formulas `baptizatus est`, `filius legitimus` (`f.l.`), `patrini` (godparents), `coniuges` (spouses), `vidua`/`viduus`, `sepultus est`; months `7bris` (Sept), `8bris` (Oct), `9bris` (Nov), `10bris` / `Xbris` (Dec).
- **Hebrew / Yiddish Gravestones & Metrical Books:** Read right-to-left; abbreviations `פ״נ` (*Po Nikbar*, here lies), `תנצב״ה` (closing blessing), `בן`/`בת` (son/daughter of), `הלוי`/`הכהן` (Levite/Kohen); decode Hebrew gematria years with `scripts/gedcom_tool.py calendar <year> --to hebrew-gematria`.
- **Church Slavonic Numerals (16th-18th c. Russian registers):** Decode Byzantine Anno Mundi years (e.g. `҂зрчз` = 7197 AM = 1688/1689 CE) with `scripts/gedcom_tool.py calendar <numeral> --to cyrillic-numeral`.
- **Ottoman Turkish / CJK Genealogies:** Ottoman *Nüfus Defterleri* use Arabic script with *Rika*/*Siyaqat* numerals; Chinese *Jiapu*, Japanese *Koseki*, and Korean *Jokbo* read top-to-bottom, right-to-left in vertical columns and list generational poem characters (*Zibei*/*Dollimja*).


## Peer-Reviewed HTR vs. VLM Routing, CATMuS & Post-OCR Discipline (v4.0)

- **Route by script difficulty (Humphries et al. 2024; Crosilla et al. 2025; arXiv:2508.11499):** Frontier VLMs are competitive on legible 18th-19th c. English prose (~5.7-7.0% CER), but degrade severely (>20-60% CER) on dense early-modern Latin, Kurrent, Secretary Hand, pre-reform Cyrillic cursive, Ottoman, medieval Hebrew, and CJK Kuzushiji. Use fine-tuned specialized HTR (**PyLaia / Kraken / Transkribus / NAF Cyrillic / DAN**) for homogeneous multi-page non-English registers.
- **Audit rare surnames separately from aggregate CER:** VLMs mask rare-surname hallucinations behind fluent prose (*DocHallu*). Always crop and visually verify proper nouns directly against the scan line.
- **No unconstrained text-only LLM post-OCR correction (Boros et al., LaTeCH-CLfL 2024):** Off-the-shelf LLMs frequently degrade historical transcripts by modernizing valid archaic orthography or hallucinating anachronistic letters ("over-historicization"). Any correction must be image-conditioned and preserve surface orthography.
- **CATMuS & PAGE/ALTO XML (Clérice et al., ICDAR 2024):** Transcribe graphematically without expanding abbreviations, normalize allographs (`u/v`, `i/j`), decompose to Unicode NFD, and store tabular registers with row/column layout preservation (POPP/SIMARA/DAN) rather than flat line OCR.
