# Modern primary-source archival workflows

Practical procedures for modern neural-OCR archives, military portals, regional AIS systems, FamilySearch unindexed films, and OCR of printed directories, regional gazettes, and local-history books across the former USSR.

## 1. Yandex Archive neural OCR (`yandex.ru/archive`)

Yandex Archive ("Поиск по архивам") indexes handwritten metric books, confession rolls, revision lists, and 20th-century lists from **TsGA Moscow (ЦГА Москвы)**, **TsGAMO (ЦГАМО)**, **GAVO (ГАВО)**, and dozens of regional archives.

- **Query strategy:** Search with short surname roots + locality or given name, testing both modern and pre-reform forms (`Ветров` / `Вѣтров`, `Ефим` / `Евфимий`, `Фёдор` / `Феодор`). Because HTR confuses `о/а`, `и/н/п`, `т/ш`, and `в/б`, test phonetic/visual variants when a known parish returns zero.
- **Lightweight SSR extraction:** When `https://yandex.ru/archive/search` is directly reachable without triggering an interactive challenge, the search endpoint returns Next.js server-rendered HTML containing structured results inside its embedded `__NEXT_DATA__` JSON payload. Parsing that payload with polite pacing lets you batch-triage candidate fonds and folios without browser overhead, then open the winning scans for full visual reading.
- **Filter by archive, fond, and year range** once you identify the parish's call number (`фонд / опись / дело`).
- **Verify on the scan:** Yandex Archive highlights the matched word on the page image. Always read the full entry (left and right columns of the spread), check the page's annual/month heading, and record the exact `archive / fond / opis / delo / frame (кадр)` citation.
- **Negative-search discipline:** Missing a surname in Yandex OCR never proves absence from the book; handwriting degradation, ink bleed, and gutter folds cause high miss rates. For critical years, browse the parish section frame by frame.

## 2. WWII and WWI military portals

### `pamyat-naroda.ru` (TsAMO / WWII)
- Search by surname + given name + patronymic + birth year + birthplace (historical raion/oblast at 1941, not only modern names).
- Inspect **all document types** separately: `Учётно-послужная картотека (УПК)`, award lists (`наградные листы`), casualty reports (`донесения о безвозвратных потерях`), hospital/evacuation records, and military commissariat (`военкомат`) call-up cards.
- **Anti-trap:** Casualty lists often misspell surnames, villages, and next-of-kin names. Always open the original scan, read the full next-of-kin column (often naming mother or wife and exact village/street), and check whether two cards with similar names belong to homonyms from different villages.
- All records derived from one TsAMO dossier or mirrored across `pamyat-naroda.ru`, `podvignaroda.ru`, and `obd-memorial.ru` share one `independence_group`.

### Complementary WWII portals (`1418museum.ru` and `poisk.re`)
- **`1418museum.ru` (*Дорога памяти*):** Frequently hosts family-uploaded wartime portraits and exact birth/death dates missing from TsAMO award cards. Always cross-check the soldier's unit, birthplace, and patronymic against `pamyat-naroda.ru` before accepting a portrait — homonym uploads are common.
- **`poisk.re`:** Useful secondary aggregator for quick date/unit/birthplace lookup and cross-checking spelling variants across Soviet wartime databases; treat hits as leads and corroborate against primary TsAMO scans.

### `gwar.mil.ru` (WWI)
- Use `scripts/gwar.py` with the isolated Russian Trusted Root CA bundle (`scripts/ca/`) so TLS verification stays strict without modifying the OS trust store.
- Search by surname, uezd/volost, and regiment; check casualty reports, hospital cards, POW lists, and award orders.
- Always fetch and read the linked document scan (`scripts/gwar.py pages --page-id <ID> --download-dir <dir>` or viewer) rather than relying solely on the JSON card.
- Locality clusters of WWI soldiers are leads for parish/village affiliation, not proof of kinship.

## 3. Regional AIS portals

### KAISA / GAKK and neural-OCR regional portals
- Regional systems such as **KAISA (КАИСА)** and **GAKK (ГАКК, Krasnoyarsk)** increasingly provide full-text HTR/OCR search alongside digital reading rooms.
- Treat OCR hits as frame locators: verify the fond/opis/delo title, inspect the scan, and check neighboring folios for siblings or parents whose names OCR missed.
- Watch for regional AIS quirks: session timeouts, single-tab viewers, and separate search indexes for pre-1917 (`И-` / `Ф-`) vs Soviet (`Р-`) fonds.

### Paid hourly archival passes (e.g., GAAK, GIS UIAD, GASO Smolensk)
Many Russian regional and federal AIS portals (such as **GAAK — Altai Krai**, **GIS UIAD `online.archives.ru`**, **GASO Smolensk**, **OGAChO**) charge by the hour or day, and the timer starts on first file open.

**Mandatory pre-activation checklist (before paying or starting the timer):**
1. **Verify the exact catalog call numbers** (`fond`, `opis`, `delo`, inclusive years, and folio count) in the free catalog/inventories first.
2. **Confirm online scan availability** for every target `delo` (an inventory entry does not guarantee digitized images).
3. **Prepare an ordered reading list** of target years, parishes, and expected folio ranges so paid minutes are spent reading images, not navigating catalogs.
4. **Use a single viewer tab** where portals enforce one active file per session (opening a second tab can drop image loading in the first).
5. **Save citations and permitted notes immediately** as each frame is verified.

## 4. FamilySearch unindexed films & contact strips

- Many ex-USSR metric books and revision lists on FamilySearch are **image-only** (unindexed DGS films). See `references/familysearch-indexes.md`.
- For long unindexed runs, download only permitted targeted batches or inspect via the viewer, locate the section title page, map frame numbers to archival folios, and use `scripts/scan_montage.py` to build numbered single-column contact strips (e.g., parents column or head-of-household column) for rapid triage, then open every candidate frame at full resolution.

## 5. Local-history village book OCR and HTR search

- District chronicles, village histories (`история села`), kolkhoz jubilee books, memory books (`Книги памяти`), and printed diocesan gazettes (`Епархиальные ведомости`) often hold 19th–20th century resident lists, settler rosters, and photographs.
- Run local OCR/HTR on permitted PDFs/scans and search across pages with `scripts/htr_search.py`, which handles pre-reform Cyrillic (`ѣ/і/ѳ/ъ`), Latin/Polish/German diacritics, homoglyphs, hyphenated line wraps, and adjectival surname endings (`-ский/-ская/-ского`).
- Always verify OCR hits on the original page image and assess the book's own sources (archival citation vs oral recollection) under `references/anti-trap-verification.md`.

## 6. Access prioritization, gated portals, and paid-pass hygiene

Archive portals frequently sit behind one or more access barriers: **geo-restrictions** (unavailable from the region where the agent runs), **CAPTCHA or anti-bot checks**, **account registration / login**, or **paid hourly/daily passes**. Work through them in two stages:

1. **Stage 1 — Exhaust open, directly reachable sources first:**
   - Collect everything available from free, no-login, unblocked portals before asking the user to intervene.
   - If a regional archive site is geo-blocked or unreachable, check whether the same microfilm Image Group Number (DGS) is hosted on **FamilySearch** or another accessible mirror before deferring it.
2. **Stage 2 — Batch gated portals for human-in-the-loop collaboration:**
   - Never attempt to bypass CAPTCHAs, anti-bot walls, or paywalls. Instead, prepare a concise queue listing each gated portal, the exact barrier (`geo-blocked`, `CAPTCHA`, `login/registration`, or `paid pass`), the target call numbers, and whether online scans exist.
   - Invite the user to work through the batch together with the agent — e.g., enabling an authorized regional connection, creating an account or signing in, solving a CAPTCHA, or activating a paid pass — so the agent can inspect and extract the prepared call numbers immediately once access is open.
- **Before activating paid access or bulk downloading:**
  - Verify online digitization status on the target call numbers first (many online catalogs list non-digitized files).
  - Inspect the cover and opening folios before downloading a full volume so you do not duplicate a second copy (consistory vs parish copy) you already checked.
  - On double-sided act books with blank backs, inspect or download only the relevant sides; on massive unindexed multi-village volumes, check for narrower indexes or inventories before blind browsing.
- **Municipal burial registries:** Where open regional or municipal cemetery registries exist, searching by surname and cemetery can reveal shared family plots (spouses, parents, siblings) and expose day-month swaps or placeholder `01.01.YYYY` birthdates. Treat burial portals as secondary leads and corroborate dates against civil or parish acts.

## 7. Iterative research sprint loop & stop conditions

Because each newly read primary scan unlocks the next generation or jurisdiction (a baptism names parents and godparents; a military card names a regiment and next of kin; a 1917 census card names a migration origin), treat online archival work as a **repeating sprint loop**:

1. **Maintain a prioritized lead queue:** Track active leads by branch, target question, and access class (`open-online` -> `gated-online` -> `offline-request`).
2. **Execute open-online sprints continuously:** In each sprint, pick the highest-leverage `open-online` leads, check `research_log.json` first so you never repeat a checked call number or `rejected-match`, verify hits on primary scans, update GEDCOM + `media-manifest.json`, append newly discovered leads to the queue, and re-run `scripts/gedcom_tool.py validate`.
3. **Know when to pause or stop:**
   - **Online frontier reached:** Stop autonomous searching only when every active `open-online` lead has been exhausted and logged.
   - **Gated batch handoff:** When only `gated-online` leads remain (`geo-blocked`, `CAPTCHA`, `login`, `paid pass`), present the prepared queue (portal, barrier, verified call numbers, digitization status) for a single collaborative session with the user, then resume the sprint loop on the unlocked scans.
   - **Offline boundary:** When remaining leads require ZAGS certificates, written archive inquiries, relative interviews, or new DNA kits, draft the concrete requests (`references/archive-requests-and-zags.md`) and per-relative questions (`references/relatives-crowdsourcing.md`).
   - **Session checkpoint:** If stopping due to a user time/scope limit, leave the canonical GEDCOM validated, `research_log.json` updated, and the remaining lead queue explicitly listed so the next session resumes with zero rework.
