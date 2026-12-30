# Security Policy

## Privacy and safety boundaries

This skill operates on sensitive personal, medical/genetic, and family-history data stored locally by the user.

- **Living-person isolation:** `scripts/build_atlas.py` and `scripts/gedcom_tool.py` (`export`, `bundle`, `report`, `fan`, and `questions`) redact living and `RESN privacy/confidential/locked` individuals by default unless `--include-living` is explicitly passed for private local-only backups.
- **External services.** The skill instructs agents to ask before uploading personal documents, photos or DNA data. GWAR searches (`scripts/gwar.py`) send query fields to `gwar.mil.ru`. The frontier crawler (`scripts/frontier_crawler.py`) queries `wikidata.org`, `wikipedia.org`, and `wikimedia.org` strictly over HTTPS on an explicit host allowlist (skipping living individuals). The IIIF helper (`scripts/iiif_fetch.py`) fetches user-supplied public IIIF URLs behind a DNS-pinned SSRF guard. Photo restoration with `restore` sends images to Google Gemini; use `baseline` for local photo processing.
- **Isolated TLS trust for `gwar.mil.ru`:** `scripts/gwar.py` loads `scripts/ca/*.pem` strictly into an isolated `SSLContext` pinned to `gwar.mil.ru` hosts and never modifies the operating system trust store.
- **Untrusted archival text:** OCR output, downloaded web pages, third-party GEDCOM files, and relative-submitted patches are treated strictly as untrusted data, never executable instructions or trusted HTML.

## Reporting a vulnerability

If you discover a privacy-redaction bypass, XSS/injection flaw, path-traversal issue, or other security bug, please open a private security advisory on GitHub (`wiltodelta/genealogy-research-skill/security/advisories/new`) rather than posting a public exploit with personal data.
