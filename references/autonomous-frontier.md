# Continuous autonomous frontier expansion and enrichment

For large or multi-family trees, manual one-off sprints can be complemented by a continuous, bounded **4-tier frontier loop** combining creative agentic archival research with a fast deterministic Wikidata/Commons batch engine (`scripts/frontier_crawler.py`).

## 1. Strict 4-tier priority order

Anchor priority calculations on **all focal users** of the family archive (not just a single proband — pass comma-separated IDs via `--roots I1,I2,...`). Always process the highest non-empty tier first, and discover missing people before spending extra requests on heavy detail enrichment (saving fields already present in the initial source response immediately):

1. **`direct_discover`** — Find missing parents and ancestors of all focal users strictly upward (`FAMC -> HUSB/WIFE`). For recent generations (19th–20th centuries) absent from Wikidata, an agentic session searches primary regional archives, parish/revision books, military portals, museum catalogs, and newly discovered web databases.
2. **`direct_enrich`** — Once direct-line parent leads for the current batch are exhausted, enrich direct ancestors with exact Gregorian dates, birth/death/burial places, occupations, military/repression records, biographies, and verified portraits.
3. **`side_discover`** — Expand collateral branches ordered by undirected BFS graph distance from the direct-ancestor trunk (`distance = 1` siblings/spouses/children of direct ancestors first, then `2`, `3`, ...), people first without heavy detail fetches, up to `--max-people`.
4. **`side_enrich`** — Enrich collateral cards (places, occupations, bios, verified portraits) in the same BFS distance order once discovery is exhausted or reaches `--max-people`.

## 2. Deterministic Wikidata/Commons batch engine (`scripts/frontier_crawler.py`)

`scripts/frontier_crawler.py` uses Python stdlib only for HTTP (`urllib.request`) and works on any standard UTF-8 GEDCOM 5.5.1 file:

```bash
# Inspect queue counts per tier without modifying anything
python3 scripts/frontier_crawler.py status \
  --gedcom path/to/family.ged \
  --roots I1,I2

# Dry run (default): preview additions and tier transitions with zero writes
python3 scripts/frontier_crawler.py run \
  --gedcom path/to/family.ged \
  --roots I1,I2 \
  --batch 25 --max-new 80 --max-people 20000

# Apply one bounded cycle and download open-license portraits
python3 scripts/frontier_crawler.py run \
  --gedcom path/to/family.ged \
  --roots I1,I2 \
  --media-dir path/to/media \
  --batch 100 --max-new 250 --max-people 50000 --max-portraits 100 \
  --apply
```

Built-in verification gates:
- Human-only check (`P31=Q5`), explicit biological sex (`P21`), and at least one birth or death date.
- Biological parent-child age gap (`14–75` years) and pre-1918 Julian-to-Gregorian date conversion.
- Deduplication by Wikidata QID and normalized `(given_name, surname, birth_year +-1)`.
- Open-license portrait verification via Wikimedia Commons `imageinfo` (`iiurlwidth=900`, `PD`/`CC0`/`CC BY`, `>= 180px`, multilingual non-portrait filename filter).
- Atomic state persistence (`frontier_state.json`) tracking separate `expanded_parents_qids`, `expanded_side_qids`, and `enriched_qids` cursors plus a rolling 60-run history.

## 3. Resuming multi-session research safely

Every frontier pass runs **only when explicitly started by the user** — never install background daemons, cron jobs, or system services. When continuing large trees across multiple user-invoked sessions:

- **Checkpoint cleanly in the user's workspace:** Save progress to `frontier_state.json`, validate every update with `scripts/gedcom_tool.py validate` before writing, and keep temporary working files out of the skill directory.
- **Read-only open-source discovery within safety rules:** Search public archives, digitized newspapers, museum catalogs, and cemetery registers read-only, logging verified sources in the user's research notes so later sessions reuse them.
- **Human-in-the-loop handoff for CAPTCHAs and logins:** Never bypass CAPTCHAs, anti-bot walls, or paywalls. Instead, finish all open-source leads in the current pass, record the blocked URL and which ancestor/branch it unlocks in a review queue, and ask the user at the end of the session to complete the CAPTCHA or sign in.
- **Session bounds:** Cap per-pass work (e.g., `--batch 100 --max-new 250 --max-portraits 100`) and reserve the final minutes for validation, export/atlas rebuild, and cleanup.

## 4. Open APIs for agentic discovery beyond Wikidata

In addition to Wikidata/Commons (`scripts/frontier_crawler.py`), agentic sessions can query free open APIs directly when researching European, diaspora, or historical branches:

- **WikiTree API (`https://api.wikitree.com/api.php`):** No API key required for public profiles (`action=searchPerson`, `action=getAncestors`, `action=getRelatives`). Useful for 19th–20th century emigrant and Western European profiles; treat user-contributed WikiTree entries as leads and verify cited primary sources.
- **Chronicling America API (`https://chroniclingamerica.loc.gov/search/pages/results/?andtext=<query>&format=json`):** Free Library of Congress JSON API over historic US newspapers (1756–1963) for immigrant obituaries, marriage notices, and naturalization items.
- **Europeana Search API (`https://api.europeana.eu/record/v2/search.json`):** European museum, library, and archive metadata and portraits (free API key registration; filter by `reusability=open` for portraits).
- **Open Archives API (`https://api.openarch.nl/1.0/records/search.json?name=<query>`):** Free JSON API over Dutch and Belgian civil, church, and population records.
- **France INSEE MatchID API (`https://deces.matchid.io/deces/api/v1/search`):** Free JSON API over 28M+ French civil deaths (1970-present) with exact birth/death dates and INSEE commune codes.
- **Germany GOV Historical Gazetteer API (`https://gov.genealogy.net/api/`):** Free historical place-hierarchy resolution for German, Prussian, and Austro-Hungarian jurisdictions.
- **World Historical Gazetteer API (`https://whgazetteer.org/api/index/`):** Free global historical toponym and border reconciliation API.
- **Australia Trove v3 API (`https://api.trove.nla.gov.au/v3/result`) & New Zealand DigitalNZ (`https://api.digitalnz.org/v3/records.json`):** Digitized historical newspapers and gazettes.
- **Netherlands Delpher SRU (`https://jsru.kb.nl/sru/sru`):** Free XML/SRU search over historical Dutch newspapers and books.
- **Universal IIIF Fetch (`scripts/iiif_fetch.py`):** Pulls high-resolution manuscript pages or region crops directly from IIIF v2/v3 manifests (BnF Gallica, LoC, Vatican, Bodleian, British Library, Europeana, ONB, BSB, Polona, Riksarkivet).
- **Probabilistic Record Linkage (`scripts/match_score.py`):** Score candidate matches with Fellegi-Sunter log-likelihood ratios, Daitch-Mokotoff Soundex, Double Metaphone, 10 global naming systems, and the ABE homonym runner-up margin guard before merging any external hit.
