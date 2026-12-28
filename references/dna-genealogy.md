# Integrated DNA genealogy workflow

Tie genetic genealogy directly to archival branches and homonym disambiguation. DNA evidence is an **independent evidence chain** alongside paper records, but an uncontextualized match alone never proves a specific ancestor.

## 1. Platform roles and data exports

| Platform | Best used for | Key exports / artifacts |
|---|---|---|
| **23andMe** | High-density autosomal matches, diaspora cousins, broad Y/mtDNA subclades | Raw autosomal text, DNA Relatives CSV, shared-segment table |
| **MyHeritage** | Strongest European & ex-USSR/diaspora match pool, built-in Chromosome Browser & AutoClusters | DNA Matches CSV, Shared DNA Segments CSV |
| **Familio** | Russia & ex-USSR autosomal match pool with settlement-linked surname/ancestor maps | Match summary JSON (`kits[].matches[]` with `cm_sum`, `cm_max`, no chromosome coordinates) |
| **FTDNA (FamilyTreeDNA)** | Big Y-700 (high-resolution Y-SNP), mtFull Sequence (mtDNA), Family Finder autosomal transfers | Y-SNP terminal haplogroup, STR markers, mtDNA full-sequence differences, segment CSV |
| **GEDmatch** | Cross-platform one-to-many & one-to-one comparison, segment triangulation, admixture/archaic checks | Segment match CSV, kit numbers, phased kits |
| **WGS / Raw VCF** | Full variant-level trio Mendelian verification, private Y-SNP discovery, phasing | Standard `.vcf` / `.vcf.gz` (single or trio) |

**Privacy rule:** Never upload raw DNA files, VCFs, or match tables of the user or relatives to third-party services without explicit permission. Keep all raw genetic data outside the skill repository.

## 2. IBD segment triangulation

Two people sharing a segment with the proband might share it on **opposite chromosomes** (one paternal, one maternal). True **triangulation** requires:
1. Proband (A) shares an IBD segment on chromosome `C` from `start` to `end` (>= 7–10 cM, ideally >= 15 cM for older ex-USSR endogamous regions) with Match B;
2. Proband (A) shares an overlapping segment on the same chromosome `C` with Match C;
3. Match B and Match C **also match each other** on that overlapping region (or the proband's segment is phased to the same parental chromosome via a parent/child kit).

Use `scripts/dna_triangulate.py ibd` to detect overlapping segment clusters and verify mutual B–C links:

```bash
python3 scripts/dna_triangulate.py ibd path/to/segments.csv --min-cm 10
```

### Tying triangulated clusters to GEDCOM branches
- When a triangulated cluster shares a documented ancestral couple (`@F...@` in GEDCOM), tag the cluster with that family ID and record the triangulation summary as a `SOUR`/`NOTE` on the ancestral couple or connecting child.
- **Homonym disambiguation via DNA:** If archival records leave two candidate fathers (e.g., two homonymous peasants in the same uezd), test whether descendants of Candidate 1's siblings or cousins triangulate with the proband on autosomal IBD segments (or share the terminal Y-SNP/mtDNA subclade).

## 3. Raw VCF trio verification

When raw VCF data exist for a **proband + father + mother** (trio), verify biological parentage and phase alleles before downstream analysis:

```bash
python3 scripts/dna_triangulate.py trio-vcf path/to/trio.vcf --proband PROBAND --father FATHER --mother MOTHER
```

- Count informative sites and Mendelian inheritance violations (e.g., proband `1/1` when father is `0/0`).
- A low Mendelian error rate (< 0.5–1% depending on sequencing/array genotyping noise) across sufficient informative autosomal sites is **consistent with** the biological trio (it is a Mendelian consistency screen, not standalone identity proof); a high violation rate flags sample swap, mislabeled kit, or non-parentage (report neutrally and check sample metadata first).

## 4. Y-SNP and mtDNA verification

Use `scripts/dna_triangulate.py haplogroup` to check lineage compatibility against a known haplogroup path:

```bash
python3 scripts/dna_triangulate.py haplogroup --type y-dna --lineage "R1a>R-M417>R-Z280>R-CTS1211>R-Y35" --tester-a R-CTS1211 --tester-b R-Y35
```

- **Y-DNA (strictly paternal line):** Two men claiming descent from a common patrilineal ancestor must share the same Y-SNP branch (one may be tested to a deeper downstream subclade than the other, which is compatible; divergent sibling subclades below a split older than the proposed ancestor refute a recent patrilineal link).
- **mtDNA (strictly maternal line):** Full-sequence mtDNA matches (0–2 coding/control-region differences) corroborate a direct maternal line, while different major haplogroups refute it. Note that shared common mtDNA haplotypes (e.g., H1) can predate surnames by millennia and need archival corroboration.
- **Open Y-DNA/mtDNA matching (`mitoYDNA`):** In addition to commercial Y/mtDNA databases (FTDNA, YFull), **mitoYDNA** (`mitoydna.org`) provides a free, volunteer-run open database for comparing Y-DNA and mtDNA haplogroups and sequences across testing vendors.

## 5. Clustering, Parental Subtraction, and WATO

- **Leeds Method & ICW clustering:** For matches in the **90–400 cM** range (typically 2nd–4th cousins), group shared matches (`scripts/dna_triangulate.py icw <edges.csv> --proband <proband_kit> --min-cm 90 --max-cm 400`) into grandparent clusters before building speculative trees.
- **Shared cM Project v4 & WATO:** Interpret total shared cM ranges using **Shared cM Project v4** probabilities (e.g., via DNA Painter), and when placing an unknown ancestor into a multi-match cluster, score competing placements with **What Are the Odds? (WATO)** — then verify the top hypothesis with chromosome triangulation and primary records.
- **Parental subtraction (`scripts/dna_triangulate.py subtract`):** When a child and **one** parent are both tested, subtract matches shared with the tested parent (`>= 7 cM`) from the child's matches (`>= 15 cM`, excluding immediate parent/child kits `> 2000 cM`, and filtering by `--min-max-cm 15` when longest-segment values are present) to isolate candidate matches belonging to the **untested parent's** side. Supports both CSV and Familio JSON exports directly. Always warn that double endogamy or closely related parents can cause legitimate matches to appear on both sides.
- **Geographic & surname enrichment:** On platforms that expose ancestral settlements and surnames for matches, cross-reference top matches' ancestral places and surnames against your known uyezds and branches to prioritize outreach.

## 6. Endogamy, false-positive cautions, and data minimization

- **Endogamy & pedigree collapse filtering** (critical for **Ashkenazi Jewish**, **Mennonite** colonies such as Molotschna/Chortitza, **Old Believer**, and long-isolated rural ex-USSR villages):
  - Raw total cM is inflated by many tiny founder segments (5–10 cM). Prioritize **longest segment >= 20–23 cM** and a healthy total-cM-to-segment ratio (roughly `>= 10:1`), backed by **shared ancestral surnames + specific localities + triangulated segments**, rather than total shared cM alone.
  - Treat matches whose longest segment is `< 15 cM` as background population sharing unless backed by multi-person chromosome triangulation and archival overlap.
- **Ethnicity estimates & Oracle calculators:** Never use vendor ethnicity percentages or third-party population-genetics/Oracle calculators as genealogical proof of a specific lineage; treat them strictly as coarse regional hypotheses.
- **Neutral reporting & data minimization:** Record negative or unexpected DNA findings neutrally (distinguishing sample/labeling errors from biological conclusions). Export match tables and segment CSVs locally, and remove temporary DNA uploads from third-party matching sites once they are no longer needed (with explicit user confirmation).


## Population Genetics v2: Sex-Specific Maps, CREST, ERSA 2.0, DRUID, hapROH & NPE Priors (v4.0)

- **Sex-specific maps + crossover interference + CREST (`dna_triangulate.py crest-2nd`):** Female recombination is ~1.6x male (Bhérer et al. 2017) and crossover interference reduces close-relative IBD SD by ~10.4% (Caballero et al. 2019). For ~1750 cM 2nd-degree matches, combine segment count (paternal half-sib ~37.1 vs. maternal half-sib ~51.9) with chronological age gap (Bonsai, Jewett et al. 2021).
- **IBD quality gates & ERSA 2.0 pile-up masking (`filter-ibd`):** Segments <7 cM carry >67% FPR (Durand et al. 2014). Enforce >=7-10 cM (>=12 cM for imputed lcWGS), >=220 SNPs/cM, and mask excess-IBD pile-up windows (chr6 HLA, chr2 LCT, chr8/15/17 inversions).
- **DRUID ancestor reconstruction & hapROH (`ancestor-ibd`, `roh-audit`):** Aggregate overlapping IBD segments across tested descendants to reconstruct an ungenotyped ancestor (Ramstetter et al. 2018). Partition ROH into `4-20 cM` (historical small Ne / endogamy) vs. `sROH(>20 cM) > 50 cM` (recent first-cousin or closer union; Ringbauer et al. 2021).
- **Callable-length Y-DNA TMRCA & stratified NPE priors (`ydna-tmrca --callable-bp`, `npe-prior`):** Normalize Y-SNP counts by intersected X-degenerate MSY length (`8.71e-10` PPPY non-palindromic vs. `7.37e-10` palindromic; Helgason et al. 2015). Calibrate DNA-pedigree mismatch alerts with empirical NPE priors (`0.91%-1.6%` rural/general, up to `5.9%` 19th-c. urban low-SES, `0.3%` mtDNA + heteroplasmy check; Larmuseau et al. 2019; Kaplanis et al. 2018).
- **Genomic privacy (Ney NDSS 2020; Edge & Coop eLife 2020):** Never publish raw rsIDs or exact chromosome-browser SNP coordinates in static/public atlases (prevents IBS tiling/probing genotype extraction).
