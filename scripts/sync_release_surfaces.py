#!/usr/bin/env python3
"""Synchronize and verify release metadata, manifests, website copy, and demo artifacts.

Single source of truth: `release-meta.json` at repository root.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

if __package__:
    from . import atomic_write_bytes, configure_utf8_stdio
    from .build_atlas import build_atlas_data
    from .build_atlas import main as build_atlas_main
    from .gedcom_tool import main as gedcom_main
    from .gedcom_tool import parse_gedcom, verify_restoration_manifest
    from .proof_engine import check_proof_chains
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import atomic_write_bytes, configure_utf8_stdio
    from scripts.build_atlas import build_atlas_data
    from scripts.build_atlas import main as build_atlas_main
    from scripts.gedcom_tool import main as gedcom_main
    from scripts.gedcom_tool import parse_gedcom, verify_restoration_manifest
    from scripts.proof_engine import check_proof_chains

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
FORBIDDEN_VISITOR_RE = re.compile(r"[<>`{}]|\b(?:sudo|pip install|brew install|npm install|MCP|CLI|CUDA|API)\b")


def load_release_meta(root: Path = ROOT) -> dict[str, Any]:
    return json.loads((root / "release-meta.json").read_text(encoding="utf-8"))


def render_claude_plugin(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": meta["name"],
        "version": meta["version"],
        "description": meta["manifest_description"],
        "author": {
            "name": meta["author"]["handle"],
            "url": meta["author"]["github_url"],
        },
        "repository": meta["repository"],
        "license": meta["license"],
        "skills": "./",
    }


def render_claude_marketplace(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": meta["name"],
        "owner": {
            "name": meta["author"]["handle"],
            "url": meta["author"]["github_url"],
        },
        "metadata": {
            "description": meta["manifest_description"],
            "version": meta["version"],
        },
        "plugins": [
            {
                "name": meta["name"],
                "description": meta["long_description"],
                "source": "./",
                "strict": False,
            }
        ],
    }


def render_codex_plugin(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": meta["name"],
        "version": meta["version"],
        "description": meta["manifest_description"],
        "author": {
            "name": meta["author"]["handle"],
            "url": meta["author"]["github_url"],
        },
        "homepage": meta["homepage"],
        "repository": meta["repository"],
        "license": meta["license"],
        "keywords": meta["keywords"],
        "skills": "./",
        "interface": {
            "displayName": meta["display_name"],
            "shortDescription": meta["short_description"],
            "longDescription": meta["long_description"],
            "developerName": meta["author"]["handle"],
            "category": meta["category"],
            "capabilities": ["Read", "Write"],
            "websiteURL": meta["homepage"],
            "defaultPrompt": meta["default_prompts"],
            "brandColor": meta["brand_color"],
            "composerIcon": meta["logo"],
            "logo": meta["logo"],
        },
    }


def render_cursor_plugin(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": meta["name"],
        "displayName": meta["display_name"],
        "version": meta["version"],
        "description": meta["manifest_description"],
        "author": {
            "name": meta["author"]["handle"],
            "url": meta["author"]["github_url"],
        },
        "homepage": meta["homepage"],
        "repository": meta["repository"],
        "license": meta["license"],
        "logo": meta["logo"],
        "category": meta["category"],
        "skills": "./",
        "keywords": meta["keywords"],
    }


def render_gemini_extension(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "$schema": "https://raw.githubusercontent.com/google-gemini/gemini-cli/main/schemas/gemini-extension.json",
        "name": meta["name"],
        "version": meta["version"],
        "description": meta["manifest_description"],
        "contextFileName": "SKILL.md",
    }


def expected_json_manifests(meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        ".claude-plugin/plugin.json": render_claude_plugin(meta),
        ".claude-plugin/marketplace.json": render_claude_marketplace(meta),
        ".codex-plugin/plugin.json": render_codex_plugin(meta),
        ".cursor-plugin/plugin.json": render_cursor_plugin(meta),
        "gemini-extension.json": render_gemini_extension(meta),
    }


def _sub_required(pattern: str, repl: str, text: str, label: str) -> str:
    updated, count = re.subn(pattern, lambda m: f"{m.group(1)}{repl}", text, count=1, flags=re.M)
    if count != 1:
        raise ValueError(f"Expected exactly 1 match for {label} (got {count})")
    return updated


def _sync_pyproject_text(text: str, meta: dict[str, Any]) -> str:
    text = _sub_required(r'^(version\s*=\s*)"[^"]*"', json.dumps(meta["version"]), text, "pyproject version")
    text = _sub_required(
        r'^(description\s*=\s*)"[^"]*"',
        json.dumps(meta["manifest_description"]),
        text,
        "pyproject description",
    )
    text = _sub_required(r'^(Homepage\s*=\s*)"[^"]*"', json.dumps(meta["homepage"]), text, "pyproject Homepage")
    text = _sub_required(r'^(Repository\s*=\s*)"[^"]*"', json.dumps(meta["repository"]), text, "pyproject Repository")
    text = _sub_required(
        r'^(Author\s*=\s*)"[^"]*"',
        json.dumps(meta["author"]["website_url"]),
        text,
        "pyproject Author",
    )
    return text


def _sync_init_text(text: str, meta: dict[str, Any]) -> str:
    return _sub_required(r'^(__version__\s*=\s*)"[^"]*"', json.dumps(meta["version"]), text, "scripts.__version__")


def _sync_skill_frontmatter(text: str, meta: dict[str, Any]) -> str:
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md must begin with YAML frontmatter")
    _, fm_block, body = text.split("---\n", 2)
    fm_block = _sub_required(r"^(name:\s*).+$", meta["name"], fm_block, "SKILL.md name")
    fm_block = _sub_required(r"^(license:\s*).+$", meta["license"], fm_block, "SKILL.md license")
    fm_block = _sub_required(r"^(\s+author:\s*).+$", meta["author"]["handle"], fm_block, "SKILL.md author")
    fm_block = _sub_required(
        r'^(\s+version:\s*)"[^"]*"$',
        json.dumps(meta["version"]),
        fm_block,
        "SKILL.md version",
    )
    return f"---\n{fm_block}---\n{body}"


def validate_website_content(content: Any) -> list[str]:
    """Validate website-content.json against wiltodelta-app/scripts/product-content.mjs rules."""
    errors: list[str] = []
    if not isinstance(content, dict) or sorted(content.keys()) != ["intro", "requirements", "sections"]:
        return ["website-content.json must be an object with exact keys: intro, requirements, sections"]

    def check_plain(label: str, value: Any, max_len: int) -> None:
        if not isinstance(value, str) or not value.strip():
            errors.append(f"website-content.json {label}: must be a non-empty string")
            return
        if len(value) > max_len:
            errors.append(f"website-content.json {label}: length {len(value)} exceeds {max_len}")
        match = FORBIDDEN_VISITOR_RE.search(value)
        if match:
            errors.append(f"website-content.json {label}: forbidden markup or jargon token {match.group(0)!r}")

    check_plain("intro", content["intro"], 400)
    check_plain("requirements", content["requirements"], 600)
    sections = content["sections"]
    if not isinstance(sections, list) or not (1 <= len(sections) <= 6):
        errors.append("website-content.json sections: must contain 1 to 6 [heading, body] pairs")
    else:
        for idx, item in enumerate(sections):
            if not isinstance(item, list) or len(item) != 2:
                errors.append(f"website-content.json sections[{idx}]: must be a 2-item list")
                continue
            check_plain(f"sections[{idx}][0]", item[0], 80)
            check_plain(f"sections[{idx}][1]", item[1], 650)
    return errors


def compute_demo_meta(root: Path = ROOT) -> dict[str, Any]:
    """Compute live showcase summary metrics directly from Darwin-Wedgwood GEDCOM."""
    demo_dir = root / "examples" / "darwin_wedgwood"
    ged_path = demo_dir / "darwin_wedgwood.ged"
    doc = parse_gedcom(ged_path.read_text(encoding="utf-8"))
    proof = check_proof_chains(doc, "@I16@")
    places = json.loads((demo_dir / "places.json").read_text(encoding="utf-8"))
    atlas = build_atlas_data(doc, places_coords=places)

    portrait_files = {
        m.get("src")
        for person in atlas["people"]
        for m in person.get("media", [])
        if isinstance(m, dict) and m.get("src")
    }
    grade_counts = proof.get("grade_counts", {})
    implex_gen3 = next(
        (row for row in proof.get("implex_by_generation", []) if row.get("generation") == 3),
        None,
    )
    total_edges = sum(int(v) for v in grade_counts.values())
    return {
        "version": load_release_meta(root)["version"],
        "dataset": "Darwin-Wedgwood Historical Pedigree (1730-1943)",
        "root_id": "@I16@",
        "root_name": proof.get("root_name", "Francis Darwin"),
        "people_count": len(atlas["people"]),
        "families_count": len(atlas["families"]),
        "portraits_count": len(portrait_files),
        "places_count": len(atlas.get("places", [])),
        "proved_edges": int(grade_counts.get("proved", 0)),
        "single_source_edges": int(grade_counts.get("single-source", 0)),
        "weak_edges": int(grade_counts.get("weak", 0)),
        "total_edges": total_edges,
        "inbreeding_f": proof.get("root_inbreeding_F", 0.0),
        "gen3_implex": implex_gen3.get("implex", 0.0) if implex_gen3 else 0.0,
        "gen3_distinct_ancestors": implex_gen3.get("distinct_ancestors", 0) if implex_gen3 else 0,
    }


def rebuild_demos(root: Path = ROOT) -> None:
    """Regenerate showcase HTML atlases, SVG fan charts, and demo-meta.json."""
    demo_base = root / "examples" / "darwin_wedgwood"
    out_dir = demo_base / "demo"
    out_dir.mkdir(parents=True, exist_ok=True)

    rc = build_atlas_main(
        [
            str(demo_base / "darwin_wedgwood.ged"),
            "--title",
            "Darwin-Wedgwood Historical Pedigree (1730-1943)",
            "--places",
            str(demo_base / "places.json"),
            "--updates",
            str(demo_base / "updates.json"),
            "--restorations",
            str(demo_base / "restoration_manifest.json"),
            "--copy-media-from",
            str(demo_base),
            "--out",
            str(out_dir / "darwin-atlas.html"),
        ]
    )
    if rc != 0:
        raise RuntimeError(f"darwin-atlas.html build failed with exit code {rc}")

    rc = build_atlas_main(
        [
            str(root / "tests" / "fixtures" / "sample_family.ged"),
            "--title",
            "Vetrov Family Archive (Privacy-Redacted Demo)",
            "--out",
            str(out_dir / "vetrov-atlas.html"),
        ]
    )
    if rc != 0:
        raise RuntimeError(f"vetrov-atlas.html build failed with exit code {rc}")

    for overlay, filename in (
        ("collapse", "fan-collapse.svg"),
        ("gaps", "fan-gaps.svg"),
        ("xdna", "fan-xdna.svg"),
    ):
        rc = gedcom_main(
            [
                "fan",
                str(demo_base / "darwin_wedgwood.ged"),
                "--root",
                "@I16@",
                "--generations",
                "4",
                "--overlay",
                overlay,
                "--force",
                "--out",
                str(out_dir / filename),
            ]
        )
        if rc != 0:
            raise RuntimeError(f"{filename} build failed with exit code {rc}")

    demo_meta = compute_demo_meta(root)
    (out_dir / "demo-meta.json").write_text(json.dumps(demo_meta, indent=2) + "\n", encoding="utf-8")


def sync_all(root: Path = ROOT, *, write: bool = False, rebuild: bool = False) -> list[str]:
    """Synchronize or verify every surface derived from release-meta.json."""
    meta = load_release_meta(root)
    errors: list[str] = []

    if len(meta.get("github_description", "")) > 350:
        errors.append("release-meta.json github_description exceeds GitHub 350-char limit")
    if not meta.get("github_description", "").endswith("By Victor Kuznetsov."):
        errors.append("release-meta.json github_description must end with 'By Victor Kuznetsov.'")
    if len(meta.get("github_topics", [])) > 20:
        errors.append("release-meta.json github_topics exceeds GitHub 20-topic limit")

    # 1. JSON manifests
    for rel, expected in expected_json_manifests(meta).items():
        path = root / rel
        rendered = json.dumps(expected, indent=2, ensure_ascii=False) + "\n"
        if write:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered, encoding="utf-8")
        else:
            if not path.is_file():
                errors.append(f"Missing manifest: {rel}")
            else:
                current = json.loads(path.read_text(encoding="utf-8"))
                if current != expected:
                    errors.append(f"Manifest out of sync with release-meta.json: {rel}")

    # 2. pyproject.toml, scripts/__init__.py, SKILL.md
    text_targets = (
        ("pyproject.toml", _sync_pyproject_text),
        ("scripts/__init__.py", _sync_init_text),
        ("SKILL.md", _sync_skill_frontmatter),
    )
    synced_texts: dict[str, str] = {}
    for rel, transform in text_targets:
        path = root / rel
        current_text = path.read_text(encoding="utf-8")
        updated_text = transform(current_text, meta)
        if write:
            if updated_text != current_text:
                path.write_text(updated_text, encoding="utf-8")
            synced_texts[rel] = updated_text
        else:
            if updated_text != current_text:
                errors.append(f"{rel} is out of sync with release-meta.json")
            synced_texts[rel] = current_text

    # 3. website-content.json contract validation
    website_path = root / "website-content.json"
    if not website_path.is_file():
        errors.append("Missing website-content.json")
    else:
        website_data = json.loads(website_path.read_text(encoding="utf-8"))
        errors.extend(validate_website_content(website_data))

    # 4. README.md, SKILL.md compatibility, CHANGELOG.md, and assets contract validation
    readme_text = (root / "README.md").read_text(encoding="utf-8")
    skill_text = synced_texts["SKILL.md"]
    for required_snippet in (
        "## Core capabilities",
        "## Quickstart",
        "by [Victor Kuznetsov](https://wiltodelta.com/)",
        "Made by [Victor Kuznetsov](https://wiltodelta.com/).",
    ):
        if required_snippet not in readme_text:
            errors.append(f"README.md missing required website/attribution contract snippet: {required_snippet!r}")
    for agent in meta.get("supported_agents", []):
        if agent not in readme_text:
            errors.append(f"README.md missing supported agent from release-meta.json: {agent!r}")
        if agent not in skill_text:
            errors.append(f"SKILL.md missing supported agent from release-meta.json: {agent!r}")

    try:
        extract_changelog_section(meta["version"], root)
    except ValueError as exc:
        errors.append(str(exc))

    for required_asset in (
        "assets/icon.svg",
        "assets/preview-atlas.png",
        "assets/preview-atlas-dark.png",
        "assets/preview-map.png",
        "assets/preview-map-dark.png",
        "assets/preview-gallery.png",
        "assets/preview-gallery-dark.png",
        "assets/social-preview.png",
    ):
        if not (root / required_asset).is_file():
            errors.append(f"Missing required website/release asset: {required_asset}")

    rest_manifest_path = root / "examples" / "darwin_wedgwood" / "restoration_manifest.json"
    if rest_manifest_path.is_file():
        rest_check = verify_restoration_manifest(
            rest_manifest_path,
            archive_root=root / "examples" / "darwin_wedgwood",
        )
        if not rest_check["valid"]:
            for err in rest_check["errors"]:
                errors.append(f"examples/darwin_wedgwood/restoration_manifest.json: {err}")

    # 5. Demo rebuild / demo-meta.json & artifact parity check
    if write and rebuild:
        rebuild_demos(root)
    demo_dir = root / "examples" / "darwin_wedgwood" / "demo"
    demo_meta_path = demo_dir / "demo-meta.json"
    expected_demo = compute_demo_meta(root)
    if write:
        if not rebuild:
            atomic_write_bytes(demo_meta_path, (json.dumps(expected_demo, indent=2) + "\n").encode("utf-8"))
    else:
        for artifact in (
            "darwin-atlas.html",
            "vetrov-atlas.html",
            "fan-collapse.svg",
            "fan-gaps.svg",
            "fan-xdna.svg",
        ):
            if not (demo_dir / artifact).is_file():
                errors.append(f"Missing generated showcase artifact: examples/darwin_wedgwood/demo/{artifact}")
        if not demo_meta_path.is_file():
            errors.append("Missing examples/darwin_wedgwood/demo/demo-meta.json")
        else:
            current_demo = json.loads(demo_meta_path.read_text(encoding="utf-8"))
            if current_demo != expected_demo:
                errors.append("examples/darwin_wedgwood/demo/demo-meta.json is out of sync with GEDCOM/version")

    return errors


def extract_changelog_section(version: str, root: Path = ROOT) -> str:
    """Extract the CHANGELOG.md body for `version` (with or without leading `v`)."""
    ver = version.lstrip("v").strip()
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    pattern = re.compile(rf"^## \[{re.escape(ver)}\][^\n]*\n(.*?)(?=^## \[|\Z)", re.M | re.S)
    match = pattern.search(text)
    if not match:
        raise ValueError(f"Version {ver!r} not found in CHANGELOG.md")
    return match.group(1).strip()


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdio()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    parser = argparse.ArgumentParser(description="Sync or check release metadata, manifests, website copy, and demos.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify all surfaces match release-meta.json (exit 1 on drift)",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="Rewrite all derived manifests and metadata from release-meta.json",
    )
    mode.add_argument(
        "--extract-changelog",
        metavar="VERSION",
        help="Print the CHANGELOG.md section for VERSION (for GitHub Release notes)",
    )
    parser.add_argument(
        "--rebuild-demos",
        action="store_true",
        help="With --write, also regenerate showcase HTML atlases, SVG fans, and demo-meta.json",
    )
    args = parser.parse_args(argv)
    if args.rebuild_demos and not args.write:
        parser.error("--rebuild-demos can only be used together with --write")

    try:
        if args.extract_changelog:
            body = extract_changelog_section(args.extract_changelog)
            sys.stdout.write(body + "\n")
            return 0

        errors = sync_all(ROOT, write=args.write, rebuild=args.rebuild_demos)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        log.error("Release surface sync failed: %s", exc)
        return 2
    if errors:
        for err in errors:
            log.error("%s", err)
        return 1
    if args.write:
        log.info("Synchronized all release surfaces from release-meta.json.")
    else:
        log.info("All release surfaces match release-meta.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
