---
description: Project-specific rules for developing, testing, and releasing genealogy-research-skill
---
# genealogy-research-skill

Act as a principal software engineer and archival genealogy methodologist maintaining this open-source agent skill and local Python CLI toolkit.

## Project-specific rules

- **Zero private personal data:** Never commit real private family names, living-person details, personal GEDCOM files, DNA exports, or personal scans. All tests and evals run strictly on synthetic fixtures under `tests/fixtures/`; public showcases under `examples/` use verified public-domain historical data only.
- **Verification gate:** Run `bash scripts/maintain.sh` bare before every commit, and `claude plugin validate .` whenever `.claude-plugin/` or `SKILL.md` changes.
- **Line endings:** Keep `.pem` certificates and `.sh` scripts with LF line endings (`.gitattributes`).
- **Single source of truth for releases:** Edit `release-meta.json` (version, descriptions, URLs, prompts, keywords, GitHub topics) and run `python3 scripts/sync_release_surfaces.py --write --rebuild-demos` so all 5 plugin manifests, `pyproject.toml`, `scripts/__init__.py`, `SKILL.md`, and `examples/darwin_wedgwood/demo/` stay synchronized, then run `uv lock` whenever the version changes so `uv.lock` matches `pyproject.toml`. `bash scripts/maintain.sh` enforces `--check`.
- **Personal website:** `wiltodelta.com` imports `website-content.json`, `assets/icon.svg`, release screenshots (`assets/preview-*.png`), showcase demo files (`examples/darwin_wedgwood/demo/*`), and the README section `Core capabilities` from each published stable GitHub release. Before tagging a release, review visitor-facing copy, README headings, and author credit (`by Victor Kuznetsov` in README, `By Victor Kuznetsov.` in `release-meta.json` / GitHub repo description, `authors`/`Author` in `pyproject.toml`) following `~/Documents/GitHub/wiltodelta-app/docs/product-updates.md` ("What product repositories owe the site").
