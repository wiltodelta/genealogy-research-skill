# Methodology: BCG GPS, FAN Club, and FamilySearch Full-Text Search

Professional genealogical standards and breakthrough search techniques applicable to any country or era.

## 1. The Genealogical Proof Standard (GPS)

Apply the five elements of the Board for Certification of Genealogists (BCG) **Genealogical Proof Standard** before asserting any non-obvious kinship link:

1. **Reasonably Exhaustive Research:** Search all relevant, accessible record classes for the time and place (vital, church, census, probate, land, tax, military, newspapers) — never stop at the first convenient match.
2. **Complete and Accurate Source Citations:** Cite every claim to the exact custodian, collection/fond, volume/delo, folio/page/entry, and access date so another researcher can independently re-verify the exact image (*Evidence Explained* principles).
3. **Thorough Analysis and Correlation:** Distinguish **original vs derivative** sources, **primary vs secondary** informants (was the informant an eyewitness to the event?), and **direct vs indirect** evidence. Correlate dates, ages, residences, and occupations across independent records.
4. **Resolution of Conflicting Evidence:** Never silently discard a contradiction (e.g., two different birth years, maiden surnames, or death dates). Explain *why* one source is more reliable (e.g., Julian/Gregorian offset, informant unfamiliarity, clerical copy error) and preserve both citations in GEDCOM `NOTE`.
5. **Soundly Written Proof Argument:** For complex or indirect conclusions (bridging destroyed records, resolving homonyms, or linking a migration origin), write a concise **Proof Summary / Proof Argument** in the person's GEDCOM `NOTE` or a companion research report stating the question, evidence table, conflict resolution, and conclusion.

## 2. The FAN Club Method (Friends, Associates, Neighbors)

When direct searches for an ancestor hit a brick wall (common surnames, missing maiden names, destroyed censuses, or unrecorded migrations), expand outward to their **FAN Club**:

- **Godparents / sponsors** (`воспріемники`, *padrinos*, *Taufpaten*) at children's baptisms — frequently maternal uncles, aunts, or grandparents from the mother's home village.
- **Marriage witnesses / bondsmen** (`поручители`, *testigos*, *Trauzeugen*).
- **Neighbors** on adjacent census households, revision-list dwellings, or land deeds — families frequently migrated in multi-family village clusters, so tracing a neighbor with a rare surname often reveals the exact town of origin.
- **Probate executors, estate buyers, and military comrades** from the same company/regiment.

## 3. FamilySearch Full-Text Search (AI-HTR Breakthrough)

**FamilySearch Full-Text Search** (`familysearch.org/en/search/full-text`) runs neural Handwritten Text Recognition (HTR) across billions of previously unindexed handwritten **wills, probate packets, land deeds, court minutes, and notarial registers** worldwide:

- **Why it breaks brick walls:** Traditional human indexes only capture the primary decedent or grantor. Full-Text Search surfaces **every name written anywhere in the document** — married daughters' surnames in a father's will, witnesses, adjacent landowners, guardians of minor orphans, and enslaved or formerly enslaved individuals.
- **Query strategy:**
  1. Combine a surname (or phonetic variant) with a **place name** (county, parish, village) or a **FAN Club associate's surname** (`"Vetrov" + "Sosnovka"`).
  2. Filter by collection type (probate, land, court) and decade.
  3. Always read the **original scan** alongside the AI transcript — HTR can misread faded ink, abbreviations, and archaic spellings.
  4. Download or cite the exact FamilySearch Image Group Number (DGS), image number, and ARK URL, and record the underlying archive call number as the source's `independence_group`.


## Diplomatics, Quantitative Demography & Factoid Evidence Modeling (v4.0)

- **Diplomatics (Duranti 1995; InterPARES):** Separate *authenticity* (the document is genuine and untampered) from *reliability* (the facts stated inside are accurate; e.g., authentic service lists or pensions still contain age/status distortions).
- **Two-layer Factoid / Persona model (`gedcom_tool.py factoids`, Pasin & Bradley 2015; CRMinf):** Separate document-scoped assertions from inferred person conclusions, track `derived_from` chains, and assign zero independent weight to unsourced user trees or derivative copies.
- **Historical demography & source-bias audits (`gedcom_tool.py validate`):**
  - Compute **Whipple's Index / ABCC / Myers' Blended Index** before setting birth-year match tolerances (widen to +/-5 yrs when Whipple > 150).
  - Classify families as **MF/MO/EF/EO** (Fleury-Henry 1956) and audit pre-1900 infant mortality ($q_0 < 5\%$ indicates infant burial omission) and sex ratio.
  - Respect regional surname-stabilization cutoffs (1787 Galicia Jews, 1804 Russian Jews, 1861-1897 Russian peasants, 1875 Japan, 1909 Korea, 1934 Turkey) and male-only censuses (Russian 1st/2nd/6th revisions, Ottoman 1831 Nufus).
  - Preserve archaic causes of death verbatim and map only through the standardized **SHiP / ICD10h** crosswalk (Janssens 2021; Reid et al. 2024).
