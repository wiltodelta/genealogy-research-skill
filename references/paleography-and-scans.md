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
