# Genealogy Research Skill

**Trace your family history back to real historical records.**

Give your AI assistant a few ancestor names, an old birth record, a family tree exported from Ancestry, MyHeritage, FamilySearch, or Gramps, or your DNA match list. It helps separate people who share the same name, checks dates and citations locally on your computer, and builds an offline interactive family atlas where living relatives are hidden by default.

```bash
npx skills add wiltodelta/genealogy-research-skill
```

*Works with Claude Code, Codex, Cursor, Antigravity, OpenClaw, Grok Build, and Gemini CLI. Never used a terminal command before? See the [3-step beginner setup](#quickstart).*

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

*Charles Darwin and Emma Wedgwood were first cousins. Follow both branches to their shared Wedgwood grandparents, or select any person to inspect the cited historical records. [Explore the live demo](https://wiltodelta.com/projects/genealogy-research-skill/demo/).*

## Plain AI chat vs. Genealogy Research Skill

| Task | Plain AI chat | Genealogy Research Skill |
| --- | --- | --- |
| Look-alike namesakes | Merges people who share a name | Compares parents, village, and calendar dates locally before editing |
| Sources and citations | Forgets where a date came from | Saves archive call numbers and page citations inside standard GEDCOM |
| Living relatives | Easy to leak into shared files | Hides living and restricted people by default and checks the output |
| DNA match lists | Asks you to paste raw data into chat | Groups matches, shared segments, and trios locally on your computer |
| Shareable output | Static text in a chat thread | Offline interactive HTML atlas with portraits, place map, and fan charts |

## How it keeps look-alike namesakes separate

A plain AI chat readily merges two people who share a name and forgets where a date came from. When an 1892 parish register lists two boys named Petr Vetrov, the skill compares parents, village, and calendar dates locally before touching your tree:

| Example parish entry | Recorded birth | Parents | Village | Decision |
| --- | --- | --- | --- | --- |
| [Page 14](tests/fixtures/sample_htr_page.txt) | March 12, 1892 | Ivan and Marfa | Sosnovka | Matches family account (`Ivanovich`, Sosnovka) |
| [Page 15](tests/fixtures/folio_15.txt) | May 8, 1892 | Pavel and Darya | Zarechnoe | Kept separate and logged as a rejected match |

Only the matching record is added to your family tree, linked directly to its archive page instead of an unsourced note.

<details>
<summary>See how the citation is saved inside your tree file (GEDCOM)</summary>

```gedcom
1 BIRT
2 DATE 12 MAR 1892
2 PLAC Sosnovka, Synthetic Uezd
2 SOUR @S1@
3 PAGE f. 10, op. 1, d. 5, l. 14
```

</details>

## Quickstart

### 1. Install the skill

```bash
npx skills add wiltodelta/genealogy-research-skill
```

<details>
<summary>New to terminal commands? (3-step setup)</summary>

1. **Pick one AI assistant app** that supports skills, such as [Claude Code](https://claude.ai/code), [Cursor](https://cursor.com/), or [Codex](https://openai.com/codex/).
2. **Open the Terminal** inside that app (or the built-in Terminal on Mac / PowerShell on Windows), paste `npx skills add wiltodelta/genealogy-research-skill`, and press Enter.
3. **Choose your assistant** when prompted. For automatic date checks and HTML atlas building on your computer, install [Python 3.11 or newer](https://www.python.org/downloads/) if you do not have it yet.

</details>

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

### 2. Open a folder for your family tree and ask in plain language

Create a dedicated folder for your family history and write to your assistant in any language (it replies in the language you use):

- **Start from family stories (no tree yet):**
  > *"My great-grandfather Petr Vetrov was born around 1892 in Sosnovka. Start my family tree, check free online archives first, keep look-alike namesakes separate, and list any paid or sign-in sites for me to review."*
- **Check an existing tree (exported from Ancestry, MyHeritage, FamilySearch, or Gramps):**
  > *"Check `family.ged` for date mistakes, mixed-up namesakes, and missing sources, then build a shareable family atlas with all living relatives automatically hidden."*
- **Read an old handwritten record or family photo:**
  > *"Help me transcribe this scanned birth record, mark uncertain letters, and check whether it matches my ancestor before updating the tree."*
- **Connect DNA match lists to your tree:**
  > *"Group our exported DNA matches locally on my computer and show which family branches they point to."*

### 3. What you get on your computer

- **One verified family tree (`family.ged`)** - a standard GEDCOM file compatible with Ancestry, MyHeritage, FamilySearch, and Gramps, with source citations and an automatic backup before every change.
- **Untouched originals & family inbox** - original archival scans and photos are never overwritten, paired with file checksums and a staging inbox for notes or corrections from relatives.
- **Shareable offline family atlas** - an `atlas.html` folder you can open in any web browser or send to relatives, with living people hidden automatically before export.

### Explore the Darwin-Wedgwood example

You can browse the full showcase online at [**wiltodelta.com/projects/genealogy-research-skill/demo/**](https://wiltodelta.com/projects/genealogy-research-skill/demo/) or open [`examples/darwin_wedgwood/demo/darwin-atlas.html`](examples/darwin_wedgwood/demo/darwin-atlas.html) locally.

<details>
<summary>Rebuild the Darwin-Wedgwood showcase locally (optional, requires Python 3.11+)</summary>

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

</details>

## Ancestor place map

Every birth and death town in your tree is plotted offline over Natural Earth coastlines with connections between recorded places and clickable resident lists.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/preview-map-dark.png">
  <img src="assets/preview-map.png" alt="Offline Natural Earth SVG map showing recorded Darwin-Wedgwood towns across England and Wales alongside clickable resident lists">
</picture>

*Offline map generated locally with no external map servers or tracking.*

## Portraits and reversible restoration

Original archival scans and portraits are never overwritten. Restored copies sit alongside the original scan in the atlas lightbox with a clear label and one-click toggle back to the original. Primary archival documents (parish registers, censuses, certificates) are blocked from AI edits.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/preview-gallery-dark.png">
  <img src="assets/preview-gallery.png" alt="Photo gallery lightbox displaying Charles Darwin's 1854 portrait with an Original vs. Restored toggle and deterministic tonal cleanup provenance badge">
</picture>

*Charles Darwin (1854 photograph by Maull & Fox, public domain) shown in the atlas lightbox with an Original / Restored toggle.*

## Ancestor fan charts for proof gaps, pedigree collapse, and X-DNA

Generate radial SVG ancestor charts from your tree to spot missing primary sources ([proof gaps](examples/darwin_wedgwood/demo/fan-gaps.svg)), shared ancestors ([pedigree collapse](examples/darwin_wedgwood/demo/fan-collapse.svg)), and lines that can pass down X-chromosome DNA ([X-DNA paths](examples/darwin_wedgwood/demo/fan-xdna.svg)).

![Radial ancestor fan chart of Francis Darwin highlighting shared Wedgwood grandparents in violet](examples/darwin_wedgwood/demo/fan-collapse.svg)

*Francis Darwin's pedigree-collapse chart: Josiah and Sarah Wedgwood appear twice in generation 3 (`F = 1/16`, implex `I(3) = 0.25`).*

## Why I built it

My own family tree grew to thousands of people across Russian Empire, Ukrainian, Siberian, and diaspora archives. Keeping old-calendar dates, scans, DNA matches, and relatives' corrections straight without mixing up namesakes or exposing living people was too fragile to do by hand, and a plain AI chat happily invents kinship links whenever sources disagree. So I built deterministic local Python checks around one canonical tree file, stripped out every trace of personal data, and open-sourced the skill.

## Privacy and limits

- **Local tools vs. cloud AI chats:** tree validation, DNA calculations, backups, and atlas building run locally on your computer, and the generated HTML atlas makes no network requests. If you use a cloud AI assistant, its provider still sees whatever text or files you share in chat; keep raw DNA files out of chat prompts and use the local helpers directly when you want strict offline handling.
- **You stay in control:** sites behind logins, CAPTCHAs, or paywalls are never bypassed and are simply queued for you to review, and historical conclusions still benefit from your own review when records disagree.

## Core capabilities

- **One verified family tree (GEDCOM 5.5.1 / 7.0 and Gramps XML):** keep every ancestor, citation, negative search, and backup in one standard file with automated date, age, namesake, and proof checks.
- **Worldwide archive workflows:** follow regional research guides across North America, UK/Ireland, Europe, Latin America, Asia, Africa, and former USSR / Russian Empire archives (parish registers, censuses, civil records, military portals, digital libraries, and FamilySearch).
- **Private local DNA analysis:** group matches, compare shared segments, separate maternal and paternal lines, and check family trios on your own computer without uploading raw DNA files to third-party servers.
- **Shareable, privacy-redacted family atlas:** browse an interactive pan/zoom tree, ancestor portraits, an offline place map, timeline, updates feed, and cited records for every person, with living relatives removed before export.
- **Reversible photo restoration and family corrections:** protect primary documents from AI edits, toggle restored portraits against untouched originals, and reconcile relatives' stories and old/new calendar dates through a structured inbox.

## Deep dive documentation

- [**CLI reference & architecture**](docs/cli-and-architecture.md) - system diagram, worked Petr Vetrov homonym example, full command catalog, and repository layout.
- [**Scientific methods & local engines**](docs/scientific-methods.md) - historical demography bounds, Colleau inbreeding and Cazes implex, probabilistic record linkage, population-genetics math, and privacy isolation checks.
- [**`SKILL.md`**](SKILL.md) - progressive-disclosure instructions loaded by AI assistants.
- [**`examples/darwin_wedgwood/`**](examples/darwin_wedgwood/) - public historical dataset, Wikimedia Commons portrait credits, and reproducible showcase files.

## License & attribution

Released under the [MIT License](LICENSE). Made by [Victor Kuznetsov](https://wiltodelta.com/).

[Privacy](PRIVACY.md) · [Terms](TERMS.md) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Portions of the regional source catalog, specialized regional/method guides, anti-trap verification rules, isolated GWAR TLS CA bundle, and CLI helper designs are adapted under the MIT License from [DenisSergeevitch/ex-ussr-kinship-research](https://github.com/DenisSergeevitch/ex-ussr-kinship-research) (MIT License, Copyright (c) 2026 Denis Shiryaev). I also acknowledge [Claude Genealogy Skills](https://github.com/ilenkov4you/claude-genealogy-skills) by Dmitrii Ilenkov for inspiring the separate archive-request checklist and resumable OCR design.
