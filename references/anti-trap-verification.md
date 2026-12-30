# Anti-trap verification rules

Field-proven guardrails against the most frequent false positives, false negatives, and silent data corruption in ex-USSR and Russian Empire archival genealogy. Adapted in part from `ex-ussr-kinship-research` (MIT) and expanded from multi-thousand-person archival and genetic research.

## 1. Always read the primary scan

- An index row, neural OCR snippet, catalog summary, or published user tree is a **locator**, never final proof.
- Open the underlying scan whenever accessible. Verify every material field: event date vs registration date, surname/patronymic spelling, estate/residence, parents, witnesses/godparents, and marginal notes.
- Machine OCR (Yandex Archive, KAISA/GAKK, UaRoots, FamilySearch Full-Text) routinely misreads pre-reform letters (`ѣ`, `і`, `ѳ`, `ъ`), swaps columns across a spread, or merges adjacent lines. Never copy an OCR year or age into the canonical GEDCOM without inspecting the image.

## 2. Source independence groups

Copies, derivatives, and mirrors of a single archival act belong to **one independence group** and count as **one source**, no matter how many websites host them:

- Parish register scan on FamilySearch + FamilySearch index row + Wikimedia Commons mirror + 4 user trees citing that index = **1 source**.
- TsAMO award card on `pamyat-naroda.ru` + `podvignaroda.ru` mirror + `obd-memorial.ru` entry from the same dossier = **1 source**.
- A consistory copy and a parish copy of the same metric book are derivative of the same underlying event registration, though discrepancies between them can reveal scribal errors.

To upgrade a relationship or identity claim from `single-source` to `corroborated`, require at least **two independent evidence chains** (for example: a parish baptism entry + an independent revision list or military service card, or an archival paper trail + triangulated IBD DNA).

## 3. Role-coverage check before negative conclusions

Before concluding that a person or surname is absent from a database or index:

1. **Check which roles are indexed.** Many parish indexes transcribe only the child and parents (omitting godparents, witnesses, clergy, and marginalia) or only the groom and bride.
2. **Check effective filters and result caps.** Verify that filters actually applied in the UI and that the result list was not truncated (e.g., 500-row caps or pagination loops).
3. **Run a positive control query** for a known entry in the same collection/year before trusting a zero-result query (especially with Cyrillic encoding, pre-reform orthography, or exact-match toggles).
4. **Scope every negative statement** to the exact collection, years, roles, and pages inspected. A search miss never proves non-existence.

## 4. Full revision return and end-of-village transfers

Revision lists (`ревизские сказки`) and confession rolls (`исповедные ведомости`) frequently trap researchers who stop early:

- **Split households.** Families sharing a surname are often separated by dozens of unrelated households in the same village return. Read the entire settlement return before concluding a family is absent.
- **End-of-village transfers and departures.** Additions, transfers (`переведены из...`, `причислены`), runaways, recruits (`отдан в рекруты`), and widows/orphans are routinely appended at the very end of a village return or in a separate estate/military section. Always inspect the closing folios of the settlement return.
- **Multi-owner villages and composite volumes.** A single village could belong to multiple landowners or estates (crown, appanage, private), each with its own return bound separately or intermixed by submission date.
- **Surname-free 18th/early-19th-century peasants.** In earlier revisions, trace households backward using `по прошлой ревизии` ages, given names, patronymics, and family composition rather than relying on surname search.

## 5. Systematic homonym purging

Homonymous peasants, soldiers, and townspeople in the same uezd or village are the leading cause of tangled trees:

- **Never merge on name + approximate birth year + locality alone.** Keep competing candidates as distinct `@I...@` records with explicit `NOTE` blocks listing what matches and what differs.
- **Expand the cluster.** Compare spouse's full name (including maiden surname), parents, children's names and birth order, godparents, witnesses, social estate (`сословие`), house/household number, military unit, and burial plot.
- **Audit existing trees for silent merges.** Look for impossible lifespans, children born after a mother's death or 20+ years apart across two villages, or contradictory patronymics/spouses attached to one person. Split immediately and mark unresolved edges explicitly.

## 6. Calendar, date, and surname traps

- **Old Style (Julian) vs New Style (Gregorian).** Russian Empire civil and Orthodox records used Julian dates until February 1918 (12 days behind Gregorian in 1800–1899; 13 days behind in 1900–1918). Record the written date and calendar style explicitly; never silently overwrite an Old Style date with a converted date without noting both.
- **Birth date vs baptism date.** Metric books record both birth and baptism; across month or year boundaries (e.g., born 30 December, baptized 2 January), indexes and family memory frequently confuse the two.
- **Age rounding and delayed Soviet acts.** Revision-list and death-record ages are often rounded to multiples of 5 or off by 1–3 years. Restored 1920s–1950s ZAGS certificates and wartime evacuation lists frequently shift birth years.
- **Female and marital surnames.** Search both maiden and all married surnames. Also watch for cases where a **husband adopted his wife's surname** (common in `примак` / uxorilocal peasant marriages or Soviet civil registrations).

## 7. Evidence grading statuses

Avoid arbitrary numeric "confidence percentages." Grade claims and edges with explainable statuses:

| Status | Meaning |
|---|---|
| `hypothesis` | Working lead; not yet backed by a verified primary record. |
| `oral-testimony` | Recorded from a living relative or family memory; preserve exact wording and verify against primary archives. |
| `single-source` | Supported by one verified evidence chain (even a strong primary scan). |
| `corroborated` | Supported by at least two independent evidence chains with no unresolved material conflict. |
| `strongly-corroborated` | Multiple independent chains including at least one direct primary record of established provenance (or archival + triangulated DNA). |
| `contradicted` | Refuted by stronger independent evidence; retain the rejected claim in notes to prevent re-introduction. |
| `unresolved` | Insufficient evidence or active conflict between sources; keep competing candidates separate. |

## 8. Genealogical Proof Standard (GPS) & Evidence Analysis Process Map

Align high-stakes conclusions (parent-child links, maiden surnames, identity merges across migrations) with the **Board for Certification of Genealogists (BCG) Genealogical Proof Standard (GPS)** and Elizabeth Shown Mills' **Evidence Analysis Process Map**:

1. **Five elements of GPS:** (a) reasonably exhaustive research across relevant civil, religious, census, military, and tax repositories; (b) complete, accurate citations down to fond/opis/delo/folio (or frame anchor); (c) analysis and correlation of evidence (timelines + **FAN club**: Friends, Associates, Neighbors); (d) explicit resolution of conflicting evidence; (e) a coherently written proof argument explaining why the conclusion holds.
2. **Three-axis classification (never conflate these):**
   - **Source form:** *Original* (the primary register or firsthand artifact) vs *Derivative* (index row, transcript, abstract, compiled tree) vs *Authored work* (local-history book).
   - **Information quality:** *Primary* (recorded by a firsthand witness near the event — e.g., a priest recording a baptism) vs *Secondary* (reported secondhand or decades later — e.g., birth year on a death certificate or postwar pension file).
   - **Evidence utility:** *Direct* (explicitly answers the question), *Indirect* (circumstantial clues combined across records), or *Negative* (meaningful absence where a person should appear, valid only after proving completeness).

## 9. FAN club, godparents (`воспріемники`), and wedding witnesses (`поручители`)

When a marriage book has a multi-year gap or a bride's maiden surname is missing:
- **Systematically transcribe godparents (`воспріемники`) on every child's baptism** and **wedding witnesses (`поручители`)** on marriages. In 19th-century Orthodox and Catholic parishes, godparents are frequently unmarried sisters, brothers, or uncles of the mother, carrying her **maiden surname** and sometimes her **home village**.
- **Two same-name fathers in one hamlet:** Never assume two entries with the same given name and surname in one village belong to the same man. Always verify **patronymic + wife's given name + wife's patronymic** on the primary scan before merging households.

## 10. Rejected-match anti-regression registry

Whenever a plausible homonym, neighbor, or lookalike military/archive record is proved unrelated, log it with `scripts/gedcom_tool.py research-log --status rejected-match --rejected-reason "..."` (and keep a brief note on the target person if it recurs often). This stops future sessions or agents from wasting hours re-investigating the same disproved lead.

## 11. Post-research corpus audit & pruning protocol

Long investigations accumulate hundreds of comparison scans, negative-check PDFs, and speculative `unlinked` people. Before finalizing or publishing a research archive:
1. Run `scripts/gedcom_tool.py validate` and inspect `unlinked_ids`, `unreferenced_obje_ids`, `homonym_candidates`, and chronological/biological errors (parent < 13 or mother > 55 at child's birth).
2. **Keep** documents with direct or high-value contextual links to verified ancestors (regimental war diaries, village resettlement inventories, same-day conscript/village lists, original primary scans).
3. **Prune** proved-unrelated homonym files, empty covers, and negative-search comparison scans **only after** logging the negative result or `rejected-match` entry in `research_log.json`, and reconcile narrative notes/chronicles against the latest primary scans so prose never contradicts the GEDCOM.
