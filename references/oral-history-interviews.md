# Oral history, relative interviews, and audio intake

For most families worldwide — especially for 20th-century generations, migration stories, and regions with sparse written archives — **living elders are irreplaceable primary informants**. Conduct structured interviews early, capture exact wording, and stage every claim for archival corroboration.

## 1. High-yield interview question bank

Avoid bare yes/no questions; use concrete prompts that unlock searchable archival anchors (exact villages, maiden surnames, workplaces, regiments, cemeteries):

1. **Names & variants:** What were your parents' and grandparents' full names, nicknames, maiden surnames, and any spelling changes or name changes after marriage or migration?
2. **Exact geography:** What was the exact village, town, district, street, or parish where each grandparent was born, married, worked, and buried? Who were the neighboring families?
3. **Dates & life milestones:** When and where did they finish school, serve in the military, move cities, or retire? What historic event (war, evacuation, famine, factory opening) happened around their birth or marriage?
4. **Documents & artifacts at home:** Do any old passports, labor books, military IDs, diplomas, letters, house-purchase contracts, or photo albums (especially with writing on the back) still exist in the family?
5. **Siblings & collateral lines:** Who were their brothers, sisters, aunts, uncles, and cousins, and which cities or countries did they move to? (Collateral branches often hold the surviving family photos and documents.)
6. **Cemeteries & family plots:** Which cemetery and section/plot are ancestors buried in? Who is buried next to them?

## 2. Audio, voice-note, and transcript workflow

1. **Preserve the raw recording:** Save original audio/video files (voice notes from WhatsApp/Telegram, phone recordings) untouched in a local `media/oral_history/` folder and hash them in `media-manifest.json`.
2. **Transcribe verbatim with speaker & date metadata:** Record narrator full name, relationship to the subject, interview date, and language.
3. **Extract atomic claims with `oral-testimony` grade:** Never treat oral testimony as verified fact without independent confirmation. Stage claims into the relatives inbox (`scripts/inbox_tool.py submit`) or GEDCOM `NOTE` tagged with narrator + date + `Evidence: oral-testimony`.
4. **Convert each claim into archival search tasks:**
   - A remembered village -> check historical gazetteer + parish/census records.
   - A remembered military unit or workplace -> check military/employment archives.
   - A remembered birthday -> check Julian/Gregorian offset (`scripts/gedcom_tool.py calendar`) and birth-vs-baptism gap before assuming a conflict.
5. **Preserve discrepancies:** When a primary scan disagrees with family memory, keep **both** recorded transparently in GEDCOM `NOTE` rather than silently deleting the family story.

## 3. Consent and privacy

- Always obtain informed consent before recording an interview or sharing excerpts/photos with other relatives.
- Keep details of living people redacted in any shared atlas or export (`scripts/build_atlas.py` and `scripts/gedcom_tool.py export` redact living people by default).
