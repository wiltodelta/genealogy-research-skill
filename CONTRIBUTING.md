# Contributing to genealogy-research-skill

Thank you for contributing! Because genealogy involves living people and sensitive personal records, every contribution must follow strict privacy and verification hygiene.

## Non-negotiable rules

1. **Strictly zero personal data.** Never include real living relatives, real family GEDCOM files, raw DNA/VCF exports, personal ZAGS scans, emails, phone numbers, or addresses in pull requests, issues, fixtures, or examples. Use clearly fictional names and settlements (e.g., *Vetrov*, *Gromova*, *Sosnovka*).
2. **Ground every archive URL and rule.** Only add or edit archival portal links and statutory rules that you have verified directly against official custodian pages or primary legislation.
3. **Run the verification gate before opening a PR:**
   ```bash
   bash scripts/maintain.sh
   ```
   All checks (`ruff`, `ruff format --check`, `pyright`, `sync_release_surfaces.py --check`, `pytest`, plus fix-aware lockfile audit on lockfile changes or `--release`) must exit 0.
4. **Keep `SKILL.md` compact (< 300 lines).** Put detailed regional or technical procedures into modular files under `references/` and link them from the Reference map in `SKILL.md`.
5. **Licensing:** All original contributions are licensed under the [MIT License](LICENSE). Do not copy prose from non-MIT-compatible sources.
