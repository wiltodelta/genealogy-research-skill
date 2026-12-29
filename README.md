# Genealogy Research Skill

**Trace your family history back to the records.**

Give your AI coding agent a few ancestor names, an old parish record, an existing GEDCOM file, or DNA matches. It helps separate people with the same name, checks dates and citations locally in Python, and builds an offline interactive HTML family atlas where living relatives are redacted by default.

```bash
npx skills add wiltodelta/genealogy-research-skill
```

*Works with Claude Code, Codex, Cursor, Antigravity, OpenClaw, Grok Build, and Gemini CLI.*

[**Open the live demo**](https://wiltodelta.com/projects/genealogy-research-skill/demo/) · [Quickstart](#quickstart) · [Website](https://wiltodelta.com/projects/genealogy-research-skill/) · [Changelog](CHANGELOG.md) · by [Victor Kuznetsov](https://wiltodelta.com/)

[![CI](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/wiltodelta/genealogy-research-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-1E4366.svg)](LICENSE)
[![skills.sh](https://skills.sh/b/wiltodelta/genealogy-research-skill)](https://skills.sh/wiltodelta/genealogy-research-skill)

<a href="https://wiltodelta.com/projects/genealogy-research-skill/demo/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/preview-atlas-dark.png">
    <img src="assets/preview-atlas.png" alt="Interactive pan/zoom Darwin-Wedgwood family tree atlas with ancestor portraits, citation-strength connectors, and a docked Charles Darwin source dossier">
  </picture>
</a>

*Charles Darwin and Emma Wedgwood were first cousins. Follow both branches to their shared Wedgwood grandparents, or select any person to inspect cited records. [Explore the live demo](https://wiltodelta.com/projects/genealogy-research-skill/demo/).*

## How it keeps namesakes separate

A plain LLM chat readily merges two people who share a name and forgets where a date came from. When a synthetic 1892 parish register lists two boys named Petr Vetrov, the skill compares parents, village, and calendar dates locally before touching the tree:

| Synthetic parish entry | Recorded birth | Parents | Village | Decision |
| --- | --- | --- | --- | --- |
| [Folio 14](tests/fixtures/sample_htr_page.txt) | March 12, 1892 | Ivan and Marfa | Sosnovka | Matches family account (`Ivanovich`, Sosnovka) |
| [Folio 15](tests/fixtures/folio_15.txt) | May 8, 1892 | Pavel and Darya | Zarechnoe | Kept separate and logged as a rejected match |

The accepted record is recorded in `family.ged` with a direct folio citation rather than an unsourced note:

```gedcom
1 BIRT
2 DATE 12 MAR 1892
2 PLAC Sosnovka, Synthetic Uezd
2 SOUR @S1@
3 PAGE f. 10, op. 1, d. 5, l. 14
```

## Quickstart

### 1. Install the skill

```bash
npx skills add wiltodelta/genealogy-research-skill
```

<details>
<summary>Other installation options (Claude Code plugin marketplace or manual git clone)</summary>

**Claude Code plugin marketplace:**

```text
/plugin marketplace add wiltodelta/genealogy-research-skill
/plugin install genealogy-research@genealogy-research
```

**Manual `git clone`:**

```bash
# Claude Code
git clone https://github.com/wiltodelta/genealogy-research-skill ~/.claude/skills/genealogy-research
# Codex / OpenClaw (shared agentskills.io path)
git clone https://github.com/wiltodelta/genealogy-research-skill ~/.agents/skills/genealogy-research
# Antigravity
git clone https://github.com/wiltodelta/genealogy-research-skill ~/.gemini/config/skills/genealogy-research
```

</details>

### 2. Open a folder for your family tree and ask your agent

Create a dedicated folder outside this repository and prompt your agent in English, Russian, or Ukrainian:

- **Start from family notes (no GEDCOM yet):**
  > *"My great-grandfather Petr Vetrov was born around 1892 in Sosnovka (Voronezh Governorate). Start a canonical GEDCOM 5.5.1, search open online archives first, keep homonyms separate, and queue login or paid portals for a joint pass."*
- **Audit an existing tree and build a shareable atlas:**
  > *"Validate `family.ged`, check dates, namesakes, and citation chains, and build an interactive HTML atlas with all living relatives automatically redacted."*
- **Combine DNA matches with archival branches:**
  > *"Run parental subtraction on our DNA match export (`K1` vs `K2`), cluster the 90-400 cM matches locally, and link top clusters to archival leads."*

### 3. What you get on disk

- **`family.ged`** - one lossless, validated GEDCOM 5.5.1 file with folio-level citations and automatic backups before every patch.
- **Checksummed media & inbox** - original archival scans stay untouched, paired with SHA-256 checksums and an inbox for notes or corrections from relatives.
- **Portable HTML atlas folder** - an offline `atlas.html` (plus `media/` when portraits are included) you can open in any browser or share with relatives, with living people hidden by default.

### Try the included Darwin-Wedgwood showcase locally

You can open the pre-built demo directly at [`examples/darwin_wedgwood/demo/darwin-atlas.html`](examples/darwin_wedgwood/demo/darwin-atlas.html), or rebuild it into a fresh folder with portraits copied automatically:

```bash
git clone https://github.com/wiltodelta/genealogy-research-skill.git
cd genealogy-research-skill

python3 scripts/gedcom_tool.py check examples/darwin_wedgwood/darwin_wedgwood.ged --root @I16@
python3 scripts/build_atlas.py examples/darwin_wedgwood/darwin_wedgwood.ged \
  --places examples/darwin_wedgwood/places.json \
  --updates examples/darwin_wedgwood/updates.json \
  --restorations examples/darwin_wedgwood/restoration_manifest.json \
  --copy-media-from examples/darwin_wedgwood \
  --out /tmp/darwin-demo/darwin-atlas.html
```

## Ancestor place map

Every geocoded birth and death location is plotted offline over Natural Earth coastlines with connections between recorded places and clickable resident lists.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/preview-map-dark.png">
  <img src="assets/preview-map.png" alt="Offline Natural Earth SVG map showing recorded Darwin-Wedgwood towns across England and Wales alongside clickable resident lists">
</picture>

*Offline SVG map generated by `scripts/build_atlas.py` with no external tile servers or network requests.*

## Portraits and reversible restoration

Original archival scans and portraits are never overwritten. Restored copies sit alongside the canonical scan in the atlas lightbox with an explicit provenance label and one-click toggle back to the original. Primary archival documents (metric books, censuses, certificates) are hard-blocked from generative edits.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/preview-gallery-dark.png">
  <img src="assets/preview-gallery.png" alt="Photo gallery lightbox displaying Charles Darwin's 1854 portrait with an Original vs. Restored toggle and deterministic tonal cleanup provenance badge">
</picture>

*Charles Darwin (1854 photograph by Maull & Fox, public domain) shown in the atlas lightbox with Original / Restored toggle.*

## Why I built it

My own family tree grew to thousands of people across Russian Empire, Ukrainian, Siberian, and diaspora archives. Keeping old-calendar dates, scans, DNA matches, and relatives' corrections straight without mixing up namesakes or exposing living people was too fragile to do by hand, and a plain LLM chat happily invents kinship links whenever sources disagree. So I built deterministic local Python checks around one canonical GEDCOM file, stripped out every trace of personal data, and open-sourced the skill.

## Privacy and limits

- **Local scripts vs. cloud agent context:** all validation, DNA math, GEDCOM patching, and atlas rendering run locally on your machine, and the generated HTML atlas makes no network requests. If you use a cloud LLM coding agent, its provider still sees whatever text or files you let the agent read; keep raw DNA files out of chat prompts and run the local CLI helpers directly when you want strict offline handling.
- **Human review stays required:** archives behind logins, CAPTCHAs, or paywalls are queued for a joint pass, and historical conclusions still require human judgment on conflicting records.

## Core capabilities

- **One verified family tree (`GEDCOM 5.5.1 / 7.0`, `Gramps XML`):** keep every ancestor, citation, negative search, and backup in one lossless file with automated date, age, homonym, and proof-chain checks.
- **Worldwide and ex-USSR archive workflows:** follow regional research guides across North America, Europe, Latin America, Asia, Africa, and Russian Empire / former USSR archives (parish books, revision lists, ZAGS, Pamyat Naroda, GWAR, Yandex Archive, IIIF libraries, and FamilySearch).
- **Local DNA triangulation and clustering:** analyze IBD segments, Leeds/Leiden clusters, parental subtraction, visual phasing, and raw `.vcf` trios on your own machine without uploading kits to third-party servers.
- **Shareable, privacy-redacted HTML atlas:** browse an interactive pan/zoom tree, ancestor portraits, an offline place map, timeline, updates feed, and source dossiers where living relatives are stripped before export.
- **Reversible photo restoration and family crowdsourcing:** protect primary documents from AI edits, toggle restored portraits against untouched originals, and reconcile relatives' corrections and Julian/Gregorian calendar offsets through a staged inbox.

## Deep dive documentation

- [**CLI reference & architecture**](docs/cli-and-architecture.md) - architecture diagram, worked Petr Vetrov homonym example, full CLI command catalog, and repository layout.
- [**Scientific methods & local engines**](docs/scientific-methods.md) - historical demography bounds, sparse Cholesky inbreeding, probabilistic record linkage, population-genetics math, and privacy isolation checks.
- [**`SKILL.md`**](SKILL.md) - progressive-disclosure entrypoint loaded by AI agents.
- [**`examples/darwin_wedgwood/`**](examples/darwin_wedgwood/) - public historical dataset, Wikimedia Commons portrait credits, and reproducible showcase files.

## License & attribution

Released under the [MIT License](LICENSE). Made by [Victor Kuznetsov](https://wiltodelta.com/).

[Privacy](PRIVACY.md) · [Terms](TERMS.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Portions of the regional source catalog, specialized regional/method guides, anti-trap verification rules, isolated GWAR TLS CA bundle, and CLI helper designs are adapted under the MIT License from [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). I also acknowledge [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) by Dmitrii Ilenkov for inspiring the separate archive-request checklist and resumable OCR design.
