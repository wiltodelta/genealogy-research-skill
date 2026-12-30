# CLI Reference & Architecture

Technical reference for `genealogy-research-skill`: system flow, worked homonym-resolution example, local CLI commands, and repository layout.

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

## Worked example: resolving a homonym (`Petr Vetrov`)

Our synthetic family remembers Petr Ivanovich Vetrov from Sosnovka. The 1892 parish register lists two boys named Petr Vetrov:

| Folio | Birth as recorded | Parents | Father's village |
| --- | --- | --- | --- |
| [14](../tests/fixtures/sample_htr_page.txt) | March 12 | Ivan and Marfa | Sosnovka |
| [15](../tests/fixtures/folio_15.txt) | May 8 | Pavel and Darya | Zarechnoe |

Searching the handwriting transcripts for `Ветров` finds the pre-reform spelling `Вѣтровъ`. Folio 14 fits both the village and patronymic (`Ivanovich` = son of Ivan). Folio 15 lists different parents and a different birthday, so it stays separate and is logged as a rejected match.

This illustrates how [sample_family.ged](../tests/fixtures/sample_family.ged) updates Petr's approximate birth year (`@I1@`) to the verified parish date with its archival citation (the fixture already reflects the post-diff verified state):

```diff
 1 BIRT
-2 DATE ABT 1892
+2 DATE 12 MAR 1892
 2 PLAC Sosnovka, Synthetic Uezd
+2 SOUR @S1@
+3 PAGE f. 10, op. 1, d. 5, l. 14
```

## CLI commands

Requires Python 3.11+. Core scripts use the standard library only. Optional extras: `pillow>=13.0.0` for `scan_montage.py`, `openpyxl` + `defusedxml` for `.xlsx` files in `table_index.py`, and the `restoration` extra (`pillow`, `numpy`, `opencv-python-headless`, `google-genai`) for `restore_photos.py`.

```bash
# 1. Pre-reform Cyrillic HTR search + GEDCOM validation + privacy-redacted atlas
python3 scripts/htr_search.py --term Ветров tests/fixtures/sample_htr_page.txt tests/fixtures/folio_15.txt
python3 scripts/gedcom_tool.py validate tests/fixtures/sample_family.ged
python3 scripts/build_atlas.py tests/fixtures/sample_family.ged --out /tmp/vetrov-atlas.html

# 2. Darwin-Wedgwood proof audit + interactive HTML atlas with portraits & place map
python3 scripts/gedcom_tool.py check examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@
python3 scripts/build_atlas.py examples/darwin_wedgwood/darwin_wedgwood.ged \
  --places examples/darwin_wedgwood/places.json \
  --updates examples/darwin_wedgwood/updates.json \
  --restorations examples/darwin_wedgwood/restoration_manifest.json \
  --copy-media-from examples/darwin_wedgwood \
  --out /tmp/darwin-demo/darwin-atlas.html

# 3. Export to Gramps XML, GEDCOM 7.0, or optional SVG fan chart
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gramps-xml --out /tmp/family.gramps.xml
python3 scripts/gedcom_tool.py export tests/fixtures/sample_family.ged --format gedcom7 --out /tmp/family.ged7
python3 scripts/gedcom_tool.py fan examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@ --generations 4 --overlay gaps --out /tmp/darwin-fan.svg

# 4. Regional archive catalog, DNA triangulation, VCF trio, and FamilySearch GedcomX
python3 scripts/find_sources.py --region ukraine --record parish --year 1895
python3 scripts/dna_triangulate.py ibd tests/fixtures/sample_dna_segments.csv --min-cm 10
python3 scripts/dna_triangulate.py trio-vcf tests/fixtures/sample_trio.vcf
python3 scripts/familysearch_gedcomx.py tests/fixtures/sample_gedcomx.json
```

## Development & verification

```bash
bash scripts/maintain.sh
```

## Repository layout

- `SKILL.md` - progressive-disclosure agent skill entrypoint, core rules, workflow, and reference map.
- `references/` - modular worldwide regional, DNA, paleography, BCG GPS, and privacy guides loaded on demand.
- `scripts/` - typed Python CLI helpers plus isolated `scripts/ca/` bundle for `gwar.mil.ru`.
- `examples/` - public historical showcase dataset (`examples/darwin_wedgwood/`).
- `docs/` - technical reference and scientific methods documentation.
- `tests/` & `evals/` - `pytest` suite using synthetic fixtures (`tests/fixtures/`) and CI trigger/trap evals.
- `LICENSE` - MIT License; see [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md) for upstream attributions.
