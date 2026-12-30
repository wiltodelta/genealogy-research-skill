# Relatives crowdsourcing loop

Family members hold irreplaceable knowledge: maiden surnames, migration stories, wartime anecdotes, nicknames, and unindexed photographs. Treat relatives as active collaborators in a structured verification loop so their contributions enrich the canonical GEDCOM without introducing unverified errors.

## 1. The four-stage crowdsourcing loop

```text
1. Collect        ->  2. Verify against      ->  3. Reconcile &       ->  4. Publish
(stories, photos,     primary archives           preserve both            dated update
 corrections)         & DNA evidence             versions in GEDCOM       in HTML atlas
```

### Stage 1: Structured intake
When a relative sends a correction, voice note, chat message, or photo scan:
- Preserve the **raw original** (photo file, reverse-side scan, exact wording, sender, and date received) without overwriting prior files.
- Separate **firsthand testimony** ("I attended my grandmother's funeral in 1978") from **secondhand family lore** ("my uncle heard they came from another province").
- Record each submission as an intake item linked to the relevant `@I...@` or `@F...@` IDs via `scripts/inbox_tool.py submit --inbox-dir <inbox_dir> --contributor "..." --person-id "@I1@" --field "..." --value "..." --basis family-testimony` (`--inbox-dir` may be placed before or after the subcommand; stores pending items under `<inbox_dir>/pending/` and supports `--dry-run`).

### Stage 2: Archival and DNA verification
Never overwrite a primary-source fact with an unverified correction, and never dismiss a relative's correction without checking why it differs:
- Cross-check dates, places, and names against metric books, revision lists, ZAGS certificates, military cards (`pamyat-naroda.ru`, `gwar.mil.ru`), and triangulated DNA clusters.
- Check neighboring years, neighboring parishes, and alternate surname spellings before concluding a family story is wrong.

### Stage 3: Common discrepancy patterns (and how to resolve them)

| Family report vs archive | Typical cause | Resolution in GEDCOM |
|---|---|---|
| Birth date off by 12–13 days | Old Style (Julian) vs New Style (Gregorian) conversion, or Soviet passport shift | Keep primary archival date with calendar marker; add `NOTE` explaining the 12/13-day Julian–Gregorian offset |
| Day and month swapped (`05.07` vs `07.05`) | `DD.MM` vs `MM.DD` transcription error in a burial database, passport, or user tree | Keep both assertions noted as `unresolved` until corroborated by the primary ZAGS or parish act |
| Birth date off by 1–5 days (or crosses month/year) | Family celebrated **baptism** or **name day (именины)** instead of biological birth | Record both `BIRT` and `CHR` from the metric book; note which date the family used |
| Birth year off by 1–3 years | Rounded age in revision list, wartime evacuation document, or deliberate age shift for school/military/pension | Anchor to earliest contemporaneous record (birth act); record later passport/military date as an alternate `BIRT` or `NOTE` |
| Unexpected surname on husband or children | **Husband took wife's surname** (uxorilocal `примак` marriage, adoption by stepfather, or Soviet civil marriage choice) | Verify marriage act and children's birth acts; record birth surname in `1 NAME` and adopted/married surname in `2 TYPE married` / `aka` with source citation |
| Different given name | Ecclesiastical baptismal name vs everyday/Soviet name (e.g., `Агриппина` / `Груша`, `Евдокия` / `Дуся`, `Георгий` / `Юрий`) | Preserve baptismal name from metric book and everyday form as `aka` |
| Missing sibling or "wrong" mother | Infant mortality (same given name reused for a later child) or widower's second marriage | Check parish death register for earlier namesake child and marriage register for second wife |

### Stage 4: Publish updates back to the family
- Archive reconciled patches with `scripts/inbox_tool.py archive` and append a concise, human-readable entry to `updates_log.json` via `scripts/gedcom_tool.py record-update` (date, summary, affected branch, sources verified, credit to contributing relative if permitted).
- Rebuild the static HTML atlas (`scripts/build_atlas.py`) with default living-person privacy isolation enabled (never pass `--include-living` for shared editions).
- Share the update along with 2–3 targeted follow-up questions (e.g., "Does anyone have the reverse side of the 1936 group photo?" or "Which town did Aunt Anna move to after 1952?").

## 2. Dynamic per-relative question backlog

Instead of sending relatives generic "tell me about our family" messages, maintain a living, per-relative question backlog tied to exact GEDCOM IDs:
- Link each open question to a specific gap (missing maiden surname, unverified 1920s residence, unidentified face in a dated group photo, or date discrepancy between family memory and a primary scan).
- Remove or mark questions answered as soon as a reply arrives, and attach the new answer + date received to the intake log before reconciling into GEDCOM.

## 3. Privacy and consent in family sharing
- Ask before crediting a living relative by full name in a shared atlas.
- Sensitive findings (non-paternity, adoption, repression, contested paternity) require neutral, source-attributed wording and explicit agreement from the user before inclusion in a family-wide edition.
