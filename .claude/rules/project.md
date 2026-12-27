---
description: Project-specific rules for developing, testing, and releasing genealogy-research-skill
---
# genealogy-research-skill

Act as a principal software engineer and archival genealogy methodologist maintaining this open-source agent skill and local Python CLI toolkit.

## Project-specific rules

- **Zero personal data:** Never commit real family names, dates, GEDCOM files, DNA exports, or personal scans. All examples, evals, and tests run strictly on synthetic fixtures under `tests/fixtures/`.
- **Verification gate:** Run `bash scripts/maintain.sh` bare before every commit, and `claude plugin validate .` whenever `.claude-plugin/` or `SKILL.md` changes.
- **Line endings:** Keep `.pem` certificates and `.sh` scripts with LF line endings (`.gitattributes`).
- **Personal website:** `wiltodelta.com` imports `website-content.json` and the README section `Core capabilities` from each published stable GitHub release, and captures the GitHub repository page in light and dark appearance. Before tagging a release, review visitor-facing copy, README headings, and author credit (`by Victor Kuznetsov` in README, `By Victor Kuznetsov.` in the GitHub repo description, `authors`/`Author` in `pyproject.toml`) following `~/Documents/GitHub/wiltodelta-app/docs/product-updates.md` ("What product repositories owe the site").
