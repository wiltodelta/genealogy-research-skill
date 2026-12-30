# Privacy policy

Genealogy Research works with files in your workspace. Depending on the task, these can include a GEDCOM family tree, scans, photos, DNA matches and research notes. The bundled tools can save results in files such as research logs, exports and HTML atlases. They do not send your tree to the plugin author.

## What can leave your workspace

- **AI agent.** Your agent may send prompts, file contents and command output to its provider. Check the agent’s permissions and privacy settings before opening a family folder. Remove private details from the copy you share.
- **Archive and library helpers.** The GWAR tool (`scripts/gwar.py`) sends your search fields, such as a surname, to `gwar.mil.ru`. The frontier crawler (`scripts/frontier_crawler.py`) sends Wikidata QIDs and Wikipedia/Wikimedia Commons titles from your GEDCOM to `wikidata.org`, `wikipedia.org`, and `wikimedia.org` (never for living individuals). The IIIF helper (`scripts/iiif_fetch.py`) fetches manifests and page images from the public IIIF URLs you supply. If you use `scripts/bulk_ocr.py --backend command`, your configured external command receives the scan paths you pass.
- **Photo restoration.** The `baseline` command processes photos locally with OpenCV. The `restore` command sends the selected image and instructions to Google Gemini. A second pass can send the restored image for colorization. Use `restore --dry-run` to check the plan without calling Gemini.

The skill instructs the agent to ask before uploading personal documents, photos or DNA data. If you run a command yourself, check what it sends before you run it.

## Storage and sharing

You control the files saved in your workspace. To remove them, delete the originals and generated copies you no longer need. Check backups and synced folders separately. Online services handle the data they receive under their own policies. Use their privacy controls to manage or delete that data.

Atlas generation and GEDCOM exports redact details about living people by default. Review notes, images and attachments before sharing. Reserve `--include-living` for private backups.

For help, use [GitHub Issues](https://github.com/wiltodelta/genealogy-research-skill/issues) with fictional examples. Report a privacy or security flaw [privately](https://github.com/wiltodelta/genealogy-research-skill/security/advisories/new). Leave real family records out of both reports.
