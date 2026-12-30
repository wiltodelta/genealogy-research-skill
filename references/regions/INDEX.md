# Global Regional Research Hub (`references/regions/INDEX.md`)

Use this two-level routing table to jump straight to the exact regional archive guide, naming system (`scripts/match_score.py normalize|score|rank --system`), and calendar rule (`scripts/gedcom_tool.py calendar`) for any ancestor in the world.

| Region / Jurisdiction | Primary Guide | Naming System | Calendar / Script Notes | Top Open Free Starting Portals |
|---|---|---|---|---|
| **United States & Canada** | `references/north-america.md` | `auto` / `french` (Quebec) | Gregorian; 1950 US Census open | NARA, FamilySearch FTS, Chronicling America, Reclaim The Records, LAC, BAnQ |
| **UK & Ireland** | `references/uk-ireland.md` | `scottish_irish` / `auto` | Julian until 1752-09-02; Secretary Hand (1500-1700) | FreeBMD, FreeREG, FreeCEN, GRO, TNA UK, ScotlandsPeople, IrishGenealogy.ie, NLI |
| **France** | `references/western-northern-europe.md` | `french` (`dit` names) | French Republican (1792-1805) <-> Gregorian (`calendar --to french-republican` / `gregorian`) | *Archives Départementales*, INSEE MatchID (`deces.matchid.io`), BnF Gallica (IIIF) |
| **Germany, Austria & Switzerland** | `references/western-northern-europe.md`, `references/germans-mennonites-diaspora.md` | `germanic` | Kurrent/Sütterlin script; GOV historical hierarchy | Matricula Online, GOV (`gov.genealogy.net`), BSB Munich (IIIF), ONB (IIIF), e-codices |
| **Italy, Spain & Portugal** | `references/western-northern-europe.md` | `hispanic` / `auto` | Ecclesiastical Latin registers; double surnames (Iberia) | Portale Antenati, PARES, Tombo.pt, Vatican Library (IIIF) |
| **Netherlands & Belgium** | `references/western-northern-europe.md` | `dutch` (`van`/`de`) | Civil registration from 1811 | Open Archives (`openarch.nl`), WieWasWie, Delpher SRU |
| **Scandinavia & Finland** | `references/western-northern-europe.md` | `nordic` (patronymics) | Parish & household exam books (*husförhörslängder*) | Riksarkivet (Sweden), Digitalarkivet (Norway), Arkivalieronline (DK), HisKi/Astia (FI) |
| **Czechia, Slovakia & Hungary** | `references/western-northern-europe.md` | `slavic` / `germanic` | Latin/German/Czech/Hungarian parish books | ActaPublica, SOA Třeboň DigiArchiv, SOA Praha, Hungaricana |
| **Russia & Russian Empire** | `references/modern-archives.md`, `references/russia-records-access.md`, `references/saint-petersburg-leningrad.md`, `references/germans-mennonites-diaspora.md` | `slavic` | Julian until 1918-01-31 (+12d 1800s, +13d 1900s); Cyrillic numerals | Yandex Archive, Pamyat Naroda, GWAR, Goskatalog, Regional AIS |
| **Ukraine** | `references/uaroots.md` | `slavic` | Julian / Gregorian; Polish/Russian/Ukrainian records | UaRoots, FamilySearch DGS, TsDIAL, regional archives |
| **Lithuania & Belarus** | `references/lithuania-belarus.md` | `slavic` | Catholic (Latin/Polish) + Orthodox (Russian) | LVIA, NIAB, EAIS, Radzima |
| **Poland, Galicia & Bukovina** | `references/galicia-bukovina-poland.md` | `slavic` / `ashkenazi` | Habsburg house numbers & land cadastres | Szukaj w Archiwach, Geneteka, JRI-Poland, AGAD, Polona (IIIF) |
| **Moldova & Bessarabia** | `references/bessarabia-moldova.md` | `slavic` / `auto` | Russian / Romanian / Moldavian ASSR | ANA fonds 211/134, FamilySearch, JewishGen Bessarabia |
| **Caucasus & Central Asia** | `references/caucasus-armenia.md`, `references/central-asia-kazakhstan.md` | `slavic` / `auto` | Cameral descriptions, WWII evacuation lists | *Kavkazskiy Kalendar*, `evacuation.archive.uz` |
| **Latin America** | `references/latin-america-middle-east-asia-africa.md` | `hispanic` | Double paternal+maternal surnames; Catholic parish books | FamilySearch, PARES, Hemeroteca Nacional |
| **Middle East & Jewish Diaspora** | `references/latin-america-middle-east-asia-africa.md`, `references/galicia-bukovina-poland.md`, `references/seed-sources.md` | `ashkenazi` / `arabic` | Hebrew gematria (`calendar --to hebrew-gematria`), Ottoman *Nüfus* | JewishGen, JRI-Poland, Israel State Archives, Ottoman State Archives |
| **East & South Asia** | `references/latin-america-middle-east-asia-africa.md` | `east_asian` | *Jiapu*, *Koseki*, *Jokbo*, Panda/FIBIS | FamilySearch Chinese Genealogies, FIBIS, National Archives of India |
| **Australia, New Zealand & Africa** | `references/western-northern-europe.md`, `references/latin-america-middle-east-asia-africa.md` | `auto` / `arabic` | Newspapers, colonial civil & shipping lists | Trove v3, DigitalNZ/Papers Past, ANOM, NASA/eGGSA |

> **Historical place reconciliation:** For shifting borders and renamed towns worldwide, pair the regional guide with **World Historical Gazetteer (`whgazetteer.org`)** and **GOV (`gov.genealogy.net`)**.
