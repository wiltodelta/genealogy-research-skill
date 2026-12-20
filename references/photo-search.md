# Historical photograph search, dating, and attribution

*Adapted from `ex-ussr-kinship-research` (MIT License, Copyright (c) 2026 Denis Shiryaev).*

Search for historical photographs alongside documentary records and index them in `media-manifest.json` (SHA-256 and MD5) linked to GEDCOM `OBJE` records.

## 1. Where to look

1. **Family albums and personal documents:** Passports, labor books (`трудовые книжки`), military IDs (`военные билеты`), student/union cards, and reverse-side inscriptions. Always scan both front and back; preserve originals untouched.
2. **Memorial and military portals:** `pamyat-naroda.ru` (personnel registration cards / УПК and military commissariat cards sometimes display portraits even when full card scans are restricted), *Бессмертный полк*, *Дорога памяти*, *Бессмертный барак*, *Последний адрес*, Yad Vashem Pages of Testimony.
3. **Group portraits:** School, technical college, factory, kolkhoz, church, and local-history museum collections, plus Yizkor and village-history books.
4. **Gravestones:** 20th-century monuments frequently carry portrait medallions; check cemetery photo projects.
5. **Archival personal files:** Employee, student, party (`РГАСПИ` / regional party archives), passport, emigration/naturalization, and repression investigation files (front/profile mugshots — handle and report sensitively).
6. **Public auctions and flea markets:** Search historical postcards and photo lots by surname, locality, or studio; evaluate the physical inscription separately from the seller's listing text. Never bid, message, or purchase without explicit user instruction.

## 2. Identification and attribution

- Ground identification in **inscription and provenance** (reverse writing, book caption, archive inventory, family testimony with narrator + date + basis). Resemblance alone is never proof.
- **Never run facial recognition or reverse image search on living people.**
- For group portraits, record row, counting direction ("second from left, front row"), and who made the identification; leave uncertain faces unresolved.
- Preserve conflicting captions and dates (e.g., reverse says "Kyiv 1930" while documents show arrival in 1934) rather than silently overwriting.

## 3. Dating clues (record as hypotheses with basis)

- **Studio imprint:** Match embossed/stamped studio name and city against pre-1917 address calendars and photographer directories.
- **Document photos:** Issue date provides an upper bound (*taken on or before*), not the exact exposure date.
- **Digital forwarding dates:** Filenames or messenger export timestamps (e.g., Telegram/WhatsApp dates from the 2020s) reflect forwarding/copying, not photo creation. Separate copy dates from image dating.
- **Uniform clues:**
  - Red Army 1943-pattern shoulder boards (`погоны`) were introduced in January 1943 (applies only to verified contemporary Red Army uniforms).
  - Collar tabs with `кубари`/`шпалы` indicate pre-1943 Red Army uniforms (transition was gradual).
  - Cross-check rank insignia against documented promotion dates in military service records.

## 4. Storage and privacy

- Save the highest permitted resolution inside the project's `media/` directory with descriptive filenames and register every file in `media-manifest.json` (`scripts/gedcom_tool.py manifest`).
- Exclude photos of living people from shared atlases unless explicitly authorized.
- Ask explicit permission before uploading family photos to external enhancement, colorization, or recognition tools.
- For safe non-destructive restoration and delicate colorization of historical family portraits (with strict archival-document exclusion, human visual QA, and WebP promotion), see `references/photo-restoration.md`.
